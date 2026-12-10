#!/usr/bin/env python3
"""Unit tests for the launch refresh policy patch script."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from scripts.patch_launch_refresh_policy import (
    ALARM_DISABLE_NEW,
    ALARM_DISABLE_OLD,
    MARKER,
    POLICY_NEW,
    POLICY_OLD,
    RECOVER_NEW,
    RECOVER_OLD,
    RETRY_CATCH_NEW,
    RETRY_CATCH_OLD,
    RETRY_EXPIRE_NEW,
    RETRY_EXPIRE_OLD,
    SCHEDULE_ADVANCE_NEW,
    SCHEDULE_ADVANCE_OLD,
    patch_repository,
)

POLICY_HARNESS = """
import Foundation

struct LiveContainerRefreshPolicy {
__POLICY__
}

let now = Date(timeIntervalSince1970: 1_800_000_000)
let day: TimeInterval = 86_400
func due(_ lastSuccessDaysAgo: Double?, _ profileExpiresInDays: Double?) -> Bool {
    LiveContainerRefreshPolicy.isLaunchRefreshDue(now: now,
        lastSuccess: lastSuccessDaysAgo.map { now.addingTimeInterval(-$0 * day) },
        profileExpiration: profileExpiresInDays.map { now.addingTimeInterval($0 * day) })
}
let cases: [(Double?, Double?)] = [
    (1.0 / 24, 6), (3.9, 6), (4, 6), (6, nil), (nil, nil), (nil, 3), (nil, 3.1), (1, 2), (1, -2), (5, 7),
]
print(cases.map { due($0.0, $0.1) ? "1" : "0" }.joined())
let target = now
let hour: TimeInterval = 3_600
let attempts: [(String, Double, Bool)] = [
    ("daily", -7, true), ("daily", -5, true), ("daily", 1, true),
    ("daily", -2, false), ("daily", -0.5, false), ("weekly", -8, true), ("interval", -20, false),
]
print(attempts.map {
    LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: $0.0, target: target,
        attempt: target.addingTimeInterval($0.1 * hour), succeeded: $0.2, lead: hour) ? "1" : "0"
}.joined())
"""

# The shipped recoverAfterLaunchOrResume() and schedule() fragments run inside a stand-in
# scheduler. Time is real: waiting moves every stored date and the schedule back instead.
SCHEDULER_HARNESS = r"""
import Foundation

struct LiveContainerRefreshPolicy {
__POLICY__
}

final class UIApplication {
    enum State { case active, inactive, background }
    static let shared = UIApplication()
    var applicationState = State.active
}

struct LiveContainerHostProfile {
    let expiration: Date
    static var bundledExpiration = Date()
    static var reads = 0
    static func read(at url: URL, expectedBundleID: String) throws -> Self {
        reads += 1
        return Self(expiration: bundledExpiration)
    }
}

enum Scheduler {
    static let defaults = UserDefaults(suiteName: "lc.refresh.harness.\(ProcessInfo.processInfo.processIdentifier)")!
    static let enabledKey = "enabled", deadlineKey = "deadline", frequencyKey = "frequency"
    static let retryExhaustedKey = "exhausted", nextRetryKey = "retry", retryCountKey = "count"
    static let satisfiedDeadlineKey = "satisfied", lastSuccessfulKey = "lastSuccess"
    static let lastAttemptKey = "lastAttempt", earliestEligibleKey = "eligible"
    static let dateKeys = [deadlineKey, nextRetryKey, satisfiedDeadlineKey, lastSuccessfulKey, lastAttemptKey,
        earliestEligibleKey, "liveContainerAutoRefreshLaunchHoldUntil", "liveContainerAutoRefreshUsedTarget"]
    static let leadTime: TimeInterval = 60 * 60
    static var firstScheduledTime = Date()
    static var period: TimeInterval = 86_400
    static var launchAttempts = 0

    // Shadows Swift's Task inside the scheduler: a launch attempt is counted, not run.
    struct Task {
        @discardableResult init(_ operation: @escaping @MainActor () async -> Void) { Scheduler.launchAttempts += 1 }
    }
    static func execute(source: String) async {}
    static func observeMissedDeadline(now: Date) {}

