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
from scripts import patch_refresh_recovery_deadlock as recovery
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


# Suspend the external operations at known boundaries. The patched scheduler,
# including its task callbacks, ledger, verification and recovery, runs unchanged.
BACKGROUND_HARNESS = r"""
@MainActor enum LCRouterLoopback {
    static var preferredPeer: String?
    __LOOPBACK_OBSERVATION__
}

enum V3SharedRefreshStore {
    static let suite = "test.lc.delivery." + UUID().uuidString
    static let defaults = UserDefaults(suiteName: suite)!
    static let isAvailable = true
    static let unavailableMessage = "Unavailable"
}

struct UIBackgroundTaskIdentifier: Equatable {
    let value: Int
    static let invalid = Self(value: 0)
}

extension UIApplication {
    enum State { case active, inactive, background }
    enum RefreshStatus { case available, denied, restricted }
    static var state = State.background
    static var access = RefreshStatus.available
    var applicationState: State { Self.state }
    var backgroundRefreshStatus: RefreshStatus { Self.access }

    static var allowTime = false
    static var requested = 0
    static var assertion = UIBackgroundTaskIdentifier.invalid
    static var expire: (@MainActor @Sendable () -> Void)?
    func beginBackgroundTask(withName: String?, expirationHandler: (@MainActor @Sendable () -> Void)?) -> UIBackgroundTaskIdentifier {
        Self.requested += 1
        guard Self.allowTime else { return .invalid }
        precondition(Self.assertion == .invalid && expirationHandler != nil)
        Self.assertion = UIBackgroundTaskIdentifier(value: Self.requested)
        Self.expire = expirationHandler
        return Self.assertion
    }
    func endBackgroundTask(_ identifier: UIBackgroundTaskIdentifier) {
        precondition(identifier != .invalid && identifier == Self.assertion)
        Self.assertion = .invalid
        Self.expire = nil
    }
}

extension BGTaskScheduler {
    // Keep the submission log for assertions, but the OS only has the most
    // recent unexecuted request per identifier.
    @MainActor func pendingTaskRequests() async -> [BGTaskRequest] {
        var seen = Set<String>()
        return requests.reversed().filter { seen.insert($0.identifier).inserted }
    }
}

final class ProcessingWindow: BGProcessingTask {
    var beforeCompletion: ((Bool) -> Void)?
    override func setTaskCompleted(success: Bool) {
        beforeCompletion?(success)
        super.setTaskCompleted(success: success)
    }
}

@MainActor final class RefreshHandler {
    static let shared = RefreshHandler()
    var v3RefreshDispatchedRunID: String?
    var pendingDispatchDate: Date?
    var refreshContinuation: CheckedContinuation<Void, Error>?
    var refreshRunID: String?
    var launchID: UUID? = UUID()
    var client: Probe? = Probe()

    final class Probe {
        var requests = 0
        var invalid = false
        func v3Execute(_ data: Data, reply: @escaping (Data) -> Void) {
            requests += 1
            let request = try! PropertyListSerialization.propertyList(from: data, format: nil) as! [String: Any]
            let result: [String: Any] = ["version": 1, "id": request["id"]!, "ok": true,
                                         "result": ["ready": requests > 1]]
            reply(invalid ? Data() : try! PropertyListSerialization.data(fromPropertyList: result, format: .binary, options: 0))
        }
    }

    // A transient not-ready reply gets one short backoff. The second wait
    // spans the entire deadline: a terminal reply must wake it, not poll.
    struct V3ServiceReadinessBackoff {
        var first = true
        mutating func nextDelay(remaining: TimeInterval) -> TimeInterval? {
            defer { first = false }
            return first ? 0.01 : remaining
        }
    }
    __AWAIT_READY__
    __FINISH_COMMAND__

    func exerciseReadiness() async {
        try! await awaitServiceReady(launchID!)
        precondition(client!.requests == 2)
        client!.invalid = true
        do {
            try await awaitServiceReady(launchID!)
            preconditionFailure("Invalid service reply accepted")
        } catch let failure as CombinedFailure {
            precondition(failure.code == .invalidResponse && client!.requests == 3)
        } catch { preconditionFailure("Unexpected readiness error") }
    }

    func sent(_ id: String) {
        v3RefreshDispatchedRunID = id
        pendingDispatchDate = Date()
    }
    func received() {
        finishRefreshContinuation(.success(()))
    }
}

@MainActor enum LiveContainerRefreshBridge {
__COMMAND_TIMING__
    enum Stop { case none, network, connecting, dispatched, delivered }
    static var stop = Stop.none
    static var waiting: CheckedContinuation<Void, Never>?
    static var calls = 0

    static func pause(_ phase: Stop) async throws {
        if stop == phase {
            await withCheckedContinuation { waiting = $0 }
            try Task.checkCancellation()
        }
    }
    static func resume() {
        let pending = waiting!
        waiting = nil
        pending.resume()
    }
    static func commandCompleted(_ runID: String, defaults: UserDefaults) {
__CALLBACK_RECEIPT__
    }
    static func refreshAllApps(runID: UUID) async throws {
        calls += 1
        let d = LiveContainerAutoRefreshScheduler.defaults
        precondition(d.object(forKey: LCRouterLoopback.observationKey) == nil)
        let hint = LCRouterLoopback.preferredPeer == nil ? "notDetected" : "registered"
        d.set(["run_id": runID.uuidString, "hint": hint], forKey: LCRouterLoopback.observationKey)
        try await pause(.connecting)
        d.set(runID.uuidString, forKey: LiveContainerAutoRefreshScheduler.uncertainMutationKey)
        RefreshHandler.shared.sent(runID.uuidString)
        try await pause(.dispatched)
        try await FixtureResults.refreshAllApps(runID: runID)
        let manifest = d.dictionary(forKey: LiveContainerAutoRefreshScheduler.verificationKey)
        if V3RefreshEvidencePolicy.canClearUncertainty(manifest, runID: runID.uuidString) {
            CombinedVerification.clearUncertainty(d, runID: runID.uuidString)
        }
        if !FixtureResults.incomplete { commandCompleted(runID.uuidString, defaults: d) }
        RefreshHandler.shared.received()
        try await pause(.delivered)
    }
}

enum V3SharedAppGroup {
    static func sharedUserDefaults() -> UserDefaults? { V3SharedRefreshStore.defaults }
}

@MainActor final class V3ServiceBridge {
    static let shared = V3ServiceBridge()
    static func strictBool(_ value: Any?) -> Bool? { V3WireContract.strictBool(value) }
    var recoveryHold = false
    var retired: [String] = []
    var beforeReply: (() throws -> Void)?
    func setHostRecoveryHold(_ active: Bool) { recoveryHold = active }
    func retireReconciledRefreshService(runID: String) { retired.append(runID) }
    func connect() async throws {}
    func request(operation: String, target: String, payload: [String: Any]) async throws -> [String: Any] {
        precondition(operation == "refreshAdmissionReconcile")
        try beforeReply?()
        return ["runID": target, "released": true, "reconciled": true]
    }
}

@MainActor final class RecoveryStore {
    var unresolvedRefreshRecoveryRunID: String?
    var unresolvedOperationRecovery: String?, unresolvedDirectRecovery: String?
    var unresolvedRecoveryJournalUnreadable = false
    var error: String?, notice: String?
    var reloads = 0
    func reload() { reloads += 1 }
__RECONCILE_LOST_REFRESH__

    func exerciseLateReply() async {
        let bridge = V3ServiceBridge.shared
        let old = UUID().uuidString, current = UUID().uuidString
        for manual in [false, true] {
            for failure in [false, true] {
                bridge.recoveryHold = true
                unresolvedRefreshRecoveryRunID = old
                bridge.beforeReply = {
                    self.unresolvedRefreshRecoveryRunID = current
                    if failure { throw CancellationError() }
                }
                if manual { reconcileLostRefreshAfterDeviceCheck() }
                else { reconcileLostRefresh(runID: old, manual: false) }
                await LiveContainerAutoRefreshScheduler.until { !self.isAutoReconcilingLostRefresh }
                precondition(unresolvedRefreshRecoveryRunID == current && bridge.recoveryHold)
                precondition(bridge.retired.isEmpty && reloads == 0 && notice == nil && error == nil)
            }
        }
        bridge.beforeReply = nil
        reconcileLostRefreshAfterDeviceCheck()
        while isAutoReconcilingLostRefresh { try? await Task.sleep(nanoseconds: 10_000_000) }
        precondition(unresolvedRefreshRecoveryRunID == nil && !bridge.recoveryHold)
        precondition(bridge.retired == [current] && reloads == 1 && notice != nil && error == nil)
    }
}

extension LiveContainerAutoRefreshScheduler {
    // Run the actual snapshot tail with no outstanding service operations.
    static func applyIdleStatus() {
        let snapshot = ["busy": false, "activeMutation": false, "recoveryHold": false]
        let unresolvedOperationRecovery: String? = nil, unresolvedRefreshRecoveryRunID: String? = nil
        let unresolvedDirectRecovery: String? = nil
        let recoveryHold = false, unresolvedRecoveryJournalUnreadable = false
__STATUS_RECOVERY__
    }

    static func exerciseUnconfirmedReadback() async {
        arm(.none)
        FixtureResults.verificationEvidence = [
            "version": 1, "mutationDispatched": true, "installAcknowledged": true,
            "profileStore": "unavailable", "renewal": "unknown", "certificate": "unknown",
            "reason": "readbackUnavailable"]
        defer { FixtureResults.verificationEvidence = FixtureResults.renewedEvidence }
        let task = BGProcessingTask()
        handle(task, source: "bgprocessing")
        await until { automaticRun == nil }
        let id = defaults.string(forKey: uncertainMutationKey)!
        let ticket = uncertaintyTicket()!
        precondition(task.completions == [false] && ticket.runID == id)
        applyIdleStatus()
        precondition(uncertaintyTicket()?.runID == id && BGTaskScheduler.shared.requests.isEmpty)

        // A missing result, another run's results, and a handoff cannot release this hold.
        defaults.removeObject(forKey: verificationKey)
        applyIdleStatus()
        FixtureResults.verificationEvidence = FixtureResults.renewedEvidence
        var evidence: [String: Any] = ["version": 2, "schema": "LiveContainerRefreshManifestV2",
            "run_id": UUID().uuidString, "expected_ids": ["app"], "results": [FixtureResults.successfulResult("app")]]
        defaults.set(evidence, forKey: verificationKey)
        applyIdleStatus()
        evidence["run_id"] = id
        evidence["host_handoff"] = true
        defaults.set(evidence, forKey: verificationKey)
        applyIdleStatus()
        precondition(uncertaintyTicket()?.runID == id && BGTaskScheduler.shared.requests.isEmpty)

        // Matching terminal evidence allows scheduling without rewriting the failed history.
        evidence["host_handoff"] = false
        defaults.set(evidence, forKey: verificationKey)
        applyIdleStatus()
        applyIdleStatus()
        precondition(defaults.string(forKey: uncertainMutationKey) == nil)
        precondition(BGTaskScheduler.shared.requests.count == 2 && Bridge.calls == 1)
        precondition(runLedger()[id]?["state"] as? String == "failed")
    }

    typealias Bridge = LiveContainerRefreshBridge
    static func until(_ condition: () -> Bool) async {
        for _ in 0..<1000 {
            if condition() { return }
            await Task.yield()
        }
        preconditionFailure("The expected background callback never arrived")
    }
    @discardableResult
    static func arm(_ stop: Bridge.Stop, minutes: Int = 30, frequency: String = "daily") -> Date {
        precondition(activeRun == nil && automaticRun == nil && Bridge.waiting == nil)
        precondition(UIApplication.assertion == .invalid && UIApplication.expire == nil)
        UIApplication.allowTime = false
        UNUserNotificationCenter.current().requests = []
        queueCheck?.cancel()
        queueCheck = nil
        defaults.removePersistentDomain(forName: V3SharedRefreshStore.suite)
        UIApplication.state = .background
        UIApplication.access = .available
        Bridge.stop = stop
        Bridge.calls = 0
        LiveContainerNetworkPreflight.checks = 0
        LiveContainerNetworkPreflight.error = nil
        FixtureResults.incomplete = false
        BGTaskScheduler.shared.requests = []
        identifiers = LiveContainerRefreshTaskIdentifiers(processing: "processing", watchdog: "watchdog")
        processingRegistered = true
        watchdogRegistered = true
        defaults.set(true, forKey: enabledKey)
        defaults.set(frequency, forKey: frequencyKey)
        defaults.set(Date().addingTimeInterval(-5 * 86400), forKey: lastSuccessfulKey)
        let time = Date().addingTimeInterval(TimeInterval(minutes * 60))
        let parts = Calendar.autoupdatingCurrent.dateComponents([.hour, .minute, .weekday], from: time)
        defaults.set(parts.hour! * 60 + parts.minute!, forKey: minutesKey)
        defaults.set(parts.weekday!, forKey: weekdayKey)
        let target = nextDate(after: time.addingTimeInterval(-90))
        defaults.set(target, forKey: deadlineKey)
        return target
    }

    static func exerciseRequests() {
        for frequency in ["daily", "weekly"] {
            let target = arm(.none, minutes: 120, frequency: frequency)
            schedule()
            let submitted = BGTaskScheduler.shared.requests
            precondition(submitted.map(\.identifier) == ["processing", "watchdog"])
            precondition(submitted.allSatisfy { $0.earliestBeginDate == target.addingTimeInterval(-leadTime) })

            // A recent renewal may delay both requests, never past the close.
            BGTaskScheduler.shared.requests = []
            let eligible = target.addingTimeInterval(-900)
            defaults.set(eligible, forKey: earliestEligibleKey)
            schedule()
            precondition(BGTaskScheduler.shared.requests.map(\.earliestBeginDate) == [eligible, eligible])
            BGTaskScheduler.shared.requests = []
            defaults.set(target.addingTimeInterval(leadTime), forKey: earliestEligibleKey)
            schedule()
            precondition(BGTaskScheduler.shared.requests.isEmpty)

            // A missing processing registration cannot suppress a usable
            // refresh grant, even when resubmitting after the target time.
            let late = arm(.none, minutes: -30, frequency: frequency)
            processingRegistered = false
            let before = Date()
            schedule()
            let fallback = BGTaskScheduler.shared.requests
            precondition(fallback.map(\.identifier) == ["watchdog"])
            precondition(fallback[0].earliestBeginDate! >= before && fallback[0].earliestBeginDate! < windowEnd(late))
        }

        let interval = arm(.none, frequency: "interval")
        schedule()
        precondition(BGTaskScheduler.shared.requests.map(\.earliestBeginDate) ==
                     [interval.addingTimeInterval(-leadTime), interval])
    }

    static func exerciseMissedWindow() async {
        func missed() -> [String: String] {
            let entries = defaults.array(forKey: historyKey) as! [[String: String]]
            let misses = entries.filter { $0["result"] == "missed_window" }
            precondition(misses.count == 1)
            return misses[0]
        }

        // On a cold background launch, the initial scheduling pass runs BEFORE
        // the handler. A late grant is not evidence of a grant in the window.
        let target = arm(.none, minutes: -136)
        recoverAfterLaunchOrResume()
        schedule()
        precondition(defaults.object(forKey: lastTaskKey) == nil)
        let entry = missed()
        precondition(entry["technical"]!.contains("checked_by=scheduler app_state=background"))
        precondition(entry["missed_target"] == stamp(target) && entry["in_window_callback"] == "false")
        let late = BGAppRefreshTask()
        handle(late, source: "bgapprefresh")
        await until { automaticRun == nil }
        precondition(late.completions == [true] && LiveContainerNetworkPreflight.checks == 0)
        precondition(missed()["post_check_callback"]?.contains("bgapprefresh") == true)
        precondition(missed()["in_window_callback"] == "false" && runLedger().isEmpty)
        precondition(defaults.object(forKey: deadlineKey) as? Date == nextDate(after: target))

        // A foreground check alone must not invent a background delivery.
        arm(.none, minutes: -136)
        defaults.set(Date().addingTimeInterval(-86400), forKey: lastSuccessfulKey)
        UIApplication.state = .active
        recoverAfterLaunchOrResume()
        schedule()
        precondition(missed()["technical"]!.contains("checked_by=launch_or_resume app_state=active"))
        precondition(defaults.object(forKey: lastTaskKey) == nil && automaticRun == nil)

        // Successful submission is not delivery. The miss belongs to this
        // occurrence, not to the requests subsequently submitted for tomorrow.
        let upcoming = arm(.none, minutes: 120)
        schedule()
        observeMissedDeadline(now: windowEnd(upcoming))
        let info = missed()["technical"]!
        precondition(info.contains("bgprocessing=accepted bgapprefresh=accepted"))
        precondition(info.contains("earliest=\(stamp(upcoming.addingTimeInterval(-leadTime)))"))
        precondition(info.contains("window_end_exclusive=\(stamp(windowEnd(upcoming)))"))
        precondition(info.contains("skip=no_in_window_callback_recorded"))

        // An in-window callback can be blocked before preflight. A later
        // callback or scheduling pass must not erase the first observation.
        let blocked = arm(.none, frequency: "weekly")
        defaults.set(true, forKey: manualOnlyAfterUncertaintyKey)
        let early = BGProcessingTask()
        handle(early, source: "bgprocessing")
        await until { automaticRun == nil }
        precondition(early.completions == [true] && LiveContainerNetworkPreflight.checks == 0)
        precondition(BGTaskScheduler.shared.requests.isEmpty && runLedger().isEmpty)
        let receipt = defaults.object(forKey: lastTaskKey) as! Date
        defaults.set(windowEnd(blocked).addingTimeInterval(60), forKey: lastTaskKey)
        observeMissedDeadline(now: windowEnd(blocked).addingTimeInterval(60), source: "bgapprefresh")
        let reason = missed()["technical"]!
        precondition(missed()["in_window_callback"] == "true")
        precondition(reason.contains("in_window_bgprocessing=\(stamp(receipt))"))
        precondition(reason.contains("in_window_bgapprefresh=not_recorded"))
        precondition(reason.contains("skip=manual_refresh_required"))
        let following = nextDate(after: blocked)
        defaults.set(following, forKey: deadlineKey)
        observeMissedDeadline(now: windowEnd(following))
        let latest = (defaults.array(forKey: historyKey) as! [[String: String]])[0]
        precondition(latest["in_window_callback"] == "false" && !latest["technical"]!.contains("manual_refresh_required"))
    }

    static func exerciseWarmResume() {
        for frequency in ["daily", "weekly"] {
            let target = arm(.none, minutes: -65, frequency: frequency)
            let verified = target.addingTimeInterval(-15.25 * 3600)
            defaults.set(verified, forKey: lastSuccessfulKey)
            defaults.set(verified.addingTimeInterval(6 * 3600), forKey: earliestEligibleKey)
            UIApplication.state = .active
            recoverAfterLaunchOrResume()
            let next = nextDate(after: target)
            precondition(defaults.object(forKey: deadlineKey) as? Date == next)
            precondition(defaults.string(forKey: lastResultKey) == "missed_window")
            precondition(automaticRun == nil && LiveContainerNetworkPreflight.checks == 0)
            precondition(defaults.object(forKey: lastAttemptKey) == nil)
            let requests = BGTaskScheduler.shared.requests
            precondition(requests.map(\.identifier) == ["processing", "watchdog"], "Resume advanced the target without queuing it")
            precondition(requests.allSatisfy { $0.earliestBeginDate == next.addingTimeInterval(-leadTime) })
        }
    }

    static func exercisePendingRequests() async {
        let target = arm(.none, minutes: 150)
        let yesterday = target.addingTimeInterval(-86400)
        let delivery = yesterday.addingTimeInterval(-3500)
        let attempt = yesterday.addingTimeInterval(-15.25 * 3600)
        defaults.set(attempt, forKey: lastSuccessfulKey)
        defaults.set(attempt, forKey: lastAttemptKey)
        defaults.set(delivery, forKey: lastTaskKey)
        UIApplication.state = .active
        schedule()
        let os = BGTaskScheduler.shared
        let earliest = target.addingTimeInterval(-leadTime)
        os.requests.removeLast() // Only processing is still in the system queue.
        let status = await scheduleSnapshot()
        precondition(status.lastCallback == delivery && status.lastAttempt == attempt)
        precondition(status.details.contains("pending_bgprocessing=\(stamp(earliest))"))
        precondition(status.details.contains("pending_bgapprefresh=not_pending"))
        precondition(os.requests.count == 1 && defaults.object(forKey: historyKey) == nil)

        recoverAfterLaunchOrResume()
        await queueCheck?.value
        precondition(os.requests.map(\.identifier) == ["processing", "watchdog"])
        let evidence = windowEvidence(for: target)["queue_check"]!
        precondition(evidence.contains("bgprocessing=pending bgapprefresh=resubmitted"))
        // Neither a valid queue nor a read-only inspection replaces a request.
        recoverAfterLaunchOrResume()
        await queueCheck?.value
        precondition(os.requests.count == 2)
        // Both requests were in the system queue at 19:45:46. Leaving the
        // foreground at 19:45:48 must not replace either one.
        UIApplication.state = .background
        schedule(onSceneExit: true)
        precondition(os.requests.count == 2)
        UIApplication.state = .active
        os.requests[0].earliestBeginDate = windowEnd(target)
        recoverAfterLaunchOrResume()
        await queueCheck?.value
        precondition(os.requests.map(\.identifier) == ["processing", "watchdog", "processing"])
        precondition(os.requests.last?.earliestBeginDate == earliest)
        // A matching time with a stale charging requirement is not the same request.
        (os.requests.last as! BGProcessingTaskRequest).requiresExternalPower = true
        recoverAfterLaunchOrResume()
        await queueCheck?.value
        precondition(os.requests.count == 4 && !(os.requests.last as! BGProcessingTaskRequest).requiresExternalPower)
        UIApplication.state = .background
        schedule(onSceneExit: true)
        precondition(os.requests.count == 4)
        UIApplication.state = .active

        // A readback racing a later submission, a pause or a permission change
        // cannot restore old work, even if the calendar target has not changed.
        os.requests = []
        recoverAfterLaunchOrResume()
        let stale = queueCheck!
        schedule()
        await stale.value
        precondition(stale.isCancelled && os.requests.count == 2)
        os.requests = []
        recoverAfterLaunchOrResume()
        defaults.set(true, forKey: manualOnlyAfterUncertaintyKey)
        await queueCheck?.value
        precondition(os.requests.isEmpty)
        defaults.set(false, forKey: manualOnlyAfterUncertaintyKey)
        UIApplication.access = .denied
        recoverAfterLaunchOrResume()
        await queueCheck?.value
        let denied = await scheduleSnapshot()
        precondition(!denied.backgroundAvailable && denied.details.contains("background_refresh=denied"))
        precondition(os.requests.isEmpty)
        precondition(automaticRun == nil && runLedger().isEmpty && LiveContainerNetworkPreflight.checks == 0)
        observeMissedDeadline(now: windowEnd(target))
        let missed = (defaults.array(forKey: historyKey) as! [[String: String]])[0]
        precondition(missed["in_window_callback"] == "false")
        precondition(missed["technical"]!.contains("bgprocessing=resubmitted bgapprefresh=pending"))

        // Never reuse a foreground observation if eligibility moved, or
        // when the system refused the repair of a missing request.
        for rejected in [false, true] {
            let future = arm(.none, minutes: 150, frequency: "weekly")
            defaults.set(Date().addingTimeInterval(-86400), forKey: lastSuccessfulKey)
            UIApplication.state = .active
            schedule()
            if rejected { os.requests.removeLast(); os.reject = true }
            recoverAfterLaunchOrResume()
            await queueCheck?.value
            os.reject = false
            if !rejected { defaults.set(future, forKey: earliestEligibleKey) }
            UIApplication.state = .background
            schedule(onSceneExit: true)
            let expected = rejected ? future.addingTimeInterval(-leadTime) : future
            let pending = await os.pendingTaskRequests()
            precondition(pending.count == 2 && pending.allSatisfy { $0.earliestBeginDate == expected })
        }
    }

    static func exerciseGrants() async {
        // A delayed or early grant must not run even if the profile is old.
        for minutes in [-136, -119, 120] {
            arm(.none, minutes: minutes)
            let protectionCount = UIApplication.requested
            let task = BGProcessingTask()
            handle(task, source: "bgprocessing")
            await until { automaticRun == nil }
            precondition(task.completions == [true] && LiveContainerNetworkPreflight.checks == 0)
            precondition(UIApplication.requested == protectionCount)
            let next = defaults.object(forKey: deadlineKey) as! Date
            precondition(next.timeIntervalSinceNow > leadTime)
            let requests = BGTaskScheduler.shared.requests
            precondition(requests.first?.earliestBeginDate == next.addingTimeInterval(-leadTime))
            precondition(requests.last?.earliestBeginDate == next.addingTimeInterval(-leadTime))
            let history = defaults.array(forKey: historyKey) as? [[String: String]] ?? []
            precondition(history.filter { $0["result"] == "missed_window" }.count == (minutes < 0 ? 1 : 0))
            if minutes < 0 {
                precondition(history.first?["technical"]?.contains("checked_by=bgprocessing app_state=background") == true)
                precondition(history.first?["in_window_callback"] == "false")
            }
        }

        // Only the watchdog was delivered, 30 minutes late. It is still a usable
        // opportunity, without first declaring the entire window missed.
        arm(.none, minutes: -30)
        let fallback = BGAppRefreshTask()
        handle(fallback, source: "bgapprefresh")
        await until { automaticRun == nil }
        precondition(fallback.completions == [true] && Bridge.calls == 1)
        precondition(defaults.string(forKey: lastResultKey) == "verified")
        precondition(defaults.object(forKey: warnedDeadlineKey) == nil)
        let notices = UNUserNotificationCenter.current().requests
        let start = notices.first { $0.identifier.hasSuffix(".started") }!.content
        precondition(start.sound == nil && start.interruptionLevel == .passive)
        precondition(notices.first { $0.identifier.hasSuffix(".verified") }?.content.sound != nil)

        // A foreground launch and either BG grant may arrive in any order.
        for foregroundFirst in [true, false] {
            arm(.dispatched)
            let primary = BGProcessingTask(), backup = BGAppRefreshTask()
            if foregroundFirst {
                UIApplication.state = .active
                recoverAfterLaunchOrResume()
            } else {
                handle(primary, source: "bgprocessing")
            }
            await until { Bridge.waiting != nil }
            UIApplication.state = .background
            if foregroundFirst { handle(primary, source: "bgprocessing") }
            handle(backup, source: "bgapprefresh")
            precondition(backup.completions.isEmpty && primary.completions.isEmpty)
            primary.expirationHandler!()
            await until { !primary.completions.isEmpty }
            precondition(primary.completions == [false] && backup.completions.isEmpty && activeRun != nil)
            Bridge.resume()
            await until { automaticRun == nil }
            precondition(backup.completions == [true] && Bridge.calls == 1)
            precondition(runLedger().count == 1 && defaults.string(forKey: lastResultKey) == "verified")
        }

        arm(.dispatched)
        let waking = BGProcessingTask()
        handle(waking, source: "bgprocessing")
        await until { Bridge.waiting != nil }
        UIApplication.state = .active
        waking.expirationHandler!()
        await until { !waking.completions.isEmpty }
        recoverAfterLaunchOrResume()
        precondition(activeRun != nil && Bridge.calls == 1)
        Bridge.resume()
        await until { automaticRun == nil }
        precondition(defaults.string(forKey: lastResultKey) == "verified" && waking.completions == [false])
    }

    static func exerciseForegroundCatchUp() async {
        for frequency in ["daily", "weekly"] {
            let target = arm(.none, minutes: 8 * 60, frequency: frequency)
            UIApplication.state = .active
            defaults.set(UUID().uuidString, forKey: uncertainMutationKey)
            recoverAfterLaunchOrResume()
            precondition(automaticRun == nil)
            defaults.removeObject(forKey: uncertainMutationKey)
            recoverAfterLaunchOrResume()
            recoverAfterLaunchOrResume()
            await until { automaticRun == nil }
            precondition(Bridge.calls == 1 && defaults.string(forKey: lastResultKey) == "verified")
            precondition(defaults.object(forKey: deadlineKey) as? Date == target)
            precondition(defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) == nil)
            precondition(defaults.object(forKey: LiveContainerRefreshPolicy.launchHoldKey) == nil)
            precondition(BGTaskScheduler.shared.requests.first?.earliestBeginDate == target.addingTimeInterval(-leadTime))
        }

        // The active scene can disappear while its launch work is queued. An
        // overlapping BG grant must not inherit permission to run out of hours.
        arm(.none, minutes: 150)
        UIApplication.state = .active
        recoverAfterLaunchOrResume()
        precondition(automaticRun != nil)
        UIApplication.state = .background
        let early = BGProcessingTask()
        handle(early, source: "bgprocessing")
        await until { automaticRun == nil }
        precondition(early.completions == [true] && LiveContainerNetworkPreflight.checks == 0)

        UIApplication.state = .active
        LiveContainerNetworkPreflight.error = NSError(domain: "LiveContainerRefresh.Network", code: 1)
        recoverAfterLaunchOrResume()
        await until { automaticRun == nil }
        precondition(LiveContainerNetworkPreflight.checks == 1 && Bridge.calls == 0)
        defaults.set(Date().addingTimeInterval(-600), forKey: lastAttemptKey)
        recoverAfterLaunchOrResume()
        precondition(automaticRun == nil && defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) == nil)

        // A real scheduled delivery uses yesterday's success, not the launch threshold.
        arm(.none)
        defaults.set(Date().addingTimeInterval(-86400), forKey: lastSuccessfulKey)
        let daily = BGProcessingTask()
        handle(daily, source: "bgprocessing")
        await until { automaticRun == nil }
        precondition(daily.completions == [true] && Bridge.calls == 1)
    }

    static func exerciseExpiration() async {
        for (boundary, code) in [(Bridge.Stop.network, "SS-NET-C04"), (.connecting, "SS-READY-C04"),
                                 (.dispatched, "SS-CMD-C04")] {
            let target = arm(boundary)
            let window = ProcessingWindow()
            handle(window, source: "bgprocessing")
            await until { Bridge.waiting != nil }
            let work = automaticRun!.work!, runID = activeRun!.uuidString
            let expire = window.expirationHandler!
            window.beforeCompletion = { success in
                precondition(!success && activeRun == nil)
                precondition(runLedger()[runID]?["state"] as? String == "failed")
                precondition(defaults.string(forKey: lastResultKey) == "expired")
                precondition(defaults.string(forKey: lastErrorKey)?.contains(code) == true)
                let history = defaults.array(forKey: historyKey) as! [[String: String]]
                precondition(history.first?["technical"]?.contains("elapsed_s=") == true)
                if boundary == .dispatched {
                    precondition(history[0]["technical"]!.contains("result_time=unavailable"))
                }
                precondition(defaults.object(forKey: nextRetryKey) == nil)
                precondition(defaults.object(forKey: deadlineKey) as? Date == nextDate(after: target))
                precondition((defaults.string(forKey: uncertainMutationKey) == runID) == (boundary == .dispatched))
            }
            expire()
            await until { !window.completions.isEmpty }
            Bridge.resume()
            await work.value
            precondition(window.completions == [false])

            // Simulate the matching recovery hold being reconciled and the app
            // opening after the one-minute coalescing guard has elapsed.
            defaults.removeObject(forKey: uncertainMutationKey)
            defaults.set(Date().addingTimeInterval(-600), forKey: lastAttemptKey)
            UIApplication.state = .active
            schedule()
            recoverAfterLaunchOrResume()
            precondition(automaticRun == nil)
            let stale = BGAppRefreshTask()
            handle(stale, source: "bgapprefresh")
            await until { automaticRun == nil }
            precondition(stale.completions == [true] && LiveContainerNetworkPreflight.checks == 1)
            precondition(runLedger().count == 1 && defaults.string(forKey: lastResultKey) == "expired")

            // A queued, stale expiration cannot fail a newer manual run.
            let manual = beginRun(source: "manual", manual: true)!
            expire()
            await Task.yield()
            precondition(activeRun == manual && window.completions == [false])
            endRun(manual)
        }

        // Only interval schedules retain a bounded pre-dispatch backoff.
        arm(.network, frequency: "interval")
        let interval = BGProcessingTask()
        handle(interval, source: "bgprocessing")
        await until { Bridge.waiting != nil }
        let work = automaticRun!.work!
        interval.expirationHandler!()
        await until { !interval.completions.isEmpty }
        let retry = defaults.object(forKey: nextRetryKey) as! Date
        precondition((290...300).contains(retry.timeIntervalSinceNow) && !compactWorkIsDue(now: Date()))
        Bridge.resume()
        await work.value

        arm(.dispatched, frequency: "interval")
        let dispatched = BGProcessingTask()
        handle(dispatched, source: "bgprocessing")
        await until { Bridge.waiting != nil }
        let interrupted = automaticRun!.work!
        dispatched.expirationHandler!()
        await until { !dispatched.completions.isEmpty }
        Bridge.resume()
        await interrupted.value
        defaults.removeObject(forKey: uncertainMutationKey)
        UIApplication.state = .active
        recoverAfterLaunchOrResume()
        precondition(automaticRun == nil && defaults.object(forKey: nextRetryKey) == nil)
        let eligible = defaults.object(forKey: earliestEligibleKey) as! Date
        precondition((21590...21600).contains(eligible.timeIntervalSinceNow))
    }

    static func exerciseResultTime() async {
        for overlap in [false, true] {
            let target = arm(.dispatched)
            UIApplication.allowTime = true
            let primary = BGProcessingTask()
            handle(primary, source: "bgprocessing")
            await until { Bridge.waiting != nil }
            let work = automaticRun!.work!, id = activeRun!, expireTime = UIApplication.expire!
            let start = UNUserNotificationCenter.current().requests.first { $0.identifier.hasSuffix(".started") }!.content
            precondition(start.interruptionLevel == .passive && start.sound == nil)
            primary.expirationHandler!()
            await until { !primary.completions.isEmpty }
            precondition(primary.completions == [false] && activeRun == id && !work.isCancelled)
            precondition(defaults.string(forKey: uncertainMutationKey) == id.uuidString)
            precondition(defaults.string(forKey: lastResultKey) == nil)
            let backup = BGAppRefreshTask()
            if overlap {
                handle(backup, source: "bgapprefresh")
                expireTime()
                precondition(UIApplication.assertion == .invalid && activeRun == id && !work.isCancelled)
            }
            Bridge.resume()
            await work.value
            expireTime() // A queued expiration after release cannot finalize twice.
            precondition(UIApplication.assertion == .invalid && Bridge.calls == 1 && activeRun == nil)
            precondition(primary.completions == [false] && backup.completions == (overlap ? [true] : []))
            precondition(defaults.string(forKey: lastResultKey) == "verified")
            precondition(defaults.object(forKey: deadlineKey) as? Date == nextDate(after: target))
        }

        // Either expiry order must stop the same command once, keep the
        // uncertainty fence, and never start a fresh installation.
        for uiFirst in [false, true] {
            arm(.dispatched)
            UIApplication.allowTime = true
            let grant = BGAppRefreshTask()
            handle(grant, source: "bgapprefresh")
            await until { Bridge.waiting != nil }
            let id = activeRun!, work = automaticRun!.work!, expireTime = UIApplication.expire!
            if uiFirst { expireTime(); precondition(!work.isCancelled) }
            grant.expirationHandler!()
            await until { !grant.completions.isEmpty }
            if !uiFirst { expireTime() }
            precondition(UIApplication.assertion == .invalid && work.isCancelled && activeRun == nil)
            Bridge.resume()
            await work.value
            let history = defaults.array(forKey: historyKey) as! [[String: String]]
            let info = history[0]["technical"]!
            precondition(info.contains("SS-CMD-C04") && info.contains("result_time=expired"))
            precondition(info.contains("last_grant_end=bgapprefresh") && !info.contains("pending_command_since=none"))
            precondition(history.count == 1 && grant.completions == [false] && Bridge.calls == 1)
            precondition(defaults.string(forKey: uncertainMutationKey) == id.uuidString)
            precondition(defaults.object(forKey: nextRetryKey) == nil && BGTaskScheduler.shared.requests.isEmpty)
        }

        // Extra time cannot authorize a new dispatch, a different run or
        // waiting for an already delivered result.
        for phase in [Bridge.Stop.connecting, .dispatched, .delivered] {
            arm(phase)
            UIApplication.allowTime = true
            let grant = BGProcessingTask()
            handle(grant, source: "bgprocessing")
            await until { Bridge.waiting != nil }
            let work = automaticRun!.work!
            if phase == .dispatched { RefreshHandler.shared.sent(UUID().uuidString) }
            grant.expirationHandler!()
            await until { !grant.completions.isEmpty }
            precondition(UIApplication.assertion == .invalid && activeRun == nil)
            precondition(grant.completions == [phase == .delivered])
            Bridge.resume()
            await work.value
        }
    }

    static func exerciseVerificationRace() async {
        for result in ["verified", "incomplete", "stale", "noCallback", "uncertain", "handoff"] {
            arm(.delivered, frequency: "weekly")
            FixtureResults.incomplete = result == "incomplete"
            let task = BGProcessingTask()
            handle(task, source: "bgprocessing")
            await until { Bridge.waiting != nil }
            let work = automaticRun!.work!, id = activeRun!.uuidString
            if result == "stale" {
                var stale = defaults.dictionary(forKey: verificationKey)!
                stale["run_id"] = UUID().uuidString
                defaults.set(stale, forKey: verificationKey)
            }
            if result == "noCallback" { defaults.removeObject(forKey: "liveContainerAutoRefreshReceivedRunID") }
            if result == "uncertain" { defaults.set(id, forKey: uncertainMutationKey) }
            if result == "handoff" {
                defaults.set(true, forKey: hostHandoffKey)
                defaults.set(id, forKey: hostHandoffRunKey)
            }
            task.expirationHandler!()
            await until { !task.completions.isEmpty }
            Bridge.resume()
            await work.value
            precondition(task.completions == [result == "verified"] && activeRun == nil)
            let state = runLedger()[id]?["state"] as? String
            precondition(state == (result == "verified" ? "completed" : result == "handoff" ? "verifying" : "failed"))
            let last = defaults.object(forKey: lastSuccessfulKey) as! Date
            precondition((last.timeIntervalSinceNow > -60) == (result == "verified"))
            precondition(defaults.object(forKey: nextRetryKey) == nil)
        }
    }

    static func exerciseRelaunch() async {
        // Simulate process loss with the active ledger still durable, before
        // either execution-window callback could run.
        for result in ["lost", "handoff", "delivered"] {
            let target = arm(.none)
            let id = beginRun(source: "bgprocessing", manual: false)!
            if result == "delivered" { try! await Bridge.refreshAllApps(runID: id) }
            if result == "handoff" {
                defaults.set(true, forKey: hostHandoffKey)
                defaults.set(id.uuidString, forKey: hostHandoffRunKey)
            }
            activeRun = nil
            registered = false
            register()
            let state = runLedger()[id.uuidString]?["state"] as? String
            precondition(state == (result == "delivered" ? "completed" : result == "handoff" ? "verifying" : "failed"))
            precondition(defaults.string(forKey: activeRunKey) == nil)
            if result == "lost" {
                let failure = defaults.dictionary(forKey: currentRunFailureKey)!
                precondition(failure["retryable"] as? Bool == false)
                precondition((failure["message"] as? String)?.contains("SS-VERIFY-C") == true)
                // A user check is not proof of renewal. No background requests
                // should be queued until a successful explicit refresh.
                let ticket = uncertaintyTicket()!
                precondition(acknowledgeUncertaintyAfterUserDeviceCheck(ticket))
                defaults.set(Date().addingTimeInterval(-600), forKey: lastAttemptKey)
                UIApplication.state = .active
                recoverAfterLaunchOrResume()
                schedule()
                precondition(automaticRun == nil && defaults.object(forKey: deadlineKey) as? Date == nextDate(after: target))
                precondition(BGTaskScheduler.shared.requests.isEmpty)
                let manual = await execute(source: "manual")
                precondition(manual && !defaults.bool(forKey: manualOnlyAfterUncertaintyKey))
                precondition(!BGTaskScheduler.shared.requests.isEmpty)
            }
        }
    }

    static func exercisePreflight() async {
        let target = arm(.none)
        let before = UIApplication.requested
        LiveContainerNetworkPreflight.error = NSError(domain: "LiveContainerRefresh.Network", code: 2)
        let task = BGProcessingTask()
        handle(task, source: "bgprocessing")
        await until { automaticRun == nil }
        precondition(task.completions == [false] && Bridge.calls == 0)
        precondition(defaults.string(forKey: healthStateKey) == "VPN_UNAVAILABLE")
        precondition(defaults.object(forKey: nextRetryKey) == nil)
        precondition(defaults.object(forKey: deadlineKey) as? Date == nextDate(after: target))
        arm(.none, minutes: 150)
        UIApplication.state = .active
        let ok = await execute(source: "manual")
        precondition(ok && Bridge.calls == 1)
        precondition(UIApplication.requested == before)
        let start = UNUserNotificationCenter.current().requests.first { $0.identifier.hasSuffix(".started") }!.content
        precondition(start.sound != nil && start.interruptionLevel == .active)
    }

    static func exerciseRouterLoopback() async {
        typealias Network = LiveContainerNetworkPreflight
        let peer = "192.168.1.241"
        // A missing tunnel exercises initial activation. With a tunnel, a
        // pre-mutation noVPN result normally allows one manual recovery.
        FixtureResults.resultFailure = .command
        defer {
            FixtureResults.resultFailure = nil
            LCRouterLoopback.preferredPeer = nil
            Network.tunnel = true
        }
        for (detected, afterWiFi, tunnel, attempts) in [
            (false, false, false, 1), (false, false, true, 2),
            (true, false, false, 0), (true, false, true, 1),
            (true, true, true, 1), (false, true, true, 1)
        ] {
            arm(.none)
            UIApplication.state = .active
            LCRouterLoopback.preferredPeer = detected ? peer : nil
            // A pair present at admission or at recovery prevents opening another VPN.
            Network.onWiFiCheck = { LCRouterLoopback.preferredPeer = afterWiFi ? peer : nil }
            Network.tunnel = tunnel
            Network.opens = 0
            let request = UUID().uuidString
            let ok = await execute(source: "manual", manualRequestID: request, manualOrigin: "home")
            precondition(!ok && Network.opens == (detected || afterWiFi ? 0 : 1) && Bridge.calls == attempts)
            let (id, record) = runLedger().first!
            let expected = detected ? "detected" : "notDetected"
            precondition(record["router_loopback_pair"] as? String == expected)
            precondition(record["network_preflight"] as? String == (attempts == 0 ? "failed" : "passed"))
            func diagnostic(_ row: [String: Any]) -> String {
                V3RefreshAllFailureDiagnostics.text(requestID: request, runID: id, record: row)!
            }
            precondition(diagnostic(record).contains("router_loopback_pair=" + expected))
            let hint = attempts == 0 ? "unknown" : (afterWiFi ? "registered" : "notDetected")
            precondition(diagnostic(record).contains("router_loopback_hint=" + hint))
            var malformed = record
            malformed["router_loopback_pair"] = peer
            malformed["router_loopback_hint"] = peer
            precondition(!diagnostic(malformed).contains(peer))
            malformed["failure"] = nil
            malformed["router_loopback_pair"] = nil
            precondition(diagnostic(malformed).contains("router_loopback_pair=unknown"))
        }
    }

    static func exerciseHeartbeatRetry() async {
        defer { LCRouterLoopback.preferredPeer = nil }
        for (interrupted, detected, changed) in [(true, false, false), (false, false, false),
                                                 (false, true, false), (true, true, false), (true, true, true)] {
            LCRouterLoopback.preferredPeer = detected ? "192.168.1.241" : nil
            let target = arm(.delivered)
            FixtureResults.resultFailure = .heartbeat
            let task = BGProcessingTask()
            handle(task, source: "bgprocessing")
            await until { Bridge.waiting != nil }
            let work = automaticRun!.work!, id = activeRun!.uuidString
            let first = defaults.dictionary(forKey: verificationKey)!
            precondition(verifyRefreshManifest(runID: id).failure?.stage == .heartbeat)
            // Only the first attempt fails. Keep the tunnel up in every case.
            FixtureResults.resultFailure = nil
            if interrupted && detected {
                // Wi-Fi and utun survive but the previous pair has disappeared or changed.
                LiveContainerNetworkPreflight.onWiFiCheck = {
                    LCRouterLoopback.preferredPeer = changed ? "192.168.2.241" : nil
                }
            } else if interrupted {
                LiveContainerNetworkPreflight.error = NSError(domain: "LiveContainerRefresh.Network", code: 1)
            }
            Bridge.stop = .none
            Bridge.resume()
            await work.value
            precondition(LiveContainerNetworkPreflight.checks == 2)
            precondition(LiveContainerNetworkPreflight.runIDs.suffix(2) == [id, id])
            precondition(task.completions == [!interrupted] && Bridge.calls == (interrupted ? 1 : 2))
            let record = runLedger()[id]!
            if interrupted {
                precondition(defaults.string(forKey: healthStateKey) == (detected ? "REFRESH_FAILED" : "WIFI_UNAVAILABLE"))
                precondition(record["network_preflight"] as? String == (detected ? "passed" : "failed"))
                precondition((record["manifest_summary"] as? [String: Any])?["failed_count"] as? Int == 1)
                precondition(NSDictionary(dictionary: first).isEqual(defaults.dictionary(forKey: verificationKey)))
                precondition(defaults.string(forKey: "liveContainerAutoRefreshReceivedRunID") == id)
                precondition(defaults.object(forKey: deadlineKey) as? Date == nextDate(after: target))
            } else {
                precondition(record["network_preflight"] as? String == "passed")
                precondition(record["state"] as? String == "completed")
                precondition(defaults.string(forKey: lastResultKey) == "verified")
            }
        }
    }
}

@main struct DeliveryTests {
    @MainActor static func main() async {
        defer { V3SharedRefreshStore.defaults.removePersistentDomain(forName: V3SharedRefreshStore.suite) }
        await RefreshHandler.shared.exerciseReadiness()
        LiveContainerAutoRefreshScheduler.exerciseRequests()
        await LiveContainerAutoRefreshScheduler.exerciseMissedWindow()
        LiveContainerAutoRefreshScheduler.exerciseWarmResume()
        await LiveContainerAutoRefreshScheduler.exercisePendingRequests()
        await LiveContainerAutoRefreshScheduler.exerciseGrants()
        await LiveContainerAutoRefreshScheduler.exerciseForegroundCatchUp()
        await LiveContainerAutoRefreshScheduler.exerciseExpiration()
        await LiveContainerAutoRefreshScheduler.exerciseResultTime()
        await LiveContainerAutoRefreshScheduler.exerciseVerificationRace()
        await LiveContainerAutoRefreshScheduler.exerciseRelaunch()
        await LiveContainerAutoRefreshScheduler.exercisePreflight()
        await LiveContainerAutoRefreshScheduler.exerciseRouterLoopback()
        await RecoveryStore().exerciseLateReply()
        await LiveContainerAutoRefreshScheduler.exerciseUnconfirmedReadback()
        await LiveContainerAutoRefreshScheduler.exerciseHeartbeatRetry()
        print("BACKGROUND_DELIVERY_PASS")
    }
}
"""


