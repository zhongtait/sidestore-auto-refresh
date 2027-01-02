@main struct HostReadbackPolicyTest {
    static func main() throws {
        let root = URL(fileURLWithPath: CommandLine.arguments[1])
        let observations = try makeObservations(root)
        let outcomes: [String: V3RefreshRenewalOutcome] = [
            "stale-cache": .installedUnchanged, "advanced": .renewed, "shortened": .verificationFailed,
            "certificate-cap": .installedUnchanged, "newer-baseline": .installedUnchanged,
        ]
        for (scenario, payload) in observations {
            let raw = payload["liveContainerAutoRefreshVerification"] as! [String: Any]
            let run = raw["run_id"] as! String
            let sanitized = CombinedVerification.sanitized(payload, runID: run)
            let manifest = sanitized["liveContainerAutoRefreshVerification"] as! [String: Any]
            let expected = outcomes[scenario] ?? .acknowledgedUnverified
            precondition(V3RefreshEvidencePolicy.outcome(manifest, runID: run) == expected, scenario)
            let entry = (manifest["results"] as! [[String: Any]])[0]
            precondition(V3RefreshProfileEvidence(entry["verification"])?.isRenewed == true)
            precondition((manifest["host_main_profile_readback"] != nil) == (outcomes[scenario] != nil), scenario)
        }
        let payload = observations["advanced"]!
        let manifest = payload["liveContainerAutoRefreshVerification"] as! [String: Any]
        let entry = (manifest["results"] as! [[String: Any]])[0]
        let proof = manifest["host_main_profile_readback"] as! [String: Any]
        let run = manifest["run_id"] as! String
        let bundleURL = root.appendingPathComponent("Host.app")
        let installed = Bundle(url: bundleURL)!
        precondition(V3HostMainProfileReadback.installedBinding(bundle: installed) == proof["installed_binding"] as? String)
        let reinstalledURL = bundleURL.deletingLastPathComponent().appendingPathComponent("Reinstalled.app")
        try FileManager.default.copyItem(at: bundleURL, to: reinstalledURL)
        precondition(V3HostMainProfileReadback.installedBinding(bundle: Bundle(url: reinstalledURL)) != proof["installed_binding"] as? String)
        func unverified(_ changed: [String: Any]) {
            var value = manifest
            value["host_main_profile_readback"] = changed
            precondition(!V3RefreshEvidencePolicy.outcome(value, runID: run).isVerified)
            let safe = CombinedVerification.sanitized(["liveContainerAutoRefreshVerification": value], runID: run)
            precondition((safe["liveContainerAutoRefreshVerification"] as? [String: Any])?["host_main_profile_readback"] == nil)
        }
        for key in proof.keys {
            var changed = proof; changed.removeValue(forKey: key); unverified(changed)
        }
        for (key, invalid) in [("version", true as Any), ("version", 1.0 as Any),
                               ("run_id", UUID().uuidString as Any),
                               ("installed_binding", String(repeating: "z", count: 64) as Any),
                               ("before_at", Date.distantFuture as Any),
                               ("after_at", Date.distantPast as Any),
                               ("creation", (entry["refreshed_date"] as! Date).addingTimeInterval(1) as Any),
                               ("expiration", (entry["expiration_date"] as! Date).addingTimeInterval(1) as Any),
                               ("unexpected_secret_field", "must be dropped" as Any)] {
            var changed = proof; changed[key] = invalid; unverified(changed)
        }
        var cached = entry
        cached["previous_expiration_date"] = Date.distantFuture
        var cachedManifest = manifest; cachedManifest["results"] = [cached]
        precondition(V3RefreshEvidencePolicy.outcome(cachedManifest, runID: run) == .renewed)
        var aggregateOnly = manifest; aggregateOnly.removeValue(forKey: "host_main_profile_readback")
        precondition(V3RefreshEvidencePolicy.outcome(aggregateOnly, runID: run) == .acknowledgedUnverified)
        var handoff = manifest; handoff["host_handoff"] = true
        precondition(!V3RefreshEvidencePolicy.outcome(handoff, runID: run).isVerified)
        print("HOST_READBACK_POLICY_PASS")
    }
}
