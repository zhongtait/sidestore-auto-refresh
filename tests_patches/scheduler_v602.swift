@MainActor enum LCRouterLoopback {
    static var preferredPeer: String?
    /*router_hint*/
    /*router_key*/
}

extension BGTaskScheduler {
    func pendingTaskRequests() async -> [BGTaskRequest] {
        var newest: [String: BGTaskRequest] = [:]
        for request in requests { newest[request.identifier] = request }
        return Array(newest.values)
    }
}

extension LiveContainerNetworkPreflight {
    static var wifi = true
    static var tunnel = true
    static var opens = 0
    static func wifiAvailable() async -> Bool { wifi }
    static func hasTunnelInterface() -> Bool { tunnel }
    static func recordActivation(_ fields: [String: String], runID: String) {}
    static func failure(_ code: Int, _ message: String) -> NSError {
        NSError(domain: "LiveContainerRefresh.Network", code: code,
                userInfo: [NSLocalizedDescriptionKey: message])
    }
    static func check(allowForegroundActivation: Bool, scheduledBackground: Bool, runID: String,
                      ownsRun: @escaping @MainActor () -> Bool) async throws -> Disposition {
        checks += 1
        runIDs.append(runID)
        try await during?()
        if let error { throw error }
        if allowForegroundActivation && !tunnel { opens += 1 }
        return try await observe(allowForegroundActivation: allowForegroundActivation,
                                 scheduledBackground: scheduledBackground, runID: runID, ownsRun: ownsRun)
    }
}

extension LiveContainerAutoRefreshScheduler {
    private static let fixtureIDs = LiveContainerRefreshTaskIdentifiers(processing: "fixture.refresh", watchdog: "fixture.refresh.watchdog")

    private static func setup(targetIn offset: TimeInterval, state: UIApplication.State = .background) {
        cancelWaitingStart()
        for key in defaults.dictionaryRepresentation().keys where key.hasPrefix("liveContainerAutoRefresh") {
            defaults.removeObject(forKey: key)
        }
        activeRun = nil
        activeWork = nil
        openScreenDelay = 0
        UIApplication.shared.applicationState = state
        LCUtils.scheme = "livecontainer"
        BGTaskScheduler.shared.requests = []
        LiveContainerRefreshBridge.calls = 0
        LiveContainerRefreshBridge.during = nil
        LiveContainerRefreshBridge.after = nil
        LiveContainerRefreshBridge.uncertain = false
        LiveContainerNetworkPreflight.error = nil
        LiveContainerNetworkPreflight.during = nil
        LiveContainerNetworkPreflight.checks = 0
        LiveContainerNetworkPreflight.opens = 0
        LiveContainerNetworkPreflight.wifi = true
        LiveContainerNetworkPreflight.tunnel = true
        identifiers = fixtureIDs
        processingRegistered = true
        watchdogRegistered = true
        defaults.set(true, forKey: enabledKey)
        defaults.set("daily", forKey: frequencyKey)
        let calendar = Calendar.autoupdatingCurrent
        let raw = Date().addingTimeInterval(offset)
        let target = calendar.dateInterval(of: .minute, for: raw)!.start
        let parts = calendar.dateComponents([.hour, .minute], from: target)
        defaults.set(parts.hour! * 60 + parts.minute!, forKey: minutesKey)
        defaults.set(target, forKey: deadlineKey)
        defaults.set(Date().addingTimeInterval(-7200), forKey: earliestEligibleKey)
    }

    private static func spin(until condition: @MainActor () -> Bool, _ message: String) async {
        for _ in 0..<5000 {
            if condition() { return }
            try? await Task.sleep(nanoseconds: 1_000_000)
        }
        preconditionFailure(message)
    }