    // Scheduled times repeat every period (a day, or a week) from firstScheduledTime; an
    // every-six-hours schedule counts from the given date, as upstream does.
    private static func nextDate(after date: Date) -> Date {
        if (defaults.string(forKey: frequencyKey) ?? "interval") == "interval" {
            return date.addingTimeInterval(6 * 60 * 60)
        }
        let elapsed = date.timeIntervalSince(firstScheduledTime)
        return elapsed < 0 ? firstScheduledTime
            : firstScheduledTime.addingTimeInterval((floor(elapsed / period) + 1) * period)
    }

    private static func compactWorkIsDue(now: Date) -> Bool {
        LiveContainerRefreshPolicy.workIsDue(now: now,
            eligible: defaults.object(forKey: earliestEligibleKey) as? Date,
            retry: defaults.object(forKey: nextRetryKey) as? Date,
            pendingHandoff: false,
            retryExhausted: defaults.bool(forKey: retryExhaustedKey), manual: false)
    }
    static func scheduledWorkIsDue() -> Bool { compactWorkIsDue(now: Date()) }

    static func recoverAfterLaunchOrResume() {
__RECOVER__
    }

    static func schedule() {
        let now = Date()
__SCHEDULE__
            // Initial schedule creation must not erase a just-recorded failure/backoff.
            if advancingExistingWindow {
                defaults.removeObject(forKey: nextRetryKey)
                defaults.set(false, forKey: retryExhaustedKey)
                defaults.set(0, forKey: retryCountKey)
            }
        }
    }

    // execute(): beginRun, the catch block of a daily schedule, then the deferred schedule().
    static func attemptFails() {
        defaults.set(Date(), forKey: lastAttemptKey)
        defaults.set(defaults.integer(forKey: retryCountKey) + 1, forKey: retryCountKey)
        defaults.removeObject(forKey: nextRetryKey)
        defaults.set(true, forKey: retryExhaustedKey)
        schedule()
    }

    // execute(): beginRun, markVerified, then the deferred schedule().
    static func attemptSucceeds() {
        defaults.set(Date(), forKey: lastAttemptKey)
        defaults.set(Date().addingTimeInterval(6 * 60 * 60), forKey: earliestEligibleKey)
        defaults.removeObject(forKey: nextRetryKey)
        defaults.set(0, forKey: retryCountKey)
        defaults.set(false, forKey: retryExhaustedKey)
        defaults.set(Date(), forKey: lastSuccessfulKey)
        if let deadline = defaults.object(forKey: deadlineKey) as? Date {
            defaults.set(deadline, forKey: satisfiedDeadlineKey)
        }
        schedule()
    }

    // scheduleChanged(): the user edits the schedule.
    static func scheduleChanged() {
        defaults.removeObject(forKey: deadlineKey)
        defaults.removeObject(forKey: satisfiedDeadlineKey)
        defaults.set(false, forKey: retryExhaustedKey)
        defaults.set(0, forKey: retryCountKey)
        schedule()
    }
}

let hour: TimeInterval = 3_600
let d = Scheduler.defaults

func start(lastSuccessDaysAgo: Double?, hoursToScheduledTime: Double, bundledProfileExpiresInDays: Double = -2,
           weekly: Bool = false) {
    for key in Scheduler.dateKeys + [Scheduler.retryExhaustedKey, Scheduler.retryCountKey] {
        d.removeObject(forKey: key)
    }
    d.set(true, forKey: Scheduler.enabledKey)
    d.set(weekly ? "weekly" : "daily", forKey: Scheduler.frequencyKey)
    Scheduler.period = (weekly ? 7 : 1) * 86_400
    Scheduler.firstScheduledTime = Date().addingTimeInterval(hoursToScheduledTime * hour)
    Scheduler.launchAttempts = 0
    UIApplication.shared.applicationState = .active
    LiveContainerHostProfile.reads = 0
    LiveContainerHostProfile.bundledExpiration = Date().addingTimeInterval(bundledProfileExpiresInDays * 24 * hour)
    if let days = lastSuccessDaysAgo {
        d.set(Date().addingTimeInterval(-days * 24 * hour), forKey: Scheduler.lastSuccessfulKey)
    }
    Scheduler.schedule()
}

