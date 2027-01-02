// The shipped SideStore executable is retained, with its Swift field metadata.
// Reflect only the named, settled value fields from 0493ed8a. Missing metadata,
// altered shapes or mismatched observations fail closed. No Swift function
// pointers, object offsets, setters or additional device commands are used.
private enum LCHostOperationReadback {
    struct Profile {
        let data: Data
        let identifier: String
        let bundleID: String
        let team: String
        let uuid: UUID
        let creation: Date
        let expiration: Date
        let certificates: [Data]

        init?(_ data: Data) {
            guard !data.isEmpty, data.count <= 1_048_576,
                  let start = data.range(of: Data("<?xml".utf8)),
                  let end = data.range(of: Data("</plist>".utf8), in: start.upperBound..<data.endIndex),
                  data.range(of: Data("<?xml".utf8), in: start.upperBound..<data.endIndex) == nil,
                  data.range(of: Data("</plist>".utf8), in: end.upperBound..<data.endIndex) == nil,
                  let plist = try? PropertyListSerialization.propertyList(from: data.subdata(in: start.lowerBound..<end.upperBound),
                      format: nil) as? [String: Any],
                  let entitlements = plist["Entitlements"] as? [String: Any],
                  let identity = entitlements["application-identifier"] as? String, !identity.isEmpty, identity.utf8.count <= 512,
                  let prefixes = plist["ApplicationIdentifierPrefix"] as? [String], !prefixes.isEmpty, prefixes.count <= 16,
                  prefixes.contains(where: { !$0.isEmpty && identity.hasPrefix($0 + ".") }),
                  let dot = identity.firstIndex(of: "."),
                  let teams = plist["TeamIdentifier"] as? [String], teams.count == 1, !teams[0].isEmpty,
                  let rawUUID = plist["UUID"] as? String, let uuid = UUID(uuidString: rawUUID),
                  let creation = plist["CreationDate"] as? Date, let expiration = plist["ExpirationDate"] as? Date,
                  V3HostMainProfileReadback.valid(creation), V3HostMainProfileReadback.valid(expiration), expiration > creation,
                  let certificates = plist["DeveloperCertificates"] as? [Data], !certificates.isEmpty, certificates.count <= 16,
                  certificates.allSatisfy({ !$0.isEmpty && $0.count <= 65_536 }) else { return nil }
            self.data = data; identifier = identity; bundleID = String(identity[identity.index(after: dot)...])
            team = teams[0]; self.uuid = uuid; self.creation = creation; self.expiration = expiration
            self.certificates = certificates
        }

        init?(reflected value: Any) {
            guard let data = field(value, "data") as? Data, let decoded = Profile(data),
                  field(value, "uuid") as? UUID == decoded.uuid,
                  field(value, "bundleIdentifier") as? String == decoded.bundleID,
                  field(value, "teamIdentifier") as? String == decoded.team,
                  field(value, "creationDate") as? Date == decoded.creation,
                  field(value, "expirationDate") as? Date == decoded.expiration else { return nil }
            self = decoded
        }
    }

    static func unwrap(_ value: Any) -> Any? {
        let mirror = Mirror(reflecting: value)
        if mirror.displayStyle == .optional { return mirror.children.first?.value }
        return value
    }

    static func field(_ value: Any, _ name: String) -> Any? {
        guard let unwrapped = unwrap(value) else { return nil }
        var mirror: Mirror? = Mirror(reflecting: unwrapped)
        for _ in 0..<8 {
            guard let current = mirror else { return nil }
            for child in current.children where child.label == name { return unwrap(child.value) }
            mirror = current.superclassMirror
        }
        return nil
    }

    static func profiles(_ value: Any?) -> [Profile]? {
        guard let value else { return nil }
        let mirror = Mirror(reflecting: value)
        guard mirror.displayStyle == .collection, mirror.children.count <= 1024 else { return nil }
        var result: [Profile] = [], total = 0
        for child in mirror.children {
            guard let profile = Profile(reflected: child.value), total <= 32 * 1024 * 1024 - profile.data.count else { return nil }
            result.append(profile); total += profile.data.count
        }
        return result
    }

