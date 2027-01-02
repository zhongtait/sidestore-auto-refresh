// OS/device doubles with the retained service's stored field names and generic
// NSObject superclass. The real injected init observer must discover instances
// and the real Swift adapter must extract their settled fields in an -O build.
struct TestDeviceProfile {
    let uuid: UUID
    let bundleIdentifier: String
    let teamIdentifier: String
    let creationDate: Date
    let expirationDate: Date
    let data: Data
}
struct TestRefreshVerification {
    enum ProfileStore { case matched, unavailable, mismatch }
    enum Renewal { case extended, unchanged, shortened, unknown }
    var profileStore = ProfileStore.matched
    var renewal = Renewal.extended
    var certificate = "valid"
    var installAcknowledged = true
    var mutationDispatched = true
}
class TestOperationContext {
    let bundleIdentifier = V3HostProfileRenewalProof.originalHostID
    var customBundleIdentifier: String? = "installed.host"
    var isPreservationRefresh = false
    var isCellularRefreshGroup = false
    var verifiedRefreshCertificate: (serial: String, data: Data, expiry: Date)?
    var refreshVerification: TestRefreshVerification? = TestRefreshVerification()
    var provisioningProfiles: [String: TestDeviceProfile]?
}
class TestBaseOperation<Context, Result>: NSObject {
    private(set) var context: Context!
    init(context: Context) {
        super.init()
        self.context = context
    }
}
final class RefreshAppOperation: TestBaseOperation<TestOperationContext, NSObject> {
    static var alive = 0
    override init(context: TestOperationContext) { super.init(context: context); Self.alive += 1 }
    deinit { Self.alive -= 1 }
    private(set) var observedBaselineProfiles: [TestDeviceProfile]?
    func baseline(_ values: [TestDeviceProfile]?) { observedBaselineProfiles = values }
}