func wait(hours: Double) {
    for key in Scheduler.dateKeys {
        if let date = d.object(forKey: key) as? Date {
            d.set(date.addingTimeInterval(-hours * hour), forKey: key)
        }
    }
    Scheduler.firstScheduledTime = Scheduler.firstScheduledTime.addingTimeInterval(-hours * hour)
    LiveContainerHostProfile.bundledExpiration =
        LiveContainerHostProfile.bundledExpiration.addingTimeInterval(-hours * hour)
}

// App launch or scene activation, followed by the schedule() every launch runs.
// True when it started a refresh.
func opensApp() -> Bool {
    let before = Scheduler.launchAttempts
    Scheduler.recoverAfterLaunchOrResume()
    Scheduler.schedule()
    return Scheduler.launchAttempts > before
}

func hoursToTarget() -> Double {
    let seconds = (d.object(forKey: Scheduler.deadlineKey) as! Date).timeIntervalSinceNow
    return (seconds / hour * 2).rounded() / 2
}

var out: [String: Any] = [:]

// A refresh renews the profile in the device's profile store, not the one inside the bundle.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 20, bundledProfileExpiresInDays: -2)
out["stale_profile_starts_refresh"] = opensApp()
out["stale_profile_reads"] = LiveContainerHostProfile.reads

// A failed launch attempt is not repeated on every launch; the scheduled attempt stays.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 20)
out["retry_first_open"] = opensApp()
Scheduler.attemptFails()
out["retry_second_open"] = opensApp()
wait(hours: 10)
out["retry_open_after_10h"] = opensApp()
out["retry_target_kept"] = hoursToTarget()
wait(hours: 9.5)
out["retry_scheduled_due_in_window"] = Scheduler.scheduledWorkIsDue()

// A failure inside the window uses the time up, and it stays used up.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 0.5)
Scheduler.attemptFails()
out["window_failure_target"] = hoursToTarget()
Scheduler.schedule()
out["window_failure_target_after_reschedule"] = hoursToTarget()

// After a failed scheduled attempt: one launch attempt, then none until the next window.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 0.5)
Scheduler.attemptFails()
wait(hours: 3)
out["after_scheduled_failure_first_open"] = opensApp()
Scheduler.attemptFails()
out["after_scheduled_failure_second_open"] = opensApp()
out["after_scheduled_failure_target"] = hoursToTarget()

// A background launch belongs to the background task and never starts a launch refresh.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 20)
UIApplication.shared.applicationState = .background
out["background_launch_starts_refresh"] = opensApp()
UIApplication.shared.applicationState = .active
out["foreground_after_background_starts_refresh"] = opensApp()

// Without a recorded success the bundled profile decides.
start(lastSuccessDaysAgo: nil, hoursToScheduledTime: 20, bundledProfileExpiresInDays: 2)
out["no_record_expiring_profile"] = opensApp()
out["no_record_reads"] = LiveContainerHostProfile.reads
start(lastSuccessDaysAgo: nil, hoursToScheduledTime: 20, bundledProfileExpiresInDays: 5)
out["no_record_fresh_profile"] = opensApp()

// A target older builds pushed days ahead returns to the next time that is not used up.
start(lastSuccessDaysAgo: 2, hoursToScheduledTime: 1)
d.set(Date().addingTimeInterval(73 * hour), forKey: Scheduler.deadlineKey)
Scheduler.schedule()
out["far_target_pulled_back"] = hoursToTarget()
start(lastSuccessDaysAgo: 2.0 / 24, hoursToScheduledTime: 1)
d.set(Date().addingTimeInterval(73 * hour), forKey: Scheduler.deadlineKey)
Scheduler.schedule()
out["far_target_after_recent_success"] = hoursToTarget()

// A success earlier that day keeps the scheduled time; one within six hours uses it up.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 20)
Scheduler.attemptSucceeds()
out["early_success_target"] = hoursToTarget()
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 5)
Scheduler.attemptSucceeds()
out["late_success_target"] = hoursToTarget()
Scheduler.schedule()
out["late_success_target_after_reschedule"] = hoursToTarget()

