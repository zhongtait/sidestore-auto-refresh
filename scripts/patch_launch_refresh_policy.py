#!/usr/bin/env python3
"""Patch LiveContainer with a less eager launch_or_resume refresh policy.

Upstream refreshes on every launch or resume once its 6-hour window passes, which
runs the network preflight on ordinary launches. This patch refreshes on launch or
resume only when the last verified refresh is at least four days old, or when the
installed host profile expires within three days. With 7-day certificates that
leaves at least three days to open the app before the host itself expires, and the
host profile is read every time so a stale success record cannot hide an expiry.
Background scheduling is unchanged.

Also:
- Retries after a failure are scheduled only for the interval frequency; daily and
  weekly schedules move to their next occurrence instead.
- A daily or weekly time is used up by a success within the six hours before it (that
  refresh counts as the scheduled one, so the time is skipped) or by a failure from the
  lead time (1 hour) before it. Refreshes earlier that day, successful or not, never skip
  the next scheduled time. A used-up time advances from max(now, deadline) to its next
  occurrence, and a stored time later than the next one not yet used up (left by older
  builds, which pushed it a day further on every refresh) is pulled back to it.
- AlarmKit deadline alarms are not scheduled; an already scheduled alarm is
  cancelled. The pre-scheduled deadline notification remains the fallback.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_LAUNCH_REFRESH_POLICY_V2"

POLICY_OLD = """    static func workIsDue(now: Date, eligible: Date?, retry: Date?, pendingHandoff: Bool,
                          retryExhausted: Bool, manual: Bool) -> Bool {
        if pendingHandoff { return false }
        if manual { return true }
        if retryExhausted { return false }
        if let retry, retry > now { return false }
        if let eligible, eligible > now { return false }
        return true
    }"""

POLICY_NEW = """    static func workIsDue(now: Date, eligible: Date?, retry: Date?, pendingHandoff: Bool,
                          retryExhausted: Bool, manual: Bool) -> Bool {
        if pendingHandoff { return false }
        if manual { return true }
        if retryExhausted { return false }
        if let retry, retry > now { return false }
        if let eligible, eligible > now { return false }
        return true
    }

    // LC_LAUNCH_REFRESH_POLICY_V2: launch and resume refresh only when the last
    // verified refresh is old enough, or the installed host profile is close to
    // expiring. Background scheduling does not use this policy.
    static let launchRefreshMinimumAge: TimeInterval = 4 * 24 * 60 * 60
    static let launchRefreshExpiryMargin: TimeInterval = 3 * 24 * 60 * 60

    static func isLaunchRefreshDue(now: Date, lastSuccess: Date?, profileExpiration: Date?) -> Bool {
        if let profileExpiration, profileExpiration.timeIntervalSince(now) <= launchRefreshExpiryMargin {
            return true
        }
        guard let lastSuccess else { return false }
        return now.timeIntervalSince(lastSuccess) >= launchRefreshMinimumAge
    }

    // A daily or weekly time is used up by a success within the six hours before it (it counts
    // as the scheduled refresh) or by a failure from the lead time before it; refreshes
    // earlier that day never skip the next scheduled time. Every-six-hours schedules keep
    // upstream behavior.
    static func attemptConsumesScheduledTarget(frequency: String, target: Date, attempt: Date,
                                               succeeded: Bool, lead: TimeInterval) -> Bool {
        if frequency == "interval" { return true }
        return attempt >= target.addingTimeInterval(succeeded ? -6 * 60 * 60 : -lead)
    }"""

RECOVER_OLD = """        observeMissedDeadline(now: Date())
        guard defaults.bool(forKey: enabledKey), defaults.object(forKey: earliestEligibleKey) != nil,
              compactWorkIsDue(now: Date()) else { return }
        Task { @MainActor in await execute(source: "launch_or_resume") }"""

RECOVER_NEW = """        observeMissedDeadline(now: Date())
        guard defaults.bool(forKey: enabledKey) else { return }
        let now = Date()
        // LC_LAUNCH_REFRESH_POLICY_V2: the host profile is read on every launch, so a
        // stale success record can never hide an approaching expiry. The 6-hour
        // eligibility after a success is still enforced by compactWorkIsDue.
        let profileExpiration: Date? = (try? LiveContainerHostProfile.read(
            at: Bundle.main.bundleURL.appendingPathComponent("embedded.mobileprovision"),
            expectedBundleID: Bundle.main.bundleIdentifier ?? ""))?.expiration
        guard LiveContainerRefreshPolicy.isLaunchRefreshDue(
            now: now,
            lastSuccess: defaults.object(forKey: lastSuccessfulKey) as? Date,
            profileExpiration: profileExpiration
        ), compactWorkIsDue(now: now) else { return }
        Task { @MainActor in await execute(source: "launch_or_resume") }"""

RETRY_CATCH_OLD = """            if defaults.string(forKey: uncertainMutationKey) == nil,
               !requiresExplicitRetry,
               !(error is CancellationError), !LiveContainerRefreshPolicy.isUserActionFailure(nsError),
               let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
                defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
            } else {
                defaults.removeObject(forKey: nextRetryKey)
                defaults.set(true, forKey: retryExhaustedKey)
            }"""

RETRY_CATCH_NEW = """            let frequency = defaults.string(forKey: frequencyKey) ?? "interval"
            if frequency == "interval",
               defaults.string(forKey: uncertainMutationKey) == nil,
               !requiresExplicitRetry,
               !(error is CancellationError), !LiveContainerRefreshPolicy.isUserActionFailure(nsError),
               let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
                defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
            } else {
                defaults.removeObject(forKey: nextRetryKey)
                defaults.set(true, forKey: retryExhaustedKey)
            }"""

RETRY_EXPIRE_OLD = """                if defaults.string(forKey: uncertainMutationKey) == nil,
                   let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
                    defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
                } else { defaults.set(true, forKey: retryExhaustedKey) }"""

RETRY_EXPIRE_NEW = """                let frequency = defaults.string(forKey: frequencyKey) ?? "interval"
                if frequency == "interval",
                   defaults.string(forKey: uncertainMutationKey) == nil,
                   let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
                    defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
                } else {
                    defaults.removeObject(forKey: nextRetryKey)
                    defaults.set(true, forKey: retryExhaustedKey)
                }"""

SCHEDULE_ADVANCE_OLD = """        var deadline = defaults.object(forKey: deadlineKey) as? Date
        if deadline == nil || deadline == (defaults.object(forKey: satisfiedDeadlineKey) as? Date) ||
            (defaults.bool(forKey: retryExhaustedKey) && (deadline ?? now) < now) {
            let advancingExistingWindow = deadline != nil
            deadline = nextDate(after: now)
            defaults.set(deadline, forKey: deadlineKey)"""

SCHEDULE_ADVANCE_NEW = """        var deadline = defaults.object(forKey: deadlineKey) as? Date
        let frequency = defaults.string(forKey: frequencyKey) ?? "interval"
        // LC_LAUNCH_REFRESH_POLICY_V2: a daily or weekly target is never later than the next
        // scheduled time no refresh has used up; older builds pushed it on every refresh.
        if frequency != "interval", let stored = deadline {
            var upcoming = nextDate(after: now)
            if LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: frequency, target: upcoming,
                   attempt: defaults.object(forKey: lastSuccessfulKey) as? Date ?? .distantPast,
                   succeeded: true, lead: leadTime) {
                upcoming = nextDate(after: upcoming)
            }
            if stored > upcoming {
                deadline = upcoming
                defaults.set(upcoming, forKey: deadlineKey)
            }
        }
        // A failure before the window keeps the scheduled attempt.
        if let target = deadline, defaults.bool(forKey: retryExhaustedKey),
           !LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: frequency, target: target,
               attempt: now, succeeded: false, lead: leadTime) {
            defaults.removeObject(forKey: nextRetryKey)
            defaults.set(false, forKey: retryExhaustedKey)
            defaults.set(0, forKey: retryCountKey)
        }
        // A success counts for the target only inside its window; an earlier one leaves it scheduled.
        var targetSatisfied = false
        if let target = deadline, target == (defaults.object(forKey: satisfiedDeadlineKey) as? Date) {
            targetSatisfied = LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: frequency,
                target: target, attempt: defaults.object(forKey: lastSuccessfulKey) as? Date ?? now,
                succeeded: true, lead: leadTime)
        }
        let shouldAdvanceExhausted = defaults.bool(forKey: retryExhaustedKey) &&
            (frequency != "interval" || (deadline ?? now) < now)
        if deadline == nil || targetSatisfied || shouldAdvanceExhausted {
            let advancingExistingWindow = deadline != nil
            deadline = nextDate(after: max(now, deadline ?? now))
            defaults.set(deadline, forKey: deadlineKey)"""

ALARM_DISABLE_OLD = """        if #available(iOS 26.1, *), deadline > now {
            Task { @MainActor in await LiveContainerAutoRefreshAlarmProvider.scheduleIfAvailable(deadline: deadline) }
        }"""

ALARM_DISABLE_NEW = """        // This build does not schedule AlarmKit deadline alarms; the deadline
        // notification scheduled above remains the fallback.
        if #available(iOS 26.1, *), defaults.bool(forKey: alarmScheduledKey) {
            LiveContainerAutoRefreshAlarmProvider.cancelIfAvailable()
        }"""


def patch_repository(target_dir: Path) -> bool:
    app_delegate = target_dir / "LiveContainerSwiftUI/App/AppDelegate.swift"
    if not app_delegate.is_file():
        raise FileNotFoundError(f"Missing AppDelegate at {app_delegate}")

    text = app_delegate.read_text(encoding="utf-8")
    if MARKER in text:
        return False

    for old, label in (
        (POLICY_OLD, "LiveContainerRefreshPolicy.workIsDue"),
        (RECOVER_OLD, "recoverAfterLaunchOrResume"),
        (RETRY_CATCH_OLD, "execute catch retry scheduling"),
        (RETRY_EXPIRE_OLD, "expirationHandler retry scheduling"),
        (SCHEDULE_ADVANCE_OLD, "schedule() exhausted deadline advance"),
        (ALARM_DISABLE_OLD, "schedule() deadline alarm scheduling"),
    ):
        if old not in text:
            raise ValueError(f"Could not find {label} anchor in AppDelegate.swift")

    text = text.replace(POLICY_OLD, POLICY_NEW, 1)
    text = text.replace(RECOVER_OLD, RECOVER_NEW, 1)
    text = text.replace(RETRY_CATCH_OLD, RETRY_CATCH_NEW, 1)
    text = text.replace(RETRY_EXPIRE_OLD, RETRY_EXPIRE_NEW, 1)
    text = text.replace(SCHEDULE_ADVANCE_OLD, SCHEDULE_ADVANCE_NEW, 1)
    text = text.replace(ALARM_DISABLE_OLD, ALARM_DISABLE_NEW, 1)
    app_delegate.write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: patch_launch_refresh_policy.py <path-to-LiveContainer>", file=sys.stderr)
        sys.exit(1)
    applied = patch_repository(Path(sys.argv[1]))
    print(f"Patch applied: {applied}")