func makeObservations(_ root: URL) throws -> [String: [String: Any]] {
    let now = Date(timeIntervalSince1970: floor(Date().timeIntervalSince1970))
    let old = now.addingTimeInterval(6 * 86400), new = old.addingTimeInterval(86400)
    let created = now.addingTimeInterval(-60)
    let certificate = Data("test-certificate".utf8)
    func profile(_ expiry: Date, bundle: String = "installed.host", team: String = "TEAM",
                 cert: Data = certificate, uuid: UUID = UUID()) throws -> TestDeviceProfile {
        let raw: [String: Any] = ["UUID": uuid.uuidString, "TeamIdentifier": [team],
            "ApplicationIdentifierPrefix": ["PREFIX"], "DeveloperCertificates": [cert],
            "Entitlements": ["application-identifier": "PREFIX." + bundle],
            "CreationDate": created, "ExpirationDate": expiry]
        var data = Data("test-profile-metadata".utf8)
        data.append(try PropertyListSerialization.data(fromPropertyList: raw, format: .xml, options: 0))
        return TestDeviceProfile(uuid: uuid, bundleIdentifier: bundle, teamIdentifier: team, creationDate: created,
                                 expirationDate: expiry, data: data)
    }
    let before = try profile(old), extended = try profile(new), shortened = try profile(old.addingTimeInterval(-3600))
    let extensionBefore = try profile(old.addingTimeInterval(-86400), bundle: "installed.host.widget")
    let bundleURL = root.appendingPathComponent("Host.app")
    try FileManager.default.createDirectory(at: bundleURL, withIntermediateDirectories: true)
    try PropertyListSerialization.data(fromPropertyList: ["CFBundleIdentifier": "installed.host"], format: .xml, options: 0)
        .write(to: bundleURL.appendingPathComponent("Info.plist"))
    try before.data.write(to: bundleURL.appendingPathComponent("embedded.mobileprovision"))
    var observations: [String: [String: Any]] = [:]
    let cases = ["stale-cache", "advanced", "shortened", "certificate-cap", "newer-baseline",
        "missing-baseline", "unavailable-baseline", "post-error", "mismatched-post", "no-ack",
        "malformed", "oversized", "wrong-team", "wrong-cert", "wrong-run", "no-operation",
        "duplicate-operation", "overlap", "missing-profile", "metadata-mismatch", "preservation"]
    for scenario in cases {
        precondition(RefreshAppOperation.alive == 0, "Completed observers must release retained operations")
        let run = UUID().uuidString
        let token = TestBegin(run, bundleURL)
        precondition(!TestIsInvalid(token), "Observer should be installed for the real Swift class")
        let context = TestOperationContext()
        context.verifiedRefreshCertificate = ("serial", certificate, scenario == "certificate-cap" ?
            old.addingTimeInterval(-3600) : new.addingTimeInterval(86400))
        var wanted = scenario == "stale-cache" ? before : (scenario == "shortened" ? shortened : extended)
        if scenario == "wrong-team" { wanted = try profile(new, team: "OTHER") }
        if scenario == "wrong-cert" { wanted = try profile(new, cert: Data("other".utf8)) }
        context.provisioningProfiles = ["installed.host": wanted]
        if scenario == "post-error" { context.refreshVerification?.profileStore = .unavailable }
        if scenario == "mismatched-post" { context.refreshVerification?.profileStore = .mismatch }
        if scenario == "no-ack" { context.refreshVerification?.installAcknowledged = false }
        if scenario == "missing-profile" { context.provisioningProfiles = nil }
        if scenario == "preservation" { context.isPreservationRefresh = true }
        var baseline = [before, extensionBefore]
        if scenario == "newer-baseline" { baseline.append(extended) }
        if scenario == "missing-baseline" { baseline = [extensionBefore] }
        if ["malformed", "oversized", "metadata-mismatch"].contains(scenario) {
            baseline = [TestDeviceProfile(uuid: before.uuid, bundleIdentifier: before.bundleIdentifier,
                teamIdentifier: before.teamIdentifier, creationDate: before.creationDate,
                expirationDate: scenario == "metadata-mismatch" ? new : old,
                data: scenario == "oversized" ? Data(repeating: 0, count: 1_048_577) :
                    (scenario == "malformed" ? Data("bad".utf8) : before.data))]
        }
        if scenario != "no-operation" {
            let operation = RefreshAppOperation(context: context)
            operation.baseline(scenario == "unavailable-baseline" ? nil : baseline)
            precondition(TestCaptureCount(token) == 1, "NSObject init must capture the Swift generic subclass")
            if scenario == "duplicate-operation" {
                let duplicate = RefreshAppOperation(context: context); duplicate.baseline(baseline)
                precondition(TestCaptureCount(token) == 2)
            }
        }
        if scenario == "overlap" { precondition(TestIsInvalid(TestBegin(UUID().uuidString, bundleURL))) }
        let entry: [String: Any] = ["bundle_id": V3HostProfileRenewalProof.originalHostID, "success": true,
            "previous_expiration_date": old.addingTimeInterval(-86400),
            "expiration_date": wanted.expirationDate, "refreshed_date": wanted.creationDate,
            "verification": ["version": 1, "mutationDispatched": true, "installAcknowledged": true,
                "profileStore": "matched", "certificate": "valid", "renewal": "extended"]]
        let manifest: [String: Any] = ["version": 2, "schema": "LiveContainerRefreshManifestV2",
            "run_id": scenario == "wrong-run" ? UUID().uuidString : run, "date": Date(),
            "requested_ids": [V3HostProfileRenewalProof.originalHostID], "expected_ids": [V3HostProfileRenewalProof.originalHostID],
            "skipped_ids": [String](), "results": [entry]]
        let payload = try PropertyListSerialization.data(fromPropertyList: ["liveContainerAutoRefreshVerification": manifest],
                                                         format: .binary, options: 0)
        let observed = TestFinish(token, payload)!
        observations[scenario] = try PropertyListSerialization.propertyList(from: observed, format: nil) as? [String: Any]
        precondition(TestFinish(token, payload) == payload, "A completed session cannot be reused")
    }
    return observations
}