// A missed time followed by a failed launch attempt: no second attempt.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 20)
wait(hours: 23)
out["missed_first_open"] = opensApp()
Scheduler.attemptFails()
out["missed_target_after_failure"] = hoursToTarget()
out["missed_second_open"] = opensApp()

// Editing the schedule starts fresh.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 20)
_ = opensApp()
Scheduler.attemptFails()
Scheduler.scheduleChanged()
out["open_after_schedule_change"] = opensApp()

// A weekly schedule holds launch attempts for a day at most.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 100, weekly: true)
_ = opensApp()
Scheduler.attemptFails()
wait(hours: 23)
out["weekly_open_after_23h"] = opensApp()
wait(hours: 2)
out["weekly_open_after_25h"] = opensApp()
out["weekly_target_kept"] = hoursToTarget()

// Every-six-hours schedules keep upstream behavior.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 20)
d.set("interval", forKey: Scheduler.frequencyKey)
d.set(true, forKey: Scheduler.retryExhaustedKey)
Scheduler.schedule()
out["interval_exhausted_stays"] = d.bool(forKey: Scheduler.retryExhaustedKey)
out["interval_target"] = hoursToTarget()

start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 20)
d.set("interval", forKey: Scheduler.frequencyKey)
Scheduler.scheduleChanged()
Scheduler.attemptSucceeds()
out["interval_target_after_success"] = hoursToTarget()
Scheduler.attemptSucceeds()
out["interval_target_after_second_success"] = hoursToTarget()

