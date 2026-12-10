#!/usr/bin/env python3
"""Patch LiveContainer with a less eager launch_or_resume refresh policy.

Upstream refreshes on every launch or resume once its 6-hour window passes, which
runs the network preflight on ordinary launches. This patch refreshes on launch or
resume only when the last verified refresh is at least four days old. With 7-day
certificates that leaves three days to open the app before the host itself expires.

- The profile inside the installed bundle changes only when the host is reinstalled;
  a refresh renews the profile in the device's profile store. It is therefore
  consulted only while no verified refresh has been recorded (due when it expires
  within three days).
- A launch or resume refresh never starts while the app is in the background. A
  background launch belongs to the background task; a launch refresh started there
  takes the run away from that task, which then completes at once, and iOS suspends
  the app in the middle of the refresh.
- Daily and weekly schedules: launch and resume start at most one refresh before the
  next scheduled window opens (a day at most), so a failed one is not repeated on every
  launch.

Background scheduling is unchanged.

Also:
- Retries after a failure are scheduled only for the interval frequency; daily and
  weekly schedules move to their next occurrence instead.
- A daily or weekly time is used up by a success within the six hours before it (that
  refresh counts as the scheduled one, so the time is skipped) or by an attempt that
  started from the lead time (1 hour) before it and failed. Refreshes earlier that day,
  successful or not, never skip the next scheduled time. A used-up time advances from
  max(now, deadline) to its next occurrence (every-six-hours schedules keep counting six
  hours from now, as upstream does) and is remembered, and a stored time later
  than the next one not yet used up (left by older builds, which pushed it a day further
  on every refresh) is pulled back to it.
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

    // LC_LAUNCH_REFRESH_POLICY_V2: launch and resume refresh only when the last verified
    // refresh is old enough. Background scheduling does not use this policy.
    static let launchRefreshMinimumAge: TimeInterval = 4 * 24 * 60 * 60
    static let launchRefreshExpiryMargin: TimeInterval = 3 * 24 * 60 * 60
    // Daily and weekly schedules: launch and resume start no refresh before this time.
    static let launchHoldKey = "liveContainerAutoRefreshLaunchHoldUntil"
    // The latest daily or weekly time an attempt has used up.
    static let usedTargetKey = "liveContainerAutoRefreshUsedTarget"

    // The profile inside the installed bundle changes only when the host is reinstalled; a
    // refresh renews the profile in the device's profile store. It is consulted only while
    // no verified refresh has been recorded.
    static func isLaunchRefreshDue(now: Date, lastSuccess: Date?, profileExpiration: Date?) -> Bool {
        if let lastSuccess { return now.timeIntervalSince(lastSuccess) >= launchRefreshMinimumAge }
        guard let profileExpiration else { return false }
        return profileExpiration.timeIntervalSince(now) <= launchRefreshExpiryMargin
    }

    // A daily or weekly time is used up by a success within the six hours before it (it counts
    // as the scheduled refresh) or by a failed attempt that started from the lead time before
    // it; refreshes earlier that day never skip the next scheduled time. Every-six-hours
    // schedules keep upstream behavior.
    static func attemptConsumesScheduledTarget(frequency: String, target: Date, attempt: Date,
                                               succeeded: Bool, lead: TimeInterval) -> Bool {
        if frequency == "interval" { return true }
        return attempt >= target.addingTimeInterval(succeeded ? -6 * 60 * 60 : -lead)
    }

    // Whether an upcoming daily or weekly time was already used up: recorded as such, or
    // covered by a success within the six hours before it.
    static func scheduledTimeIsUsedUp(_ time: Date, usedTarget: Date?, lastSuccess: Date?) -> Bool {
        if let usedTarget, time <= usedTarget { return true }
        guard let lastSuccess else { return false }
        return lastSuccess >= time.addingTimeInterval(-6 * 60 * 60)
    }"""

RECOVER_OLD = """        observeMissedDeadline(now: Date())
        guard defaults.bool(forKey: enabledKey), defaults.object(forKey: earliestEligibleKey) != nil,
              compactWorkIsDue(now: Date()) else { return }
        Task { @MainActor in await execute(source: "launch_or_resume") }"""