class PinnedSchedulerTests(unittest.TestCase):
    """CI checks out the actual owner alongside this repository before patch tests."""

    def test_background_delivery_and_expiration(self):
        owner = REPO_ROOT.parent / "LiveContainer"
        pin = "5d2498d4dfffa14c031ca1481ab9f3417bfccc3f"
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

        # Reuse the maintained declaration boundaries, but take the scheduler
        # from the patched owner rather than a template or the upstream blob.
        sources = {str(patch.APP_PATH): app, str(patch.SUPPORT_PATH): support,
                   str(loopback.SHELL): shell}
        chunks = []
        for role in ("combined_failure", "v3_wire_contract", "host_behavioral_primitives",
                     "livecontainer_refresh_policy", "livecontainer_vpn_recovery", "livecontainer_refresh_scheduler"):
            _, path, start, end, imports = SOURCES[role + ".swift"]
            text = sources[path]
            chunks.extend([imports, text[text.index(start):declaration_end(text, text.index(end))]])
        def support_declaration(marker):
            begin = support.index(marker)
            return support[begin:declaration_end(support, begin)]

        chunks.extend([support_declaration("public enum V3RefreshNotificationLocalization {"),
                       support_declaration("enum V3ServiceReadinessProbeState: Equatable {"),
                       support_declaration("extension V3ServiceReadinessFailure {"),
                       app[app.index("enum LiveContainerHeartbeatReadinessRetryPolicy {"):
                           declaration_end(app, app.index("enum LiveContainerHeartbeatReadinessRetryPolicy {"))],
                       original("LiveContainerSwiftUI/Utilities/V3Localization.swift")])
        stubs = (REPO_ROOT / "tests/fixtures/livecontainer_scheduler_stubs.swift").read_text(encoding="utf-8")
        stubs = stubs[stubs.index("@MainActor enum LiveContainerNetworkPreflight {"):]
        # Run the real Wi-Fi and tunnel checks with only OS observations and URL opening stubbed.
        check = app.index("    static func check(allowForegroundActivation:")
        preflight = app[check:declaration_end(app, check)]
        enable = "    static func enableInForeground(runID: String) async throws {"
        stubs = stubs.replace("        return false\n    }\n" + enable, """
        return try await observe(allowForegroundActivation: allowForegroundActivation, runID: runID, ownsRun: ownsRun)
    }
    static var tunnel = true, opens = 0
    static func hasTunnelInterface() -> Bool { tunnel }
    static var onWiFiCheck: (() -> Void)?
    static func wifiAvailable() async -> Bool {
        onWiFiCheck?()
        onWiFiCheck = nil
        return true
    }
    static func failure(_ code: Int, _ message: String) -> NSError {
        NSError(domain: "LiveContainerRefresh.Network", code: code)
    }
""" + preflight.replace("func check(", "func observe(") + "\n" + enable + """
        opens += 1
        tunnel = true""", 1)
        stubs = stubs.replace("enum LiveContainerRefreshBridge {", "enum FixtureResults {")
        stubs = stubs.replace("retryable: resultRetryable).wire",
                              """retryable: resultRetryable, sourceStep: .refreshReadiness,
                signingContext: stage == .command ? ["refresh_failure_kind": "noVPN", "refresh_readiness_reason": "vpnUnavailable"] : [:]).wire""")
        stubs = stubs.replace("class UNMutableNotificationContent {", """class UNMutableNotificationContent {
    enum Level { case active, passive }
    var interruptionLevel = Level.active""")
        stubs = stubs.replace("        checks += 1", """        let d = LiveContainerAutoRefreshScheduler.defaults
        let manual = d.string(forKey: LiveContainerAutoRefreshScheduler.activeManualOriginRunKey) == runID
        precondition(allowForegroundActivation == (manual && LCRouterLoopback.preferredPeer == nil))
        checks += 1
        try await LiveContainerRefreshBridge.pause(.network)""")
        hint_type = support_declaration("public enum Hint: String {")
        hint_key = next(line for line in support.splitlines() if "public static let observationKey =" in line)
        harness = (BACKGROUND_HARNESS.replace("__CALLBACK_RECEIPT__", patch.CALLBACK_RECEIPT)
                   .replace("__LOOPBACK_OBSERVATION__", hint_type + "\n" + hint_key)
                   .replace("__RECONCILE_LOST_REFRESH__", recovery.RECONCILE_NEW.replace("@Published ", ""))
                   .replace("__STATUS_RECOVERY__", recovery.CLEAR_STALE_UNCERTAIN_NEW)
                   .replace("__COMMAND_TIMING__", support_declaration("@MainActor public static func pendingCommandStart("))
                   .replace("__AWAIT_READY__", support_declaration("private func awaitServiceReady("))
                   .replace("__FINISH_COMMAND__", support_declaration("private func finishRefreshContinuation(")))
        chunks.extend([stubs, harness])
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
            self.assertIn(patch.HANDLE_NEW, app)
            self.assertIn(patch.RECOVER_NEW, app)
            self.assertIn(patch.COPY_NEW, view)
            self.assertIn(patch.CAPTION_NEW, view)
            self.assertFalse(patch.patch_repository(root))
            self.assertEqual(app, (root / patch.APP_PATH).read_text(encoding="utf-8"))

    def test_missing_or_duplicate_anchor_leaves_all_files_untouched(self):
        for change in ("missing", "duplicate", "partial"):
            with self.subTest(change=change), tempfile.TemporaryDirectory() as tmp_dir:
                root = Path(tmp_dir)
                self.fixture(root)
                view = root / patch.VIEW_PATH
                original = view.read_text(encoding="utf-8")
                if change == "missing":
                    view.write_text(original.replace(patch.COPY_OLD, ""), encoding="utf-8")
                else:
                    view.write_text(original + (patch.COPY_OLD if change == "duplicate" else patch.MARKER), encoding="utf-8")
                before = {root / path: (root / path).read_bytes() for path in patch.PATCHES}
                with self.assertRaises(ValueError):
                    patch.patch_repository(root)
                for path, content in before.items():
                    self.assertEqual(content, path.read_bytes())


if __name__ == "__main__":
    unittest.main()