d.removePersistentDomain(forName: "lc.refresh.harness.\(ProcessInfo.processInfo.processIdentifier)")
print(String(data: try! JSONSerialization.data(withJSONObject: out, options: [.sortedKeys]), encoding: .utf8)!)
"""


def _compile_and_run(test: unittest.TestCase, source_text: str) -> str:
    swiftc = shutil.which("swiftc")
    if not swiftc:
        test.skipTest("swiftc is required for the refresh policy harness")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "main.swift"
        binary = Path(tmp) / "harness"
        source.write_text(source_text, encoding="utf-8")
        built = subprocess.run([swiftc, str(source), "-o", str(binary)], capture_output=True, text=True)
        test.assertEqual(built.returncode, 0, built.stderr)
        return subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout


class SchedulerBehaviorTests(unittest.TestCase):
    """Run the shipped launch and schedule fragments against a stand-in scheduler."""

    results = None

    def run_harness(self) -> dict:
        cls = type(self)
        if cls.results is None:
            source_text = (SCHEDULER_HARNESS.replace("__POLICY__", POLICY_NEW)
                           .replace("__RECOVER__", RECOVER_NEW).replace("__SCHEDULE__", SCHEDULE_ADVANCE_NEW))
            cls.results = json.loads(_compile_and_run(self, source_text))
        return cls.results

    def test_bundled_profile_is_ignored_once_a_success_is_recorded(self):
        results = self.run_harness()
        self.assertFalse(results["stale_profile_starts_refresh"])
        self.assertEqual(results["stale_profile_reads"], 0)
        self.assertTrue(results["no_record_expiring_profile"])
        self.assertEqual(results["no_record_reads"], 1)
        self.assertFalse(results["no_record_fresh_profile"])

    def test_failed_launch_attempt_is_not_repeated_on_every_launch(self):
        results = self.run_harness()
        self.assertTrue(results["retry_first_open"])
        self.assertFalse(results["retry_second_open"])
        self.assertFalse(results["retry_open_after_10h"])
        # The failure did not cost the scheduled attempt.
        self.assertEqual(results["retry_target_kept"], 10.0)
        self.assertTrue(results["retry_scheduled_due_in_window"])
        self.assertTrue(results["missed_first_open"])
        self.assertEqual(results["missed_target_after_failure"], 21.0)
        self.assertFalse(results["missed_second_open"])
        self.assertTrue(results["open_after_schedule_change"])
        self.assertFalse(results["weekly_open_after_23h"])
        self.assertTrue(results["weekly_open_after_25h"])
        self.assertEqual(results["weekly_target_kept"], 75.0)

    def test_one_launch_attempt_after_a_failed_scheduled_attempt(self):
        results = self.run_harness()
        self.assertTrue(results["after_scheduled_failure_first_open"])
        self.assertFalse(results["after_scheduled_failure_second_open"])
        self.assertEqual(results["after_scheduled_failure_target"], 21.5)

    def test_background_launch_never_starts_a_launch_refresh(self):
        results = self.run_harness()
        self.assertFalse(results["background_launch_starts_refresh"])
        self.assertTrue(results["foreground_after_background_starts_refresh"])

    def test_used_up_time_stays_used_up(self):
        results = self.run_harness()
        self.assertEqual(results["window_failure_target"], 24.5)
        self.assertEqual(results["window_failure_target_after_reschedule"], 24.5)
        self.assertEqual(results["early_success_target"], 20.0)
        self.assertEqual(results["late_success_target"], 29.0)
        self.assertEqual(results["late_success_target_after_reschedule"], 29.0)

    def test_far_daily_target_is_pulled_back_unless_used_up(self):
        results = self.run_harness()
        self.assertEqual(results["far_target_pulled_back"], 1.0)
        self.assertEqual(results["far_target_after_recent_success"], 25.0)

    def test_interval_schedule_keeps_upstream_behavior(self):
        results = self.run_harness()
        self.assertTrue(results["interval_exhausted_stays"])
        self.assertEqual(results["interval_target"], 20.0)
        # The next time is six hours after each success, not six hours after the old target.
        self.assertEqual(results["interval_target_after_success"], 6.0)
        self.assertEqual(results["interval_target_after_second_success"], 6.0)


class LaunchRefreshPolicyBehaviorTests(unittest.TestCase):
    """Compile the shipped Swift policy instead of restating it in Python."""

    def test_launch_refresh_window(self):
        policy = "    // LC_LAUNCH_REFRESH_POLICY_V2" + POLICY_NEW.split("    // LC_LAUNCH_REFRESH_POLICY_V2", 1)[1]
        output = _compile_and_run(self, POLICY_HARNESS.replace("__POLICY__", policy)).split()
        # A recorded success decides: due from four days on, whatever the bundled profile says.
        # Without one, a bundled profile expiring within three days makes it due.
        self.assertEqual(output[0], "0011010001")
        # Daily/weekly: a success within 6 h before counts (the time is skipped), a failure only
        # from the lead time (1 h) before; anything earlier that day keeps the next refresh.
        self.assertEqual(output[1], "0110101")

    def test_alarm_change_is_documented(self):
        self.assertIn("does not schedule AlarmKit deadline", ALARM_DISABLE_NEW)


class LaunchRefreshPolicyTests(unittest.TestCase):
    def test_patch_repository_applies_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            tmp_path = Path(tmp_dir)
            app_dir = tmp_path / "LiveContainerSwiftUI/App"
            app_dir.mkdir(parents=True)
            app_delegate = app_dir / "AppDelegate.swift"

            content = "\n".join([
                "// Sample file",
                POLICY_OLD,
                "// other code",
                RECOVER_OLD,
                RETRY_CATCH_OLD,
                RETRY_EXPIRE_OLD,
                SCHEDULE_ADVANCE_OLD,
                ALARM_DISABLE_OLD,
            ]) + "\n"
            app_delegate.write_text(content, encoding="utf-8")

            # First apply should succeed
            applied = patch_repository(tmp_path)
            self.assertTrue(applied)

            patched_content = app_delegate.read_text(encoding="utf-8")
            self.assertIn(MARKER, patched_content)
            self.assertIn(POLICY_NEW, patched_content)
            self.assertIn(RECOVER_NEW, patched_content)
            self.assertIn(RETRY_CATCH_NEW, patched_content)
            self.assertIn(RETRY_EXPIRE_NEW, patched_content)
            self.assertIn(SCHEDULE_ADVANCE_NEW, patched_content)
            self.assertIn(ALARM_DISABLE_NEW, patched_content)

            # Second apply should be idempotent and return False
            applied_again = patch_repository(tmp_path)
            self.assertFalse(applied_again)


if __name__ == "__main__":
    unittest.main()