    static func proof(operations: [Any], runID: String, installed: Profile, binding: String,
                      startedAt: Date, manifest: [String: Any], entry: [String: Any]) -> [String: Any]? {
        var hosts: [Any] = []
        for operation in operations {
            guard let context = field(operation, "context"), let bundleID = field(context, "bundleIdentifier") as? String else { return nil }
            if bundleID == V3HostProfileRenewalProof.originalHostID { hosts.append(operation) }
        }
        guard hosts.count == 1, let operation = hosts.first, let context = field(operation, "context"),
              field(context, "isPreservationRefresh") as? Bool == false,
              field(context, "isCellularRefreshGroup") as? Bool == false,
              let before = profiles(field(operation, "observedBaselineProfiles")),
              let certificate = field(context, "verifiedRefreshCertificate"),
              let serial = field(certificate, "serial") as? String, !serial.isEmpty,
              let certificateData = field(certificate, "data") as? Data, !certificateData.isEmpty,
              let certificateExpiration = field(certificate, "expiry") as? Date,
              V3HostMainProfileReadback.valid(certificateExpiration),
              installed.certificates.contains(certificateData),
              let verified = field(context, "refreshVerification"),
              field(verified, "mutationDispatched") as? Bool == true,
              field(verified, "installAcknowledged") as? Bool == true,
              field(verified, "certificate") as? String == "valid",
              let store = field(verified, "profileStore"), String(describing: store) == "matched",
              let renewal = field(verified, "renewal"), String(describing: renewal) == "extended",
              let supplied = field(context, "provisioningProfiles") else { return nil }
        let signedID = (field(context, "customBundleIdentifier") as? String) ?? V3HostProfileRenewalProof.originalHostID
        guard signedID == installed.bundleID else { return nil }
        let dictionary = Mirror(reflecting: supplied)
        guard dictionary.displayStyle == .dictionary, dictionary.children.count <= 1024 else { return nil }
        var mains: [Profile] = []
        for child in dictionary.children {
            let tuple = Array(Mirror(reflecting: child.value).children)
            guard tuple.count == 2, let key = tuple[0].value as? String else { return nil }
            if key == signedID {
                guard let main = Profile(reflected: tuple[1].value) else { return nil }
                mains.append(main)
            }
        }
        guard mains.count == 1, let main = mains.first,
              main.identifier == installed.identifier, main.team == installed.team, main.certificates.contains(certificateData),
              let previous = before.filter({ $0.identifier == main.identifier && $0.bundleID == main.bundleID && $0.team == main.team &&
                  $0.certificates.contains(certificateData) }).map(\.expiration).max(),
              let completed = manifest["date"] as? Date, startedAt <= completed,
              entry["expiration_date"] as? Date == main.expiration, entry["refreshed_date"] as? Date == main.creation else { return nil }
        // profileStore=matched is emitted only after a successful owned device
        // read matches every selected UUID and the exact bytes of each profile.
        return ["version": 1, "run_id": runID, "installed_binding": binding,
                "previous_expiration": previous, "expiration": main.expiration, "creation": main.creation,
                "certificate_expiration": certificateExpiration, "before_at": startedAt, "after_at": completed]
    }
}

@_cdecl("LCHostInstalledProfileBinding")
func LCHostInstalledProfileBinding(_ root: NSURL?, _ bundleID: NSString?) -> NSString? {
    guard let root, let bundleID, let bundle = Bundle(url: root as URL), bundle.bundleIdentifier == bundleID as String else { return nil }
    return V3HostMainProfileReadback.installedBinding(bundle: bundle) as NSString?
}

@_cdecl("LCReadHostProfileEvidence")
func LCReadHostProfileEvidence(_ runID: NSString, _ operations: NSArray, _ startedAt: NSDate,
                               _ payload: NSData?, _ installedProfile: NSData, _ binding: NSString) -> NSData? {
    guard let payload, payload.length <= 262_144, operations.count <= 1024,
          let installed = LCHostOperationReadback.Profile(installedProfile as Data),
          var outer = try? PropertyListSerialization.propertyList(from: payload as Data, format: nil) as? [String: Any],
          var manifest = outer["liveContainerAutoRefreshVerification"] as? [String: Any],
          CombinedVerification.hasCompleteTerminalResults(manifest, runID: runID as String),
          manifest["host_handoff"] as? Bool != true,
          let results = manifest["results"] as? [[String: Any]],
          let entry = results.first(where: { $0["bundle_id"] as? String == V3HostProfileRenewalProof.originalHostID }),
          entry["success"] as? Bool == true, V3RefreshProfileEvidence(entry["verification"])?.isRenewed == true,
          let proof = LCHostOperationReadback.proof(operations: operations.map { $0 }, runID: runID as String,
              installed: installed, binding: binding as String, startedAt: startedAt as Date, manifest: manifest, entry: entry) else { return payload }
    manifest["host_main_profile_readback"] = proof
    guard V3HostMainProfileReadback(manifest, entry: entry) != nil else { return payload }
    outer["liveContainerAutoRefreshVerification"] = manifest
    guard let data = try? PropertyListSerialization.data(fromPropertyList: outer, format: .binary, options: 0),
          data.count <= 262_144 else { return payload }
    return data as NSData
}
