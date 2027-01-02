#!/usr/bin/env python3
"""Patch the host scheduler, not the embedded SideStore refresh pipeline.

Daily/weekly targets do not depend on refresh age. An active foreground open
can also catch up after four days without a verified refresh. A background
wake alone never qualifies for that fallback. Only manual requests can
activate a VPN app.

Both background requests can serve the entire daily/weekly window. Overlapping
iOS grants share one refresh. Finish the ledger and reschedule before releasing
the last grant; never expire somebody else's run.
Keep the pre-scheduled notification instead of scheduling an AlarmKit alarm.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_LAUNCH_REFRESH_POLICY_V4"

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

    // LC_LAUNCH_REFRESH_POLICY_V4: age limits foreground catch-up, not the schedule.
    static let launchRefreshMinimumAge: TimeInterval = 4 * 24 * 60 * 60
    static let launchRefreshExpiryMargin: TimeInterval = 3 * 24 * 60 * 60
    static let calendarSuccessCoverage: TimeInterval = 6 * 60 * 60
    // Hold a failed foreground catch-up until the next scheduled window.
    static let launchHoldKey = "liveContainerAutoRefreshLaunchHoldUntil"
    // The latest daily or weekly time an attempt has used up.
    static let usedTargetKey = "liveContainerAutoRefreshUsedTarget"
    static let windowEvidenceKey = "liveContainerAutoRefreshWindowEvidence"
    static let callbackSourceKey = "liveContainerAutoRefreshLastCallbackSource"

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
        return attempt >= target.addingTimeInterval(succeeded ? -calendarSuccessCoverage : -lead)
    }

    // Whether an upcoming daily or weekly time was already used up: recorded as such, or
    // covered by a success within the six hours before it.
    static func scheduledTimeIsUsedUp(_ time: Date, usedTarget: Date?, lastSuccess: Date?) -> Bool {
        if let usedTarget, time <= usedTarget { return true }
        guard let lastSuccess else { return false }
        return lastSuccess >= time.addingTimeInterval(-calendarSuccessCoverage)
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
        observeMissedDeadline(now: now, source: "launch_or_resume")
        // didFinishLaunching can also run while inactive. Wait for scene activation.
        guard UIApplication.shared.applicationState == .active, automaticRun == nil,
              defaults.bool(forKey: enabledKey) else { return }
        let previous = defaults.object(forKey: deadlineKey) as? Date
        if compactWorkIsDue(now: now, onOpen: true) {
            handle(nil, source: "launch_or_resume")
        } else if usesCalendarSchedule {
            // A warm scene activation has no didFinishLaunching scheduling pass.
            if previous != defaults.object(forKey: deadlineKey) as? Date { schedule() }
            else { checkUpcomingRequests() }
        }"""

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

HEARTBEAT_RETRY_POLICY = """// Pre-mutation CoreDevice heartbeat readiness (SS-HEART-C11-S36) can drop once
// during background wake or tunnel setup. Retry it at most once within the same
// run without opening any VPN app; never retry when mutation is uncertain.
enum LiveContainerHeartbeatReadinessRetryPolicy {
    static let settleDelayNanoseconds: UInt64 = 2_000_000_000

    static func eligibleFailure(_ failure: CombinedFailure, runID: String) -> Bool {
        failure.operation == "refresh" &&
            failure.correlationID == runID &&
            failure.stage == .heartbeat &&
            failure.code == .failed &&
            failure.sourceStep == .refreshReadiness &&
            failure.retryable != false
    }

    static func permitsRetry(error: Error, runID: String, retryAlreadyAttempted: Bool,
                             tunnelPresent: Bool, activeRunID: String?, expectedRunID: String?,
                             requestID: String?, activeRequestID: String?,
                             record: [String: Any]?, hostHandoffPending: Bool,
                             uncertainMutationRunID: String?, manifest: [String: Any]?) -> Bool {
        guard !retryAlreadyAttempted, tunnelPresent, !(error is CancellationError),
              activeRunID == runID, expectedRunID == runID,
              let record, record["run_id"] as? String == runID,
              record["state"] as? String == "running",
              !hostHandoffPending, uncertainMutationRunID == nil else { return false }
        if let requestID {
            guard UUID(uuidString: requestID)?.uuidString == requestID,
                  activeRequestID == requestID,
                  record["request_id"] as? String == requestID else { return false }
        } else {
            guard activeRequestID == nil,
                  (record["request_id"] as? String ?? "").isEmpty else { return false }
        }
        if let failure = error as? CombinedFailure, !eligibleFailure(failure, runID: runID) {
            return false
        }
        guard let manifest, CombinedVerification.hasCompleteTerminalResults(manifest, runID: runID),
              manifest["host_handoff"] as? Bool != true,
              let entries = manifest["results"] as? [[String: Any]], !entries.isEmpty else { return false }
        return entries.allSatisfy { entry in
            guard entry["success"] as? Bool == false,
                  let wire = entry["failure"] as? [String: Any],
                  wire["correlationID"] as? String == runID,
                  let failure = CombinedFailure.decode(wire, expectedID: runID) else { return false }
            return eligibleFailure(failure, runID: runID)
        }
    }

    @MainActor
    static func run(attempt: () async throws -> Void,
                    mayRetry: (Error) -> Bool,
                    settle: () async throws -> Void,
                    prepareRetry: () throws -> Void) async throws {
        try Task.checkCancellation()
        do { try await attempt() }
        catch {
            try Task.checkCancellation()
            guard mayRetry(error) else { throw error }
            try await settle()
            try Task.checkCancellation()
            // The service may have replaced the evidence while we waited.
            guard mayRetry(error) else { throw error }
            try prepareRetry()
            // Deliberately outside a retry loop: a second failure is final.
            try await attempt()
        }
    }
}"""

VPN_RECOVERY_OLD = r'''        try await LiveContainerVPNRefreshRecoveryPolicy.run(attempt: {
            try await performRefresh(runID: runID)
            // Some canonical refresh failures are returned in the terminal
            // manifest rather than thrown by the AppIntent wrapper.
            let verification = verifyRefreshManifest(runID: runID.uuidString)
            if !verification.hostHandoff, let failure = verification.failure { throw failure }
        }, mayRecover: { error in'''

VPN_RECOVERY_NEW = r'''        let singleAttempt: () async throws -> Void = {
            try await performRefresh(runID: runID)
            // Some canonical refresh failures are returned in the terminal
            // manifest rather than thrown by the AppIntent wrapper.
            let verification = verifyRefreshManifest(runID: runID.uuidString)
            if !verification.hostHandoff, let failure = verification.failure { throw failure }
        }
        var heartbeatRetryAttempted = false
        try await LiveContainerVPNRefreshRecoveryPolicy.run(attempt: {
            try await LiveContainerHeartbeatReadinessRetryPolicy.run(attempt: singleAttempt, mayRetry: { error in
                LiveContainerHeartbeatReadinessRetryPolicy.permitsRetry(
                    error: error, runID: runID.uuidString,
                    retryAlreadyAttempted: heartbeatRetryAttempted,
                    tunnelPresent: LiveContainerNetworkPreflight.hasTunnelInterface(),
                    activeRunID: activeRun == runID ? defaults.string(forKey: activeRunKey) : nil,
                    expectedRunID: defaults.string(forKey: expectedRunKey),
                    requestID: requestID, activeRequestID: defaults.string(forKey: activeManualRequestKey),
                    record: runLedger()[runID.uuidString],
                    hostHandoffPending: defaults.bool(forKey: hostHandoffKey),
                    uncertainMutationRunID: defaults.string(forKey: uncertainMutationKey),
                    manifest: defaults.dictionary(forKey: verificationKey))
            }, settle: {
                try await Task.sleep(nanoseconds: LiveContainerHeartbeatReadinessRetryPolicy.settleDelayNanoseconds)
                try Task.checkCancellation()
                guard ownsNetworkRun() else { throw CancellationError() }
                // A tunnel can survive a switch to cellular. Keep the first
                // result until Wi-Fi and the tunnel pass a fresh passive check.
                recordNetworkPreflight("pending", runID: runID.uuidString)
                _ = try await LiveContainerNetworkPreflight.check(
                    allowForegroundActivation: false, scheduledBackground: false, runID: runID.uuidString, ownsRun: ownsNetworkRun)
                try Task.checkCancellation()
                guard ownsNetworkRun() else { throw CancellationError() }
                recordNetworkPreflight("passed", runID: runID.uuidString)
            }, prepareRetry: {
                guard ownsNetworkRun() else { throw CancellationError() }
                heartbeatRetryAttempted = true
                defaults.removeObject(forKey: verificationKey)
                defaults.removeObject(forKey: "liveContainerAutoRefreshReceivedRunID")
                print("[LIVE_CONTAINER_REFRESH] HEARTBEAT_READINESS_RETRY run_id=\(runID.uuidString) retry=1")
            })
        }, mayRecover: { error in'''

HEARTBEAT_MESSAGE_OLD = """        if let local = localRefreshMessage { return local }
        if operation == "refresh", safeCause == nil {
            return "Refresh failed during \\(stage.rawValue), but no safe underlying cause was available."
        }"""

