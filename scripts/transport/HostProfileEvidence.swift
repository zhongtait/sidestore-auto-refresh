import CryptoKit

// The retained service's aggregate flag and cached previous_expiration_date
// cannot establish whether the main profile changed. Only the service-process
// observer reads the actual operation's same-run device-store comparison. No raw profile,
// certificate, signing identity or device identifier leaves that process.
public struct V3HostMainProfileReadback {
    public let wire: [String: Any]
    public let previous: Date
    public let expiration: Date
    public let creation: Date
    public let certificateExpiration: Date
    public let installedBinding: String
    private let recordedAt: Date

    public init?(_ manifest: [String: Any], entry: [String: Any]) {
        guard manifest["host_handoff"] as? Bool != true,
              let runID = manifest["run_id"] as? String, UUID(uuidString: runID)?.uuidString == runID,
              entry["bundle_id"] as? String == V3HostProfileRenewalProof.originalHostID,
              let success = entry["success"] as? NSNumber, CFGetTypeID(success) == CFBooleanGetTypeID(), success.boolValue,
              let proof = manifest["host_main_profile_readback"] as? [String: Any],
              Set(proof.keys) == ["version", "run_id", "installed_binding", "previous_expiration",
                                  "expiration", "creation", "certificate_expiration", "before_at", "after_at"],
              let version = proof["version"] as? NSNumber, CFGetTypeID(version) != CFBooleanGetTypeID(),
              ["c", "s", "i", "l", "q", "C", "S", "I", "L", "Q"].contains(String(cString: version.objCType)),
              version.intValue == 1, proof["run_id"] as? String == runID,
              let binding = proof["installed_binding"] as? String, binding.utf8.count == 64,
              binding.utf8.allSatisfy({ (48...57).contains($0) || (97...102).contains($0) }),
              let previous = proof["previous_expiration"] as? Date,
              let expiration = proof["expiration"] as? Date,
              let creation = proof["creation"] as? Date,
              let certificate = proof["certificate_expiration"] as? Date,
              let before = proof["before_at"] as? Date, let after = proof["after_at"] as? Date,
              let recorded = manifest["date"] as? Date,
              [previous, expiration, creation, certificate, before, after, recorded].allSatisfy(Self.valid),
              before <= after, after <= recorded, creation <= after, expiration > creation,
              entry["expiration_date"] as? Date == expiration,
              entry["refreshed_date"] as? Date == creation else { return nil }
        wire = proof; self.previous = previous; self.expiration = expiration
        self.creation = creation; certificateExpiration = certificate; installedBinding = binding
        recordedAt = recorded
    }

    public var renewal: String {
        let old = min(previous, certificateExpiration), next = min(expiration, certificateExpiration)
        if next <= recordedAt || next < old { return "shortened" }
        return next == old ? "unchanged" : "extended"
    }

    public static func valid(_ date: Date) -> Bool {
        date.timeIntervalSinceReferenceDate.isFinite && date > .distantPast && date < .distantFuture
    }

    // Bind the profile bytes, signed ID and installation instance. A reinstall
    // using the same embedded profile cannot inherit the previous proof. Paths
    // and file identities stay inside this opaque hash, out of diagnostics.
    public static func installedBinding(bundle: Bundle?) -> String? {
        guard let bundle, let identifier = bundle.bundleIdentifier, !identifier.isEmpty,
              let identity = identifier.data(using: .utf8) else { return nil }
        let root = bundle.bundleURL.resolvingSymlinksInPath()
        let url = root.appendingPathComponent("embedded.mobileprovision")
        guard let size = try? url.resourceValues(forKeys: [.fileSizeKey]).fileSize,
              size > 0, size <= 1_048_576,
              var bytes = try? Data(contentsOf: url), bytes.count == size,
              let attributes = try? FileManager.default.attributesOfItem(atPath: url.path),
              let device = attributes[.systemNumber] as? NSNumber,
              let inode = attributes[.systemFileNumber] as? NSNumber else { return nil }
        bytes.append(0); bytes.append(identity)
        for part in [root.path, device.stringValue + ":" + inode.stringValue] {
            bytes.append(0); bytes.append(contentsOf: part.utf8)
        }
        return SHA256.hash(data: bytes).map { String(format: "%02x", $0) }.joined()
    }
}

// Historical validity evidence has its own lifetime. Clearing the latest
// attempt's manifest, or trimming its ledger, must not erase a verified date.
public enum V3RetainedHostProfileExpiry {
    public static let key = "liveContainerLastVerifiedHostProfileExpiry"

    public static func record(_ manifest: [String: Any], runID: String,
                              embeddedExpiration: Date?, installedBinding: String?) -> [String: Any]? {
        guard CombinedVerification.hasCompleteTerminalResults(manifest, runID: runID),
              V3RefreshEvidencePolicy.outcome(manifest, runID: runID).isVerified,
              let results = manifest["results"] as? [[String: Any]],
              let entry = results.first(where: { $0["bundle_id"] as? String == V3HostProfileRenewalProof.originalHostID }),
              V3RefreshEvidencePolicy.profileEvidence(for: entry, in: manifest)?.isRenewed == true,
              let proof = V3HostMainProfileReadback(manifest, entry: entry), proof.installedBinding == installedBinding,
              let embeddedExpiration, V3HostMainProfileReadback.valid(embeddedExpiration) else { return nil }
        var host: [String: Any] = ["bundle_id": V3HostProfileRenewalProof.originalHostID, "success": true,
            "expiration_date": proof.expiration, "refreshed_date": proof.creation]
        host["verification"] = V3RefreshProfileEvidence(entry["verification"])?.wire
        return ["version": 1, "run_id": runID, "date": manifest["date"]!,
                "embedded_expiration": embeddedExpiration, "host_result": host,
                "host_main_profile_readback": proof.wire]
    }

    public static func expiration(_ record: [String: Any]?, installedBinding: String?,
                                  embeddedExpiration: Date?, refreshedDate: Date?) -> Date? {
        guard let record, Set(record.keys) == ["version", "run_id", "date", "embedded_expiration",
                                               "host_result", "host_main_profile_readback"],
              let version = record["version"] as? NSNumber, CFGetTypeID(version) != CFBooleanGetTypeID(),
              ["c", "s", "i", "l", "q", "C", "S", "I", "L", "Q"].contains(String(cString: version.objCType)), version.intValue == 1,
              let baseline = record["embedded_expiration"] as? Date, V3HostMainProfileReadback.valid(baseline),
              baseline == embeddedExpiration, let host = record["host_result"] as? [String: Any],
              let proof = V3HostMainProfileReadback(record, entry: host),
              proof.installedBinding == installedBinding, proof.creation == refreshedDate,
              V3RefreshEvidencePolicy.profileEvidence(for: host, in: record)?.isRenewed == true else { return nil }
        return proof.expiration
    }
}
