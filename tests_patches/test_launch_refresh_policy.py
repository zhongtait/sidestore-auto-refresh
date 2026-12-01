#!/usr/bin/env python3
"""Unit tests for the launch refresh policy patch script."""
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
    (1.0 / 24, 6), (3.9, 6), (4, 6), (6, nil), (nil, nil), (nil, 3), (nil, 3.1), (1, 2), (1, 7),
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


SCHEDULE_HARNESS = """
import Foundation

struct LiveContainerRefreshPolicy {
__POLICY__
}

enum Scheduler {
    static let defaults = UserDefaults(suiteName: "lc.schedule.harness.\\(ProcessInfo.processInfo.processIdentifier)")!
    static let deadlineKey = "deadline", frequencyKey = "frequency", retryExhaustedKey = "exhausted"
    static let nextRetryKey = "retry", retryCountKey = "count", satisfiedDeadlineKey = "satisfied"
    static let lastSuccessfulKey = "lastSuccess"
    static let leadTime: TimeInterval = 60 * 60
    static var now = Date(timeIntervalSince1970: 1_800_000_000)
    // Scheduled times fall one hour from now and then every 24 hours.
    private static func nextDate(after date: Date) -> Date {
        let first = now.addingTimeInterval(3_600)
        if date < first { return first }
        return first.addingTimeInterval((floor(date.timeIntervalSince(first) / 86_400) + 1) * 86_400)
    }
    static func schedule() {
        let now = Scheduler.now
__SCHEDULE__
            _ = advancingExistingWindow
        }
    }
}

let day: TimeInterval = 86_400
func storedAfter(lastSuccessHoursAgo: Double?) -> Double {
    let d = Scheduler.defaults
    d.set("daily", forKey: Scheduler.frequencyKey)
    d.set(Scheduler.now.addingTimeInterval(3 * day), forKey: Scheduler.deadlineKey)
    d.removeObject(forKey: Scheduler.satisfiedDeadlineKey)
    d.set(false, forKey: Scheduler.retryExhaustedKey)
    if let hours = lastSuccessHoursAgo {
        d.set(Scheduler.now.addingTimeInterval(-hours * 3_600), forKey: Scheduler.lastSuccessfulKey)
    } else {
        d.removeObject(forKey: Scheduler.lastSuccessfulKey)
    }
    Scheduler.schedule()
    return (d.object(forKey: Scheduler.deadlineKey) as! Date).timeIntervalSince(Scheduler.now) / 3_600
}
print(storedAfter(lastSuccessHoursAgo: 48), storedAfter(lastSuccessHoursAgo: nil), storedAfter(lastSuccessHoursAgo: 2))
"""


class StaleScheduleBehaviorTests(unittest.TestCase):
    """Run the shipped schedule() fragment against a stand-in scheduler."""

    def test_far_daily_target_is_pulled_back_unless_used_up(self):
        swiftc = shutil.which("swiftc")
        if not swiftc:
            self.skipTest("swiftc is required for the schedule harness")
        policy = "    // LC_LAUNCH_REFRESH_POLICY_V2" + POLICY_NEW.split("    // LC_LAUNCH_REFRESH_POLICY_V2", 1)[1]
        source_text = SCHEDULE_HARNESS.replace("__POLICY__", policy).replace("__SCHEDULE__", SCHEDULE_ADVANCE_NEW)
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "main.swift"
            binary = Path(tmp) / "schedule"
            source.write_text(source_text, encoding="utf-8")
            built = subprocess.run([swiftc, str(source), "-o", str(binary)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            output = subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout.split()
        # A target pushed 3 days out returns to the next time (1 h away); when a success within
        # 6 h before that time already used it up, to the following one (25 h away).
        self.assertEqual([float(value) for value in output], [1.0, 1.0, 25.0])


class LaunchRefreshPolicyBehaviorTests(unittest.TestCase):
    """Compile the shipped Swift policy instead of restating it in Python."""

    def test_launch_refresh_window(self):
        swiftc = shutil.which("swiftc")
        if not swiftc:
            self.skipTest("swiftc is required for the launch refresh policy harness")
        policy = "    // LC_LAUNCH_REFRESH_POLICY_V2" + POLICY_NEW.split("    // LC_LAUNCH_REFRESH_POLICY_V2", 1)[1]
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "main.swift"
            binary = Path(tmp) / "policy"
            source.write_text(POLICY_HARNESS.replace("__POLICY__", policy), encoding="utf-8")
            built = subprocess.run([swiftc, str(source), "-o", str(binary)], capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            output = subprocess.run([str(binary)], capture_output=True, text=True, check=True).stdout.split()
        # Under four days only when the host profile still has more than three days;
        # four days old, or a host profile expiring within three days, refreshes.
        self.assertEqual(output[0], "001101010")
        # Daily/weekly: a success within 6 h before counts (the time is skipped), a failure only
        # from the lead time (1 h) before; anything earlier that day keeps the next refresh.
        self.assertEqual(output[1], "0110101")

    def test_profile_is_always_read_and_alarm_change_is_documented(self):
        self.assertNotIn("lastSuccess == nil ?", RECOVER_NEW)
        self.assertIn("LiveContainerHostProfile.read(", RECOVER_NEW)
        self.assertIn("compactWorkIsDue(now: now)", RECOVER_NEW)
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
