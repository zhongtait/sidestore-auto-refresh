#!/usr/bin/env python3
"""Patch LiveContainer with 6-day expiration guard for launch_or_resume.

Replaces the eager 6-hour launch_or_resume check with a 6-day expiration policy,
preventing spurious network preflight failures on normal app launches while
preserving emergency expiration fallback when nearing 7-day certificate expiry.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_LAUNCH_REFRESH_POLICY_SIX_DAYS_V1"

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

    // LC_LAUNCH_REFRESH_POLICY_SIX_DAYS_V1
    static func isLaunchRefreshDue(now: Date, lastSuccess: Date?, profileExpiration: Date?) -> Bool {
        let sixDays: TimeInterval = 6 * 24 * 60 * 60
        if let lastSuccess {
            return now.timeIntervalSince(lastSuccess) >= sixDays
        }
        if let profileExpiration {
            return profileExpiration.timeIntervalSince(now) <= 24 * 60 * 60
        }
        return false
    }"""

RECOVER_OLD = """        observeMissedDeadline(now: Date())
        guard defaults.bool(forKey: enabledKey), defaults.object(forKey: earliestEligibleKey) != nil,
              compactWorkIsDue(now: Date()) else { return }
        Task { @MainActor in await execute(source: "launch_or_resume") }"""

RECOVER_NEW = """        observeMissedDeadline(now: Date())
        guard defaults.bool(forKey: enabledKey) else { return }
        let now = Date()
        let lastSuccess = defaults.object(forKey: lastSuccessfulKey) as? Date
        let profileExpiration: Date? = lastSuccess == nil ? (try? LiveContainerHostProfile.read(
            at: Bundle.main.bundleURL.appendingPathComponent("embedded.mobileprovision"),
            expectedBundleID: Bundle.main.bundleIdentifier ?? ""))?.expiration : nil
        guard LiveContainerRefreshPolicy.isLaunchRefreshDue(
            now: now,
            lastSuccess: lastSuccess,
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
        let shouldAdvanceExhausted = defaults.bool(forKey: retryExhaustedKey) &&
            (frequency != "interval" || (deadline ?? now) < now)
        if deadline == nil || deadline == (defaults.object(forKey: satisfiedDeadlineKey) as? Date) ||
            shouldAdvanceExhausted {
            let advancingExistingWindow = deadline != nil
            deadline = nextDate(after: max(now, deadline ?? now))
            defaults.set(deadline, forKey: deadlineKey)"""

ALARM_DISABLE_OLD = """        if #available(iOS 26.1, *), deadline > now {
            Task { @MainActor in await LiveContainerAutoRefreshAlarmProvider.scheduleIfAvailable(deadline: deadline) }
        }"""

ALARM_DISABLE_NEW = """        if #available(iOS 26.1, *), defaults.bool(forKey: alarmScheduledKey) {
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
