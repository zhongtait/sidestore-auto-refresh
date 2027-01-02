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

from scripts import patch_router_loopback as loopback
from scripts import patch_launch_refresh_policy as patch
from tests.support.product_sources import SOURCES, declaration_end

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
print([-3601.0, -3600, -1, 0, 3599, 3600].map {
    LiveContainerRefreshPolicy.inScheduledWindow(now.addingTimeInterval($0), target: target, lead: hour) ? "1" : "0"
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

enum LiveContainerNetworkPreflight {
    static var pending = false
    static func consumePendingReturn() -> Bool {
        defer { pending = false }
        return pending
    }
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
    static let satisfiedDeadlineKey = "satisfied", warnedDeadlineKey = "warned", lastSuccessfulKey = "lastSuccess"
    static let lastAttemptKey = "lastAttempt", earliestEligibleKey = "eligible"
    static let dateKeys = [deadlineKey, nextRetryKey, satisfiedDeadlineKey, lastSuccessfulKey, lastAttemptKey,
        earliestEligibleKey, "liveContainerAutoRefreshLaunchHoldUntil", "liveContainerAutoRefreshUsedTarget"]
    static let leadTime: TimeInterval = 60 * 60
    static var firstScheduledTime = Date()
    static var period: TimeInterval = 86_400
    static var launchAttempts = 0
    static var activeRun: UUID?
    static var automaticRun: UUID?
    static var warningDate = Date()

    // Count VPN returns separately from normal foreground admissions.
    struct Task {
        @discardableResult init(_ operation: @escaping @MainActor () async -> Void) { Scheduler.launchAttempts += 1 }
    }
    static func execute(source: String) async {}
    static func handle(_ task: Any?, source: String) {
        precondition(source == "launch_or_resume")
        launchAttempts += 1
        let manual = false, onOpen = true, now = Date()
__CLAIM__
    }
    static func observeMissedDeadline(now: Date, source: String) {}
    static func checkUpcomingRequests() {} // Exercised with the OS queue in the pinned scheduler.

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

__DEADLINE_POLICY__

__COMPACT__
        return LiveContainerRefreshPolicy.workIsDue(now: now,
            eligible: defaults.object(forKey: earliestEligibleKey) as? Date,
            retry: defaults.object(forKey: nextRetryKey) as? Date,
            pendingHandoff: false,
            retryExhausted: defaults.bool(forKey: retryExhaustedKey), manual: manual)
    }
    static func scheduledWorkIsDue() -> Bool { compactWorkIsDue(now: Date()) }

    static func recoverAfterLaunchOrResume() {
__RECOVER__
    }

    static func schedule() {
        let now = Date()
__SCHEDULE__
        warningDate = windowEnd(deadline)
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
__SUCCESS__
        if let deadline = defaults.object(forKey: deadlineKey) as? Date {
            defaults.set(deadline, forKey: satisfiedDeadlineKey)
        }
        schedule()
    }

    // scheduleChanged(): the user edits the schedule.
    static func scheduleChanged() {
__CHANGED__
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
d.set("interval", forKey: Scheduler.frequencyKey)
Scheduler.scheduleChanged()
out["stale_profile_starts_refresh"] = opensApp()
out["stale_profile_reads"] = LiveContainerHostProfile.reads

// Yesterday's verified renewal never makes a daily schedule wait four days.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 0.5)
var daily: [Bool] = []
for _ in 0..<4 {
    daily.append(Scheduler.scheduledWorkIsDue())
    Scheduler.attemptSucceeds()
    wait(hours: 24)
}
out["consecutive_daily"] = daily

// Midnight, target 05:00. A background wake at 07:16, followed by an actual
// foreground open, cannot make up today's missed occurrence.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 5)
wait(hours: 4)
out["due_at_0400"] = Scheduler.scheduledWorkIsDue()
wait(hours: 119.0 / 60)
out["due_at_0559"] = Scheduler.scheduledWorkIsDue()
wait(hours: 1.0 / 60)
out["due_at_0600"] = Scheduler.scheduledWorkIsDue()
wait(hours: 76.0 / 60)
UIApplication.shared.applicationState = .background
out["background_at_0716"] = opensApp() || Scheduler.scheduledWorkIsDue()
UIApplication.shared.applicationState = .active
out["open_at_0716"] = opensApp()
out["target_after_0716"] = d.object(forKey: Scheduler.deadlineKey) as? Date ==
    Scheduler.firstScheduledTime.addingTimeInterval(86400)

// 21:45 verified yesterday, 13:00 target, the very same process resumes at
// 14:05. Unlike a cold launch there is no following didFinishLaunching/schedule.
start(lastSuccessDaysAgo: (15.25 - 2) / 24, hoursToScheduledTime: 2)
wait(hours: 3 + 5.0 / 60)
Scheduler.recoverAfterLaunchOrResume()
out["warm_open_attempts"] = Scheduler.launchAttempts
out["warm_open_rearmed"] = Scheduler.warningDate == Scheduler.firstScheduledTime.addingTimeInterval(25 * hour)

// The four-day exception applies to an actual open, not an OS wake. The
// bundled profile is stale and must not move this threshold forward.
start(lastSuccessDaysAgo: 95.5 / 24, hoursToScheduledTime: 20)
out["before_four_days"] = opensApp()
wait(hours: 0.5)
UIApplication.shared.applicationState = .background
out["four_days_background_launch"] = opensApp()
UIApplication.shared.applicationState = .active
out["four_days_background_task"] = Scheduler.scheduledWorkIsDue()
d.set(false, forKey: Scheduler.enabledKey)
out["four_days_disabled"] = opensApp()
d.set(true, forKey: Scheduler.enabledKey)
out["four_days_open"] = opensApp()
out["four_days_profile_reads"] = LiveContainerHostProfile.reads
Scheduler.attemptSucceeds()
out["after_catch_up_open"] = opensApp()
out["after_catch_up_target"] = hoursToTarget()

// An unsuccessful out-of-window catch-up holds further opens, but does not
// use up the real daily occurrence.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 20)
out["retry_first_open"] = opensApp()
out["early_background_due"] = Scheduler.scheduledWorkIsDue()
Scheduler.attemptFails()
out["retry_second_open"] = opensApp()
wait(hours: 10)
out["retry_open_after_10h"] = opensApp()
out["retry_target_kept"] = hoursToTarget()
wait(hours: 9.5)
out["retry_scheduled_due_in_window"] = Scheduler.scheduledWorkIsDue()
out["due_foreground_in_window"] = opensApp()
out["second_foreground_in_window"] = opensApp()
out["background_after_foreground"] = Scheduler.scheduledWorkIsDue()

// A failure inside the window uses the time up, and it stays used up.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 0.5)
out["warning_offset"] = Scheduler.warningDate.timeIntervalSince(Scheduler.firstScheduledTime)
Scheduler.attemptFails()
out["window_failure_target"] = hoursToTarget()
Scheduler.schedule()
out["window_failure_target_after_reschedule"] = hoursToTarget()

// Never replay a consumed window. After it closes, an overdue foreground
// catch-up is still allowed once.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 0.5)
Scheduler.attemptFails()
out["after_scheduled_failure_immediate"] = opensApp()
wait(hours: 3)
out["after_scheduled_failure_first_open"] = opensApp()
out["after_scheduled_failure_second_open"] = opensApp()
out["after_scheduled_failure_target"] = hoursToTarget()

// A background launch belongs to the background task and never starts a launch refresh.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 0.5)
UIApplication.shared.applicationState = .background
out["background_launch_starts_refresh"] = opensApp()
UIApplication.shared.applicationState = .inactive
out["inactive_launch_starts_refresh"] = opensApp()
UIApplication.shared.applicationState = .active
out["foreground_after_background_starts_refresh"] = opensApp()

start(lastSuccessDaysAgo: nil, hoursToScheduledTime: 20)
LiveContainerNetworkPreflight.pending = true
UIApplication.shared.applicationState = .background
out["background_consumes_vpn_return"] = opensApp()
UIApplication.shared.applicationState = .active
out["foreground_consumes_vpn_return"] = opensApp()
out["vpn_return_replayed"] = opensApp()

// Only interval launch fallback consults the bundled profile.
start(lastSuccessDaysAgo: nil, hoursToScheduledTime: 20, bundledProfileExpiresInDays: 2)
out["calendar_no_record_expiring_profile"] = opensApp()
out["calendar_no_record_reads"] = LiveContainerHostProfile.reads
d.set("interval", forKey: Scheduler.frequencyKey)
Scheduler.scheduleChanged()
out["no_record_expiring_profile"] = opensApp()
out["no_record_reads"] = LiveContainerHostProfile.reads
start(lastSuccessDaysAgo: nil, hoursToScheduledTime: 20, bundledProfileExpiresInDays: 5)
d.set("interval", forKey: Scheduler.frequencyKey)
Scheduler.scheduleChanged()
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

// Missing yesterday must not suppress a wake in today's window.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 20)
wait(hours: 23)
out["missed_first_open"] = opensApp()
out["missed_target"] = hoursToTarget()
out["missed_second_open"] = opensApp()
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 1)
wait(hours: 25.5)
out["missed_day_now_in_window"] = Scheduler.scheduledWorkIsDue()
out["missed_day_pulls_to_today"] = hoursToTarget()

// A new target replaces the old attempt hold and backoff; stale requests
// cannot bypass a new target that is still hours away.
start(lastSuccessDaysAgo: 5, hoursToScheduledTime: 0.5)
_ = opensApp()
d.set(["bgprocessing": "old"], forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
Scheduler.firstScheduledTime = Date().addingTimeInterval(20 * hour)
Scheduler.scheduleChanged()
out["stale_trace_after_edit"] = d.object(forKey: LiveContainerRefreshPolicy.windowEvidenceKey) != nil
out["early_after_schedule_change"] = Scheduler.scheduledWorkIsDue()
d.set(Date().addingTimeInterval(8 * hour), forKey: Scheduler.nextRetryKey)
Scheduler.firstScheduledTime = Date().addingTimeInterval(0.5 * hour)
Scheduler.scheduleChanged()
out["open_after_schedule_change"] = opensApp()

// A weekly target and a four-day catch-up have independent due dates.
start(lastSuccessDaysAgo: 3, hoursToScheduledTime: 100, weekly: true)
wait(hours: 23)
out["weekly_open_after_23h"] = opensApp()
wait(hours: 2)
out["weekly_open_after_25h"] = opensApp()
Scheduler.attemptFails()
out["weekly_target_kept"] = hoursToTarget()
wait(hours: 25)
out["weekly_no_daily_retry"] = opensApp()
wait(hours: 50.5)
out["weekly_late_in_window"] = opensApp()
out["weekly_after_use"] = hoursToTarget()
Scheduler.attemptSucceeds()
wait(hours: 25)
out["weekly_after_used_day"] = opensApp()
wait(hours: 71)
out["weekly_after_four_days"] = opensApp()
Scheduler.attemptSucceeds()
out["weekly_target_after_catch_up"] = hoursToTarget()

// Every-six-hours schedules keep upstream behavior.
start(lastSuccessDaysAgo: 1, hoursToScheduledTime: 20)
d.set("interval", forKey: Scheduler.frequencyKey)
d.set(true, forKey: Scheduler.retryExhaustedKey)
Scheduler.schedule()
out["interval_exhausted_stays"] = d.bool(forKey: Scheduler.retryExhaustedKey)
out["interval_target"] = hoursToTarget()
out["interval_warning_offset"] = Scheduler.warningDate.timeIntervalSince(Scheduler.firstScheduledTime)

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


def _compile_and_run(test: unittest.TestCase, source_text: str, *, async_main=False) -> str:
    swiftc = shutil.which("swiftc")
    if not swiftc:
        test.skipTest("swiftc is required for the refresh policy harness")
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "main.swift"
        binary = Path(tmp) / "harness"
        source.write_text(source_text, encoding="utf-8")
        flags = ["-swift-version", "5"] + (["-parse-as-library"] if async_main else [])
        built = subprocess.run([swiftc, *flags, str(source), "-o", str(binary)], capture_output=True, text=True)
        test.assertEqual(built.returncode, 0, built.stderr)
        result = subprocess.run([str(binary)], capture_output=True, text=True, timeout=20)
        test.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        return result.stdout


class PinnedSchedulerTests(unittest.TestCase):
    """Compile and exercise the patched v6.0.2 scheduler with OS doubles."""

    def test_background_delivery_and_expiration(self):
        owner = REPO_ROOT.parent / "LiveContainer"
        pin = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"
        if not (owner / ".git").exists():
            self.skipTest("Pinned LiveContainer checkout unavailable")

        def original(path):
            return subprocess.check_output(["git", "-C", str(owner), "show", f"{pin}:{path}"]).decode()

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            for path in set(patch.PATCHES) | {loopback.SHELL, loopback.CLIENT}:
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(original(path), encoding="utf-8")
            self.assertTrue(patch.patch_repository(root))
            self.assertTrue(loopback.patch_repository(root))
            self.assertFalse(loopback.patch_repository(root))
            app = (root / patch.APP_PATH).read_text(encoding="utf-8")
            support = (root / patch.SUPPORT_PATH).read_text(encoding="utf-8")
            shell = (root / loopback.SHELL).read_text(encoding="utf-8")

        def declaration(text, signature):
            at = text.index(signature)
            return text[at:declaration_end(text, at)]

        sources = {str(patch.APP_PATH): app, str(patch.SUPPORT_PATH): support,
                   str(loopback.SHELL): shell}
        chunks = []
        for role in ("combined_failure", "v3_wire_contract", "host_behavioral_primitives",
                     "livecontainer_refresh_policy", "livecontainer_vpn_recovery", "livecontainer_refresh_scheduler"):
            _, path, start, end, imports = SOURCES[role + ".swift"]
            text = sources[path]
            chunks.extend([imports, text[text.index(start):declaration_end(text, text.index(end))]])
        chunks.extend([
            declaration(original("LiveContainerSwiftUI/Utilities/Shared.swift"), "enum V3ContainerPlacement:"),
            original("LiveContainerSwiftUI/Utilities/V3SharedAppGroup.swift"),
            original("LiveContainerSwiftUI/Utilities/V3Localization.swift"),
            declaration(app, "enum LiveContainerVPNActivationEvidence {"),
            declaration(app, "enum LiveContainerHeartbeatReadinessRetryPolicy {"),
            declaration(support, "public enum V3RefreshNotificationLocalization {"),
            declaration(support, "enum V3ServiceReadinessProbeState: Equatable {"),
            declaration(support, "extension V3ServiceReadinessFailure {"),
        ])
        # The scheduler sees its normal preflight implementation. Only Wi-Fi,
        # interfaces, opening VPN, and the transport are supplied by the harness.
        stubs = (REPO_ROOT / "tests/fixtures/livecontainer_scheduler_stubs.swift").read_text(encoding="utf-8")
        check = declaration(app, "    static func check(allowForegroundActivation:")
        stub_check = declaration(stubs, "    static func check(allowForegroundActivation:")
        chunks.extend([
            stubs.replace(stub_check, check.replace("func check(", "func observe(")),
            Path(__file__).with_name("scheduler_v602.swift").read_text(encoding="utf-8")
            .replace("/*router_hint*/", declaration(support, "public enum Hint: String {"))
            .replace("/*router_key*/", next(line for line in support.splitlines()
                                          if "public static let observationKey =" in line)),
        ])
        output = _compile_and_run(self, "\n".join(chunks), async_main=True)
        self.assertIn("BACKGROUND_DELIVERY_PASS", output)


class SchedulerBehaviorTests(unittest.TestCase):
    """Run the shipped launch and schedule fragments against a stand-in scheduler."""

    results = None

    def run_harness(self) -> dict:
        cls = type(self)
        if cls.results is None:
            source_text = (SCHEDULER_HARNESS.replace("__POLICY__", patch.POLICY_NEW)
                           .replace("__CLAIM__", patch.CLAIM_TARGET)
                           .replace("__SUCCESS__", patch.SUCCESS_NEW)
                           .replace("__DEADLINE_POLICY__", patch.DEADLINE_POLICY)
                           .replace("__COMPACT__", patch.COMPACT_NEW)
                           .replace("__RECOVER__", patch.RECOVER_NEW)
                           .replace("__CHANGED__", patch.SCHEDULE_CHANGED_NEW)
                           .replace("__SCHEDULE__", patch.SCHEDULE_ADVANCE_NEW))
            cls.results = json.loads(_compile_and_run(self, source_text))
        return cls.results

    def test_bundled_profile_is_ignored_once_a_success_is_recorded(self):
        results = self.run_harness()
        self.assertFalse(results["stale_profile_starts_refresh"])
        self.assertEqual(results["stale_profile_reads"], 0)
        self.assertFalse(results["calendar_no_record_expiring_profile"])
        self.assertEqual(results["calendar_no_record_reads"], 0)
        self.assertTrue(results["no_record_expiring_profile"])
        self.assertEqual(results["no_record_reads"], 1)
        self.assertFalse(results["no_record_fresh_profile"])

    def test_calendar_frequency_and_four_day_open_are_independent(self):
        results = self.run_harness()
        self.assertEqual(results["consecutive_daily"], [True] * 4)
        self.assertFalse(results["before_four_days"])
        self.assertFalse(results["four_days_background_launch"])
        self.assertFalse(results["four_days_background_task"])
        self.assertFalse(results["four_days_disabled"])
        self.assertTrue(results["four_days_open"])
        self.assertEqual(results["four_days_profile_reads"], 0)
        self.assertFalse(results["after_catch_up_open"])
        self.assertEqual(results["after_catch_up_target"], 19.5)

    def test_failed_foreground_catch_up_keeps_the_daily_occurrence(self):
        results = self.run_harness()
        self.assertTrue(results["retry_first_open"])
        self.assertFalse(results["early_background_due"])
        self.assertFalse(results["retry_second_open"])
        self.assertFalse(results["retry_open_after_10h"])
        # The failure did not cost the scheduled attempt.
        self.assertEqual(results["retry_target_kept"], 10.0)
        self.assertTrue(results["retry_scheduled_due_in_window"])
        self.assertTrue(results["due_foreground_in_window"])
        self.assertFalse(results["second_foreground_in_window"])
        self.assertFalse(results["background_after_foreground"])
        self.assertEqual(results["warning_offset"], 3600)

    def test_missed_and_edited_schedules_revalidate_on_delivery(self):
        results = self.run_harness()
        self.assertTrue(results["missed_first_open"])
        self.assertEqual(results["missed_target"], 21.0)
        self.assertFalse(results["missed_second_open"])
        self.assertTrue(results["missed_day_now_in_window"])
        self.assertEqual(results["missed_day_pulls_to_today"], -0.5)
        self.assertFalse(results["stale_trace_after_edit"])
        self.assertFalse(results["early_after_schedule_change"])
        self.assertTrue(results["open_after_schedule_change"])

    def test_daily_0500_does_not_run_at_0716(self):
        results = self.run_harness()
        self.assertTrue(results["due_at_0400"])
        self.assertTrue(results["due_at_0559"])
        self.assertFalse(results["due_at_0600"])
        self.assertFalse(results["background_at_0716"])
        self.assertFalse(results["open_at_0716"])
        self.assertTrue(results["target_after_0716"])

    def test_daily_1300_warm_resume_at_1405_arms_tomorrow_without_refresh(self):
        results = self.run_harness()
        self.assertEqual(results["warm_open_attempts"], 0)
        self.assertTrue(results["warm_open_rearmed"])

    def test_weekly_schedule_and_four_day_catch_up_do_not_block_each_other(self):
        results = self.run_harness()
        self.assertFalse(results["weekly_open_after_23h"])
        self.assertTrue(results["weekly_open_after_25h"])
        self.assertEqual(results["weekly_target_kept"], 75.0)
        self.assertFalse(results["weekly_no_daily_retry"])
        self.assertTrue(results["weekly_late_in_window"])
        self.assertEqual(results["weekly_after_use"], 167.5)
        self.assertFalse(results["weekly_after_used_day"])
        self.assertTrue(results["weekly_after_four_days"])
        self.assertEqual(results["weekly_target_after_catch_up"], 71.5)

    def test_overdue_catch_up_waits_until_the_failed_window_closes(self):
        results = self.run_harness()
        self.assertFalse(results["after_scheduled_failure_immediate"])
        self.assertTrue(results["after_scheduled_failure_first_open"])
        self.assertFalse(results["after_scheduled_failure_second_open"])
        self.assertEqual(results["after_scheduled_failure_target"], 21.5)

    def test_background_launch_never_starts_a_launch_refresh(self):
        results = self.run_harness()
        self.assertFalse(results["background_launch_starts_refresh"])
        self.assertFalse(results["inactive_launch_starts_refresh"])
        self.assertTrue(results["foreground_after_background_starts_refresh"])
        self.assertFalse(results["background_consumes_vpn_return"])
        self.assertTrue(results["foreground_consumes_vpn_return"])
        self.assertFalse(results["vpn_return_replayed"])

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
        self.assertEqual(results["interval_warning_offset"], 0)
        # The next time is six hours after each success, not six hours after the old target.
        self.assertEqual(results["interval_target_after_success"], 6.0)
        self.assertEqual(results["interval_target_after_second_success"], 6.0)


class LaunchRefreshPolicyBehaviorTests(unittest.TestCase):
    """Compile the shipped Swift policy instead of restating it in Python."""

    def test_launch_refresh_window(self):
        output = _compile_and_run(self, POLICY_HARNESS.replace("__POLICY__", patch.POLICY_NEW)).split()
        # A recorded success decides: due from four days on, whatever the bundled profile says.
        # Without one, a bundled profile expiring within three days makes it due.
        self.assertEqual(output[0], "0011010001")
        # Daily/weekly: a success within 6 h before counts (the time is skipped), a failure only
        # from the lead time (1 h) before; anything earlier that day keeps the next refresh.
        self.assertEqual(output[1], "0110101")
        self.assertEqual(output[2], "011110")

    def test_alarm_change_is_documented(self):
        self.assertIn("does not schedule AlarmKit deadline", patch.ALARM_DISABLE_NEW)

    def test_heartbeat_readiness_retry_policy(self):
        harness = r"""
import Foundation

struct CombinedFailure: Error {
    enum Stage: String { case heartbeat, command, signing, refreshVerification }
    enum Code: String { case failed, timedOut, cancelled }
    enum SourceStep: String { case refreshReadiness, refreshApplication }
    let operation: String
    let stage: Stage
    let code: Code
    let correlationID: String
    let sourceStep: SourceStep?
    let retryable: Bool?

    static func decode(_ wire: [String: Any], expectedID: String) -> CombinedFailure? {
        guard let op = wire["operation"] as? String,
              let st = (wire["stage"] as? String).flatMap(Stage.init(rawValue:)),
              let cd = (wire["code"] as? String).flatMap(Code.init(rawValue:)),
              let id = wire["correlationID"] as? String, id == expectedID else { return nil }
        let step = (wire["sourceStep"] as? String).flatMap(SourceStep.init(rawValue:))
        return CombinedFailure(operation: op, stage: st, code: cd, correlationID: id,
                               sourceStep: step, retryable: wire["retryable"] as? Bool)
    }
}

enum CombinedVerification {
    static func hasCompleteTerminalResults(_ manifest: [String: Any], runID: String) -> Bool {
        manifest["run_id"] as? String == runID && (manifest["complete"] as? Bool == true)
    }
}

__HEARTBEAT_POLICY__

let runID = "11111111-2222-4333-8444-555555555555"
let reqID = "AAAAAAAA-BBBB-4CCC-8DDD-EEEEEEEEEEEE"
func failure(stage: CombinedFailure.Stage = .heartbeat, code: CombinedFailure.Code = .failed,
             step: CombinedFailure.SourceStep? = .refreshReadiness, retryable: Bool? = nil,
             id: String = runID) -> CombinedFailure {
    CombinedFailure(operation: "refresh", stage: stage, code: code, correlationID: id,
                    sourceStep: step, retryable: retryable)
}
func wire(_ f: CombinedFailure) -> [String: Any] {
    var d: [String: Any] = ["operation": f.operation, "stage": f.stage.rawValue,
                            "code": f.code.rawValue, "correlationID": f.correlationID]
    if let s = f.sourceStep { d["sourceStep"] = s.rawValue }
    if let r = f.retryable { d["retryable"] = r }
    return d
}
func manifest(entries: [[String: Any]], hostHandoff: Bool = false, complete: Bool = true) -> [String: Any] {
    ["run_id": runID, "host_handoff": hostHandoff, "complete": complete, "results": entries]
}
let hbEntry: [String: Any] = ["success": false, "failure": wire(failure())]
let autoRecord: [String: Any] = ["run_id": runID, "request_id": "", "state": "running"]
let manualRecord: [String: Any] = ["run_id": runID, "request_id": reqID, "state": "running"]

func check(error: Error = failure(), retried: Bool = false, tunnel: Bool = true,
           active: String? = runID, expected: String? = runID, request: String? = nil,
           activeRequest: String? = nil, record: [String: Any]? = autoRecord,
           handoff: Bool = false, uncertain: String? = nil,
           m: [String: Any]? = manifest(entries: [hbEntry])) -> Bool {
    LiveContainerHeartbeatReadinessRetryPolicy.permitsRetry(
        error: error, runID: runID, retryAlreadyAttempted: retried, tunnelPresent: tunnel,
        activeRunID: active, expectedRunID: expected, requestID: request,
        activeRequestID: activeRequest, record: record, hostHandoffPending: handoff,
        uncertainMutationRunID: uncertain, manifest: m)
}

let flags: [Bool] = [
    check(),                                                                // automatic run allowed
    check(request: reqID, activeRequest: reqID, record: manualRecord),      // manual run allowed
    check(error: NSError(domain: "x", code: 1)),                            // non-structured error w/ heartbeat manifest
    check(error: CancellationError()),                                      // never retry cancellation
    check(retried: true),                                                   // max once
    check(tunnel: false),                                                   // never retry without tunnel
    check(uncertain: runID),                                                // never retry while uncertain
    check(handoff: true),                                                   // never retry during host handoff
    check(request: nil, activeRequest: reqID),                              // auto/manual mismatch blocked
    check(error: failure(stage: .signing, step: .refreshApplication)),      // non-heartbeat error blocked
    check(error: failure(retryable: false)),                                // non-retryable blocked
    check(m: nil),                                                          // missing manifest blocked
    check(m: manifest(entries: [hbEntry], complete: false)),                // incomplete manifest blocked
    check(m: manifest(entries: [hbEntry], hostHandoff: true)),              // host handoff manifest blocked
    check(m: manifest(entries: [hbEntry, ["success": true]])),              // mixed batch blocked
    check(m: manifest(entries: [hbEntry, ["success": false, "failure": wire(failure(stage: .signing))]])),
]
// Exercise run(): retries once and succeeds; second failure is final (no loop).
@main struct HeartbeatRetryHarness {
    @MainActor static func main() async throws {
        print(flags.map { $0 ? "1" : "0" }.joined())
        final class Box: @unchecked Sendable { var attempts = 0; var settles = 0; var prepares = 0 }
        let recover = Box()
        try await LiveContainerHeartbeatReadinessRetryPolicy.run(attempt: {
            recover.attempts += 1
            if recover.attempts == 1 { throw failure() }
        }, mayRetry: { _ in check() }, settle: { recover.settles += 1 }, prepareRetry: { recover.prepares += 1 })
        precondition(recover.attempts == 2 && recover.settles == 1 && recover.prepares == 1)

        let twice = Box()
        do {
            try await LiveContainerHeartbeatReadinessRetryPolicy.run(attempt: {
                twice.attempts += 1
                throw failure()
            }, mayRetry: { _ in check(retried: twice.prepares > 0) },
               settle: { twice.settles += 1 }, prepareRetry: { twice.prepares += 1 })
            fatalError("Expected second failure")
        } catch {
            precondition(twice.attempts == 2 && twice.settles == 1 && twice.prepares == 1)
        }

        let changed = Box()
        do {
            try await LiveContainerHeartbeatReadinessRetryPolicy.run(attempt: {
                changed.attempts += 1
                throw failure()
            }, mayRetry: { _ in check(uncertain: changed.settles > 0 ? runID : nil) },
               settle: { changed.settles += 1 }, prepareRetry: { changed.prepares += 1 })
            fatalError("Expected retry refusal after losing the original evidence")
        } catch {
            precondition(changed.attempts == 1 && changed.settles == 1 && changed.prepares == 0)
        }
    }
}
"""
        output = _compile_and_run(self, harness.replace("__HEARTBEAT_POLICY__", patch.HEARTBEAT_RETRY_POLICY),
                                  async_main=True).strip()
        self.assertEqual(output, "1110000000000000")

    def test_heartbeat_message_preserves_localized_stage_text(self):
        self.assertIn("if operation == \"refresh\", stage == .heartbeat, safeCause == nil {", patch.HEARTBEAT_MESSAGE_NEW)
        self.assertIn("return message", patch.HEARTBEAT_MESSAGE_NEW)


class LaunchRefreshPolicyTests(unittest.TestCase):
    def fixture(self, root: Path):
        for path, edits in patch.PATCHES.items():
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text("\n".join(old for old, _, count in edits for _ in range(count)), encoding="utf-8")

    def test_patch_repository_applies_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            self.fixture(root)
            self.assertTrue(patch.patch_repository(root))
            app = (root / patch.APP_PATH).read_text(encoding="utf-8")
            view = (root / patch.VIEW_PATH).read_text(encoding="utf-8")
            self.assertIn(patch.ADMISSION_V602_NEW, app)
            self.assertIn(patch.SCREEN_ACTIVE_NEW, app)
            self.assertIn('runRecord["host_embedded_expiration"] = expiration', app)
            for source in ("bgprocessing", "bgapprefresh"):
                self.assertEqual(app.count(f'handle(task, source: "{source}", receivedAt: receivedAt)'), 1)
            self.assertIn(patch.COPY_V602_NEW, view)
            self.assertIn(patch.CAPTION_NEW, view)
            self.assertFalse(patch.patch_repository(root))
            self.assertEqual(app, (root / patch.APP_PATH).read_text(encoding="utf-8"))

    def test_earlier_v4_without_callback_observation_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            self.fixture(root)
            self.assertTrue(patch.patch_repository(root))
            path = root / patch.APP_PATH
            old = path.read_text(encoding="utf-8").replace(patch.HANDLE_V602_NEW, patch.HANDLE_V602_OLD)
            path.write_text(old, encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "clean pinned checkout"):
                patch.patch_repository(root)
            self.assertEqual(old, path.read_text(encoding="utf-8"))

    def test_missing_or_duplicate_anchor_leaves_all_files_untouched(self):
        for change in ("missing", "duplicate", "partial"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp_dir:
                root = Path(tmp_dir)
                self.fixture(root)
                view = root / patch.VIEW_PATH
                original = view.read_text(encoding="utf-8")
                if change == "missing":
                    view.write_text(original.replace(patch.COPY_V602_OLD, ""), encoding="utf-8")
                else:
                    view.write_text(original + (patch.COPY_V602_OLD if change == "duplicate" else patch.MARKER), encoding="utf-8")
                before = {root / path: (root / path).read_bytes() for path in patch.PATCHES}
                with self.assertRaises(ValueError):
                    patch.patch_repository(root)
                for path, content in before.items():
                    self.assertEqual(content, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