    static func scenarios() async {
        typealias Bridge = LiveContainerRefreshBridge
        typealias Network = LiveContainerNetworkPreflight
        // A background launch may recover prior records and schedule, but the
        // callback must own this run. A second grant must not end before it.
        setup(targetIn: -30)
        let target = defaults.object(forKey: deadlineKey) as! Date
        let owner = BGProcessingTask(), overlapping = BGAppRefreshTask()
        recoverAfterLaunchOrResume()
        screenBecameActive()
        schedule()
        precondition(Bridge.calls == 0 && Network.checks == 0)
        Bridge.during = {
            while !Task.isCancelled && overlapping.expirationHandler == nil { await Task.yield() }
            try await Task.sleep(nanoseconds: 20_000_000)
            precondition(overlapping.completions.isEmpty, "coalesced task ended while the owner was in flight")
        }
        handle(owner, source: "bgprocessing")
        await spin(until: { Bridge.calls == 1 }, "background grant failed to reach SideStore")
        handle(overlapping, source: "bgapprefresh")
        await spin(until: { !owner.completions.isEmpty && !overlapping.completions.isEmpty }, "grants did not complete")
        precondition(owner.completions == [true] && overlapping.completions == [true])
        precondition(Bridge.calls == 1 && Network.opens == 0)
        precondition(defaults.object(forKey: lastSuccessfulKey) is Date)
        precondition((defaults.object(forKey: deadlineKey) as? Date).map { $0 > target } == true)

        // A late wake annotates the missed occurrence and arms the next one.
        setup(targetIn: -7200)
        recoverAfterLaunchOrResume()
        schedule()
        let late = BGProcessingTask()
        handle(late, source: "bgprocessing")
        await spin(until: { !late.completions.isEmpty }, "late grant did not complete")
        let history = defaults.array(forKey: historyKey) as? [[String: String]] ?? []
        precondition(late.completions == [true] && Bridge.calls == 0)
        precondition(history.contains { $0["result"] == "missed_window" && $0["post_check_callback"] != nil })

        // A granted window is attempted once, even if the passive gate fails.
        for wifi in [false, true] {
            setup(targetIn: -30)
            Network.wifi = wifi
            Network.tunnel = !wifi
            let denied = BGProcessingTask(), second = BGAppRefreshTask()
            handle(denied, source: "bgprocessing")
            await spin(until: { !denied.completions.isEmpty }, "preflight denial did not complete")
            handle(second, source: "bgapprefresh")
            await spin(until: { !second.completions.isEmpty }, "second grant did not complete")
            precondition(denied.completions == [false] && second.completions == [true])
            precondition(Network.checks == 1 && Network.opens == 0 && Bridge.calls == 0)
        }

        // Expiring before dispatch is settled. Expiring after dispatch fences
        // further scheduled mutations, including a foreground catch-up.
        for dispatched in [false, true] {
            setup(targetIn: -30)
            let grant = BGProcessingTask()
            let wait: @MainActor () async throws -> Void = { try await Task.sleep(nanoseconds: 10_000_000_000) }
            if dispatched {
                Bridge.during = {
                    // SideStoreSupport writes this immediately before sending
                    // the XPC command. No callback arrives in this scenario.
                    defaults.set(activeRun!.uuidString, forKey: uncertainMutationKey)
                    try await wait()
                }
            } else { Network.during = wait }
            handle(grant, source: "bgprocessing")
            await spin(until: { dispatched ? Bridge.calls == 1 : Network.checks == 1 }, "did not reach expiry checkpoint")
            grant.expirationHandler?()
            await spin(until: { !grant.completions.isEmpty && activeRun == nil }, "expiry did not clear the live owner")
            precondition(grant.completions == [false])
            precondition((defaults.string(forKey: uncertainMutationKey) != nil) == dispatched)
            let later = BGAppRefreshTask()
            handle(later, source: "bgapprefresh")
            await spin(until: { !later.completions.isEmpty }, "follow-up grant did not complete")
            precondition(Bridge.calls == (dispatched ? 1 : 0))
        }

        // Four days is a foreground fallback. A failed early catch-up should
        // hold until the next window, leaving that occurrence available.
        setup(targetIn: 3 * 3600, state: .active)
        let upcoming = defaults.object(forKey: deadlineKey) as! Date
        defaults.set(Date().addingTimeInterval(-5 * 86400), forKey: lastSuccessfulKey)
        Network.wifi = false
        screenBecameActive()
        await spin(until: { Network.checks == 1 && activeRun == nil }, "missing catch-up attempt")
        precondition(defaults.object(forKey: deadlineKey) as? Date == upcoming)
        precondition(defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) == nil)
        precondition(!isDueOnOpenScreen(now: Date()))
        precondition(isDueOnOpenScreen(now: upcoming.addingTimeInterval(-lead)))

        // Warm returns repair a lost request, retain the scheduled pair on
        // scene exit and avoid starting a foreground refresh early.
        setup(targetIn: 3 * 3600, state: .active)
        schedule()
        precondition(BGTaskScheduler.shared.requests.count == 2)
        BGTaskScheduler.shared.requests.removeLast()
        screenBecameActive()
        await queueCheck?.value
        precondition(BGTaskScheduler.shared.requests.count == 2 && Network.checks == 0)
        schedule(onSceneExit: true)
        precondition(BGTaskScheduler.shared.requests.count == 2)

        // A verified pre-mutation heartbeat error is allowed one retry in the
        // same run. The second attempt must recheck Wi-Fi and the tunnel.
        setup(targetIn: -30)
        let heartbeat = BGAppRefreshTask()
        Bridge.during = {
            guard Bridge.calls == 1 else { return }
            let id = activeRun!.uuidString
            let failure = CombinedFailure(operation: "refresh", stage: .heartbeat, code: .failed,
                id: id, retryable: true, sourceStep: .refreshReadiness)
            defaults.set(["version": 2, "schema": "LiveContainerRefreshManifestV2",
                "run_id": id, "expected_ids": ["test"], "requested_ids": ["test"], "skipped_ids": [],
                "results": [["bundle_id": "test", "success": false, "failure": failure.wire] as [String: Any]]],
                forKey: verificationKey)
            throw failure
        }
        handle(heartbeat, source: "bgapprefresh")
        await spin(until: { !heartbeat.completions.isEmpty }, "heartbeat did not finish")
        precondition(heartbeat.completions == [true] && Bridge.calls == 2 && Network.checks == 2 && Network.opens == 0)
    }
}

@main struct SchedulerScenarios {
    @MainActor static func main() async {
        HarnessContainerFileManager.install()
        V3SharedAppGroup.publishRuntimeGroup(V3SharedAppGroup.packagedGroup)
        setbuf(stdout, nil)
        await LiveContainerAutoRefreshScheduler.scenarios()
        print("BACKGROUND_DELIVERY_PASS")
    }
}
