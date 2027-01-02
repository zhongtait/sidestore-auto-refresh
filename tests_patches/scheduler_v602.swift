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
        defaults.removeObject(forKey: V3RetainedHostProfileExpiry.key)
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

    private static func reportedWindows() async {
        // Compare two local schedules on the same date. Use the scheduler's
        // own date-taking methods, independent of the machine's wall clock.
        let calendar = Calendar(identifier: .gregorian)
        let six = calendar.date(from: DateComponents(year: 2027, month: 1, day: 1, hour: 6))!
        let verified = six.addingTimeInterval(-6 * 3600 - 45 * 60 - 10)
        let submitted = verified.addingTimeInterval(143)
        let allowed = verified.addingTimeInterval(6 * 3600)
        let opened = six.addingTimeInterval(2 * 3600 + 47 * 60 + 30)
        let callback = six.addingTimeInterval(3 * 3600 + 60)
        let previousWake = six.addingTimeInterval(-86400 - 118 * 60)
        setup(targetIn: 0)
        defaults.set(360, forKey: minutesKey)
        defaults.set(six, forKey: deadlineKey)
        defaults.set(six.addingTimeInterval(-86400), forKey: wantedKey)
        defaults.set(verified, forKey: lastSuccessfulKey)
        defaults.set(previousWake, forKey: lastTaskKey)
        defaults.set(allowed, forKey: earliestEligibleKey)
        precondition(earliestRequest(now: submitted, deadline: six) == allowed)
        // A previous day's reminder must not survive a later verified renewal.
        precondition(advanceTarget(now: submitted) == six)
        precondition(missingSince() == six)
        let requests = submitRequests(now: submitted, deadline: six, earliest: allowed)
        precondition(requests == "bgprocessing=accepted bgapprefresh=accepted")
        let pending = await BGTaskScheduler.shared.pendingTaskRequests()
        precondition(pending.count == 2 && pending.allSatisfy { $0.earliestBeginDate == allowed })
        precondition(!compactWorkIsDue(now: allowed.addingTimeInterval(-1)))
        precondition(compactWorkIsDue(now: allowed) && compactWorkIsDue(now: six))
        precondition(compactWorkIsDue(now: windowEnd(six).addingTimeInterval(-1)))
        observeMissedDeadline(now: opened, source: "launch")
        observeMissedDeadline(now: opened, source: "scene_activation")
        let history = defaults.array(forKey: historyKey) as! [[String: String]]
        precondition(history.count == 1 && history[0]["missed_target"] == stamp(six))
        let details = history[0]["technical"]!
        precondition(details.contains("checked_by=launch app_state=background"))
        precondition(details.contains("last_verified=\(stamp(verified))"))
        precondition(details.contains("last_callback=\(stamp(previousWake))"))
        precondition(details.contains("last_callback_source=not_recorded"))
        precondition(details.contains("foreground_catch_up_age_gate=not_met"))
        precondition(details.contains("skip=no_in_window_callback_recorded"))
        precondition(!compactWorkIsDue(now: windowEnd(six)))
        precondition(!isDueOnOpenScreen(now: opened) && !compactWorkIsDue(now: callback))
        precondition(defaults.object(forKey: lastAttemptKey) == nil)
        precondition(defaults.object(forKey: lastTaskKey) as? Date == previousWake)
        let next = defaults.object(forKey: deadlineKey) as! Date
        precondition(next == calendar.date(byAdding: .day, value: 1, to: six)!)
        precondition(missingSince() == six, "A real miss must survive the rollover")
        precondition(warningDate(now: opened)! >= next)
        precondition(earliestRequest(now: opened, deadline: next) == next.addingTimeInterval(-3600))

        // A 09:01 callback falls within the other phone's 10:00 schedule.
        let ten = six.addingTimeInterval(4 * 3600)
        defaults.set(600, forKey: minutesKey)
        defaults.set(ten, forKey: deadlineKey)
        precondition(compactWorkIsDue(now: callback))
        precondition(!isDueOnOpenScreen(now: opened))
        defaults.set(540, forKey: minutesKey)
        defaults.set(six.addingTimeInterval(3 * 3600), forKey: deadlineKey)
        precondition(isDueOnOpenScreen(now: opened) && compactWorkIsDue(now: callback))

        // A 05:00 target aligns with the 04:00–06:00 router observation
        // period. A 23:14 verified renewal already covers this occurrence.
        let five = six.addingTimeInterval(-3600)
        let four = five.addingTimeInterval(-3600)
        defaults.set(300, forKey: minutesKey)
        defaults.set(five, forKey: deadlineKey)
        precondition(advanceTarget(now: submitted) == calendar.date(byAdding: .day, value: 1, to: five)!)
        precondition(!compactWorkIsDue(now: four.addingTimeInterval(120)))
        // Without another late manual refresh, both requests can start at
        // 04:00 the following morning. An earlier wake cannot consume it.
        let tomorrow = calendar.date(byAdding: .day, value: 1, to: five)!
        let evening = calendar.date(byAdding: .day, value: 1, to: submitted)!
        let start = tomorrow.addingTimeInterval(-3600)
        precondition(advanceTarget(now: evening) == tomorrow)
        precondition(earliestRequest(now: evening, deadline: tomorrow) == start)
        _ = submitRequests(now: evening, deadline: tomorrow, earliest: start)
        let overnight = await BGTaskScheduler.shared.pendingTaskRequests()
        precondition(overnight.count == 2 && overnight.allSatisfy { $0.earliestBeginDate == start })
        precondition(!compactWorkIsDue(now: start.addingTimeInterval(-1)))
        for minute in [0, 2, 4, 7] {
            precondition(compactWorkIsDue(now: start.addingTimeInterval(Double(minute * 60))))
        }
        precondition(!compactWorkIsDue(now: tomorrow.addingTimeInterval(3600)))
    }

    // SideStore's "extended" compares the minimum across the main app and
    // its extensions. A formerly shorter-lived extension can move that
    // minimum forward even when the LiveContainer profile did not advance.
    private static func checkHostRenewal() async {
        typealias Bridge = LiveContainerRefreshBridge
        let host = V3HostProfileRenewalProof.originalHostID
        let previous = Date(timeIntervalSince1970: floor(Date().timeIntervalSince1970) + 6 * 86400)
        let lastSuccess = Date().addingTimeInterval(-36 * 3600)
        let root = FileManager.default.temporaryDirectory.appendingPathComponent("host-expiry-\(UUID().uuidString).app")
        try! FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        let installedID = "installed.test.host"
        let embeddedExpiration = previous.addingTimeInterval(-86400)
        let embedded: [String: Any] = ["UUID": UUID().uuidString, "ApplicationIdentifierPrefix": ["PREFIX"],
            "Entitlements": ["application-identifier": "PREFIX." + installedID], "ExpirationDate": embeddedExpiration]
        try! PropertyListSerialization.data(fromPropertyList: ["CFBundleIdentifier": installedID], format: .xml, options: 0)
            .write(to: root.appendingPathComponent("Info.plist"))
        try! PropertyListSerialization.data(fromPropertyList: embedded, format: .xml, options: 0)
            .write(to: root.appendingPathComponent("embedded.mobileprovision"))
        let originalBundle = hostBundle
        hostBundle = Bundle(url: root)!
        defer { hostBundle = originalBundle; try? FileManager.default.removeItem(at: root) }
        let binding = V3HostMainProfileReadback.installedBinding(bundle: hostBundle)!
        for (next, expected) in [(previous, "installedUnchanged"),
                                 (previous.addingTimeInterval(-60), "verificationFailed"),
                                 (nil, "acknowledgedUnverified"),
                                 (previous.addingTimeInterval(5 * 3600), "verified")] as [(Date?, String)] {
            setup(targetIn: -30)
            defaults.set(lastSuccess, forKey: lastSuccessfulKey)
            Bridge.after = {
                let id = activeRun!.uuidString
                var row = Bridge.successfulResult(host)
                // The retained service has rebuilt this cache from the older IPA.
                row["previous_expiration_date"] = embeddedExpiration
                row["expiration_date"] = next
                let issued = Date(), observed = issued.addingTimeInterval(0.1)
                row["refreshed_date"] = issued
                var manifest: [String: Any] = ["version": 2, "schema": "LiveContainerRefreshManifestV2",
                    "run_id": id, "date": observed, "requested_ids": [host], "expected_ids": [host],
                    "skipped_ids": [String](), "results": [row]]
                if let next {
                    manifest["host_main_profile_readback"] = ["version": 1, "run_id": id, "installed_binding": binding,
                        "previous_expiration": previous, "expiration": next, "creation": issued,
                        "certificate_expiration": previous.addingTimeInterval(86400),
                        "before_at": issued.addingTimeInterval(-1), "after_at": observed]
                }
                defaults.set(manifest, forKey: verificationKey)
            }
            let task = BGProcessingTask()
            handle(task, source: "bgprocessing")
            await spin(until: { !task.completions.isEmpty }, "host result did not settle")
            let verified = expected == "verified"
            let history = defaults.array(forKey: historyKey) as! [[String: String]]
            precondition(history.first?["result"] == expected, "Host result should be \(expected)")
            precondition(task.completions == [verified] && Bridge.calls == 1)
            let stored = defaults.object(forKey: lastSuccessfulKey) as! Date
            precondition(verified ? stored > lastSuccess : stored == lastSuccess)
            let details = history.first!["technical"]!
            precondition(details.contains("host_previous_recorded_expiration=\(stamp(embeddedExpiration))"))
            precondition(details.contains("host_previous_device_expiration=\(next == nil ? "not_recorded" : stamp(previous))"))
            precondition(details.contains("host_expiration=\(next.map(stamp) ?? "not_recorded")"))
            precondition(details.contains("aggregate_renewal=extended"))
            precondition(details.contains("host_renewal=extended") == verified)
            precondition(!details.contains(host))
            let record = runLedger().values.first!
            precondition(record["state"] as? String == (verified ? "completed" : "failed"))
            let summary = record["manifest_summary"] as! [String: Any]
            precondition(summary["verified"] as? Bool == verified)
            precondition(summary["renewed_count"] as? Int == (verified ? 1 : 0))
            precondition(summary["profile_store_verified_count"] as? Int == (verified ? 1 : 0))
            let targets = summary["target_diagnostics"] as! [[String: Any]]
            precondition((targets.first?["renewal"] as? String == "extended") == verified)
            precondition(defaults.object(forKey: nextRetryKey) == nil)
            precondition((defaults.object(forKey: V3RetainedHostProfileExpiry.key) != nil) == verified)
        }
        // Exercise actual beginRun + a network failure, after a completed host
        // verification and before another dispatch. The current manifest is
        // cleared, while the independently stored profile proof survives.
        let retained = defaults.dictionary(forKey: V3RetainedHostProfileExpiry.key)!
        defaults.set(Date().addingTimeInterval(-120), forKey: lastAttemptKey)
        LiveContainerNetworkPreflight.wifi = false
        await execute(source: "manual")
        precondition(defaults.dictionary(forKey: verificationKey) == nil, "Preflight clears only the current manifest")
        precondition(NSDictionary(dictionary: defaults.dictionary(forKey: V3RetainedHostProfileExpiry.key)!).isEqual(to: retained),
                     "A network preflight failure must preserve the last verified host date")
        precondition(V3RetainedHostProfileExpiry.expiration(retained, installedBinding: binding,
            embeddedExpiration: embeddedExpiration,
            refreshedDate: (retained["host_result"] as! [String: Any])["refreshed_date"] as? Date) != nil,
            "Retained expiry remains bound to the installed host")
        precondition(Bridge.calls == 1, "No refresh is dispatched without Wi-Fi")
        LiveContainerNetworkPreflight.wifi = true
        Bridge.after = nil
        Bridge.during = {
            let id = activeRun!.uuidString
            let failure = CombinedFailure(operation: "refresh", stage: .command, code: .failed, id: id,
                sourceStep: .provisioningProfileFetch)
            defaults.set(["version": 2, "schema": "LiveContainerRefreshManifestV2",
                "run_id": id, "date": Date(), "requested_ids": [host], "expected_ids": [host], "skipped_ids": [],
                "results": [["bundle_id": host, "success": false, "failure": failure.wire,
                    "verification": ["version": 1, "mutationDispatched": false, "installAcknowledged": false,
                        "profileStore": "unavailable", "renewal": "unknown", "certificate": "unknown"]] as [String: Any]]],
                forKey: verificationKey)
            throw failure
        }
        await execute(source: "manual")
        precondition(defaults.object(forKey: V3RetainedHostProfileExpiry.key) != nil,
                     "A complete no-mutation result preserves the historical expiry")
        Bridge.during = {
            let id = activeRun!.uuidString
            let failure = CombinedFailure(operation: "refresh", stage: .command, code: .failed, id: id,
                sourceStep: .provisioningProfileFetch)
            defaults.set(["version": 2, "schema": "LiveContainerRefreshManifestV2",
                "run_id": id, "date": Date(), "requested_ids": [host], "expected_ids": [host], "skipped_ids": [],
                "results": [["bundle_id": host, "success": false, "failure": failure.wire]] as [[String: Any]]],
                forKey: verificationKey)
            throw failure
        }
        await execute(source: "manual")
        precondition(defaults.object(forKey: V3RetainedHostProfileExpiry.key) != nil,
                     "A complete pre-mutation failure preserves the historical expiry without verification fields")
        Bridge.during = {
            throw CombinedFailure(operation: "refresh", stage: .serviceReadiness, code: .failed, id: activeRun!.uuidString)
        }
        await execute(source: "manual")
        precondition(defaults.object(forKey: V3RetainedHostProfileExpiry.key) != nil,
                     "A service readiness failure preserves expiry even after entering the refresh bridge")
        // An uncertain dispatched mutation must retire that historical date.
        Bridge.during = {
            throw CombinedFailure(operation: "refresh", stage: .command, code: .failed, id: activeRun!.uuidString)
        }
        await execute(source: "manual")
        precondition(defaults.object(forKey: V3RetainedHostProfileExpiry.key) == nil)
        // A genuinely replaced host uses its own installed-bundle readback.
        // An aggregate-only result must not take its place during recovery.
        let id = UUID().uuidString
        let now = Date()
        var row = Bridge.successfulResult(host)
        row["previous_expiration_date"] = previous
        row["expiration_date"] = previous.addingTimeInterval(60)
        var manifest: [String: Any] = ["version": 2, "schema": "LiveContainerRefreshManifestV2",
            "run_id": id, "date": now, "host_handoff": true, "requested_ids": [host],
            "expected_ids": [host], "skipped_ids": [String](), "results": [row]]
        precondition(!V3RefreshEvidencePolicy.outcome(manifest, runID: id).isVerified)
        manifest["host_profile_verification"] = ["version": 1, "run_id": id, "bundle_id": host,
            "previous_expiration": previous, "observed_expiration": previous.addingTimeInterval(60), "observed_at": now]
        precondition(V3RefreshEvidencePolicy.outcome(manifest, runID: id) == .hostProfileAdvanced)
        precondition(hostProfileDetails(manifest, runID: id)?.contains("host_source=installed_bundle") == true)
        precondition(hostProfileDetails(manifest, runID: UUID().uuidString) == nil)
        manifest.removeValue(forKey: "host_profile_verification")
        manifest["host_handoff"] = false
        row.removeValue(forKey: "previous_expiration_date")
        manifest["results"] = [row]
        precondition(V3RefreshEvidencePolicy.outcome(manifest, runID: id) == .acknowledgedUnverified)
        row["previous_expiration_date"] = now.addingTimeInterval(-120)
        row["expiration_date"] = now.addingTimeInterval(-60)
        manifest["results"] = [row]
        precondition(!V3RefreshEvidencePolicy.outcome(manifest, runID: id).isVerified)
        row["expiration_date"] = Date.distantFuture
        manifest["results"] = [row]
        precondition(!V3RefreshEvidencePolicy.outcome(manifest, runID: id).isVerified)
    }

    static func scenarios() async {
        typealias Bridge = LiveContainerRefreshBridge
        typealias Network = LiveContainerNetworkPreflight
        await reportedWindows()
        await checkHostRenewal()
        // iOS may expire either grant before the queued execute() can start.
        // The receipt must survive, without a claim or a false refresh result.
        for source in ["bgprocessing", "bgapprefresh"] {
            setup(targetIn: -30)
            let target = defaults.object(forKey: deadlineKey) as! Date
            let received = Date().addingTimeInterval(-3)
            let task: BGTask = source == "bgprocessing" ? BGProcessingTask() : BGAppRefreshTask()
            handle(task, source: source, receivedAt: received)
            task.expirationHandler?()
            await spin(until: { !task.completions.isEmpty }, "unadmitted grant did not end")
            precondition(task.completions == [false] && Bridge.calls == 0 && Network.checks == 0)
            precondition(defaults.object(forKey: lastTaskKey) as? Date == received)
            precondition(defaults.object(forKey: lastAttemptKey) == nil)
            precondition(defaults.object(forKey: LiveContainerRefreshPolicy.usedTargetKey) == nil)
            observeMissedDeadline(now: windowEnd(target), source: "scene_activation")
            let rows = defaults.array(forKey: historyKey) as! [[String: String]]
            precondition(rows.count == 1 && rows[0]["in_window_callback"] == "true")
            let details = rows[0]["technical"]!
            precondition(details.contains("in_window_\(source)=\(stamp(received))"))
            precondition(details.contains("last_callback_source=\(source)"))
            precondition(details.contains("skip=expired_before_admission"))
            precondition(details.contains("foreground_catch_up_age_gate=no_verified_refresh"))
        }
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
        let delivered = Date().addingTimeInterval(-2)
        handle(late, source: "bgprocessing", receivedAt: delivered)
        await spin(until: { !late.completions.isEmpty }, "late grant did not complete")
        let history = defaults.array(forKey: historyKey) as? [[String: String]] ?? []
        precondition(late.completions == [true] && Bridge.calls == 0)
        precondition(history.contains { $0["result"] == "missed_window" &&
            $0["post_check_callback"] == "bgprocessing at=\(stamp(delivered)) outside_window" })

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
        let nextWindow = defaults.object(forKey: deadlineKey) as! Date
        let evidence = windowEvidence(for: nextWindow)
        precondition(evidence["scene_exit"]?.contains("reused_pending_pair=true") == true)
        precondition(evidence["submission"]?.contains("bgapprefresh=accepted") == true)
        precondition(evidence["queue_check"]?.contains("bgapprefresh=resubmitted") == true)
        let snapshot = await scheduleSnapshot()
        precondition(snapshot.details.contains("window_start=\(stamp(nextWindow.addingTimeInterval(-lead)))"))
        precondition(snapshot.details.contains("window_end_exclusive=\(stamp(windowEnd(nextWindow)))"))
        precondition(snapshot.details.contains("last_scene_exit=" + evidence["scene_exit"]!))
        precondition(snapshot.details.contains("last_verified=not_recorded"))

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