RECOVER_NEW = """        observeMissedDeadline(now: Date())
        guard defaults.bool(forKey: enabledKey) else { return }
        // LC_LAUNCH_REFRESH_POLICY_V2: a background launch belongs to the background task. A
        // launch refresh started there would take the run away from that task, which then
        // completes at once, and iOS suspends the app in the middle of the refresh.
        guard UIApplication.shared.applicationState != .background else { return }
        let now = Date()
        let scheduled = (defaults.string(forKey: frequencyKey) ?? "interval") != "interval"
        if scheduled, let hold = defaults.object(forKey: LiveContainerRefreshPolicy.launchHoldKey) as? Date,
           hold > now { return }
        let lastSuccess = defaults.object(forKey: lastSuccessfulKey) as? Date
        let profileExpiration: Date? = lastSuccess == nil ? (try? LiveContainerHostProfile.read(
            at: Bundle.main.bundleURL.appendingPathComponent("embedded.mobileprovision"),
            expectedBundleID: Bundle.main.bundleIdentifier ?? ""))?.expiration : nil
        guard LiveContainerRefreshPolicy.isLaunchRefreshDue(
            now: now,
            lastSuccess: lastSuccess,
            profileExpiration: profileExpiration
        ), compactWorkIsDue(now: now) else { return }
        if scheduled {
            // Daily and weekly schedules: launch and resume start at most one refresh before the
            // next scheduled window opens (a day at most), so a failed one is not repeated on
            // every launch.
            var holdUntil = nextDate(after: now).addingTimeInterval(-leadTime)
            if holdUntil <= now {
                holdUntil = nextDate(after: nextDate(after: now)).addingTimeInterval(-leadTime)
            }
            defaults.set(min(holdUntil, now.addingTimeInterval(24 * 60 * 60)),
                         forKey: LiveContainerRefreshPolicy.launchHoldKey)
        }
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
        var targetSatisfied = deadline != nil && deadline == (defaults.object(forKey: satisfiedDeadlineKey) as? Date)
        // LC_LAUNCH_REFRESH_POLICY_V2: daily and weekly schedules.
        if frequency != "interval", var target = deadline {
            let lastSuccess = defaults.object(forKey: lastSuccessfulKey) as? Date
            // The target is never later than the next scheduled time that is not used up;
            // older builds pushed it a day further on every refresh.
            var upcoming = nextDate(after: now)
            if LiveContainerRefreshPolicy.scheduledTimeIsUsedUp(upcoming,
                   usedTarget: defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date,
                   lastSuccess: lastSuccess) {
                upcoming = nextDate(after: upcoming)
            }
            if target > upcoming {
                target = upcoming
                deadline = upcoming
                defaults.set(upcoming, forKey: deadlineKey)
                targetSatisfied = false
            }
            // A success counts for the target only within the six hours before it; an earlier
            // one leaves it scheduled.
            if targetSatisfied {
                targetSatisfied = LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: frequency,
                    target: target, attempt: lastSuccess ?? now, succeeded: true, lead: leadTime)
            }
            // A failed attempt that started before the window keeps the scheduled attempt.
            if defaults.bool(forKey: retryExhaustedKey),
               !LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: frequency, target: target,
                   attempt: defaults.object(forKey: lastAttemptKey) as? Date ?? now,
                   succeeded: false, lead: leadTime) {
                defaults.removeObject(forKey: nextRetryKey)
                defaults.set(false, forKey: retryExhaustedKey)
                defaults.set(0, forKey: retryCountKey)
            }
        }
        let shouldAdvanceExhausted = defaults.bool(forKey: retryExhaustedKey) &&
            (frequency != "interval" || (deadline ?? now) < now)
        if deadline == nil || targetSatisfied || shouldAdvanceExhausted {
            let advancingExistingWindow = deadline != nil
            if frequency != "interval" {
                if let usedUp = deadline {
                    // Remembered so that the time is not scheduled again before it has passed.
                    defaults.set(usedUp, forKey: LiveContainerRefreshPolicy.usedTargetKey)
                } else {
                    // A new or edited schedule starts fresh.
                    defaults.removeObject(forKey: LiveContainerRefreshPolicy.usedTargetKey)
                    defaults.removeObject(forKey: LiveContainerRefreshPolicy.launchHoldKey)
                }
            }
            // Every-six-hours schedules count from now, as upstream does.
            deadline = nextDate(after: frequency == "interval" ? now : max(now, deadline ?? now))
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
