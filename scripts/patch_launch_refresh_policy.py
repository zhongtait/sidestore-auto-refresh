#!/usr/bin/env python3
"""Patch the host scheduler, not the embedded SideStore refresh pipeline.

Daily/weekly targets do not depend on refresh age. An active foreground open
can also catch up after four days without a verified refresh. A background
wake alone never qualifies for that fallback. Only manual requests can
activate a VPN app.

Overlapping iOS execution windows share one refresh. Finish the ledger and
reschedule before releasing the last window; never expire somebody else's run.
Keep the pre-scheduled notification instead of scheduling an AlarmKit alarm.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_LAUNCH_REFRESH_POLICY_V3"

POLICY_OLD = """    static func workIsDue(now: Date, eligible: Date?, retry: Date?, pendingHandoff: Bool,
                          retryExhausted: Bool, manual: Bool) -> Bool {
        if pendingHandoff { return false }
        if manual { return true }
        if retryExhausted { return false }
        if let retry, retry > now { return false }
        if let eligible, eligible > now { return false }
        return true
    }"""

POLICY_NEW = POLICY_OLD + """

    // LC_LAUNCH_REFRESH_POLICY_V3: age limits foreground catch-up, not the schedule.
    static let launchRefreshMinimumAge: TimeInterval = 4 * 24 * 60 * 60
    static let launchRefreshExpiryMargin: TimeInterval = 3 * 24 * 60 * 60
    // Hold a failed foreground catch-up until the next scheduled window.
    static let launchHoldKey = "liveContainerAutoRefreshLaunchHoldUntil"
    // The latest daily or weekly time an attempt has used up.
    static let usedTargetKey = "liveContainerAutoRefreshUsedTarget"

    static func inScheduledWindow(_ now: Date, target: Date, lead: TimeInterval) -> Bool {
        now >= target.addingTimeInterval(-lead) && now < target.addingTimeInterval(lead)
    }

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

RECOVER_OLD = """        if LiveContainerNetworkPreflight.consumePendingReturn() {
            Task { @MainActor in await execute(source: "vpn_return") }
            return
        }
        observeMissedDeadline(now: Date())
        guard defaults.bool(forKey: enabledKey), defaults.object(forKey: earliestEligibleKey) != nil,
              compactWorkIsDue(now: Date()) else { return }
        Task { @MainActor in await execute(source: "launch_or_resume") }"""

RECOVER_NEW = """        // A background launch belongs to the BG task, even after a VPN handoff.
        guard UIApplication.shared.applicationState != .background else { return }
        if LiveContainerNetworkPreflight.consumePendingReturn() {
            Task { @MainActor in await execute(source: "vpn_return") }
            return
        }
        let now = Date()
        observeMissedDeadline(now: now)
        // didFinishLaunching can also run while inactive. Wait for scene activation.
        guard UIApplication.shared.applicationState == .active, automaticRun == nil,
              defaults.bool(forKey: enabledKey), compactWorkIsDue(now: now, onOpen: true) else { return }
        handle(nil, source: "launch_or_resume")"""

RETRY_CATCH_OLD = """            if defaults.string(forKey: uncertainMutationKey) == nil,
               !requiresExplicitRetry,
               !(error is CancellationError), !LiveContainerRefreshPolicy.isUserActionFailure(nsError),
               let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
                defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
            } else {
                defaults.removeObject(forKey: nextRetryKey)
                defaults.set(true, forKey: retryExhaustedKey)
            }"""

RETRY_CATCH_NEW = """            planRetry(count: count, safe: !requiresExplicitRetry &&
                !(error is CancellationError) && !LiveContainerRefreshPolicy.isUserActionFailure(nsError))"""

