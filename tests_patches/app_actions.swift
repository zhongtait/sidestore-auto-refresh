import Combine

@MainActor enum V3VPNApp {
    static var isInstalled = true
    static var isConnected = true
}

@MainActor enum V3ScreenAwake {
    static func hold() {}
    static func release() {}
}

enum V3SharedRefreshStore {
    static let name = "test.apps." + UUID().uuidString
    static let defaults = UserDefaults(suiteName: name)!
}

@MainActor
final class V3SideStoreStatusStore {
    struct Install { var hasActiveAttempt = false }
    var installAttempt = Install()
    var loading = false, connected = true, pairing = "Pairing file available"
    var presentation: String?
    var unresolvedOperationRecovery: String?, unresolvedRefreshRecoveryRunID: String?, unresolvedDirectRecovery: String?
    var unresolvedRecoveryJournalUnreadable = false
    var installedApps: [V3SideStoreApp] = []
    var selected: [String] = []
    func perform(_ operation: String, target: String, title: String) {
        precondition(operation == "refreshApp")
        selected.append(target)
        presentation = target
    }
}

@main
struct AppActions {
    static func checkSignInHelp() {
        var failure: [String: Any] = ["stage": "authentication", "code": "failed", "kind": "unknown",
            "sourceStep": "appleAuthentication", "signingContext": ["typed_error": "sideSignServerReportedError",
                "server_code": "unknown", "http_status": "200"]]
        func hint(_ locale: String = "zh-Hans") -> String? {
            LCAnisetteClientConfigCopy.signInHelp(failure, locale: Locale(identifier: locale))
        }
        precondition(V3AuthFailureDiagnosticsPolicy.diagnosticCode(for: failure) == "SS-AUTH-C11-S03-T01-A00")
        precondition(hint()?.contains("无法判断密码") == true)
        precondition(hint("zh-Hant")?.contains("技術詳細資訊") == true)
        precondition(hint("en")?.contains("server_code") == true)
        for (key, value) in [("kind", "invalidCredentials"), ("kind", "networkFailure"), ("kind", "rateLimited"),
                             ("sourceStep", "anisetteFetch"), ("code", "timeout"), ("stage", "provisioning")] {
            let original = failure[key]
            failure[key] = value
            precondition(hint() == nil)
            failure[key] = nil
            if key != "kind" { precondition(hint() == nil) }
            failure[key] = original
        }
        failure["message"] = "SS-AUTH-C11-S03-T01-A00 -29004"
        failure["signingContext"] = ["typed_error": "sideSignServerReportedError", "server_code": "invalid"]
        precondition(hint() == nil)
        failure["signingContext"] = ["typed_error": "sideSignServerReportedError", "server_code": "-29004"]
        precondition(hint()?.contains("-29004") == true)
        precondition(hint()?.contains("server_code") == false)
    }

    static func checkCertificatePortalGuidance() {
        func hint(operation: String = "command", request: String? = "certPortalList", http: String = "401",
                  step: CombinedFailure.SourceStep = .fetchCertificate,
                  cause: CombinedFailure.SafeCause = .developerPortalRejectedRequest) -> Bool {
            let id = UUID().uuidString
            var failure = CombinedFailure(operation: operation, stage: .signing, code: .failed, id: id,
                safeCause: cause, sourceStep: step,
                signingContext: ["typed_error": "sideSignServerReportedError", "http_status": http])
            if let request { failure.annotatingRequest(requestedOperation: request, requestID: id) }
            return LCCertificatePresentation.portalNeedsSignIn(failure)
        }
        precondition(hint())
        // The wire error normalizes the operation to command. Only the
        // correlated host context establishes which command was requested.
        precondition(hint(operation: "certPortalList"))
        precondition(!hint(operation: "certPortalList", request: nil))
        precondition(!hint(request: nil) && !hint(request: "certPortalListExtra"))
        precondition(!hint(request: "certCreate") && !hint(request: "certRevoke"))
        precondition(!hint(http: "403") && !hint(http: "unavailable"))
        precondition(!hint(step: .certificateValidation) && !hint(cause: .unknownSigningCause))
        precondition(!hint(operation: "refresh", request: nil, http: "unavailable",
                           step: .certificateValidation, cause: .unknownSigningCause))
    }

