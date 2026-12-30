@MainActor enum V3SharedRefreshStore {
    static let suite = "lc.recovery.test." + UUID().uuidString
    static let defaults = UserDefaults(suiteName: suite)!
}
@MainActor enum V3SharedAppGroup {
    static func sharedUserDefaults() -> UserDefaults? { V3SharedRefreshStore.defaults }
}
@MainActor enum LiveContainerAutoRefreshScheduler {
    struct Ticket { let runID: String }
    static var marker: String?
    static var acknowledged = [String]()
    static var schedules = 0
    static func schedule() { schedules += 1 }
    static func uncertaintyTicket() -> Ticket? { marker.map { Ticket(runID: $0) } }
    static func acknowledgeUncertaintyAfterUserDeviceCheck(_ ticket: Ticket) -> Bool {
        guard marker == ticket.runID else { return false }
        acknowledged.append(ticket.runID)
        return true
    }
}
@MainActor final class V3ServiceBridge {
    static let shared = V3ServiceBridge()
    static func strictBool(_ raw: Any?) -> Bool? {
        guard let raw = raw as? NSNumber, CFGetTypeID(raw) == CFBooleanGetTypeID() else { return nil }
        return raw.boolValue
    }
    var reply = [String: Any]()
    var during: (() -> Void)?
    var retired = [String]()
    var requests = 0
    var hold = false
    func setHostRecoveryHold(_ value: Bool) { hold = value }
    func retireReconciledRefreshService(runID: String) { retired.append(runID) }
    func request(operation: String, target: String, payload: [String: Bool]) async throws -> [String: Any] {
        precondition(operation == "refreshAdmissionReconcile" && payload == ["userConfirmed": true])
        requests += 1
        during?()
        return reply
    }
}
@MainActor final class Status {
    var unresolvedOperationRecovery: String?, unresolvedRefreshRecoveryRunID: String?, unresolvedDirectRecovery: String?
    var unresolvedRecoveryJournalUnreadable = false
    var notice: String?, error: String?
    func reload() {}
    /*ownership*/
    /*confirm*/
    func apply(_ snapshot: [String: Any]) {
        let recoveryHold = V3ServiceBridge.strictBool(snapshot["recoveryHold"]) == true
        /*cleanup*/
    }
}
@main struct RecoveryTests {
    @MainActor static func main() async {
        typealias Scheduler = LiveContainerAutoRefreshScheduler
        let old = UUID().uuidString, new = UUID().uuidString
        let status = Status(), bridge = V3ServiceBridge.shared
        let defaults = V3SharedRefreshStore.defaults
        defer { defaults.removePersistentDomain(forName: V3SharedRefreshStore.suite) }
        let key = "liveContainerAutoRefreshUncertainMutationRunID"
        let active = "liveContainerAutoRefreshActiveRunID"
        let verification = "liveContainerAutoRefreshVerification"
        let idle: [String: Any] = ["busy": false, "activeMutation": false, "recoveryHold": false]
        var manifest: [String: Any] = ["run_id": old, "version": 2, "schema": "LiveContainerRefreshManifestV2",
            "requested_ids": ["demo"], "expected_ids": ["demo"], "skipped_ids": [],
            "results": [["bundle_id": "demo", "success": true, "verification": ["version": 1,
                "mutationDispatched": true, "installAcknowledged": true, "profileStore": "matched",
                "certificate": "valid", "renewal": "extended"] as [String: Any]] as [String: Any]]]
        defaults.set(old, forKey: key)
        status.apply(idle)
        precondition(defaults.string(forKey: key) == old)
        defaults.set(manifest, forKey: verification)
        for field in idle.keys {
            var snapshot = idle
            for value: Any? in [true, nil, 0] {
                snapshot[field] = value
                status.apply(snapshot)
                precondition(defaults.string(forKey: key) == old)
            }
        }
        defaults.set(new, forKey: active)
        status.apply(idle)
        defaults.removeObject(forKey: active)
        defaults.set(["run_id": new], forKey: V3DirectRefreshRunClaimPolicy.defaultsKey)
        status.apply(idle)
        defaults.removeObject(forKey: V3DirectRefreshRunClaimPolicy.defaultsKey)
        status.unresolvedRecoveryJournalUnreadable = true
        status.apply(idle)
        status.unresolvedRecoveryJournalUnreadable = false
        precondition(defaults.string(forKey: key) == old && bridge.hold)
        defaults.set(new, forKey: key)
        status.apply(idle)
        precondition(defaults.string(forKey: key) == new)
        defaults.set(old, forKey: key)
        for handoff: Any in [true, 1, "invalid"] {
            manifest["host_handoff"] = handoff
            defaults.set(manifest, forKey: verification)
            status.apply(idle)
            precondition(defaults.string(forKey: key) == old)
        }
        manifest.removeValue(forKey: "host_handoff")
        var bad = manifest
        bad["results"] = [["bundle_id": "demo", "success": true] as [String: Any]]
        defaults.set(bad, forKey: verification)
        status.apply(idle)
        precondition(defaults.string(forKey: key) == old && Scheduler.schedules == 0)
        defaults.set(manifest, forKey: verification)
        status.apply(idle)
        precondition(defaults.string(forKey: key) == nil && Scheduler.schedules == 1 && bridge.requests == 0)

        bridge.reply = ["runID": old, "released": true, "reconciled": true]
        Scheduler.marker = old
        status.unresolvedRefreshRecoveryRunID = old
        bridge.during = { status.unresolvedRefreshRecoveryRunID = new }
        status.reconcileLostRefreshAfterDeviceCheck()
        while bridge.requests < 1 { await Task.yield() }
        precondition(bridge.retired.isEmpty && Scheduler.acknowledged.isEmpty && status.unresolvedRefreshRecoveryRunID == new)
        status.unresolvedRefreshRecoveryRunID = old
        bridge.during = nil
        bridge.reply["released"] = false
        status.reconcileLostRefreshAfterDeviceCheck()
        while bridge.requests < 2 { await Task.yield() }
        precondition(bridge.retired.isEmpty && Scheduler.acknowledged.isEmpty && status.unresolvedRefreshRecoveryRunID == old)
        bridge.reply["released"] = true
        bridge.during = { Scheduler.marker = new }
        status.reconcileLostRefreshAfterDeviceCheck()
        while bridge.requests < 3 { await Task.yield() }
        precondition(bridge.retired == [old] && Scheduler.acknowledged.isEmpty && Scheduler.marker == new)
        Scheduler.marker = old
        status.unresolvedRefreshRecoveryRunID = old
        bridge.during = nil
        status.reconcileLostRefreshAfterDeviceCheck()
        while bridge.requests < 4 { await Task.yield() }
        precondition(Scheduler.acknowledged == [old] && status.unresolvedRefreshRecoveryRunID == nil)
        print("RECOVERY_PASS")
    }
}