RETRY_PLAN = """    private static func planRetry(count: Int, safe: Bool, now: Date = Date()) {
        if !usesCalendarSchedule, safe, defaults.string(forKey: uncertainMutationKey) == nil,
           !defaults.bool(forKey: hostHandoffKey), !defaults.bool(forKey: manualOnlyAfterUncertaintyKey),
           let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
            defaults.set(now.addingTimeInterval(delay), forKey: nextRetryKey)
            defaults.set(false, forKey: retryExhaustedKey)
        } else {
            defaults.removeObject(forKey: nextRetryKey)
            defaults.set(true, forKey: retryExhaustedKey)
        }
    }

    // Clearing a lost service lease must not make an interrupted installation
    // immediately due again, even when the last success was over four days ago.
    private static func finishInterruptedPeriod(now: Date) {
        defaults.removeObject(forKey: nextRetryKey)
        if usesCalendarSchedule {
            defaults.set(true, forKey: retryExhaustedKey)
        } else {
            let next = nextDate(after: now)
            defaults.set(next, forKey: earliestEligibleKey)
            defaults.set(next, forKey: deadlineKey)
            defaults.set(false, forKey: retryExhaustedKey)
            defaults.set(0, forKey: retryCountKey)
        }
    }"""

SCHEDULE_ADVANCE_OLD = """        var deadline = defaults.object(forKey: deadlineKey) as? Date
        if deadline == nil || deadline == (defaults.object(forKey: satisfiedDeadlineKey) as? Date) ||
            (defaults.bool(forKey: retryExhaustedKey) && (deadline ?? now) < now) {
            let advancingExistingWindow = deadline != nil
            deadline = nextDate(after: now)
            defaults.set(deadline, forKey: deadlineKey)
            // Initial schedule creation must not erase a just-recorded failure/backoff.
            if advancingExistingWindow {
                defaults.removeObject(forKey: nextRetryKey)
                defaults.set(false, forKey: retryExhaustedKey)
                defaults.set(0, forKey: retryCountKey)
            }
        }
        guard let deadline else { return }"""

DEADLINE_POLICY = """    private static var usesCalendarSchedule: Bool {
        (defaults.string(forKey: frequencyKey) ?? "interval") != "interval"
    }

    private static func windowEnd(_ target: Date) -> Date {
        usesCalendarSchedule ? target.addingTimeInterval(leadTime) : target
    }

    // Normalize at delivery as well as submission. iOS only promises a lower bound,
    // and an old request may arrive after a schedule edit or a missed day.
    private static func refreshDeadline(now: Date) -> Date {
        let previous = defaults.object(forKey: deadlineKey) as? Date
        let exhausted = defaults.bool(forKey: retryExhaustedKey)
        var target: Date
        if usesCalendarSchedule {
            // A late delivery can still serve the current window. A new/edited
            // schedule, however, starts with the next occurrence, not a past one.
            let allowLate = previous.map { $0 <= now } ?? false
            target = nextDate(after: allowLate ? now.addingTimeInterval(-leadTime) : now)
            if exhausted, let attempt = defaults.object(forKey: lastAttemptKey) as? Date,
               LiveContainerRefreshPolicy.inScheduledWindow(attempt, target: target, lead: leadTime) {
                // Includes manual failures and interrupted attempts from older builds.
                defaults.set(target, forKey: LiveContainerRefreshPolicy.usedTargetKey)
            }
            if LiveContainerRefreshPolicy.scheduledTimeIsUsedUp(target,
                usedTarget: defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date,
                lastSuccess: defaults.object(forKey: lastSuccessfulKey) as? Date) {
                target = nextDate(after: target)
            }
            if previous == target && !exhausted && defaults.object(forKey: nextRetryKey) == nil { return target }
        } else {
            if let previous, previous != defaults.object(forKey: satisfiedDeadlineKey) as? Date,
               !(exhausted && previous < now) {
                return previous
            }
            target = nextDate(after: now)
        }
        defaults.set(target, forKey: deadlineKey)
        if previous != nil || usesCalendarSchedule {
            defaults.removeObject(forKey: nextRetryKey)
            defaults.set(false, forKey: retryExhaustedKey)
            defaults.set(0, forKey: retryCountKey)
        }
        return target
    }"""

SCHEDULE_ADVANCE_NEW = """        guard activeRun == nil else { return }
        let deadline = refreshDeadline(now: now)"""

COMPACT_OLD = """    private static func compactWorkIsDue(now: Date, manual: Bool = false) -> Bool {"""