HEARTBEAT_MESSAGE_NEW = """        if let local = localRefreshMessage { return local }
        // LC_LAUNCH_REFRESH_POLICY_V4: preserve the localized heartbeat message
        // instead of replacing it with the generic unknown-cause sentence.
        if operation == "refresh", stage == .heartbeat, safeCause == nil {
            return message
        }
        if operation == "refresh", safeCause == nil {
            return "Refresh failed during \\(stage.rawValue), but no safe underlying cause was available."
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

REQUESTS_OLD = r'''        defaults.set(processingRegistered ? "native_without_alarmkit" : "foreground_recovery_only", forKey: strategyKey)
        if let ids = identifiers, processingRegistered, defaults.string(forKey: uncertainMutationKey) == nil,
           !defaults.bool(forKey: retryExhaustedKey), !defaults.bool(forKey: hostHandoffKey) {
            let earliest = LiveContainerRefreshPolicy.earliestUsefulDate(now: now, deadline: deadline, lead: leadTime,
                eligible: defaults.object(forKey: earliestEligibleKey) as? Date,
                retry: defaults.object(forKey: nextRetryKey) as? Date)
            let request = BGProcessingTaskRequest(identifier: ids.processing)
            request.requiresNetworkConnectivity = true
            request.requiresExternalPower = false
            request.earliestBeginDate = earliest
            do {
                try BGTaskScheduler.shared.submit(request)
                print("[LIVE_CONTAINER_REFRESH] SCHEDULE_PASS target_deadline=\(deadline.timeIntervalSince1970) earliest_begin=\(earliest.timeIntervalSince1970)")
            } catch {
                defaults.set(Self.backgroundSubmitFailedMessage, forKey: lastErrorKey)
                record(source: "scheduler", result: "bgprocessing_submit_failed", detail: error.localizedDescription)
            }
            // A watchdog is one bounded opportunity, not a repeated polling job.
            if watchdogRegistered, deadline > now {
                let watchdog = BGAppRefreshTaskRequest(identifier: ids.watchdog)
                watchdog.earliestBeginDate = deadline
                do { try BGTaskScheduler.shared.submit(watchdog) }
                catch { record(source: "scheduler", result: "bgapprefresh_submit_failed", detail: error.localizedDescription) }
            }
        }'''

REQUEST_POLICY = r'''    private static var automaticPauseReason: String? {
        if defaults.string(forKey: uncertainMutationKey) != nil { return "uncertain_mutation" }
        if !V3RefreshUncertaintyAcknowledgmentPolicy.mayRunAutomatically(
            manualOnlyAfterAcknowledgment: defaults.bool(forKey: manualOnlyAfterUncertaintyKey)) {
            return "manual_refresh_required"
        }
        if defaults.bool(forKey: hostHandoffKey) { return "host_handoff" }
        if defaults.bool(forKey: retryExhaustedKey) { return "retry_exhausted" }
        return nil
    }

    private static var backgroundConditions: String {
        let status = UIApplication.shared.backgroundRefreshStatus
        let access = status == .available ? "available" : (status == .denied ? "denied" : "restricted")
        return "background_refresh=\(access) low_power_mode=\(ProcessInfo.processInfo.isLowPowerModeEnabled)"
    }

    private static func earliestRequest(now: Date, deadline: Date) -> Date {
        LiveContainerRefreshPolicy.earliestUsefulDate(now: now, deadline: deadline, lead: leadTime,
            eligible: defaults.object(forKey: earliestEligibleKey) as? Date,
            retry: defaults.object(forKey: nextRetryKey) as? Date)
    }

    private static func submitRequests(now: Date, deadline: Date, earliest: Date,
                                       pending: [BGTaskRequest]? = nil) -> String {
        if let reason = automaticPauseReason { return "paused=" + reason }
        guard let ids = identifiers else { return "missing_identifiers" }
        let calendar = usesCalendarSchedule
        guard !calendar || earliest < windowEnd(deadline) else { return "not_eligible_before_close" }

        func matchesPending(_ request: BGTaskRequest) -> Bool {
            guard let existing = pending?.first(where: { $0.identifier == request.identifier }),
                  let actual = existing.earliestBeginDate, let expected = request.earliestBeginDate,
                  abs(actual.timeIntervalSince(expected)) < 1 else { return false }
            if let processing = request as? BGProcessingTaskRequest {
                guard let queued = existing as? BGProcessingTaskRequest else { return false }
                return queued.requiresNetworkConnectivity == processing.requiresNetworkConnectivity &&
                    queued.requiresExternalPower == processing.requiresExternalPower
            }
            return existing is BGAppRefreshTaskRequest
        }

        var queued = 0
        func submit(_ request: BGTaskRequest, source: String) -> String {
            if matchesPending(request) {
                queued += 1
                return "pending"
            }
            do {
                try BGTaskScheduler.shared.submit(request)
                queued += 1
                let begin = request.earliestBeginDate ?? earliest
                print("[LIVE_CONTAINER_REFRESH] SCHEDULE_PASS source=\(source) target_deadline=\(deadline.timeIntervalSince1970) earliest_begin=\(begin.timeIntervalSince1970)")
                return pending == nil ? "accepted" : "resubmitted"
            } catch {
                if source == "bgprocessing" { defaults.set(Self.backgroundSubmitFailedMessage, forKey: lastErrorKey) }
                record(source: "scheduler", result: source + "_submit_failed", detail: error.localizedDescription)
                return "rejected:\((error as NSError).code)"
            }
        }

        var processing = "unregistered", refresh = "unregistered"
        if processingRegistered {
            let request = BGProcessingTaskRequest(identifier: ids.processing)
            request.requiresNetworkConnectivity = true
            request.requiresExternalPower = false
            request.earliestBeginDate = earliest
            processing = submit(request, source: "bgprocessing")
        }
        // Either calendar grant can run the refresh, including after the target.
        // The interval watchdog still only resubmits a registered processing task.
        if watchdogRegistered, calendar || (processingRegistered && deadline > now) {
            let watchdog = BGAppRefreshTaskRequest(identifier: ids.watchdog)
            watchdog.earliestBeginDate = calendar ? earliest : deadline
            refresh = submit(watchdog, source: "bgapprefresh")
        }
        if pending != nil, queued == 2 { checkedPair = (deadline, earliest) }
        return "bgprocessing=\(processing) bgapprefresh=\(refresh)"
    }

    private static func pendingSummary(_ requests: [BGTaskRequest]) -> String {
        func begin(_ id: String?) -> String {
            guard let id else { return "unknown_identifier" }
            guard let request = requests.first(where: { $0.identifier == id }) else { return "not_pending" }
            return request.earliestBeginDate.map(stamp) ?? "no_start_delay"
        }
        return "pending_bgprocessing=\(begin(identifiers?.processing)) pending_bgapprefresh=\(begin(identifiers?.watchdog))"
    }

    // Inspect the system queue on a warm foreground return. Never wait for it
    // inside a BG grant or replace a task that may already be launching.
    private static var queueCheck: Task<Void, Never>?
    private static var checkedPair: (target: Date, earliest: Date)?
    private static func checkUpcomingRequests() {
        checkedPair = nil
        guard let target = defaults.object(forKey: deadlineKey) as? Date,
              Date() < target.addingTimeInterval(-leadTime), identifiers != nil,
              automaticPauseReason == nil else { return }
        queueCheck?.cancel()
        queueCheck = Task { @MainActor in
            let pending = await BGTaskScheduler.shared.pendingTaskRequests()
            let now = Date()
            guard !Task.isCancelled, UIApplication.shared.applicationState == .active,
                  UIApplication.shared.backgroundRefreshStatus == .available,
                  activeRun == nil, automaticRun == nil, defaults.bool(forKey: enabledKey),
                  usesCalendarSchedule, defaults.object(forKey: deadlineKey) as? Date == target,
                  now < target.addingTimeInterval(-leadTime), automaticPauseReason == nil else { return }
            let result = submitRequests(now: now, deadline: target,
                earliest: earliestRequest(now: now, deadline: target), pending: pending)
            var evidence = windowEvidence(for: target)
            evidence["queue_check"] = "at=\(stamp(now)) \(pendingSummary(pending)) \(result)"
            defaults.set(evidence, forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
        }
    }

    struct ScheduleSnapshot {
        let lastCallback: Date?
        let lastAttempt: Date?
        let backgroundAvailable: Bool
        let details: String
    }

    // These two timestamps also exist on older builds. They are the latest
    // observations, not evidence belonging to any particular history row.
    static func scheduleSnapshot() async -> ScheduleSnapshot {
        let pending = await BGTaskScheduler.shared.pendingTaskRequests()
        let target = defaults.object(forKey: deadlineKey) as? Date
        let details = [
            "checked_at=\(stamp(Date())) target=\(target.map(stamp) ?? "not_recorded")",
            backgroundConditions,
            pendingSummary(pending)
        ].joined(separator: "\n")
        return ScheduleSnapshot(lastCallback: defaults.object(forKey: lastTaskKey) as? Date,
                                lastAttempt: defaults.object(forKey: lastAttemptKey) as? Date,
                                backgroundAvailable: UIApplication.shared.backgroundRefreshStatus == .available,
                                details: details)
    }'''

SCENE_EXIT_OLD = """        NotificationCenter.default.addObserver(forName: UIScene.didEnterBackgroundNotification, object: nil, queue: .main) { _ in
            Task { @MainActor in LiveContainerAutoRefreshScheduler.schedule() }"""

SCHEDULE_ENTRY = """    static func schedule(onSceneExit: Bool = false) {
        queueCheck?.cancel()
        // Submitting an existing identifier replaces it. Reuse a foreground
        // queue check only on this scene exit, never as durable queue evidence.
        let checked = onSceneExit ? checkedPair : nil
        checkedPair = nil"""

REQUESTS_NEW = r'''        let background = processingRegistered || (usesCalendarSchedule && watchdogRegistered)
        defaults.set(background ? "native_without_alarmkit" : "foreground_recovery_only", forKey: strategyKey)
        let earliest = earliestRequest(now: now, deadline: deadline)
        let keepPair = usesCalendarSchedule && checked?.target == deadline && checked?.earliest == earliest &&
            now < deadline.addingTimeInterval(-leadTime) && automaticPauseReason == nil &&
            UIApplication.shared.backgroundRefreshStatus == .available
        if !keepPair {
            let submission = submitRequests(now: now, deadline: deadline, earliest: earliest)
            if usesCalendarSchedule {
                var evidence = windowEvidence(for: deadline)
                evidence["submission"] = "at=\(stamp(now)) earliest=\(stamp(earliest)) \(backgroundConditions) \(submission)"
                defaults.set(evidence, forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
            }
        }'''

MISSED_OLD = r'''    private static func observeMissedDeadline(now: Date) {
        guard defaults.bool(forKey: enabledKey),
              let deadline = defaults.object(forKey: deadlineKey) as? Date, now > deadline,
              (defaults.object(forKey: satisfiedDeadlineKey) as? Date) != deadline,
              (defaults.object(forKey: warnedDeadlineKey) as? Date) != deadline else { return }
        defaults.set(deadline, forKey: warnedDeadlineKey)
        defaults.set("REFRESH_DEADLINE_MISSED", forKey: healthStateKey)
        record(source: "watchdog", result: "missed_window", detail: "No verified refresh for the expected deadline. The task may have been delayed, failed, or never launched.")
        print("[LIVE_CONTAINER_REFRESH] MISSED_BACKGROUND_REFRESH deadline=\(deadline.timeIntervalSince1970)")
    }'''

MISSED_NEW = r'''    private static let windowClock: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.timeZone = .autoupdatingCurrent
        return formatter
    }()

    private static func stamp(_ date: Date) -> String { windowClock.string(from: date) }

    // Track observations for just one occurrence. A later callback must not
    // erase an earlier in-window delivery or inherit a previous day's skip.
    private static func windowEvidence(for target: Date) -> [String: String] {
        let id = stamp(target)
        if let saved = defaults.dictionary(forKey: LiveContainerRefreshPolicy.windowEvidenceKey) as? [String: String],
           saved["target"] == id { return saved }
        return ["target": id]
    }

    private static func notePostCheckCallback(_ source: String, now: Date) {
        // On a cold launch schedule() can check the expired window before iOS
        // delivers the task. Annotate only that check, never a later result.
        guard let target = defaults.object(forKey: deadlineKey) as? Date,
              let previous = defaults.object(forKey: warnedDeadlineKey) as? Date,
              now >= windowEnd(previous), now < target.addingTimeInterval(-leadTime),
              target == nextDate(after: previous),
              var history = defaults.array(forKey: historyKey) as? [[String: String]],
              history.first?["missed_target"] == stamp(previous),
              history[0]["post_check_callback"] == nil else { return }
        history[0]["post_check_callback"] = "\(source) at=\(stamp(now)) outside_window"
        defaults.set(history, forKey: historyKey)
        NotificationCenter.default.post(name: Notification.Name("LiveContainerAutoRefreshHistoryChanged"), object: nil)
    }

    private static func noteDelivery(_ run: AutomaticRun?, skip: String?) {
        guard usesCalendarSchedule, defaults.bool(forKey: enabledKey),
              let delivery = run?.delivery, let target = defaults.object(forKey: deadlineKey) as? Date,
              LiveContainerRefreshPolicy.inScheduledWindow(delivery.date, target: target, lead: leadTime) else { return }
        var evidence = windowEvidence(for: target)
        evidence[delivery.source] = stamp(delivery.date)
        evidence["skip"] = skip
        defaults.set(evidence, forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
    }

    private static func observeMissedDeadline(now: Date, source: String = "scheduler") {
        guard defaults.bool(forKey: enabledKey),
              activeRun == nil, !defaults.bool(forKey: hostHandoffKey),
              let deadline = defaults.object(forKey: deadlineKey) as? Date, now >= windowEnd(deadline),
              (defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date) != deadline,
              (defaults.object(forKey: satisfiedDeadlineKey) as? Date) != deadline,
              (defaults.object(forKey: warnedDeadlineKey) as? Date) != deadline else { return }
        defaults.set(deadline, forKey: warnedDeadlineKey)
        defaults.set("REFRESH_DEADLINE_MISSED", forKey: healthStateKey)
        if usesCalendarSchedule {
            let evidence = windowEvidence(for: deadline)
            let received = evidence["bgprocessing"] != nil || evidence["bgapprefresh"] != nil
            let state = UIApplication.shared.applicationState
            let app = state == .active ? "active" : (state == .inactive ? "inactive" : "background")
            let technical = [
                "window_start=\(stamp(deadline.addingTimeInterval(-leadTime))) target=\(stamp(deadline)) window_end_exclusive=\(stamp(windowEnd(deadline)))",
                "checked_at=\(stamp(now)) checked_by=\(source) app_state=\(app)",
                "last_submission=\(evidence["submission"] ?? "not_recorded")",
                "foreground_queue_check=\(evidence["queue_check"] ?? "not_recorded")",
                "in_window_bgprocessing=\(evidence["bgprocessing"] ?? "not_recorded") in_window_bgapprefresh=\(evidence["bgapprefresh"] ?? "not_recorded")",
                "skip=\(evidence["skip"] ?? (received ? "no_admission_recorded" : "no_in_window_callback_recorded"))"
            ].joined(separator: "\n")
            record(source: "watchdog", result: "missed_window",
                   detail: received ? "A background task arrived in the window, but no scheduled refresh was recorded."
                                    : "No background task callback was recorded in the scheduled window.",
                   technical: technical, missedWindow: (deadline, received))
        } else {
            record(source: "watchdog", result: "missed_window", detail: "No verified refresh for the expected deadline. The task may have been delayed, failed, or never launched.")
        }
        print("[LIVE_CONTAINER_REFRESH] MISSED_BACKGROUND_REFRESH deadline=\(deadline.timeIntervalSince1970)")
    }'''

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
        defaults.removeObject(forKey: warnedDeadlineKey)
        defaults.removeObject(forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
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
            noteDelivery(task, skip: automaticPauseReason ?? "not_yet_eligible")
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

RUN_OWNER_NEW = """            noteDelivery(task, skip: "coalesced")
            if task != nil, activeRun == nil { schedule() }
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
        var delivery: (source: String, date: Date)?
        var windows: [BGTask] = []
        var work: Task<Void, Never>?
        var resultTime = UIBackgroundTaskIdentifier.invalid
        var resultTimeExpired = false
        var lastGrantEnd: (source: String, date: Date)?

        func endResultTime() {
            guard resultTime != .invalid else { return }
            let identifier = resultTime
            resultTime = .invalid
            UIApplication.shared.endBackgroundTask(identifier)
        }
    }
    private static var automaticRun: AutomaticRun?

    // Request protection before entering the service, never from an expiration
    // handler. UIKit can decline it or expire it before either BGTask ends.
    private static func protectResult(_ run: AutomaticRun) {
        run.resultTime = UIApplication.shared.beginBackgroundTask(withName: "LiveContainer.refreshResult") { [weak run] in
            guard let run, run.resultTime != .invalid else { return }
            run.resultTimeExpired = true
            defer { run.endResultTime() }
            _ = finishIfOutOfTime(run)
        }
    }

    private static func handle(_ task: BGTask?, source: String) {
        if let task, !requireSharedStore() { task.setTaskCompleted(success: false); return }
        let now = Date()
        if task != nil { defaults.set(now, forKey: lastTaskKey) }
        if let task, source == "bgapprefresh", !usesCalendarSchedule, automaticRun == nil {
            // The six-hour watchdog only renews the processing request.
            if activeRun == nil { schedule() }
            task.setTaskCompleted(success: true)
            return
        }
        let run = automaticRun ?? AutomaticRun()
        if let task {
            run.delivery = (source, now)
            if usesCalendarSchedule, defaults.bool(forKey: enabledKey) {
                notePostCheckCallback(source, now: now)
                noteDelivery(run, skip: activeRun == nil ? nil : "coalesced")
            }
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
            defer { run.endResultTime() }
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
        if run.windows.isEmpty {
            run.lastGrantEnd = (task is BGProcessingTask ? "bgprocessing" : "bgapprefresh", Date())
        }
        task.setTaskCompleted(success: finishIfOutOfTime(run))
    }

    private static func finishIfOutOfTime(_ run: AutomaticRun) -> Bool {
        guard automaticRun === run, run.windows.isEmpty else { return false }
        let dispatched = run.runID.flatMap { LiveContainerRefreshBridge.pendingCommandStart($0) }
        if let id = run.runID, activeRun == id {
            if UIApplication.shared.applicationState == .active { return false }
            // Return the expired BGTask immediately. Only a live command for
            // this admission can finish under the independent UIKit assertion.
            if run.resultTime != .invalid, !run.resultTimeExpired, dispatched != nil,
               defaults.string(forKey: activeRunKey) == id.uuidString,
               defaults.string(forKey: expectedRunKey) == id.uuidString,
               defaults.string(forKey: uncertainMutationKey) == id.uuidString,
               !defaults.bool(forKey: hostHandoffKey) { return false }
        }
        guard run.gate.claim() else { return false }
        automaticRun = nil
        defer { run.endResultTime() }
        run.work?.cancel()
        guard let uuid = run.runID, activeRun == uuid else {
            if run.runID == nil { noteDelivery(run, skip: "expired_before_admission") }
            if activeRun == nil { schedule() }
            return false
        }
        let id = uuid.uuidString
        guard let record = runLedger()[id], let source = record["source"] as? String,
              defaults.string(forKey: activeRunKey) == id,
              defaults.string(forKey: expectedRunKey) == id else { return false }
        defer { schedule() }
        if let result = settleDeliveredResult(uuid, source: source) { return result }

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
        let grant = run.lastGrantEnd.map { "\($0.source) at=\(stamp($0.date))" } ?? "not_recorded"
        let protection = run.resultTimeExpired ? "expired" :
            (run.resultTime != .invalid ? "unused" : (passed ? "unavailable" : "not_requested"))
        let technical = failure.technicalDetails + "\nnetwork_preflight_passed=\(passed) elapsed_s=\(elapsed)" +
            " uncertain=\(uncertain == id) retry_scheduled=\(defaults.object(forKey: nextRetryKey) != nil)" +
            "\nstarted_at=\(stamp(Date(timeIntervalSince1970: started))) last_grant_end=\(grant)" +
            " pending_command_since=\(dispatched.map(stamp) ?? "none") result_time=\(protection)"
        _ = markFailed(runID: id, source: source, health: "REFRESH_INTERRUPTED",
                       failure: failure, message: detail, result: "expired", technical: technical)
        return false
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

CALLBACK_RECEIPT = """        // LC_LAUNCH_REFRESH_POLICY_V4: only the accepted, successful command
        // callback may attest delivery. The scheduler still verifies renewal.
        if defaults.string(forKey: "liveContainerAutoRefreshActiveRunID") == runID,
           defaults.string(forKey: "liveContainerAutoRefreshExpectedRunID") == runID {
            defaults.set(runID, forKey: "liveContainerAutoRefreshReceivedRunID")
        }"""

# Keep the readiness backoff for a not-ready service. An actual reply can
# otherwise sit on the main actor for 200-1000 ms before the caller sees it.
READINESS_REPLY_OLD = """                        case .notReady: break
                        case .failed(let failure): terminalFailure = failure
                        case .ready: ready = true
                        }"""

READINESS_REPLY_NEW = """                        case .notReady: return
                        case .failed(let failure): terminalFailure = failure
                        case .ready: ready = true
                        }
                        nextProbe?.cancel()"""

READINESS_WAIT_OLD = """            guard let delay = backoff.nextDelay(remaining: until.timeIntervalSinceNow) else { continue }
            try await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))"""

READINESS_WAIT_NEW = """            guard let delay = backoff.nextDelay(remaining: until.timeIntervalSinceNow) else { continue }
            // A terminal XPC reply wakes this wait; only a not-ready reply
            // needs the full backoff. The loop checks cancellation and launch ID.
            let pause = Task<Void, Never> {
                try? await Task.sleep(nanoseconds: UInt64(delay * 1_000_000_000))
            }
            nextProbe = pause
            await withTaskCancellationHandler(operation: { await pause.value }, onCancel: { pause.cancel() })
            nextProbe = nil"""

COMMAND_TIMING = """    // The durable uncertainty fence can outlive both the command and its
    // process. Only this owner's live XPC continuation can still return a result.
    @MainActor public static func pendingCommandStart(_ runID: UUID) -> Date? {
        let owner = RefreshHandler.shared
        guard owner.v3RefreshDispatchedRunID == runID.uuidString else { return nil }
        return owner.pendingDispatchDate
    }
"""

# SideStore v6.0.2 reports an aggregate renewal flag and cached main dates.
# Require the in-service observer's same-run main-profile device readback.
HOST_PROFILE_TYPES = (Path(__file__).with_name("transport") / "HostProfileEvidence.swift").read_text(encoding="utf-8")
HOST_PROFILE_OBSERVER = (Path(__file__).with_name("transport") / "HostProfileReadback.m").read_text(encoding="utf-8")
HOST_SERVICE_READBACK = (Path(__file__).with_name("transport") / "HostProfileServiceReadback.swift").read_text(encoding="utf-8")

HOST_EVIDENCE = r'''    public static func profileEvidence(for entry: [String: Any], in manifest: [String: Any]) -> V3RefreshProfileEvidence? {
        let reported = V3RefreshProfileEvidence(entry["verification"])
        guard entry["bundle_id"] as? String == V3HostProfileRenewalProof.originalHostID,
              let reported, reported.isRenewed else { return reported }

        // Never upgrade evidence. Keep the service's wire record intact for
        // diagnostics. A host replacement has its own installed-bundle proof.
        var checked = reported.wire
        if let proof = V3HostMainProfileReadback(manifest, entry: entry) {
            checked["renewal"] = proof.renewal
        } else {
            checked["renewal"] = "unknown"
        }
        return V3RefreshProfileEvidence(checked)
    }'''

SUPPORT_EDITS = (
    ("// V3_HOST_COMMAND_BRIDGE_V1", HOST_SERVICE_READBACK + "\n// V3_HOST_COMMAND_BRIDGE_V1", 1),
    ("public enum V3RefreshEvidencePolicy {", HOST_PROFILE_TYPES + "\npublic enum V3RefreshEvidencePolicy {\n" + HOST_EVIDENCE, 1),
    ('        if let date = manifest["date"] as? Date { result["date"] = date }',
     '''        if let date = manifest["date"] as? Date { result["date"] = date }
        if let host = entries.first(where: { $0["bundle_id"] as? String == V3HostProfileRenewalProof.originalHostID }),
           let proof = V3HostMainProfileReadback(manifest, entry: host) {
            result["host_main_profile_readback"] = proof.wire
        }''', 1),
    ('entry["success"] as? Bool == true && (V3RefreshProfileEvidence(entry["verification"])?.isRenewed == true ||',
     'entry["success"] as? Bool == true && (profileEvidence(for: entry, in: manifest)?.isRenewed == true ||', 1),
    ('guard let evidence = V3RefreshProfileEvidence(entry["verification"]) else { return false }',
     'guard let evidence = profileEvidence(for: entry, in: manifest) else { return false }', 1),
    ('let evidence = entries.compactMap { V3RefreshProfileEvidence($0["verification"]) }',
     'let evidence = entries.compactMap { profileEvidence(for: $0, in: manifest) }', 1),
    ('            let evidence = V3RefreshProfileEvidence(entry["verification"])\n            let failure =',
     '            let evidence = V3RefreshEvidencePolicy.profileEvidence(for: entry, in: manifest)\n            let failure =', 1),
    (CALLBACK_OLD, CALLBACK_RECEIPT + "\n" + CALLBACK_OLD, 1),
    ("        var backoff = V3ServiceReadinessBackoff()",
     "        var backoff = V3ServiceReadinessBackoff()\n        var nextProbe: Task<Void, Never>?", 1),
    (READINESS_REPLY_OLD, READINESS_REPLY_NEW, 1),
    (READINESS_WAIT_OLD, READINESS_WAIT_NEW, 1),
    ("public enum LiveContainerRefreshBridge {", "public enum LiveContainerRefreshBridge {\n" + COMMAND_TIMING, 1),
    (HEARTBEAT_MESSAGE_OLD, HEARTBEAT_MESSAGE_NEW, 1),
    ("    var v3RefreshDispatchedRunID: String?",
     "    var v3RefreshDispatchedRunID: String?\n    fileprivate var pendingDispatchDate: Date?", 1),
    ("                    v3RefreshDispatchedRunID = run\n",
     "                    v3RefreshDispatchedRunID = run\n                    pendingDispatchDate = Date()\n", 1),
    ("        let pending = refreshContinuation; refreshContinuation = nil; refreshRunID = nil",
     """        pendingDispatchDate = nil
        let pending = refreshContinuation; refreshContinuation = nil; refreshRunID = nil""", 1),
)

HISTORY_OLD = """    static func record(source: String, result: String, detail: String = "") {
        let now = Date()
        let entry = ["date": ISO8601DateFormatter().string(from: now), "source": source,
                     "result": result, "detail": String(detail.prefix(300))]"""

HISTORY_NEW = """    static func record(source: String, result: String, detail: String = "", technical: String? = nil,
                       missedWindow: (target: Date, received: Bool)? = nil) {
        let now = Date()
        var entry = ["date": ISO8601DateFormatter().string(from: now), "source": source,
                     "result": result, "detail": String(detail.prefix(300))]
        entry["technical"] = technical
        if let missedWindow {
            entry["missed_target"] = stamp(missedWindow.target)
            entry["in_window_callback"] = String(missedWindow.received)
        }"""

# Apply whole blocks before the repeated completion sites in execute(). The
# expected counts guard against leaving an unconverted exit in the async path.
APP_EDITS = (
    (POLICY_OLD, POLICY_NEW, 1),
    ("enum LiveContainerVPNRefreshRecoveryPolicy {", HEARTBEAT_RETRY_POLICY + "\n\nenum LiveContainerVPNRefreshRecoveryPolicy {", 1),
    (VPN_RECOVERY_OLD, VPN_RECOVERY_NEW, 1),
    (RECOVER_OLD, RECOVER_NEW, 1),
    (COMPACT_OLD, "\n\n".join((DEADLINE_POLICY, RETRY_PLAN, REQUEST_POLICY, COMPACT_NEW)), 1),
    (SCHEDULE_CHANGED_OLD, SCHEDULE_CHANGED_NEW, 1),
    (SCENE_EXIT_OLD, SCENE_EXIT_OLD.replace("schedule()", "schedule(onSceneExit: true)"), 1),
    ("    static func schedule() {", SCHEDULE_ENTRY, 1),
    (SCHEDULE_ADVANCE_OLD, SCHEDULE_ADVANCE_NEW, 1),
    (SUCCESS_OLD, SUCCESS_NEW, 1),
    ("""            content.sound = .default
            var identity: [String: String] = ["kind": kind]""",
     """            // A background start should not light the lock screen while
            // BGProcessing depends on the device remaining idle.
            if kind == "started", origin == "bgprocessing" || origin == "bgapprefresh" {
                content.interruptionLevel = .passive
            } else {
                content.sound = .default
            }
            var identity: [String: String] = ["kind": kind]""", 1),
    (MISSED_OLD, MISSED_NEW, 1),
    ('''        if source == "bgprocessing" || source == "bgapprefresh" { defaults.set(now, forKey: lastTaskKey) }
        observeMissedDeadline(now: now)''', "        observeMissedDeadline(now: now, source: source)", 1),
    ("scheduleDeadlineWarning(deadline)", "scheduleDeadlineWarning(windowEnd(deadline))", 1),
    (REQUESTS_OLD, REQUESTS_NEW, 1),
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
    ("            try await performRefreshWithVPNRecovery(runID: runID, source: source,",
     """            if let task, !task.windows.isEmpty { protectResult(task) }
            try await performRefreshWithVPNRecovery(runID: runID, source: source,""", 1),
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

COPY_NEW = r'''                    // LC_LAUNCH_REFRESH_POLICY_V4: do not attach a previous attempt's diagnostics.
                    Button("Copy Refresh Diagnostics") {
                        let message = V3DiagnosticPresentation.label(lastError, context: .refresh)
                        let failure = defaults.dictionary(forKey: LiveContainerAutoRefreshScheduler.currentRunFailureKey)
                        let extra = failure?["message"] as? String == lastError ? failure?["technical"] as? String : nil
                        UIPasteboard.general.string = V3DiagnosticCopy.details(visibleMessage: message,
                            technical: message + (extra.map { "\n" + $0 } ?? ""))
                    }'''

CAPTION_OLD = r'''                    V3LocalizedText("iOS chooses the moment itself, so a refresh can come hours before or after this time.")
                        .font(.caption).foregroundColor(.secondary)'''

CAPTION_NEW = r'''                    let language = V3AppLanguage.resolve(dateLocale.identifier)
                        Text(verbatim: language == .simplifiedChinese
                            ? "每次计划刷新在目标时间前后 1 小时内最多尝试一次，实际唤醒时间由 iOS 决定。距上次验证成功已满 4 天时，打开应用也会尝试补刷。"
                            : language == .traditionalChinese
                            ? "每次排程重新整理在目標時間前後 1 小時內最多嘗試一次，實際喚醒時間由 iOS 決定。距上次驗證成功已滿 4 天時，開啟應用程式也會嘗試重新整理。"
                            : "iOS decides when to wake the app for one attempt within an hour of the target. Opening the app also triggers a catch-up after 4 days without a verified refresh.")
                            .font(.caption).foregroundColor(.secondary)'''

VIEW_EDITS = (
    (COPY_OLD, COPY_NEW, 1),
    (CAPTION_OLD, CAPTION_NEW, 1),
    ("Text(verbatim: detail).font(.caption2).textSelection(.enabled)",
     r'''let callback = entry.values["post_check_callback"].map { "\npost_check_callback=" + $0 } ?? ""
                        Text(verbatim: detail + (entry.values["technical"].map { "\n" + $0 } ?? "") + callback)
                            .font(.caption2).textSelection(.enabled)''', 1),
)

OWNED_PROBE_OLD = r'''        if LiveContainerVPNOnDemandReadinessPolicy.shouldDeferToOwnedProbe(
            isBackground: scheduledBackground,
            tunnelPresent: tunnelPresent,
            foregroundActivationAllowed: allowForegroundActivation) {
            guard ownsRun() else { throw CancellationError() }
            print("[AUTO_REFRESH] LOCALDEVVPN_ON_DEMAND_PROBE_START run_id=\(runID)")
            recordActivation(["activation_method": "on_demand",
                              "transport_ready": "owned_pipeline_pending",
                              "final_admission": "deferred_to_owned_probe"], runID: runID)
            return .deferredToOwnedProbe
        }'''
OWNED_PROBE_NEW = r'''        // Automatic refresh requires a connected tunnel. Keep the owned
        // CoreDevice readiness probe after the passive interface check.'''

SCREEN_ACTIVE_OLD = r'''    static func screenBecameActive() {
        // V3_SECONDARY_REFRESH_OWNERSHIP_V1
        guard !V3ContainerPlacement.isSecondary else { return }
        guard activeRun == nil else { return }
        guard requireSharedStore() else { return }
        cancelWaitingStart()
        if LiveContainerNetworkPreflight.consumePendingReturn() {
            let work = Work(source: "vpn_return")
            start(work) { await execute(source: "vpn_return", gate: work.gate, work: work) }
            return
        }
        if isDueOnOpenScreen(now: Date()) { startSoon() }
    }'''
SCREEN_ACTIVE_NEW = r'''    static func screenBecameActive() {
        // V3_SECONDARY_REFRESH_OWNERSHIP_V1
        guard !V3ContainerPlacement.isSecondary else { return }
        guard UIApplication.shared.applicationState == .active, activeRun == nil else { return }
        guard requireSharedStore() else { return }
        cancelWaitingStart()
        if LiveContainerNetworkPreflight.consumePendingReturn() {
            let work = Work(source: "vpn_return")
            start(work) { await execute(source: "vpn_return", gate: work.gate, work: work) }
            return
        }
        let now = Date()
        if isDueOnOpenScreen(now: now) {
            startSoon()
        } else if usesCalendarSchedule {
            // A warm return may be the only opportunity to repair a missing request.
            if !(defaults.object(forKey: deadlineKey) is Date) { schedule() }
            checkUpcomingRequests()
        }
    }'''

OPEN_DUE_OLD = r'''    private static func isDueOnOpenScreen(now: Date) -> Bool {
        guard defaults.bool(forKey: enabledKey), defaults.object(forKey: earliestEligibleKey) != nil else { return false }
        let deadline = advanceTarget(now: now)
        guard compactWorkIsDue(now: now) else { return false }
        return now >= min(missingSince() ?? deadline, deadline.addingTimeInterval(-lead))
    }'''
OPEN_DUE_NEW = r'''    private static func isDueOnOpenScreen(now: Date) -> Bool {
        guard defaults.bool(forKey: enabledKey), defaults.object(forKey: earliestEligibleKey) != nil else { return false }
        return compactWorkIsDue(now: now, onOpen: true)
    }'''

COMPACT_V602_OLD = r'''    private static func compactWorkIsDue(now: Date, manual: Bool = false) -> Bool {
        guard manual || (defaults.string(forKey: uncertainMutationKey) == nil &&
            V3RefreshUncertaintyAcknowledgmentPolicy.mayRunAutomatically(manualOnlyAfterAcknowledgment: defaults.bool(forKey: manualOnlyAfterUncertaintyKey))) else { return false }
        return LiveContainerRefreshPolicy.workIsDue(now: now,
            eligible: defaults.object(forKey: earliestEligibleKey) as? Date,
            retry: defaults.object(forKey: nextRetryKey) as? Date,
            pendingHandoff: defaults.bool(forKey: hostHandoffKey),
            retryExhausted: defaults.bool(forKey: retryExhaustedKey), manual: manual)
    }'''
COMPACT_V602_NEW = r'''    private static func automaticTriggerIsDue(now: Date, onOpen: Bool) -> Bool {
        let calendar = usesCalendarSchedule
        if calendar {
            let target = advanceTarget(now: now)
            if LiveContainerRefreshPolicy.inScheduledWindow(now, target: target, lead: lead) { return true }
        }
        guard onOpen else { return !calendar }

        let lastSuccess = defaults.object(forKey: lastSuccessfulKey) as? Date
        if calendar {
            // Reopening must not replay a consumed window or a failed catch-up.
            guard lastSuccess != nil else { return false }
            if let hold = defaults.object(forKey: LiveContainerRefreshPolicy.launchHoldKey) as? Date,
               hold > now { return false }
            if let used = defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date,
               LiveContainerRefreshPolicy.inScheduledWindow(now, target: used, lead: lead) { return false }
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
        guard manual || automaticTriggerIsDue(now: now, onOpen: onOpen) else { return false }
        guard manual || (defaults.string(forKey: uncertainMutationKey) == nil &&
            V3RefreshUncertaintyAcknowledgmentPolicy.mayRunAutomatically(manualOnlyAfterAcknowledgment: defaults.bool(forKey: manualOnlyAfterUncertaintyKey))) else { return false }
        return LiveContainerRefreshPolicy.workIsDue(now: now,
            eligible: defaults.object(forKey: earliestEligibleKey) as? Date,
            retry: defaults.object(forKey: nextRetryKey) as? Date,
            pendingHandoff: defaults.bool(forKey: hostHandoffKey),
            retryExhausted: defaults.bool(forKey: retryExhaustedKey), manual: manual)
    }'''

MISSED_V602_OLD = r'''    private static func observeMissedDeadline(now: Date) {
        guard let wanted = missingSince(), now > LiveContainerRefreshPolicy.overdueDate(wanted: wanted),
              (defaults.object(forKey: warnedDeadlineKey) as? Date) != wanted else { return }
        defaults.set(wanted, forKey: warnedDeadlineKey)
        defaults.set("REFRESH_DEADLINE_MISSED", forKey: healthStateKey)
        record(source: "watchdog", result: "missed_window",
               detail: "No refresh was confirmed for more than a day. iOS may not have started it, or it did not work.")
        print("[LIVE_CONTAINER_REFRESH] MISSED_BACKGROUND_REFRESH wanted_since=\(wanted.timeIntervalSince1970)")
    }'''
MISSED_V602_NEW = r'''    private static let windowClock: ISO8601DateFormatter = {
        let formatter = ISO8601DateFormatter()
        formatter.timeZone = .autoupdatingCurrent
        return formatter
    }()

    private static func stamp(_ date: Date) -> String { windowClock.string(from: date) }

    // Track observations for just one occurrence. A later callback must not
    // erase an earlier in-window delivery or inherit a previous day's skip.
    private static func windowEvidence(for target: Date) -> [String: String] {
        let id = stamp(target)
        if let saved = defaults.dictionary(forKey: LiveContainerRefreshPolicy.windowEvidenceKey) as? [String: String],
           saved["target"] == id { return saved }
        return ["target": id]
    }

    private static func notePostCheckCallback(_ source: String, now: Date) {
        // On a cold launch schedule() can check the expired window before iOS
        // delivers the task. Annotate only that check, never a later result.
        guard let target = defaults.object(forKey: deadlineKey) as? Date,
              let previous = defaults.object(forKey: warnedDeadlineKey) as? Date,
              now >= windowEnd(previous), now < target.addingTimeInterval(-lead),
              target == nextDate(after: previous),
              var history = defaults.array(forKey: historyKey) as? [[String: String]],
              history.first?["missed_target"] == stamp(previous),
              history[0]["post_check_callback"] == nil else { return }
        history[0]["post_check_callback"] = "\(source) at=\(stamp(now)) outside_window"
        defaults.set(history, forKey: historyKey)
        NotificationCenter.default.post(name: Notification.Name("LiveContainerAutoRefreshHistoryChanged"), object: nil)
    }

    private static func noteDelivery(_ source: String, now: Date, skip: String?) {
        guard !V3ContainerPlacement.isSecondary, sharedStoreAvailable,
              usesCalendarSchedule, defaults.bool(forKey: enabledKey),
              source == "bgprocessing" || source == "bgapprefresh",
              let target = defaults.object(forKey: deadlineKey) as? Date,
              LiveContainerRefreshPolicy.inScheduledWindow(now, target: target, lead: lead) else { return }
        var evidence = windowEvidence(for: target)
        // Preserve receipt time when execution later records an admission decision.
        if evidence[source] == nil { evidence[source] = stamp(now) }
        evidence["skip"] = skip
        defaults.set(evidence, forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
    }

    private static func windowTiming(_ target: Date) -> String {
        "window_start=\(stamp(target.addingTimeInterval(-lead))) target=\(stamp(target)) window_end_exclusive=\(stamp(windowEnd(target)))"
    }

    private static func refreshTiming(now: Date) -> String {
        let verified = defaults.object(forKey: lastSuccessfulKey) as? Date
        let threshold = verified?.addingTimeInterval(LiveContainerRefreshPolicy.launchRefreshMinimumAge)
        let age = threshold.map { now >= $0 ? "met" : "not_met" } ?? "no_verified_refresh"
        return [
            "last_callback=\((defaults.object(forKey: lastTaskKey) as? Date).map(stamp) ?? "not_recorded")",
            "last_callback_source=\(defaults.string(forKey: LiveContainerRefreshPolicy.callbackSourceKey) ?? "not_recorded")",
            "last_attempt=\((defaults.object(forKey: lastAttemptKey) as? Date).map(stamp) ?? "not_recorded")",
            "last_verified=\(verified.map(stamp) ?? "not_recorded")",
            "foreground_catch_up_age_gate=\(age) age_threshold_at=\(threshold.map(stamp) ?? "not_recorded")"
        ].joined(separator: " ")
    }

    private static func observeMissedDeadline(now: Date, source: String = "scheduler") {
        guard usesCalendarSchedule else { observeMissedIntervalDeadline(now: now); return }
        guard defaults.bool(forKey: enabledKey),
              activeRun == nil, !defaults.bool(forKey: hostHandoffKey),
              let deadline = defaults.object(forKey: deadlineKey) as? Date, now >= windowEnd(deadline),
              (defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date) != deadline,
              (defaults.object(forKey: satisfiedDeadlineKey) as? Date) != deadline,
              (defaults.object(forKey: warnedDeadlineKey) as? Date) != deadline else { return }
        defaults.set(deadline, forKey: warnedDeadlineKey)
        defaults.set("REFRESH_DEADLINE_MISSED", forKey: healthStateKey)
        if usesCalendarSchedule {
            let evidence = windowEvidence(for: deadline)
            let received = evidence["bgprocessing"] != nil || evidence["bgapprefresh"] != nil
            let state = UIApplication.shared.applicationState
            let app = state == .active ? "active" : (state == .inactive ? "inactive" : "background")
            let technical = [
                windowTiming(deadline),
                "checked_at=\(stamp(now)) checked_by=\(source) app_state=\(app)",
                refreshTiming(now: now),
                "last_submission=\(evidence["submission"] ?? "not_recorded")",
                "foreground_queue_check=\(evidence["queue_check"] ?? "not_recorded")",
                "last_scene_exit=\(evidence["scene_exit"] ?? "not_recorded")",
                "in_window_bgprocessing=\(evidence["bgprocessing"] ?? "not_recorded") in_window_bgapprefresh=\(evidence["bgapprefresh"] ?? "not_recorded")",
                "skip=\(evidence["skip"] ?? (received ? "no_admission_recorded" : "no_in_window_callback_recorded"))"
            ].joined(separator: "\n")
            record(source: "watchdog", result: "missed_window",
                   detail: received ? "A background task arrived in the window, but no scheduled refresh was recorded."
                                    : "No background task callback was recorded in the scheduled window.",
                   technical: technical, missedWindow: (deadline, received))
        } else {
            record(source: "watchdog", result: "missed_window", detail: "No verified refresh for the expected deadline. The task may have been delayed, failed, or never launched.")
        }
        print("[LIVE_CONTAINER_REFRESH] MISSED_BACKGROUND_REFRESH deadline=\(deadline.timeIntervalSince1970)")
    }

    private static func observeMissedIntervalDeadline(now: Date) {
        guard let wanted = missingSince(), now > LiveContainerRefreshPolicy.overdueDate(wanted: wanted),
              (defaults.object(forKey: warnedDeadlineKey) as? Date) != wanted else { return }
        defaults.set(wanted, forKey: warnedDeadlineKey)
        defaults.set("REFRESH_DEADLINE_MISSED", forKey: healthStateKey)
        record(source: "watchdog", result: "missed_window",
               detail: "No refresh was confirmed for more than a day. iOS may not have started it, or it did not work.")
        print("[LIVE_CONTAINER_REFRESH] MISSED_BACKGROUND_REFRESH wanted_since=\(wanted.timeIntervalSince1970)")
    }'''

HISTORY_V602_OLD = r'''    static func record(source: String, result: String, detail: String = "") {
        // V3_SECONDARY_REFRESH_OWNERSHIP_V1: the history belongs to the primary.
        guard !V3ContainerPlacement.isSecondary else { return }
        let now = Date()
        // Keep a trailing stable Error ID when bounding the detail: it is the
        // correlation the history row and support report need. Truncating the
        // whole string used to cut the ID off long failures.
        let boundedDetail: String
        if detail.count <= 300 {
            boundedDetail = detail
        } else if let range = detail.range(of: "\nError ID: ", options: .backwards) {
            let identifier = String(detail[range.lowerBound...].prefix(80))
            boundedDetail = String(detail[..<range.lowerBound].prefix(max(0, 300 - identifier.count))) + identifier
        } else {
            boundedDetail = String(detail.prefix(300))
        }
        let entry = ["date": ISO8601DateFormatter().string(from: now), "source": source,
                     "result": result, "detail": boundedDetail]'''
HISTORY_V602_NEW = r'''    static func record(source: String, result: String, detail: String = "", technical: String? = nil,
                       missedWindow: (target: Date, received: Bool)? = nil) {
        // V3_SECONDARY_REFRESH_OWNERSHIP_V1: the history belongs to the primary.
        guard !V3ContainerPlacement.isSecondary else { return }
        let now = Date()
        // Keep a trailing stable Error ID when bounding the detail: it is the
        // correlation the history row and support report need. Truncating the
        // whole string used to cut the ID off long failures.
        let boundedDetail: String
        if detail.count <= 300 {
            boundedDetail = detail
        } else if let range = detail.range(of: "\nError ID: ", options: .backwards) {
            let identifier = String(detail[range.lowerBound...].prefix(80))
            boundedDetail = String(detail[..<range.lowerBound].prefix(max(0, 300 - identifier.count))) + identifier
        } else {
            boundedDetail = String(detail.prefix(300))
        }
        var entry = ["date": ISO8601DateFormatter().string(from: now), "source": source,
                     "result": result, "detail": boundedDetail]
        entry["technical"] = technical
        if let missedWindow {
            entry["missed_target"] = stamp(missedWindow.target)
            entry["in_window_callback"] = String(missedWindow.received)
        }'''


def callback_edits(source: str) -> tuple[str, str, int]:
    # Date and a fixed system log message are safe on the scheduler's queue.
    # Shared history and the execution gate belong to the main actor.
    old = f'                Task {{ @MainActor in handle(task, source: "{source}") }}'
    new = f'''                let receivedAt = Date()
                NSLog("[LIVE_CONTAINER_REFRESH] BG_CALLBACK_RECEIVED source={source}")
                Task {{ @MainActor in handle(task, source: "{source}", receivedAt: receivedAt) }}'''
    return old, new, 1


HANDLE_V602_OLD = r'''                if let run = work.runID, run == activeRun { confirmed = recordExpiration(of: run, source: source) }
                schedule()
                task.setTaskCompleted(success: confirmed)
            }
        }
    }'''
HANDLE_V602_NEW = r'''                if let run = work.runID, run == activeRun { confirmed = recordExpiration(of: run, source: source) }
                if work.runID == nil { noteDelivery(source, now: receivedAt, skip: "expired_before_admission") }
                schedule()
                task.setTaskCompleted(success: confirmed)
            }
        }
        // Install the expiration handler first. The queued execute() may be
        // cancelled before it gets a turn. Receipt alone never claims a run.
        guard !V3ContainerPlacement.isSecondary, sharedStoreAvailable else { return }
        defaults.set(receivedAt, forKey: lastWakeKey)
        defaults.set(receivedAt, forKey: lastTaskKey)
        defaults.set(source, forKey: LiveContainerRefreshPolicy.callbackSourceKey)
        if usesCalendarSchedule { notePostCheckCallback(source, now: receivedAt) }
        noteDelivery(source, now: receivedAt, skip: nil)
    }'''

DELIVERY_V602_OLD = r'''        let startedByIOS = source == "bgprocessing" || source == "bgapprefresh"
        if startedByIOS { defaults.set(now, forKey: lastWakeKey) }
        observeMissedDeadline(now: now)'''
DELIVERY_V602_NEW = r'''        let startedByIOS = source == "bgprocessing" || source == "bgapprefresh"
        let onOpen = source == "launch_or_resume"
        observeMissedDeadline(now: now, source: source)'''

ADMISSION_V602_OLD = r'''        // Before anything else: the mark of a refresh that is running looks like the one of a refresh that was cut off.
        if activeRun != nil { await alreadyRunning(); return }
        if startedByIOS { advanceTarget(now: now) }
        guard compactWorkIsDue(now: now, manual: manual) else {
            if manual, defaults.bool(forKey: hostHandoffKey) {
                notify(title: "Refresh awaiting verification", body: "A host replacement is still pending. Reopen LiveContainer and check the installed profile before retrying.", kind: "host_handoff",
                       requestID: manualRequestID)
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
ADMISSION_V602_NEW = r'''        // Before anything else: the mark of a refresh that is running looks like the one of a refresh that was cut off.
        if activeRun != nil { await alreadyRunning(); return }
        if startedByIOS { advanceTarget(now: now) }
        guard compactWorkIsDue(now: now, manual: manual, onOpen: onOpen) else {
            noteDelivery(source, now: now, skip: automaticPauseReason ?? "not_yet_eligible")
            if manual, defaults.bool(forKey: hostHandoffKey) {
                notify(title: "Refresh awaiting verification", body: "A host replacement is still pending. Reopen LiveContainer and check the installed profile before retrying.", kind: "host_handoff",
                       requestID: manualRequestID)
            }
            print("[LIVE_CONTAINER_REFRESH] NO_OP source=\(source)")
            finish(true)
            if task != nil { schedule() }
            return
        }
        if source == "bgapprefresh", !usesCalendarSchedule {
            print("[LIVE_CONTAINER_REFRESH] WATCHDOG_DUE action=resubmit_bgprocessing")
            schedule()
            finish(true)
            return
        }'''

CLAIM_V602_OLD = r'''        if source == "bgprocessing" { defaults.set(now, forKey: lastTaskKey) }'''
CLAIM_V602_NEW = r'''        noteDelivery(source, now: now, skip: nil)
        // Claim only the trigger we actually admitted, before the first await.
        // A failed early catch-up must leave the calendar occurrence available.
        if !manual, usesCalendarSchedule, let target = defaults.object(forKey: deadlineKey) as? Date {
            if LiveContainerRefreshPolicy.inScheduledWindow(now, target: target, lead: lead) {
                defaults.set(target, forKey: LiveContainerRefreshPolicy.usedTargetKey)
            } else if onOpen {
                defaults.set(target.addingTimeInterval(-lead), forKey: LiveContainerRefreshPolicy.launchHoldKey)
            }
        }'''

STANDBY_V602_OLD = r'''        if startedByIOS { schedule() }'''
STANDBY_V602_NEW = r'''        if startedByIOS, !usesCalendarSchedule { schedule() }'''

RETRY_V602_OLD = r'''            if defaults.string(forKey: uncertainMutationKey) == nil,
               !requiresExplicitRetry,
               !(error is CancellationError), !LiveContainerRefreshPolicy.isUserActionFailure(nsError),
               let delay = counts ? LiveContainerRefreshPolicy.retryDelay(failureCount: count) : openScreenRetryDelay {
                defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
            } else {
                defaults.removeObject(forKey: nextRetryKey)
                defaults.set(true, forKey: retryExhaustedKey)
            }'''
RETRY_V602_NEW = r'''            if usesCalendarSchedule {
                // The window was already claimed on admission. A failed early catch-up
                // leaves the next calendar occurrence available.
                defaults.removeObject(forKey: nextRetryKey)
            } else {
                if defaults.string(forKey: uncertainMutationKey) == nil,
                   !requiresExplicitRetry,
                   !(error is CancellationError), !LiveContainerRefreshPolicy.isUserActionFailure(nsError),
                   let delay = counts ? LiveContainerRefreshPolicy.retryDelay(failureCount: count) : openScreenRetryDelay {
                    defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
                } else {
                    defaults.removeObject(forKey: nextRetryKey)
                    defaults.set(true, forKey: retryExhaustedKey)
                }
            }'''

EXPIRY_RETRY_V602_OLD = r'''        if sentNothing, let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
            defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
        } else { defaults.set(true, forKey: retryExhaustedKey) }'''
EXPIRY_RETRY_V602_NEW = r'''        if usesCalendarSchedule {
            defaults.removeObject(forKey: nextRetryKey)
        } else if sentNothing, let delay = LiveContainerRefreshPolicy.retryDelay(failureCount: count) {
            defaults.set(Date().addingTimeInterval(delay), forKey: nextRetryKey)
        } else { defaults.set(true, forKey: retryExhaustedKey) }'''

TARGET_V602_OLD = r'''    private static func advanceTarget(now: Date) -> Date {
        let current = defaults.object(forKey: deadlineKey) as? Date
        let satisfied = current != nil && current == defaults.object(forKey: satisfiedDeadlineKey) as? Date
        if let current, !satisfied, !(defaults.bool(forKey: retryExhaustedKey) && current < now) { return current }
        var from = now
        if satisfied, frequency != "interval", let confirmed = defaults.object(forKey: lastSuccessfulKey) as? Date {
            // A refresh shortly before the chosen time counts for that time.
            from = max(now, confirmed.addingTimeInterval(lead))
        }
        let next = nextDate(after: from)
        defaults.set(next, forKey: deadlineKey)
        defaults.removeObject(forKey: satisfiedDeadlineKey)
        if satisfied || current == nil { defaults.set(next, forKey: wantedKey) }
        else if defaults.object(forKey: wantedKey) == nil { defaults.set(current, forKey: wantedKey) }
        // Initial schedule creation must not erase a just-recorded failure/backoff.
        if current != nil {
            defaults.removeObject(forKey: nextRetryKey)
            defaults.set(false, forKey: retryExhaustedKey)
            defaults.set(0, forKey: retryCountKey)
        }
        return next
    }'''
TARGET_V602_NEW = r'''    private static func advanceTarget(now: Date) -> Date {
        if usesCalendarSchedule { return advanceCalendarTarget(now: now) }
        let current = defaults.object(forKey: deadlineKey) as? Date
        let satisfied = current != nil && current == defaults.object(forKey: satisfiedDeadlineKey) as? Date
        if let current, !satisfied, !(defaults.bool(forKey: retryExhaustedKey) && current < now) { return current }
        var from = now
        if satisfied, frequency != "interval", let confirmed = defaults.object(forKey: lastSuccessfulKey) as? Date {
            // A refresh shortly before the chosen time counts for that time.
            from = max(now, confirmed.addingTimeInterval(lead))
        }
        let next = nextDate(after: from)
        defaults.set(next, forKey: deadlineKey)
        defaults.removeObject(forKey: satisfiedDeadlineKey)
        if satisfied || current == nil { defaults.set(next, forKey: wantedKey) }
        else if defaults.object(forKey: wantedKey) == nil { defaults.set(current, forKey: wantedKey) }
        // Initial schedule creation must not erase a just-recorded failure/backoff.
        if current != nil {
            defaults.removeObject(forKey: nextRetryKey)
            defaults.set(false, forKey: retryExhaustedKey)
            defaults.set(0, forKey: retryCountKey)
        }
        return next
    }

    private static var usesCalendarSchedule: Bool { frequency != "interval" }

    private static func windowEnd(_ target: Date) -> Date { target.addingTimeInterval(lead) }

    private static func advanceCalendarTarget(now: Date) -> Date {
        let current = defaults.object(forKey: deadlineKey) as? Date
        if let current, activeRun != nil || defaults.bool(forKey: hostHandoffKey) { return current }
        let allowLate = current.map { $0 <= now } ?? false
        var target = nextDate(after: allowLate ? now.addingTimeInterval(-lead) : now)
        if let current, current == target, defaults.bool(forKey: retryExhaustedKey),
           let lastAttempt = defaults.object(forKey: lastAttemptKey) as? Date,
           LiveContainerRefreshPolicy.inScheduledWindow(lastAttempt, target: target, lead: lead) {
            // Migrate the previous fork scheduler's period marker.
            defaults.set(target, forKey: LiveContainerRefreshPolicy.usedTargetKey)
        }
        let verified = defaults.object(forKey: lastSuccessfulKey) as? Date
        if LiveContainerRefreshPolicy.scheduledTimeIsUsedUp(target,
            usedTarget: defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) as? Date,
            lastSuccess: verified) {
            target = nextDate(after: target)
        }
        // The day-old reminder tracks the oldest unconfirmed occurrence.
        // Repair stale reminders from older installs even if the next target
        // is unchanged. A failed attempt cannot satisfy a reminder.
        if let verified, let wanted = defaults.object(forKey: wantedKey) as? Date {
            let coveredThrough = verified.addingTimeInterval(LiveContainerRefreshPolicy.calendarSuccessCoverage)
            if wanted <= coveredThrough { defaults.set(nextDate(after: coveredThrough), forKey: wantedKey) }
        }
        if current != target {
            defaults.set(target, forKey: deadlineKey)
            defaults.removeObject(forKey: satisfiedDeadlineKey)
            defaults.removeObject(forKey: nextRetryKey)
            defaults.set(false, forKey: retryExhaustedKey)
            defaults.set(0, forKey: retryCountKey)
            if current == nil || defaults.object(forKey: wantedKey) == nil { defaults.set(target, forKey: wantedKey) }
        }
        return target
    }'''

SCHEDULE_V602_OLD = r'''    static func schedule() {
        // V3_SECONDARY_REFRESH_OWNERSHIP_V1
        guard !V3ContainerPlacement.isSecondary else { return }
        guard requireSharedStore() else { return }
        defer { NotificationCenter.default.post(name: planChangedNotification, object: nil) }
        guard defaults.bool(forKey: enabledKey) else {
            if let ids = identifiers {
                BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: ids.processing)
                BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: ids.watchdog)
            }
            cancelDeadlineProtection()
            defaults.set("disabled", forKey: strategyKey)
            return
        }
        let now = Date()
        observeMissedDeadline(now: now)
        let deadline = advanceTarget(now: now)
        let warning = warningDate(now: now)
        if let warning { scheduleDeadlineWarning(warning) } // Pre-scheduled; does not require a future app wake.
        defaults.set(processingRegistered ? "native_without_alarmkit" : "foreground_recovery_only", forKey: strategyKey)
        if let ids = identifiers, var earliest = nextStart(now: now) {
            // During a refresh this request only stands by.
            if activeRun != nil { earliest = max(earliest, now.addingTimeInterval(30 * 60)) }
            let request = BGProcessingTaskRequest(identifier: ids.processing)
            request.requiresNetworkConnectivity = true
            request.requiresExternalPower = false
            request.earliestBeginDate = earliest
            do {
                try BGTaskScheduler.shared.submit(request)
                print("[LIVE_CONTAINER_REFRESH] SCHEDULE_PASS target_deadline=\(deadline.timeIntervalSince1970) earliest_begin=\(earliest.timeIntervalSince1970)")
            } catch {
                defaults.set(Self.backgroundSubmitFailedMessage, forKey: lastErrorKey)
                record(source: "scheduler", result: "bgprocessing_submit_failed", detail: error.localizedDescription)
            }
            // A watchdog is one bounded opportunity, not a repeated polling job.
            if watchdogRegistered, deadline > now {
                let watchdog = BGAppRefreshTaskRequest(identifier: ids.watchdog)
                watchdog.earliestBeginDate = deadline
                do { try BGTaskScheduler.shared.submit(watchdog) }
                catch { record(source: "scheduler", result: "bgapprefresh_submit_failed", detail: error.localizedDescription) }
            }
        }
        if #available(iOS 26.1, *), let warning {
            Task { @MainActor in await LiveContainerAutoRefreshAlarmProvider.scheduleIfAvailable(deadline: warning) }
        }
    }'''
SCHEDULE_V602_NEW = r'''    static func schedule(onSceneExit: Bool = false) {
        queueCheck?.cancel()
        // Submitting an existing identifier replaces it. Reuse a foreground
        // queue check only on this scene exit, never as durable queue evidence.
        let checked = onSceneExit ? checkedPair : nil
        checkedPair = nil
        // V3_SECONDARY_REFRESH_OWNERSHIP_V1
        guard !V3ContainerPlacement.isSecondary else { return }
        guard requireSharedStore() else { return }
        defer { NotificationCenter.default.post(name: planChangedNotification, object: nil) }
        guard defaults.bool(forKey: enabledKey) else {
            if let ids = identifiers {
                BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: ids.processing)
                BGTaskScheduler.shared.cancel(taskRequestWithIdentifier: ids.watchdog)
            }
            cancelDeadlineProtection()
            defaults.set("disabled", forKey: strategyKey)
            return
        }
        let now = Date()
        observeMissedDeadline(now: now, source: onSceneExit ? "scene_exit" : "scheduler")
        if usesCalendarSchedule, activeRun != nil { return }
        let deadline = advanceTarget(now: now)
        let warning = warningDate(now: now)
        if let warning { scheduleDeadlineWarning(warning) } // Pre-scheduled; does not require a future app wake.
        if usesCalendarSchedule {
            let background = processingRegistered || (usesCalendarSchedule && watchdogRegistered)
            defaults.set(background ? "native_without_alarmkit" : "foreground_recovery_only", forKey: strategyKey)
            let earliest = earliestRequest(now: now, deadline: deadline)
            let keepPair = usesCalendarSchedule && checked?.target == deadline && checked?.earliest == earliest &&
                now < deadline.addingTimeInterval(-lead) && automaticPauseReason == nil &&
                UIApplication.shared.backgroundRefreshStatus == .available
            var evidence = windowEvidence(for: deadline)
            if onSceneExit {
                evidence["scene_exit"] = "at=\(stamp(now)) reused_pending_pair=\(keepPair) \(backgroundConditions)"
            }
            if !keepPair {
                let submission = submitRequests(now: now, deadline: deadline, earliest: earliest)
                evidence["submission"] = "at=\(stamp(now)) earliest=\(stamp(earliest)) \(backgroundConditions) \(submission)"
            }
            defaults.set(evidence, forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
            return
        }
        defaults.set(processingRegistered ? "native_without_alarmkit" : "foreground_recovery_only", forKey: strategyKey)
        if let ids = identifiers, var earliest = nextStart(now: now) {
            // During a refresh this request only stands by.
            if activeRun != nil { earliest = max(earliest, now.addingTimeInterval(30 * 60)) }
            let request = BGProcessingTaskRequest(identifier: ids.processing)
            request.requiresNetworkConnectivity = true
            request.requiresExternalPower = false
            request.earliestBeginDate = earliest
            do {
                try BGTaskScheduler.shared.submit(request)
                print("[LIVE_CONTAINER_REFRESH] SCHEDULE_PASS target_deadline=\(deadline.timeIntervalSince1970) earliest_begin=\(earliest.timeIntervalSince1970)")
            } catch {
                defaults.set(Self.backgroundSubmitFailedMessage, forKey: lastErrorKey)
                record(source: "scheduler", result: "bgprocessing_submit_failed", detail: error.localizedDescription)
            }
            // A watchdog is one bounded opportunity, not a repeated polling job.
            if watchdogRegistered, deadline > now {
                let watchdog = BGAppRefreshTaskRequest(identifier: ids.watchdog)
                watchdog.earliestBeginDate = deadline
                do { try BGTaskScheduler.shared.submit(watchdog) }
                catch { record(source: "scheduler", result: "bgapprefresh_submit_failed", detail: error.localizedDescription) }
            }
        }
        // This fork does not schedule AlarmKit deadline alarms.
    }'''

REQUEST_V602 = r'''    private static var automaticPauseReason: String? {
        if defaults.string(forKey: uncertainMutationKey) != nil { return "uncertain_mutation" }
        if !V3RefreshUncertaintyAcknowledgmentPolicy.mayRunAutomatically(
            manualOnlyAfterAcknowledgment: defaults.bool(forKey: manualOnlyAfterUncertaintyKey)) {
            return "manual_refresh_required"
        }
        if defaults.bool(forKey: hostHandoffKey) { return "host_handoff" }
        if defaults.bool(forKey: retryExhaustedKey) && !usesCalendarSchedule { return "retry_exhausted" }
        return nil
    }

    private static var backgroundConditions: String {
        let status = UIApplication.shared.backgroundRefreshStatus
        let access = status == .available ? "available" : (status == .denied ? "denied" : "restricted")
        return "background_refresh=\(access) low_power_mode=\(ProcessInfo.processInfo.isLowPowerModeEnabled)"
    }

    private static func earliestRequest(now: Date, deadline: Date) -> Date {
        LiveContainerRefreshPolicy.earliestUsefulDate(now: now, deadline: deadline, lead: lead,
            eligible: defaults.object(forKey: earliestEligibleKey) as? Date,
            retry: defaults.object(forKey: nextRetryKey) as? Date)
    }

    private static func submitRequests(now: Date, deadline: Date, earliest: Date,
                                       pending: [BGTaskRequest]? = nil) -> String {
        if let reason = automaticPauseReason { return "paused=" + reason }
        guard let ids = identifiers else { return "missing_identifiers" }
        let calendar = usesCalendarSchedule
        // Earliest eligibility (for example six hours after a recent success)
        // may extend past a closing window. A later scheduled grant must
        // still exist even if the phone does not wake again before it.
        var deadline = deadline, earliest = earliest
        if calendar, earliest >= windowEnd(deadline) {
            deadline = nextDate(after: deadline)
            earliest = earliestRequest(now: now, deadline: deadline)
        }
        guard !calendar || earliest < windowEnd(deadline) else { return "not_eligible_before_close" }

        func matchesPending(_ request: BGTaskRequest) -> Bool {
            guard let existing = pending?.first(where: { $0.identifier == request.identifier }),
                  let actual = existing.earliestBeginDate, let expected = request.earliestBeginDate,
                  abs(actual.timeIntervalSince(expected)) < 1 else { return false }
            if let processing = request as? BGProcessingTaskRequest {
                guard let queued = existing as? BGProcessingTaskRequest else { return false }
                return queued.requiresNetworkConnectivity == processing.requiresNetworkConnectivity &&
                    queued.requiresExternalPower == processing.requiresExternalPower
            }
            return existing is BGAppRefreshTaskRequest
        }

        var queued = 0
        func submit(_ request: BGTaskRequest, source: String) -> String {
            if matchesPending(request) {
                queued += 1
                return "pending"
            }
            do {
                try BGTaskScheduler.shared.submit(request)
                queued += 1
                let begin = request.earliestBeginDate ?? earliest
                print("[LIVE_CONTAINER_REFRESH] SCHEDULE_PASS source=\(source) target_deadline=\(deadline.timeIntervalSince1970) earliest_begin=\(begin.timeIntervalSince1970)")
                return pending == nil ? "accepted" : "resubmitted"
            } catch {
                if source == "bgprocessing" { defaults.set(Self.backgroundSubmitFailedMessage, forKey: lastErrorKey) }
                record(source: "scheduler", result: source + "_submit_failed", detail: error.localizedDescription)
                return "rejected:\((error as NSError).code)"
            }
        }

        var processing = "unregistered", refresh = "unregistered"
        if processingRegistered {
            let request = BGProcessingTaskRequest(identifier: ids.processing)
            request.requiresNetworkConnectivity = true
            request.requiresExternalPower = false
            request.earliestBeginDate = earliest
            processing = submit(request, source: "bgprocessing")
        }
        // Either calendar grant can run the refresh, including after the target.
        // The interval watchdog still only resubmits a registered processing task.
        if watchdogRegistered, calendar || (processingRegistered && deadline > now) {
            let watchdog = BGAppRefreshTaskRequest(identifier: ids.watchdog)
            watchdog.earliestBeginDate = calendar ? earliest : deadline
            refresh = submit(watchdog, source: "bgapprefresh")
        }
        if pending != nil, queued == 2 { checkedPair = (deadline, earliest) }
        return "bgprocessing=\(processing) bgapprefresh=\(refresh)"
    }

    private static func pendingSummary(_ requests: [BGTaskRequest]) -> String {
        func begin(_ id: String?) -> String {
            guard let id else { return "unknown_identifier" }
            guard let request = requests.first(where: { $0.identifier == id }) else { return "not_pending" }
            return request.earliestBeginDate.map(stamp) ?? "no_start_delay"
        }
        return "pending_bgprocessing=\(begin(identifiers?.processing)) pending_bgapprefresh=\(begin(identifiers?.watchdog))"
    }

    // Inspect the system queue on a warm foreground return. Never wait for it
    // inside a BG grant or replace a task that may already be launching.
    private static var queueCheck: Task<Void, Never>?
    private static var checkedPair: (target: Date, earliest: Date)?
    private static func checkUpcomingRequests() {
        checkedPair = nil
        guard let target = defaults.object(forKey: deadlineKey) as? Date,
              Date() < target.addingTimeInterval(-lead), identifiers != nil,
              automaticPauseReason == nil else { return }
        queueCheck?.cancel()
        queueCheck = Task { @MainActor in
            let pending = await BGTaskScheduler.shared.pendingTaskRequests()
            let now = Date()
            guard !Task.isCancelled, UIApplication.shared.applicationState == .active,
                  UIApplication.shared.backgroundRefreshStatus == .available,
                  activeRun == nil, defaults.bool(forKey: enabledKey),
                  usesCalendarSchedule, defaults.object(forKey: deadlineKey) as? Date == target,
                  now < target.addingTimeInterval(-lead), automaticPauseReason == nil else { return }
            let result = submitRequests(now: now, deadline: target,
                earliest: earliestRequest(now: now, deadline: target), pending: pending)
            var evidence = windowEvidence(for: target)
            evidence["queue_check"] = "at=\(stamp(now)) \(pendingSummary(pending)) \(result)"
            defaults.set(evidence, forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
        }
    }

    struct ScheduleSnapshot {
        let lastCallback: Date?
        let lastAttempt: Date?
        let backgroundAvailable: Bool
        let details: String
    }

    // These two timestamps also exist on older builds. They are the latest
    // observations, not evidence belonging to any particular history row.
    static func scheduleSnapshot() async -> ScheduleSnapshot {
        let pending = await BGTaskScheduler.shared.pendingTaskRequests()
        let now = Date()
        let target = defaults.object(forKey: deadlineKey) as? Date
        var lines = ["checked_at=\(stamp(now))"]
        if usesCalendarSchedule, let target {
            lines.append(windowTiming(target))
            lines.append(refreshTiming(now: now))
            lines.append("last_scene_exit=\(windowEvidence(for: target)["scene_exit"] ?? "not_recorded")")
        } else {
            lines.append("target=\(target.map(stamp) ?? "not_recorded")")
        }
        lines += [backgroundConditions, pendingSummary(pending)]
        return ScheduleSnapshot(lastCallback: defaults.object(forKey: lastTaskKey) as? Date,
                                lastAttempt: defaults.object(forKey: lastAttemptKey) as? Date,
                                backgroundAvailable: UIApplication.shared.backgroundRefreshStatus == .available,
                                details: lines.joined(separator: "\n"))
    }'''

SUCCESS_V602_OLD = r'''        if let deadline = defaults.object(forKey: deadlineKey) as? Date {
            defaults.set(deadline, forKey: satisfiedDeadlineKey)
        }'''
SUCCESS_V602_NEW = r'''        defaults.removeObject(forKey: LiveContainerRefreshPolicy.launchHoldKey)
        if let deadline = defaults.object(forKey: deadlineKey) as? Date,
           LiveContainerRefreshPolicy.attemptConsumesScheduledTarget(frequency: frequency,
               target: deadline, attempt: Date(), succeeded: true, lead: lead) {
            defaults.set(deadline, forKey: satisfiedDeadlineKey)
        }'''

SCENE_EXIT_V602_OLD = r'''                LiveContainerAutoRefreshScheduler.cancelWaitingStart()
                LiveContainerAutoRefreshScheduler.schedule()'''
SCENE_EXIT_V602_NEW = r'''                LiveContainerAutoRefreshScheduler.cancelWaitingStart()
                LiveContainerAutoRefreshScheduler.schedule(onSceneExit: true)'''

CHANGED_V602_OLD = r'''        defaults.removeObject(forKey: deadlineKey)
        defaults.removeObject(forKey: satisfiedDeadlineKey)
        defaults.removeObject(forKey: wantedKey)'''
CHANGED_V602_NEW = r'''        defaults.removeObject(forKey: deadlineKey)
        defaults.removeObject(forKey: satisfiedDeadlineKey)
        defaults.removeObject(forKey: wantedKey)
        defaults.removeObject(forKey: LiveContainerRefreshPolicy.usedTargetKey)
        defaults.removeObject(forKey: LiveContainerRefreshPolicy.launchHoldKey)
        defaults.removeObject(forKey: LiveContainerRefreshPolicy.windowEvidenceKey)
        defaults.removeObject(forKey: warnedDeadlineKey)
        defaults.removeObject(forKey: nextRetryKey)'''

POSSIBLE_V602_OLD = r'''    static var isPossible: Bool { processingRegistered }'''
POSSIBLE_V602_NEW = r'''    static var isPossible: Bool { processingRegistered || (usesCalendarSchedule && watchdogRegistered) }'''

NEXT_START_V602_OLD = r'''        guard defaults.bool(forKey: retryExhaustedKey) else { return earliest }'''
NEXT_START_V602_NEW = r'''        if usesCalendarSchedule, earliest >= windowEnd(deadline) {
            return earliestRequest(now: now, deadline: nextDate(after: deadline))
        }
        guard defaults.bool(forKey: retryExhaustedKey) else { return earliest }'''

COPY_V602_OLD = r'''        technical += LiveContainerAutoRefreshScheduler.planDiagnostics()'''
COPY_V602_NEW = r'''        // LC_LAUNCH_REFRESH_POLICY_V4: attach evidence for the missed occurrence.
        technical += LiveContainerAutoRefreshScheduler.planDiagnostics()
        if let entry = history.first, entry.values["result"] == "missed_window",
           let window = entry.values["technical"] {
            technical.append(window)
            if let callback = entry.values["post_check_callback"] {
                technical.append("post_check_callback=" + callback)
            }
        }'''

ALARM_CONTROL_OLD = r'''                if #available(iOS 26.1, *) {
                    Button("Ring an alarm when a refresh is missing") {
                        Task { @MainActor in await LiveContainerAutoRefreshAlarmProvider.requestAuthorization() }
                    }
                }'''
ALARM_CONTROL_NEW = r''''''

LEAD_V602_OLD = """        switch frequency {
        case "daily": return day / 2
        case "weekly": return day
        default: return 60 * 60
        }"""

HOST_DETAILS = r'''    // Keep the dates belonging to this run. The installed-app snapshot
    // can be rebuilt from the embedded profile on the next service launch.
    private static func hostProfileDetails(_ manifest: [String: Any]?, runID: String) -> String? {
        guard let manifest, CombinedVerification.hasCompleteTerminalResults(manifest, runID: runID),
              let results = manifest["results"] as? [[String: Any]],
              let host = results.first(where: { $0["bundle_id"] as? String == V3HostProfileRenewalProof.originalHostID }),
              host["success"] as? Bool == true else { return nil }
        func date(_ value: Any?) -> String {
            guard let date = value as? Date, date > .distantPast, date < .distantFuture else { return "not_recorded" }
            return stamp(date)
        }
        if V3HostProfileRenewalProof.matches(manifest, entry: host, runID: runID),
           let proof = manifest["host_profile_verification"] as? [String: Any] {
            return "host_source=installed_bundle host_previous_expiration=\(date(proof["previous_expiration"]))" +
                " host_expiration=\(date(proof["observed_expiration"]))"
        }
        let reported = V3RefreshProfileEvidence(host["verification"])
        let checked = V3RefreshEvidencePolicy.profileEvidence(for: host, in: manifest)
        let readback = V3HostMainProfileReadback(manifest, entry: host)
        return "host_source=profile_store profile_store=\(reported?.profileStore ?? "unknown")" +
            " aggregate_renewal=\(reported?.renewal ?? "unknown") host_renewal=\(checked?.renewal ?? "unknown")" +
            "\nhost_previous_recorded_expiration=\(date(host["previous_expiration_date"]))" +
            " host_refreshed=\(date(host["refreshed_date"])) host_expiration=\(date(host["expiration_date"]))" +
            "\nhost_previous_device_expiration=\(date(readback?.previous))" +
            " host_device_expiration=\(date(readback?.expiration))"
    }'''

APP_V602_EDITS = (
    ('V3RefreshProfileEvidence($0["verification"])?.isRenewed == true',
     'V3RefreshEvidencePolicy.profileEvidence(for: $0, in: manifest)?.isRenewed == true', 2),
    ("    private static func runLedger() -> [String: [String: Any]] {",
     HOST_DETAILS + "\n\n    private static func runLedger() -> [String: [String: Any]] {", 1),
    ('"verified" : renewalOutcome.rawValue, detail: terminalDetail)',
     '"verified" : renewalOutcome.rawValue, detail: terminalDetail,\n'
     '               technical: hostProfileDetails(manifest, runID: runID))', 1),
    ('record(source: source, result: evidenceOutcome?.rawValue ?? result, detail: safeMessage)',
     'record(source: source, result: evidenceOutcome?.rawValue ?? result, detail: safeMessage,\n'
     '               technical: hostProfileDetails(currentManifest, runID: runID))', 1),
    ('        runRecord["manifest"] = manifest\n        runRecord["state"] = "verifying"\n        runRecord["terminal_intent"] = "verified"',
     '        runRecord["manifest"] = manifest\n'
     '        if let baseline = defaults.dictionary(forKey: hostBaselineKey),\n'
     '           baseline["run_id"] as? String == runID,\n'
     '           let expiration = baseline["expiration"] as? Date {\n'
     '            runRecord["host_embedded_expiration"] = expiration\n'
     '        }\n'
     '        runRecord["state"] = "verifying"\n        runRecord["terminal_intent"] = "verified"', 1),
    ('        runRecord["terminal_intent"] = "verified"\n        runRecord["updated_at"] = Date().timeIntervalSince1970\n        saveRunRecord(runRecord, runID: runID)',
     '''        runRecord["terminal_intent"] = "verified"
        runRecord["updated_at"] = Date().timeIntervalSince1970
        saveRunRecord(runRecord, runID: runID)
        // Persist validity before relinquishing ownership. A background finish
        // need not wait for the UI, and a later run cannot erase this evidence.
        if let retained = V3RetainedHostProfileExpiry.record(manifest, runID: runID,
                embeddedExpiration: runRecord["host_embedded_expiration"] as? Date,
                installedBinding: V3HostMainProfileReadback.installedBinding(bundle: hostBundle)) {
            defaults.set(retained, forKey: V3RetainedHostProfileExpiry.key)
        } else if (manifest["expected_ids"] as? [String])?.contains(V3HostProfileRenewalProof.originalHostID) == true {
            defaults.removeObject(forKey: V3RetainedHostProfileExpiry.key)
        }''', 1),
    ('        let currentManifest = (runRecord["manifest"] as? [String: Any]) ?? defaults.dictionary(forKey: verificationKey)',
     '''        let currentManifest = (runRecord["manifest"] as? [String: Any]) ?? defaults.dictionary(forKey: verificationKey)
        // A classified pre-mutation failure remains conclusive even when it
        // arrives through the refresh bridge and has no terminal manifest.
        let preMutationFailure = V3RefreshEvidencePolicy.isPreMutationFailure(stage: structured.stage.rawValue,
            sourceStep: structured.sourceStep?.rawValue)
        let noMutation = currentManifest.map { manifest in
            CombinedVerification.hasCompleteTerminalResults(manifest, runID: runID) &&
                (manifest["results"] as? [[String: Any]])?.allSatisfy { entry in
                    if let evidence = V3RefreshProfileEvidence(entry["verification"]) {
                        return !evidence.mutationDispatched
                    }
                    guard entry["success"] as? Bool == false,
                          let wire = entry["failure"] as? [String: Any],
                          let failure = CombinedFailure.decode(wire, expectedID: runID),
                          failure.operation == "refresh" else { return false }
                    return V3RefreshEvidencePolicy.isPreMutationFailure(stage: failure.stage.rawValue,
                        sourceStep: failure.sourceStep?.rawValue)
                } == true
        } ?? false
        if !preMutationFailure && !noMutation { defaults.removeObject(forKey: V3RetainedHostProfileExpiry.key) }''', 1),
    (LEAD_V602_OLD, "        return 60 * 60", 1),
    (POLICY_OLD, POLICY_NEW, 1),
    ("enum LiveContainerVPNRefreshRecoveryPolicy {", HEARTBEAT_RETRY_POLICY + "\n\nenum LiveContainerVPNRefreshRecoveryPolicy {", 1),
    (VPN_RECOVERY_OLD, VPN_RECOVERY_NEW, 1),
    (OWNED_PROBE_OLD, OWNED_PROBE_NEW, 1),
    ("    static func recoverAfterLaunchOrResume() {",
     "    static func recoverAfterLaunchOrResume(sceneActivation: Bool = false) {", 1),
    ("                LiveContainerAutoRefreshScheduler.recoverAfterLaunchOrResume()",
     "                LiveContainerAutoRefreshScheduler.recoverAfterLaunchOrResume(sceneActivation: true)", 1),
    ("        observeMissedDeadline(now: Date())",
     '        observeMissedDeadline(now: Date(), source: sceneActivation ? "scene_activation" : "launch")', 1),
    (SCREEN_ACTIVE_OLD, SCREEN_ACTIVE_NEW, 1),
    (OPEN_DUE_OLD, OPEN_DUE_NEW, 1),
    (COMPACT_V602_OLD, COMPACT_V602_NEW, 1),
    (MISSED_V602_OLD, MISSED_V602_NEW, 1),
    (HISTORY_V602_OLD, HISTORY_V602_NEW, 1),
    callback_edits("bgprocessing"),
    callback_edits("bgapprefresh"),
    ("    private static func handle(_ task: BGTask, source: String) {",
     "    private static func handle(_ task: BGTask, source: String, receivedAt: Date = Date()) {", 1),
    (HANDLE_V602_OLD, HANDLE_V602_NEW, 1),
    ("        func alreadyRunning() async {",
     '        func alreadyRunning() async {\n            noteDelivery(source, now: now, skip: "coalesced")', 1),
    (DELIVERY_V602_OLD, DELIVERY_V602_NEW, 1),
    (ADMISSION_V602_OLD, ADMISSION_V602_NEW, 1),
    (CLAIM_V602_OLD, CLAIM_V602_NEW, 1),
    (STANDBY_V602_OLD, STANDBY_V602_NEW, 1),
    (RETRY_V602_OLD, RETRY_V602_NEW, 1),
    (EXPIRY_RETRY_V602_OLD, EXPIRY_RETRY_V602_NEW, 1),
    (TARGET_V602_OLD, TARGET_V602_NEW, 1),
    (SCHEDULE_V602_OLD, SCHEDULE_V602_NEW + "\n\n" + REQUEST_V602, 1),
    (SUCCESS_V602_OLD, SUCCESS_V602_NEW, 1),
    (SCENE_EXIT_V602_OLD, SCENE_EXIT_V602_NEW, 1),
    (CHANGED_V602_OLD, CHANGED_V602_NEW, 1),
    (POSSIBLE_V602_OLD, POSSIBLE_V602_NEW, 1),
    (NEXT_START_V602_OLD, NEXT_START_V602_NEW, 1),
    ("        defaults.removeObject(forKey: currentRunFailureKey)",
     '        defaults.removeObject(forKey: "liveContainerAutoRefreshReceivedRunID")\n        defaults.removeObject(forKey: currentRunFailureKey)', 1),
)

VIEW_V602_EDITS = (
    (COPY_V602_OLD, COPY_V602_NEW, 1),
    (CAPTION_OLD, CAPTION_NEW, 1),
    (ALARM_CONTROL_OLD, ALARM_CONTROL_NEW, 1),
    VIEW_EDITS[-1],
)

APP_PATH = Path("LiveContainerSwiftUI/App/AppDelegate.swift")
VIEW_PATH = Path("LiveContainerSwiftUI/Views/Settings/LCEmbeddedSideStoreRefreshView.swift")
SUPPORT_PATH = Path("SideStoreSupport/SideStore.swift")
CLIENT_PATH = Path("SideStoreSupport/XPCClient.m")
CLIENT_EDITS = (
    ("void installSideStoreHooks(void);",
     "void installSideStoreHooks(void);\n// " + MARKER + "\n" + HOST_PROFILE_OBSERVER, 1),
    ("        [service refreshForHost:runID admissionID:dispatchAdmissionID progress:^(double value) {",
     "        id hostProfileReadback = LCBeginHostProfileReadback(runID);\n"
     "        [service refreshForHost:runID admissionID:dispatchAdmissionID progress:^(double value) {", 1),
    ("            [server finishHostRefresh:error runID:runID admissionID:dispatchAdmissionID verification:verification];",
     "            NSData *observedVerification = LCFinishHostProfileReadback(hostProfileReadback, verification);\n"
     "            [server finishHostRefresh:error runID:runID admissionID:dispatchAdmissionID verification:observedVerification];", 1),
)
PATCHES = {APP_PATH: APP_V602_EDITS, VIEW_PATH: VIEW_V602_EDITS, SUPPORT_PATH: SUPPORT_EDITS, CLIENT_PATH: CLIENT_EDITS}


def patch_repository(target_dir: Path) -> bool:
    sources = {path: (target_dir / path).read_text(encoding="utf-8") for path in PATCHES}
    if (all(MARKER in text for text in sources.values())
            and HANDLE_V602_NEW in sources[APP_PATH] and COPY_V602_NEW in sources[VIEW_PATH]
            and HOST_EVIDENCE in sources[SUPPORT_PATH] and HOST_DETAILS in sources[APP_PATH]
            and HOST_PROFILE_TYPES in sources[SUPPORT_PATH] and HOST_PROFILE_OBSERVER in sources[CLIENT_PATH]
            and HOST_SERVICE_READBACK in sources[SUPPORT_PATH]
            and 'V3RetainedHostProfileExpiry.record(manifest, runID: runID,' in sources[APP_PATH]
            and 'LCFinishHostProfileReadback(hostProfileReadback, verification)' in sources[CLIENT_PATH]
            and 'runRecord["host_embedded_expiration"] = expiration' in sources[APP_PATH]
            and 'V3RefreshEvidencePolicy.profileEvidence(for: $0, in: manifest)' in sources[APP_PATH]
            and all(callback_edits(source)[1] in sources[APP_PATH] for source in ("bgprocessing", "bgapprefresh"))):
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