    @MainActor static func main() async {
        checkSignInHelp()
        checkCertificatePortalGuidance()
        let now = Date()
        func app(_ name: String, _ hours: Double, host: Bool = false, active: Bool = true) -> V3SideStoreApp {
            V3SideStoreApp(["identifier": name, "bundleID": "org.example." + name,
                "name": name, "version": "1", "isActive": active, "hasUpdate": false, "isHost": host,
                "expirationDate": now.addingTimeInterval(hours * 3600)])!
        }
        let host = app("Host", 168, host: true), other = app("Music", 6), inactive = app("Off", 1, active: false)
        let apps = [host, other, inactive]
        let search = SearchContext()
        search.query = "other"
        search.debouncedQuery = "other"
        search.open(.guests)
        precondition(search.scope == .guests && search.debouncedQuery.isEmpty && search.query.isEmpty)
        let first = search.routeID
        search.open(.sideloaded)
        precondition(search.scope == .sideloaded && search.routeID != first)
        for (query, count) in [("", 3), ("MuSiC", 1), ("EXAMPLE.HOST", 1), ("other", 0)] {
            precondition(apps.filter { LCAppScope.matches(query, name: $0.name, bundleID: $0.bundleID) }.count == count)
        }
        precondition(LCAppRefreshTarget.resolve(host, in: apps, stale: false, confirmed: false) == .confirmAll)
        precondition(LCAppRefreshTarget.resolve(host, in: apps, stale: false, confirmed: true) == .all)
        precondition(LCAppRefreshTarget.resolve(host, in: [host, inactive], stale: false, confirmed: false) == .all)
        precondition(LCAppRefreshTarget.resolve(host, in: [host], stale: true, confirmed: false) == .confirmAll)
        precondition(LCAppRefreshTarget.resolve(other, in: apps, stale: false, confirmed: false) == .selected("Music"))
        precondition(LCAppRefreshTarget.resolve(other, in: [host], stale: false, confirmed: true) == nil)
        precondition(LCAppRefreshTarget.resolve(other, in: [app("Music", 1, host: true)], stale: false, confirmed: false) == nil)
        precondition(LCAppRefreshTarget.resolve(host, in: [app("Host", 1, host: true, active: false)], stale: false, confirmed: true) == nil)
        precondition(LCAppRefreshTarget.resolve(inactive, in: apps, stale: false, confirmed: false) == nil)
        precondition(LCAppValidity(host, now: now, stale: true) == .unknown)
        precondition(LCAppValidity(inactive, now: now, stale: false) == .inactive)
        precondition(LCAppValidity(app("Old", 0), now: now, stale: false) == .expired)
        precondition(LCAppValidity(app("Soon", 48), now: now, stale: false).urgent)
        precondition(!LCAppValidity(app("Later", 49), now: now, stale: false).urgent)
        for language in V3AppLanguage.allCases {
            precondition(LCAppValidity(host, now: now, stale: false).title(language).contains("7"))
            precondition(LCAppValidity(other, now: now, stale: false).title(language).contains("6"))
            precondition(!LCAppValidity.remaining(1).title(language).isEmpty)
            precondition(LCAppValidity.remaining(1).title(language) != LCAppValidity.remaining(60).title(language))
        }

        let status = V3SideStoreStatusStore(), refresh = LCManualRefresh()
        precondition(refresh.showsBatchAction(running: false, uncertain: false, blocked: false))
        precondition(!refresh.showsBatchAction(running: false, uncertain: false, blocked: true))
        let store = V3SharedRefreshStore.defaults
        defer { store.removePersistentDomain(forName: V3SharedRefreshStore.name) }
        status.installedApps = apps
        var requests = [[String: String]]()
        let subscription = NotificationCenter.default.publisher(for: Notification.Name("LiveContainerAutoRefreshRunNow"))
            .sink { requests.append($0.userInfo as! [String: String]) }
        defer { subscription.cancel() }
        func tapBoth() {
            refresh.startSelected("Music", status: status)
            refresh.start(status: status, origin: "home")
        }
        for key in ["ActiveRunID", "HealthState", "UncertainMutationRunID"] {
            let fullKey = "liveContainerAutoRefresh" + key
            store.set(key == "HealthState" ? "REFRESH_IN_PROGRESS" : UUID().uuidString, forKey: fullKey)
            tapBoth()
            store.removeObject(forKey: fullKey)
        }
        status.loading = true
        tapBoth()
        status.loading = false
        status.unresolvedDirectRecovery = "hold"
        tapBoth()
        status.unresolvedDirectRecovery = nil
        for id in ["Host", "Off", "", "removed"] { refresh.startSelected(id, status: status) }
        status.pairing = "Pairing file required"
        tapBoth()
        status.pairing = "Pairing file invalid"
        tapBoth()
        precondition(status.selected.isEmpty && requests.isEmpty)
        status.connected = false // A disconnected, cached pairing string is not a prohibition.
        tapBoth()
        refresh.startSelected("Music", status: status)
        precondition(status.selected == ["Music"] && requests.isEmpty)
        status.presentation = nil
        refresh.start(status: status, origin: "refreshManager")
        tapBoth()
        precondition(requests.count == 1 && requests[0]["origin"] == "refreshManager")
        precondition(status.selected == ["Music"] && refresh.isBusy)
        let id = requests[0]["requestID"]!, run = UUID().uuidString
        precondition(UUID(uuidString: id) != nil && refresh.attempt.requestID == id)
        let record = ["request_id": id, "run_id": run, "state": "completed"]
        store.set([run: record], forKey: "liveContainerAutoRefreshRunLedger")
        for _ in 0..<40 where !refresh.isTerminal { try? await Task.sleep(nanoseconds: 50_000_000) }
        precondition(refresh.attempt.phase == .failed && !refresh.canRetry, "An unverified completion is not a success or a safe retry")
        precondition(!refresh.showsBatchAction(running: false, uncertain: false, blocked: false))
        precondition(refresh.showsBatchAction(running: false, uncertain: true, blocked: false))
        precondition(!refresh.showsVerifiedSuccess)
        refresh.acknowledge()

        status.connected = true
        status.pairing = "Unknown"
        refresh.start(status: status, origin: "home")
        precondition(requests.count == 2 && refresh.isBusy)
        let verifiedID = UUID().uuidString
        let summary: [String: Any] = [
            "version": 2, "schema": "LiveContainerRefreshManifestSummaryV2", "verified": true,
            "run_id": verifiedID, "evidence_version": 1, "renewal_outcome": "renewed",
            "expected_count": 1, "result_count": 1, "failed_count": 0, "renewed_count": 1,
            "acknowledged_count": 1, "skipped_count": 1, "requested_count": 2
        ]
        let verified: [String: Any] = ["request_id": requests[1]["requestID"]!, "run_id": verifiedID,
            "state": "completed", "terminal_intent": "verified", "manifest_run_id": verifiedID,
            "health": "REFRESH_SUCCEEDED", "manifest_summary": summary]
        store.set([run: record, verifiedID: verified], forKey: "liveContainerAutoRefreshRunLedger")
        for _ in 0..<40 where !refresh.isTerminal { try? await Task.sleep(nanoseconds: 50_000_000) }
        precondition(refresh.attempt.phase == .completed && refresh.skipped == 1, "Do not report a full success when a running app was skipped")
        precondition(!refresh.showsVerifiedSuccess)
        tapBoth()
        precondition(requests.count == 2 && status.selected == ["Music"])

        // A verified host refresh can have an empty name in the sanitized ledger.
        // Observe the actual scheduler records, including a retry after a failure.
        func complete(_ owner: LCManualRefresh, renewal: String = "extended", skipped: Int = 0,
                      name: String = "") async {
            owner.start(status: status, origin: "home")
            precondition(owner.isBusy && !owner.showsVerifiedSuccess)
            let runID = UUID().uuidString
            var facts = summary
            facts["run_id"] = runID
            facts["skipped_count"] = skipped
            facts["skipped_ids"] = [String]() // Bounded IDs can be absent even when a skip is reported.
            facts["requested_count"] = 1 + skipped
            facts["target_presentation"] = [["target": 1, "bundleID": host.bundleID,
                "operation": "completed", "name": name, "expiration": "2027-01-06T15:58:22Z",
                "previousExpiration": "2027-01-06T14:45:28Z"] as [String: Any]]
            facts["target_diagnostics"] = [["target": 1, "renewal": renewal, "certificate": "valid",
                "acknowledged": "yes", "dispatched": "yes"] as [String: Any]]
            var done = verified
            done["request_id"] = owner.attempt.requestID
            done["run_id"] = runID
            done["manifest_run_id"] = runID
            done["manifest_summary"] = facts
            store.set([runID: done], forKey: "liveContainerAutoRefreshRunLedger")
            for _ in 0..<40 where !owner.isTerminal { try? await Task.sleep(nanoseconds: 50_000_000) }
            precondition(owner.attempt.phase == .completed && owner.attempt.runID == runID)
        }
        let partial = LCManualRefresh()
        await complete(partial, skipped: 1, name: "Original name")
        precondition(partial.attempt.counts?.isFullyVerified == true && partial.skipped == 1 && !partial.showsVerifiedSuccess,
                     "Skipped apps may be absent from the bounded target rows")
        precondition(partial.resultDetails()?.verified == false && partial.resultDetails()?.skipped == 1)
        precondition(partial.attempt.targets[0].displayName(in: apps) == "Original name")
        let inconsistent = LCManualRefresh()
        await complete(inconsistent, renewal: "unchanged")
        precondition(!inconsistent.showsVerifiedSuccess && inconsistent.resultDetails()?.verified == false)

        // An old timer cannot dismiss a later verified request in the same presenter.
        let replaced = LCManualRefresh()
        await complete(replaced)
        let oldRequest = replaced.attempt.requestID
        replaced.acknowledge()
        let success = LCManualRefresh()
        let started = Date()
        await complete(success)
        precondition(success.showsVerifiedSuccess && success.attempt.counts?.isFullyVerified == true)
        precondition(!success.showsBatchAction(running: false, uncertain: false, blocked: false))
        precondition(success.showsBatchAction(running: true, uncertain: false, blocked: false))
        let snapshot = success.resultDetails()!
        precondition(snapshot.verified && snapshot.skipped == 0 && snapshot.counts == success.attempt.counts)
        precondition(snapshot.id == success.attempt.requestID && snapshot.targets == success.attempt.targets)
        let result = success.attempt.targets[0], diagnostics = success.diagnostics
        precondition(result.name.isEmpty && result.displayName(in: apps) == host.name)
        precondition(result.displayName(in: [other]).isEmpty && result.displayName(in: [host, host]).isEmpty)
        precondition(diagnostics.contains("counts=1 of 1 verified") && diagnostics.contains("name= outcome=verified"))
        precondition(result.expiration == "2027-01-06T15:58:22Z" && result.previousExpiration == "2027-01-06T14:45:28Z")

        try? await Task.sleep(nanoseconds: 1_000_000_000)
        await complete(replaced)
        precondition(replaced.attempt.requestID != oldRequest)
        let posted = requests.count
        for _ in 0..<120 where success.isTerminal { try? await Task.sleep(nanoseconds: 50_000_000) }
        precondition(success.attempt.phase == .idle && success.diagnostics.isEmpty && !success.showsVerifiedSuccess)
        precondition(success.showsBatchAction(running: false, uncertain: false, blocked: false))
        precondition(Date().timeIntervalSince(started) >= 2.5, "The verified result must be readable before it closes")
        precondition(success.resultDetails() == nil && snapshot.targets == [result])
        precondition(snapshot.diagnostics.hasSuffix(diagnostics) && snapshot.diagnostics.contains("builder_commit="))
        precondition(partial.isTerminal && inconsistent.isTerminal && refresh.isTerminal)
        precondition(replaced.showsVerifiedSuccess, "An earlier timer cleared the new result")
        replaced.acknowledge()
        precondition(requests.count == posted, "Dismissing a result must not start another request")
        success.start(status: status, origin: "home")
        precondition(requests.count == posted + 1 && success.isBusy, "The next manual refresh must be available")
        success.acknowledge()

        var reply: [String: Any] = ["state": "completed"]
        precondition(LCSelectedRefresh.outcome(reply, settled: true, uncertain: false) == .unconfirmed)
        let legacy = LCSelectedRefresh.profileOperation("refreshApp", reply: reply)
        precondition(!V3DirectProfileVerificationPolicy.requiresDeviceCheck(reply, operation: legacy))
        var evidence: [String: Any] = ["version": 1, "mutationDispatched": true, "installAcknowledged": true,
                                      "profileStore": "matched", "renewal": "extended", "certificate": "valid"]
        reply["verification"] = evidence
        precondition(LCSelectedRefresh.outcome(reply, settled: nil, uncertain: false) == .unconfirmed)
        precondition(LCSelectedRefresh.outcome(reply, settled: true, uncertain: true) == .unconfirmed)
        precondition(LCSelectedRefresh.outcome(reply, settled: true, uncertain: false) == .renewed)
        evidence["renewal"] = "unchanged"
        reply["verification"] = evidence
        precondition(LCSelectedRefresh.outcome(reply, settled: true, uncertain: false) == .installedUnchanged)
        evidence["certificate"] = "invalid"
        reply["verification"] = evidence
        precondition(LCSelectedRefresh.outcome(reply, settled: true, uncertain: false) == .verificationFailed)

        // An interrupted callback is not evidence that the device never received the install.
        evidence = ["version": 1, "mutationDispatched": true, "installAcknowledged": false,
                    "profileStore": "unavailable", "renewal": "unknown", "certificate": "unknown"]
        for state in ["failed", "cancelled"] {
            let interrupted: [String: Any] = ["state": state, "backendSettled": true, "verification": evidence]
            let operation = LCSelectedRefresh.profileOperation("refreshApp", reply: interrupted)
            precondition(V3DirectProfileVerificationPolicy.outcome(interrupted, operation: operation) == .mutationUnconfirmed)
            precondition(V3DirectProfileVerificationPolicy.blocksRetry(interrupted, operation: operation))
            precondition(V3DirectProfileVerificationPolicy.requiresDeviceCheck(interrupted, operation: operation))
            precondition(V3DirectProfileVerificationPolicy.stopTerminalPolling(interrupted, operation: operation))
            precondition(LCSelectedRefresh.profileOperation("delete", reply: interrupted) == "delete")
        }
        evidence["mutationDispatched"] = false
        let preflight: [String: Any] = ["state": "failed", "backendSettled": true, "verification": evidence]
        let operation = LCSelectedRefresh.profileOperation("refreshApp", reply: preflight)
        precondition(!V3DirectProfileVerificationPolicy.blocksRetry(preflight, operation: operation))
    }
}