COMPACT_NEW = """    private static func automaticTriggerIsDue(now: Date, onOpen: Bool) -> Bool {
        let calendar = usesCalendarSchedule
        if calendar {
            let target = refreshDeadline(now: now)
            if LiveContainerRefreshPolicy.inScheduledWindow(now, target: target, lead: leadTime) { return true }
        }
        guard onOpen else { return !calendar }

        let lastSuccess = defaults.object(forKey: lastSuccessfulKey) as? Date
        if calendar {
            // Reopening must not replay a consumed window or a failed catch-up.
            guard lastSuccess != nil else { return false }
            if let hold = defaults.object(forKey: LiveContainerRefreshPolicy.launchHoldKey) as? Date,
               hold > now { return false }
            if let used = defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date,
               LiveContainerRefreshPolicy.inScheduledWindow(now, target: used, lead: leadTime) { return false }
        }
        // Only the legacy interval fallback uses the install-time profile if no
        // verified timestamp exists. It cannot date a previous renewal.
        let profileExpiration: Date? = lastSuccess == nil ? (try? LiveContainerHostProfile.read(
            at: Bundle.main.bundleURL.appendingPathComponent("embedded.mobileprovision"),
            expectedBundleID: Bundle.main.bundleIdentifier ?? ""))?.expiration : nil
        return LiveContainerRefreshPolicy.isLaunchRefreshDue(now: now, lastSuccess: lastSuccess,
            profileExpiration: profileExpiration)
    }

    private static func compactWorkIsDue(now: Date, manual: Bool = false, onOpen: Bool = false) -> Bool {
        guard manual || automaticTriggerIsDue(now: now, onOpen: onOpen) else { return false }"""

SCHEDULE_CHANGED_OLD = """        defaults.removeObject(forKey: deadlineKey)
        defaults.removeObject(forKey: satisfiedDeadlineKey)"""

SCHEDULE_CHANGED_NEW = SCHEDULE_CHANGED_OLD + """
        defaults.removeObject(forKey: nextRetryKey)
        defaults.removeObject(forKey: LiveContainerRefreshPolicy.launchHoldKey)
        defaults.removeObject(forKey: LiveContainerRefreshPolicy.usedTargetKey)"""

EXECUTE_START_OLD = """    private static func execute(source: String, task: BGTask? = nil, manualRequestID: String? = nil,
                                manualOrigin: String? = nil,
                                gate: LiveContainerRefreshCompletionGate = LiveContainerRefreshCompletionGate()) async {
        if !requireSharedStore() {
            task?.setTaskCompleted(success: false)
            return
        }
        guard !gate.isFinished, !Task.isCancelled else { return }"""

EXECUTE_START_NEW = """    @discardableResult
    private static func execute(source: String, task: AutomaticRun? = nil, manualRequestID: String? = nil,
                                manualOrigin: String? = nil) async -> Bool {
        let gate = task?.gate ?? LiveContainerRefreshCompletionGate()
        guard requireSharedStore(), !gate.isFinished, !Task.isCancelled else { return false }
        // The app can leave the foreground between scene activation and this task.
        let onOpen = source == "launch_or_resume" && UIApplication.shared.applicationState == .active
        if source == "launch_or_resume", !onOpen, task?.windows.isEmpty != false { return true }"""

ADMISSION_OLD = r'''        func finish(_ success: Bool) {
            if gate.claim() { task?.setTaskCompleted(success: success) }
        }
        guard manual || defaults.bool(forKey: enabledKey) else { finish(true); return }
        guard compactWorkIsDue(now: now, manual: manual) else {
            if manual, defaults.bool(forKey: hostHandoffKey) {
                notify(title: "Refresh awaiting verification", body: "A host replacement is still pending. Reopen LiveContainer and check the installed profile before retrying.", kind: "host_handoff")
            }
            print("[LIVE_CONTAINER_REFRESH] NO_OP source=\(source)")
            finish(true)
            if task != nil { schedule() }
            return
        }
        if source == "bgapprefresh" {
            print("[LIVE_CONTAINER_REFRESH] WATCHDOG_DUE action=resubmit_bgprocessing")
            schedule()
            finish(true)
            return
        }'''

ADMISSION_NEW = r'''        guard manual || defaults.bool(forKey: enabledKey) else { return true }
        guard compactWorkIsDue(now: now, manual: manual, onOpen: onOpen) else {
            if manual, defaults.bool(forKey: hostHandoffKey) {
                notify(title: "Refresh awaiting verification", body: "A host replacement is still pending. Reopen LiveContainer and check the installed profile before retrying.", kind: "host_handoff")
            }
            print("[LIVE_CONTAINER_REFRESH] NO_OP source=\(source)")
            if task != nil, activeRun == nil { schedule() }
            return true
        }'''

RUN_OWNER_OLD = """            finish(true)
            if task != nil { schedule() }
            return
        }
        defer { schedule() }"""

CLAIM_TARGET = """        // Claim only the trigger we actually admitted, before the first await.
        // A failed early catch-up must leave the calendar occurrence available.
        if !manual, usesCalendarSchedule, let target = defaults.object(forKey: deadlineKey) as? Date {
            if LiveContainerRefreshPolicy.inScheduledWindow(now, target: target, lead: leadTime) {
                defaults.set(target, forKey: LiveContainerRefreshPolicy.usedTargetKey)
            } else if onOpen {
                defaults.set(target.addingTimeInterval(-leadTime), forKey: LiveContainerRefreshPolicy.launchHoldKey)
            }
        }"""

SUCCESS_OLD = """        defaults.set(Date(), forKey: lastSuccessfulKey)"""
SUCCESS_NEW = SUCCESS_OLD + """
        defaults.removeObject(forKey: LiveContainerRefreshPolicy.launchHoldKey)"""

RUN_OWNER_NEW = """            if task != nil, activeRun == nil { schedule() }
            return true
        }
        task?.runID = runID
""" + CLAIM_TARGET + """
        // Expiration owns its own resubmission. A cancelled continuation can
        // return much later, even after another window has started.
        defer { if task == nil || automaticRun === task { schedule() } }"""

HANDLE_OLD = """    private static func handle(_ task: BGTask, source: String) {
        let gate = LiveContainerRefreshCompletionGate()
        let work = Task { @MainActor in await execute(source: source, task: task, gate: gate) }
        task.expirationHandler = {
            work.cancel()
            guard gate.claim() else { return }
            task.setTaskCompleted(success: false)
            Task { @MainActor in
                let count = defaults.integer(forKey: retryCountKey) + 1
                defaults.set(count, forKey: retryCountKey)
                if defaults.string(forKey: uncertainMutationKey) == nil,
                   let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
                    defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
                } else { defaults.set(true, forKey: retryExhaustedKey) }
                let detail = "iOS ended the background execution window; refresh was not verified."
                if let id = activeRun?.uuidString ?? defaults.string(forKey: activeRunKey) {
                    let failure = CombinedFailure(operation: "refresh", stage: .refreshVerification,
                        code: .timedOut, id: id, retryable: true)
                    _ = markFailed(runID: id, source: source, health: "REFRESH_INTERRUPTED",
                                   failure: failure, message: detail, result: "expired")
                } else {
                    defaults.set("REFRESH_INTERRUPTED", forKey: healthStateKey)
                    record(source: source, result: "expired", detail: detail)
                    notify(title: "Refresh interrupted", body: "iOS ended background execution before completion. Open LiveContainer to check the result.", kind: "expired")
                }
            }
        }
    }"""

HANDLE_NEW = r'''    // BGProcessing can end when the phone wakes. Keep an overlapping
    // BGAppRefresh grant (or the foreground app) on the same admitted run.
    @MainActor private final class AutomaticRun {
        let gate = LiveContainerRefreshCompletionGate()
        var runID: UUID?
        var windows: [BGTask] = []
        var work: Task<Void, Never>?
    }
    private static var automaticRun: AutomaticRun?

    private static func handle(_ task: BGTask?, source: String) {
        if let task, !requireSharedStore() { task.setTaskCompleted(success: false); return }
        if let task, source == "bgapprefresh", !usesCalendarSchedule, automaticRun == nil {
            // The six-hour watchdog only renews the processing request.
            defaults.set(Date(), forKey: lastTaskKey)
            if activeRun == nil { schedule() }
            task.setTaskCompleted(success: true)
            return
        }
        let run = automaticRun ?? AutomaticRun()
        if let task {
            run.windows.append(task)
            task.expirationHandler = { [weak run, weak task] in
                Task { @MainActor in
                    guard let run, let task else { return }
                    expire(task, in: run)
                }
            }
        }
        guard run.work == nil else { return }
        automaticRun = run
        run.work = Task { @MainActor in
            let success = await execute(source: source, task: run)
            guard automaticRun === run else { return }
            automaticRun = nil
            // execute has committed the terminal evidence and scheduled the next
            // request. iOS can suspend us immediately after setTaskCompleted.
            for window in run.windows {
                window.expirationHandler = nil
                window.setTaskCompleted(success: success)
            }
            run.windows.removeAll()
        }
    }

    private static func expire(_ task: BGTask, in run: AutomaticRun) {
        guard automaticRun === run,
              let index = run.windows.firstIndex(where: { $0 === task }) else { return }
        run.windows.remove(at: index)
        task.expirationHandler = nil
        var verified = false
        defer { task.setTaskCompleted(success: verified) }
        guard run.windows.isEmpty else { return }
        if let id = run.runID, activeRun == id, UIApplication.shared.applicationState == .active {
            return // The foreground can finish without a background grant.
        }
        guard run.gate.claim() else { return }
        automaticRun = nil
        run.work?.cancel()
        guard let uuid = run.runID, activeRun == uuid else {
            if activeRun == nil { schedule() }
            return
        }
        let id = uuid.uuidString
        guard let record = runLedger()[id], let source = record["source"] as? String,
              defaults.string(forKey: activeRunKey) == id,
              defaults.string(forKey: expectedRunKey) == id else { return }
        defer { schedule() }
        if let result = settleDeliveredResult(uuid, source: source) {
            verified = result
            return
        }

        let now = Date()
        let count = defaults.integer(forKey: retryCountKey) + 1
        defaults.set(count, forKey: retryCountKey)
        // The bridge sets uncertainty BEFORE dispatch. Report the last observed
        // boundary, not a speculative VPN or signing failure.
        let uncertain = defaults.string(forKey: uncertainMutationKey)
        let manifest = defaults.dictionary(forKey: verificationKey)
        let safe = uncertain == nil && manifest == nil && !defaults.bool(forKey: hostHandoffKey)
        if safe { planRetry(count: count, safe: true, now: now) }
        else { finishInterruptedPeriod(now: now) }
        let passed = record["network_preflight"] as? String == "passed"
        let stage: CombinedFailure.Stage = !passed ? .network :
            (manifest?["run_id"] as? String == id ? .refreshVerification : (uncertain == id ? .command : .serviceReadiness))
        let failure = CombinedFailure(operation: "refresh", stage: stage, code: .timedOut, id: id, retryable: safe)
        let detail = "iOS ended the background execution window; refresh was not verified." + "\n" + failure.diagnosticLabel
        let started = record["started_at"] as? TimeInterval ?? now.timeIntervalSince1970
        let elapsed = String(format: "%.1f", max(0, now.timeIntervalSince1970 - started))
        let technical = failure.technicalDetails + "\nnetwork_preflight_passed=\(passed) elapsed_s=\(elapsed)" +
            " uncertain=\(uncertain == id) retry_scheduled=\(defaults.object(forKey: nextRetryKey) != nil)"
        _ = markFailed(runID: id, source: source, health: "REFRESH_INTERRUPTED",
                       failure: failure, message: detail, result: "expired", technical: technical)
    }

    // A callback may have delivered its evidence while the bridge is still
    // awaiting admission release. A pending host replacement is not success;
    // leave it for verifyPendingHostHandoff rather than failing it on relaunch.
    private static func settleDeliveredResult(_ uuid: UUID, source: String) -> Bool? {
        let id = uuid.uuidString
        guard defaults.string(forKey: activeRunKey) == id,
              defaults.string(forKey: expectedRunKey) == id,
              let record = runLedger()[id], record["run_id"] as? String == id,
              ["running", "verifying"].contains(record["state"] as? String ?? "") else { return nil }
        let manifest = defaults.dictionary(forKey: verificationKey)
        if defaults.bool(forKey: hostHandoffKey) {
            guard defaults.string(forKey: hostHandoffRunKey) == id else { return nil }
            markRunVerifying(runID: id, manifest: manifest?["run_id"] as? String == id ? manifest : nil)
            endRun(uuid)
            defaults.set("HOST_REFRESH_AWAITING_RELAUNCH", forKey: healthStateKey)
            let detail = "Reopen LiveContainer to check that its installed profile renewed."
            Self.record(source: source, result: "host_handoff_awaiting_relaunch", detail: detail)
            notify(title: "Host refresh awaiting verification", body: detail, kind: "host_handoff", runID: id)
            return false
        }
        guard defaults.string(forKey: "liveContainerAutoRefreshReceivedRunID") == id,
              defaults.string(forKey: uncertainMutationKey) == nil,
              manifest?["run_id"] as? String == id, manifest?["host_handoff"] as? Bool != true,
              verifyRefreshManifest(runID: id).verified, verifyGuestSignatures(),
              markVerified(runID: id, source: source, detail: "All requested installed-app results were confirmed.")
        else { return nil }
        return true
    }'''

ALARM_DISABLE_OLD = """        if #available(iOS 26.1, *), deadline > now {
            Task { @MainActor in await LiveContainerAutoRefreshAlarmProvider.scheduleIfAvailable(deadline: deadline) }
        }"""

ALARM_DISABLE_NEW = """        // This build does not schedule AlarmKit deadline alarms; the deadline
        // notification scheduled above remains the fallback.
        if #available(iOS 26.1, *), defaults.bool(forKey: alarmScheduledKey) {
            LiveContainerAutoRefreshAlarmProvider.cancelIfAvailable()
        }"""

INTERRUPTED_OLD = """        if let interruptedRunID = defaults.string(forKey: activeRunKey) {"""

INTERRUPTED_NEW = """        if let interrupted = defaults.string(forKey: activeRunKey), let id = UUID(uuidString: interrupted) {
            _ = settleDeliveredResult(id, source: "relaunch_recovery")
        }
        if let interruptedRunID = defaults.string(forKey: activeRunKey) {
            finishInterruptedPeriod(now: Date())"""

INTERRUPTED_FAILURE_OLD = """            if !markFailed(runID: interruptedRunID, source: "relaunch", health: "REFRESH_INTERRUPTED",
                           failure: CombinedFailure(operation: "refresh", stage: .refreshVerification,
                               code: .interrupted, id: interruptedRunID, retryable: true),
                           message: "Refresh was interrupted when LiveContainer closed before its result was recorded.",
                           result: "interrupted") {"""

INTERRUPTED_FAILURE_NEW = r'''            let interruption = CombinedFailure(operation: "refresh", stage: .refreshVerification,
                code: .interrupted, id: interruptedRunID, retryable: false)
            let detail = "Refresh was interrupted when LiveContainer closed before its result was recorded."
            if !markFailed(runID: interruptedRunID, source: "relaunch", health: "REFRESH_INTERRUPTED",
                           failure: interruption, message: detail + "\n" + interruption.diagnosticLabel,
                           result: "interrupted") {'''

# Host callback in SideStoreSupport. The embedded service can publish a manifest
# before its XPC callback, including on failure. Mere presence is not a receipt.
CALLBACK_OLD = """        NSLog("[LIVE_CONTAINER_REFRESH] RESULT_RECEIVED run_id=%@", runID)
        // The existing scheduler evaluates the imported installation evidence; this is command completion only.
        finishRefreshContinuation(.success(()))"""

CALLBACK_RECEIPT = """        // LC_LAUNCH_REFRESH_POLICY_V3: only the accepted, successful command
        // callback may attest delivery. The scheduler still verifies renewal.
        if defaults.string(forKey: "liveContainerAutoRefreshActiveRunID") == runID,
           defaults.string(forKey: "liveContainerAutoRefreshExpectedRunID") == runID {
            defaults.set(runID, forKey: "liveContainerAutoRefreshReceivedRunID")
        }"""

SUPPORT_EDITS = ((CALLBACK_OLD, CALLBACK_RECEIPT + "\n" + CALLBACK_OLD, 1),)

HISTORY_OLD = """    static func record(source: String, result: String, detail: String = "") {
        let now = Date()
        let entry = ["date": ISO8601DateFormatter().string(from: now), "source": source,
                     "result": result, "detail": String(detail.prefix(300))]"""

HISTORY_NEW = """    static func record(source: String, result: String, detail: String = "", technical: String? = nil) {
        let now = Date()
        var entry = ["date": ISO8601DateFormatter().string(from: now), "source": source,
                     "result": result, "detail": String(detail.prefix(300))]
        entry["technical"] = technical"""

# Apply whole blocks before the repeated completion sites in execute(). The
# expected counts guard against leaving an unconverted exit in the async path.
APP_EDITS = (
    (POLICY_OLD, POLICY_NEW, 1),
    (RECOVER_OLD, RECOVER_NEW, 1),
    (COMPACT_OLD, DEADLINE_POLICY + "\n\n" + RETRY_PLAN + "\n\n" + COMPACT_NEW, 1),
    (SCHEDULE_CHANGED_OLD, SCHEDULE_CHANGED_NEW, 1),
    (SCHEDULE_ADVANCE_OLD, SCHEDULE_ADVANCE_NEW, 1),
    (SUCCESS_OLD, SUCCESS_NEW, 1),
    ("let deadline = defaults.object(forKey: deadlineKey) as? Date, now > deadline,",
     """activeRun == nil, !defaults.bool(forKey: hostHandoffKey),
              let deadline = defaults.object(forKey: deadlineKey) as? Date, now >= windowEnd(deadline),
              (defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date) != deadline,""", 1),
    ("scheduleDeadlineWarning(deadline)", "scheduleDeadlineWarning(windowEnd(deadline))", 1),
    ("           !defaults.bool(forKey: retryExhaustedKey), !defaults.bool(forKey: hostHandoffKey) {",
     """           !defaults.bool(forKey: retryExhaustedKey), !defaults.bool(forKey: hostHandoffKey),
           V3RefreshUncertaintyAcknowledgmentPolicy.mayRunAutomatically(
               manualOnlyAfterAcknowledgment: defaults.bool(forKey: manualOnlyAfterUncertaintyKey)) {""", 1),
    ("if let deadline = defaults.object(forKey: deadlineKey) as? Date {",
     """if let deadline = defaults.object(forKey: deadlineKey) as? Date,
           LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: defaults.string(forKey: frequencyKey) ?? "interval",
               target: deadline, attempt: Date(), succeeded: true, lead: leadTime) {""", 1),
    (ALARM_DISABLE_OLD, ALARM_DISABLE_NEW, 1),
    (HANDLE_OLD, HANDLE_NEW, 1),
    (INTERRUPTED_OLD, INTERRUPTED_NEW, 1),
    (INTERRUPTED_FAILURE_OLD, INTERRUPTED_FAILURE_NEW, 1),
    ("        defaults.removeObject(forKey: currentRunFailureKey)",
     """        defaults.removeObject(forKey: "liveContainerAutoRefreshReceivedRunID")
        defaults.removeObject(forKey: currentRunFailureKey)""", 1),
    (EXECUTE_START_OLD, EXECUTE_START_NEW, 1),
    (ADMISSION_OLD, ADMISSION_NEW, 1),
    (RUN_OWNER_OLD, RUN_OWNER_NEW, 1),
    (RETRY_CATCH_OLD, RETRY_CATCH_NEW, 1),
    ("            finish(false)\n            return", "            return false", 1),
    ("guard gate.claim() else { return }", "guard gate.claim() else { return false }", 3),
    ("task?.setTaskCompleted(success: false)\n                        return", "return false", 1),
    ("task?.setTaskCompleted(success: false)", "return false", 3),
    ("task?.setTaskCompleted(success: true)", "return true", 1),
    (HISTORY_OLD, HISTORY_NEW, 1),
    ('result: String = "failure") -> Bool {', 'result: String = "failure", technical: String? = nil) -> Bool {', 1),
    ("        defaults.set(terminalFailure, forKey: currentRunFailureKey)",
     """        terminalFailure["technical"] = technical
        defaults.set(terminalFailure, forKey: currentRunFailureKey)""", 1),
    ("record(source: source, result: evidenceOutcome?.rawValue ?? result, detail: safeMessage)",
     "record(source: source, result: evidenceOutcome?.rawValue ?? result, detail: safeMessage, technical: technical)", 1),
)

COPY_OLD = """                    Button("Copy Refresh Diagnostics") { UIPasteboard.general.string = V3DiagnosticCopy.details(visibleMessage: V3DiagnosticPresentation.label(lastError, context: .refresh), technical: V3DiagnosticPresentation.label(lastError, context: .refresh)) }"""

COPY_NEW = r'''                    // LC_LAUNCH_REFRESH_POLICY_V3: do not attach a previous attempt's diagnostics.
                    Button("Copy Refresh Diagnostics") {
                        let message = V3DiagnosticPresentation.label(lastError, context: .refresh)
                        let failure = defaults.dictionary(forKey: LiveContainerAutoRefreshScheduler.currentRunFailureKey)
                        let extra = failure?["message"] as? String == lastError ? failure?["technical"] as? String : nil
                        UIPasteboard.general.string = V3DiagnosticCopy.details(visibleMessage: message,
                            technical: message + (extra.map { "\n" + $0 } ?? ""))
                    }'''

CAPTION_OLD = """                Text("Refresh can start before the target time to allow for iOS scheduling delays.")
                    .font(.caption).foregroundColor(.secondary)"""

CAPTION_NEW = """                if frequency != "interval" {
                    let language = V3AppLanguage.resolve(dateLocale.identifier)
                    Text(verbatim: language == .simplifiedChinese
                        ? "\u6bcf\u6b21\u8ba1\u5212\u5237\u65b0\u5728\u76ee\u6807\u65f6\u95f4\u524d\u540e 1 \u5c0f\u65f6\u5185\u6700\u591a\u5c1d\u8bd5\u4e00\u6b21\uff0c\u5b9e\u9645\u5524\u9192\u65f6\u95f4\u7531 iOS \u51b3\u5b9a\u3002\u8ddd\u4e0a\u6b21\u9a8c\u8bc1\u6210\u529f\u5df2\u6ee1 4 \u5929\u65f6\uff0c\u6253\u5f00\u5e94\u7528\u4e5f\u4f1a\u5c1d\u8bd5\u8865\u5237\u3002"
                        : language == .traditionalChinese
                        ? "\u6bcf\u6b21\u6392\u7a0b\u91cd\u65b0\u6574\u7406\u5728\u76ee\u6a19\u6642\u9593\u524d\u5f8c 1 \u5c0f\u6642\u5167\u6700\u591a\u5617\u8a66\u4e00\u6b21\uff0c\u5be6\u969b\u559a\u9192\u6642\u9593\u7531 iOS \u6c7a\u5b9a\u3002\u8ddd\u4e0a\u6b21\u9a57\u8b49\u6210\u529f\u5df2\u6eff 4 \u5929\u6642\uff0c\u958b\u555f\u61c9\u7528\u7a0b\u5f0f\u4e5f\u6703\u5617\u8a66\u91cd\u65b0\u6574\u7406\u3002"
                        : "iOS decides when to wake the app for one attempt within an hour of the target. Opening the app also triggers a catch-up after 4 days without a verified refresh.")
                        .font(.caption).foregroundColor(.secondary)
                }"""

VIEW_EDITS = (
    (COPY_OLD, COPY_NEW, 1),
    (CAPTION_OLD, CAPTION_NEW, 1),
    ("Text(verbatim: detail).font(.caption2).textSelection(.enabled)",
     r'''Text(verbatim: detail + (entry.values["technical"].map { "\n" + $0 } ?? ""))
                            .font(.caption2).textSelection(.enabled)''', 1),
)

APP_PATH = Path("LiveContainerSwiftUI/App/AppDelegate.swift")
VIEW_PATH = Path("LiveContainerSwiftUI/Views/Settings/LCEmbeddedSideStoreRefreshView.swift")
SUPPORT_PATH = Path("SideStoreSupport/SideStore.swift")
PATCHES = {APP_PATH: APP_EDITS, VIEW_PATH: VIEW_EDITS, SUPPORT_PATH: SUPPORT_EDITS}


def patch_repository(target_dir: Path) -> bool:
    sources = {path: (target_dir / path).read_text(encoding="utf-8") for path in PATCHES}
    if all(MARKER in text for text in sources.values()):
        return False
    if any(MARKER in text for text in sources.values()):
        raise ValueError(f"Partial {MARKER} patch; use a clean pinned checkout")
    for path, edits in PATCHES.items():
        text = sources[path]
        for old, new, expected in edits:
            count = text.count(old)
            if count != expected:
                raise ValueError(f"{path.name}: expected {expected} anchor(s), found {count}: {old.strip().splitlines()[0]}")
            text = text.replace(old, new)
        sources[path] = text
    for path, text in sources.items():
        (target_dir / path).write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: patch_launch_refresh_policy.py <path-to-LiveContainer>", file=sys.stderr)
        sys.exit(1)
    applied = patch_repository(Path(sys.argv[1]))
    print(f"Patch applied: {applied}")
