"""Run the inactive fork client metadata parser and service bridge without Apple IO."""
from __future__ import annotations

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts import patch_anisette_client_config as patch
from scripts import patch_signing_state_reset as signing


HARNESS = r'''
import Foundation
import CoreFoundation
import Darwin

__PRODUCTION_SUPPORT__

@MainActor enum Fixture {
    static var root = URL(fileURLWithPath: "/unused-test-path")
    static var mode = "success"
    static var raceOutcome = "not-attempted"
    static var raceOwnerPreserved = false
    static var ordinaryConnectionOutcome = "not-attempted"
    static var wrongOwnerOutcome = "not-attempted"
    static var matchingOwnerAllowed = false
    static var callerTask: Task<Void, Never>?
    static var cancelledAfterPublication = false
    static var handshakeCancelled = false
    static var storage: URL { root.appendingPathComponent("Documents/SideStore", isDirectory: true) }
    static var requestURL: URL { storage.appendingPathComponent(".LCAnisetteClientConfigRequestV1.plist") }
    static var resultURL: URL { storage.appendingPathComponent(".LCAnisetteClientConfigResultV1.plist") }
}

@MainActor enum CombinedServiceConnection {
    static func resolveHost(_ ignoredHome: String?) throws -> URL { Fixture.root }
}

@MainActor final class FixtureServiceConnection {
    var connector: (() async throws -> Void)?
    func ensureConnected() async throws {
        if Fixture.mode == "cancel-after-publish" {
            Fixture.cancelledAfterPublication = FileManager.default.fileExists(atPath: Fixture.requestURL.path)
            Fixture.callerTask?.cancel()
        }
        try await connector?()
    }
}

@MainActor final class RefreshHandler {
    static let shared = RefreshHandler()
    var sideStorePid: Int32 = 0
    var retiringPID: Int32 = 0
    var launchID: UUID?
    var retiringRequestPending: String?
    var stopCount = 0
    var ownerProbe: (() -> Bool)?
    var whileWaiting: (() async -> Void)?
    var afterConnectionAdmission: (() async -> Void)?
    var leaseChecks: [Bool] = []
    let service = FixtureServiceConnection()
    func v3_stopService() {
        stopCount += 1
        leaseChecks.append(ownerProbe?() == true)
        retiringPID = sideStorePid
        sideStorePid = 0
        if ["race", "late-old-launch", "late-launch-settles"].contains(Fixture.mode) {
            retiringRequestPending = "late-launch-callback"
        }
        if Fixture.mode == "race" || Fixture.mode == "late-launch-settles" {
            Task { @MainActor in
                leaseChecks.append(ownerProbe?() == true)
                if let whileWaiting { await whileWaiting() }
                leaseChecks.append(ownerProbe?() == true)
                retiringRequestPending = nil
            }
        }
    }
__PRODUCTION_RETIREMENT_HELPER__
__PRODUCTION_CONNECTION_ADMISSION__
        if let afterConnectionAdmission { await afterConnectionAdmission() }
__PRODUCTION_CONNECTION_RECHECK__
    }
}

@MainActor final class V3ServiceBridge {
    static let shared = V3ServiceBridge()
    var activeMutation: String?
    var pending: Set<String> = []
    var isMutating: Bool { activeMutation != nil }
    var connectCount = 0
    var disconnectCount = 0
    var capturedRequests: [[String: Any]] = []
    var leaseChecks: [Bool] = []

    static func strictInt(_ value: Any?) -> Int? {
        guard let number = value as? NSNumber,
              CFGetTypeID(number) != CFBooleanGetTypeID(),
              !["f", "d"].contains(String(cString: number.objCType)) else { return nil }
        return number.intValue
    }
    static func strictBool(_ value: Any?) -> Bool? {
        guard let number = value as? NSNumber,
              CFGetTypeID(number) == CFBooleanGetTypeID() else { return nil }
        return number.boolValue
    }
    func disconnected() { disconnectCount += 1; leaseChecks.append(isMutating) }
    func connect() async throws {
        connectCount += 1
        leaseChecks.append(isMutating)
        let data = try Data(contentsOf: Fixture.requestURL)
        let request = try PropertyListSerialization.propertyList(from: data, format: nil) as! [String: Any]
        capturedRequests.append(request)
        await Task.yield()
        Fixture.handshakeCancelled = Task.isCancelled
        try Task.checkCancellation()
        leaseChecks.append(isMutating)
        if Fixture.mode == "connect-failure" { throw NSError(domain: "TestConnection", code: 1) }
        if Fixture.mode == "foreign-request" {
            var foreign = request
            foreign["requestID"] = "23EC8C23-4600-4317-84E4-13607710C5C2"
            let bytes = try PropertyListSerialization.data(fromPropertyList: foreign, format: .binary, options: 0)
            try bytes.write(to: Fixture.requestURL, options: .atomic)
            throw NSError(domain: "TestConnection", code: 1)
        }
        try FileManager.default.removeItem(at: Fixture.requestURL)
        if Fixture.mode == "missing-result" { return }
        if Fixture.mode == "malformed-result" {
            try Data("not a plist".utf8).write(to: Fixture.resultURL)
            return
        }
        let applying = request["action"] as? String == "apply"
        var receipt: [String: Any] = [
            "version": 1, "requestID": request["requestID"]!, "action": request["action"]!,
            "success": true, "errorCode": "none", "clientInfoApplied": applying,
            "userAgentApplied": applying && request["userAgent"] != nil, "adiReset": !applying,
        ]
        switch Fixture.mode {
        case "rejected": receipt["success"] = false; receipt["errorCode"] = "serverSelectionChanged"
        case "rejected-unknown-code": receipt["success"] = false; receipt["errorCode"] = "untrusted-server-message"
        case "wrong-request-id": receipt["requestID"] = UUID().uuidString
        case "wrong-action": receipt["action"] = "unrelated"
        case "bool-version": receipt["version"] = true
        case "float-version": receipt["version"] = 1.0
        case "string-success": receipt["success"] = "true"
        case "integer-success": receipt["success"] = 1
        case "integer-flags": receipt["clientInfoApplied"] = applying ? 1 : 0
        case "missing-flags": receipt.removeValue(forKey: "adiReset")
        case "wrong-flags": receipt["adiReset"] = applying
        case "wrong-user-agent-flag": receipt["userAgentApplied"] = !(applying && request["userAgent"] != nil)
        case "oversized-result": receipt["padding"] = String(repeating: "x", count: 8193)
        default: break
        }
        let encoded = try PropertyListSerialization.data(fromPropertyList: receipt, format: .binary, options: 0)
        try encoded.write(to: Fixture.resultURL, options: .atomic)
        if Fixture.mode == "ownership-replaced" {
            activeMutation = "replacement-owner"
            lcAnisetteClientMaintenanceOwner = "replacement-owner"
        }
        if Fixture.mode == "receipt-before-readiness-failure" { throw NSError(domain: "TestReadiness", code: 2) }
    }

__PRODUCTION_BRIDGE_METHODS__
}

func errorName(_ error: Error) -> String {
    guard let error = error as? LCAnisetteClientConfigError else { return "unexpected:\(error)" }
    switch error {
    case .invalidServer: return "invalidServer"
    case .invalidResponse: return "invalidResponse"
    case .invalidHeaders: return "invalidHeaders"
    case .busy: return "busy"
    case .serviceUnavailable: return "serviceUnavailable"
    case .outcomeUnknown: return "outcomeUnknown"
    case .httpStatus(let value): return "httpStatus:\(value)"
    case .network(let value): return "network:\(value)"
    case .rejected(let value): return "rejected:\(value)"
    }
}

func metadataScenarios() throws -> Int {
    var checks = 0
    func check(_ condition: @autoclosure () -> Bool, _ message: String) {
        checks += 1
        precondition(condition(), message)
    }
    func rejects(_ expected: String, _ work: () throws -> Void) {
        do { try work(); preconditionFailure("Expected \(expected)") }
        catch { check(errorName(error) == expected, "Expected \(expected), received \(errorName(error))") }
    }
    func json(_ object: Any) throws -> Data { try JSONSerialization.data(withJSONObject: object) }
    let server = "https://metadata.example.invalid/base/"
    let url = try LCAnisetteClientMetadata.configurationURL(serverURL: server)
    check(url.absoluteString == "https://metadata.example.invalid/base/v3/client_info", "Metadata path must retain base path")
    let portURL = try LCAnisetteClientMetadata.configurationURL(serverURL: "https://metadata.example.invalid:8443/")
    check(portURL.port == 8443, "Explicit HTTPS port must be retained")
    for invalid in ["", "relative/path", "http://metadata.example.invalid", "ftp://metadata.example.invalid",
                    "https:///", "https://user@metadata.example.invalid", "https://user:pass@metadata.example.invalid",
                    "https://metadata.example.invalid/?query=1", "https://metadata.example.invalid/?",
                    "https://metadata.example.invalid/#part", "https://metadata.example.invalid/#",
                    "https://metadata.example.invalid:0/", "https://metadata.example.invalid:65536/",
                    "https://metadata.example.invalid/" + String(repeating: "x", count: 2049)] {
        rejects("invalidServer") { _ = try LCAnisetteClientMetadata.configurationURL(serverURL: invalid) }
    }
    for clientKey in ["client_info", "clientInfo", "X-Mme-Client-Info"] {
        for agentKey in ["user_agent", "userAgent", "User-Agent"] {
            let headers = try LCAnisetteClientMetadata.decode(try json([clientKey: "client", agentKey: "agent"]), serverURL: server)
            check(headers == LCAnisetteClientHeaders(serverURL: server, clientInfo: "client", userAgent: "agent"), "JSON aliases must agree")
        }
    }
    let identical = try LCAnisetteClientMetadata.decode(try json(["client_info": "client", "clientInfo": "client",
        "user_agent": "agent", "User-Agent": "agent"]), serverURL: server)
    check(identical.clientInfo == "client" && identical.userAgent == "agent", "Identical aliases are valid")
    let optional = try LCAnisetteClientMetadata.decode(try json(["client_info": "client",
        "device_id": "must-not-map", "X-Apple-I-MD": "must-not-map"]), serverURL: server)
    check(optional.userAgent == nil && optional.clientInfo == "client", "Only explicit supported headers may be decoded")
    for object: [String: Any] in [
        [:], ["client_info": 1], ["client_info": NSNull()],
        ["client_info": "client", "clientInfo": "different"],
        ["client_info": "client", "userAgent": "agent", "User-Agent": "different"],
        ["client_info": "client", "user_agent": NSNull()],
        ["client_info": "client", "user_agent": false],
    ] {
        rejects("invalidHeaders") { _ = try LCAnisetteClientMetadata.decode(try json(object), serverURL: server) }
    }
    for value in ["", "   ", "line\r\nheader", "null\0byte", "tab\tvalue", "del\u{7f}", "非ASCII", String(repeating: "x", count: 1025)] {
        check(!LCAnisetteClientMetadata.validHeaders(clientInfo: value, userAgent: nil), "Reject invalid Client Info")
        rejects("invalidHeaders") {
            _ = try LCAnisetteClientMetadata.decode(try json(["client_info": value]), serverURL: server)
        }
    }
    for value in ["", "   ", "line\nagent", "tab\tvalue", "非ASCII", String(repeating: "x", count: 513)] {
        check(!LCAnisetteClientMetadata.validHeaders(clientInfo: "client", userAgent: value), "Reject invalid User-Agent")
    }
    check(LCAnisetteClientMetadata.validHeaders(clientInfo: String(repeating: "c", count: 1024),
        userAgent: String(repeating: "u", count: 512)), "Exact header limits are valid")
    for data in [Data(), Data("not JSON".utf8), try json(["array"]), Data(repeating: 32, count: 16385)] {
        rejects("invalidResponse") { _ = try LCAnisetteClientMetadata.decode(data, serverURL: server) }
    }
    var maximumJSON = try json(["client_info": "client"])
    maximumJSON.append(Data(repeating: 32, count: 16384 - maximumJSON.count))
    let maximumHeaders = try LCAnisetteClientMetadata.decode(maximumJSON, serverURL: server)
    check(maximumHeaders.clientInfo == "client", "Exact metadata body limit is valid")
    return checks
}

@main struct AnisetteClientConfigHarness {
    @MainActor static func main() async throws {
        precondition(CommandLine.arguments.count == 4)
        Fixture.root = URL(fileURLWithPath: CommandLine.arguments[1], isDirectory: true)
        Fixture.mode = CommandLine.arguments[2]
        let operation = CommandLine.arguments[3]
        if Fixture.mode == "metadata" {
            let checks = try metadataScenarios()
            print("{\"checks\":\(checks),\"passed\":true}")
            return
        }
        let bridge = V3ServiceBridge.shared
        RefreshHandler.shared.ownerProbe = { bridge.isMutating }
        RefreshHandler.shared.service.connector = { try await bridge.connect() }
        if Fixture.mode == "busy" { bridge.activeMutation = "existing-owner" }
        if Fixture.mode == "stuck-pid" { RefreshHandler.shared.sideStorePid = getpid() }
        if Fixture.mode == "active-launch" { RefreshHandler.shared.launchID = UUID() }
        if Fixture.mode == "existing-request" {
            try FileManager.default.createDirectory(at: Fixture.storage, withIntermediateDirectories: true)
            try Data("earlier-request".utf8).write(to: Fixture.requestURL)
        }
        if Fixture.mode == "race" {
            RefreshHandler.shared.whileWaiting = {
                let previousOwner = bridge.activeMutation
                do { try await bridge.resetEmbeddedAnisetteADI(serverURL: "https://selected.example.invalid/base/"); Fixture.raceOutcome = "success" }
                catch { Fixture.raceOutcome = errorName(error) }
                Fixture.raceOwnerPreserved = bridge.activeMutation == previousOwner
                do { try await RefreshHandler.shared.ensureServiceConnected(); Fixture.ordinaryConnectionOutcome = "success" }
                catch { Fixture.ordinaryConnectionOutcome = errorName(error) }
                do {
                    try await RefreshHandler.shared.ensureServiceConnected(lcAnisetteMaintenanceOwner: "wrong-owner")
                    Fixture.wrongOwnerOutcome = "success"
                } catch { Fixture.wrongOwnerOutcome = errorName(error) }
                do {
                    try bridge.lcCheckAnisetteClientMaintenanceAccess(owner: previousOwner)
                    Fixture.matchingOwnerAllowed = true
                } catch { Fixture.matchingOwnerAllowed = false }
            }
        }
        var headers = LCAnisetteClientHeaders(serverURL: "https://selected.example.invalid/base/",
            clientInfo: "selected-client", userAgent: operation == "optional" ? nil : "selected-agent")
        if Fixture.mode == "invalid-server" {
            headers = LCAnisetteClientHeaders(serverURL: "http://selected.example.invalid/", clientInfo: "client", userAgent: nil)
        }
        if Fixture.mode == "invalid-headers" {
            headers = LCAnisetteClientHeaders(serverURL: "https://selected.example.invalid/", clientInfo: "bad\r\nheader", userAgent: nil)
        }
        if operation == "decoded" {
            let source: [String: Any] = ["clientInfo": "selected-client", "User-Agent": "selected-agent",
                "deviceID": "must-not-map", "localUserID": "must-not-map", "serialNumber": "must-not-map",
                "X-Apple-I-MD": "must-not-map", "identifier": "must-not-map"]
            headers = try LCAnisetteClientMetadata.decode(try JSONSerialization.data(withJSONObject: source),
                serverURL: "https://selected.example.invalid/base/")
        }
        var outcome = "success"
        let caller = Task { @MainActor in
            do {
                if Fixture.mode == "connection-admission-race" {
                    RefreshHandler.shared.afterConnectionAdmission = {
                        bridge.activeMutation = "later-maintenance-owner"
                        bridge.lcAnisetteClientMaintenanceOwner = "later-maintenance-owner"
                    }
                    try await RefreshHandler.shared.ensureServiceConnected()
                } else if operation == "reset" {
                    try await bridge.resetEmbeddedAnisetteADI(serverURL: "https://selected.example.invalid/base/")
                } else {
                    try await bridge.applyEmbeddedAnisetteClientHeaders(headers)
                }
            } catch { outcome = errorName(error) }
        }
        Fixture.callerTask = caller
        await caller.value
        let requestBytes = try? Data(contentsOf: Fixture.requestURL)
        let pendingRequest = requestBytes.flatMap {
            (try? PropertyListSerialization.propertyList(from: $0, format: nil)) as? [String: Any]
        }
        let report: [String: Any] = ["outcome": outcome, "requests": bridge.capturedRequests,
            "connectCount": bridge.connectCount, "disconnectCount": bridge.disconnectCount,
            "stopCount": RefreshHandler.shared.stopCount,
            "activeMutation": bridge.activeMutation as Any? ?? NSNull(),
            "maintenanceOwner": bridge.lcAnisetteClientMaintenanceOwner as Any? ?? NSNull(),
            "leaseChecks": bridge.leaseChecks + RefreshHandler.shared.leaseChecks,
            "requestExists": FileManager.default.fileExists(atPath: Fixture.requestURL.path),
            "resultExists": FileManager.default.fileExists(atPath: Fixture.resultURL.path),
            "pendingRequest": pendingRequest as Any? ?? NSNull(),
            "pendingRaw": requestBytes.flatMap { String(data: $0, encoding: .utf8) } as Any? ?? NSNull(),
            "raceOutcome": Fixture.raceOutcome, "raceOwnerPreserved": Fixture.raceOwnerPreserved,
            "ordinaryConnectionOutcome": Fixture.ordinaryConnectionOutcome,
            "wrongOwnerOutcome": Fixture.wrongOwnerOutcome, "matchingOwnerAllowed": Fixture.matchingOwnerAllowed,
            "callerCancelled": caller.isCancelled, "handshakeCancelled": Fixture.handshakeCancelled,
            "cancelledAfterPublication": Fixture.cancelledAfterPublication]
        let result = try JSONSerialization.data(withJSONObject: report, options: [.sortedKeys])
        print(String(data: result, encoding: .utf8)!)
    }
}
'''


@unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
class AnisetteClientConfigHostTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory(prefix="lc-anisette-host-tests-")
        cls.addClassCleanup(cls.temp.cleanup)
        root = Path(cls.temp.name)
        source = root / "client-config.swift"
        source.write_text(HARNESS.replace("__PRODUCTION_SUPPORT__", patch.SWIFT_SUPPORT)
                          .replace("__PRODUCTION_BRIDGE_METHODS__", patch.BRIDGE_METHODS)
                          .replace("__PRODUCTION_RETIREMENT_HELPER__", signing.RETIREMENT_HELPER)
                          .replace("__PRODUCTION_CONNECTION_ADMISSION__", patch.CONNECTION_NEW)
                          .replace("__PRODUCTION_CONNECTION_RECHECK__", patch.CONNECTION_FINISH_NEW), encoding="utf-8")
        cls.binary = root / "client-config"
        compiled = subprocess.run([
            "swiftc", "-parse-as-library", "-module-cache-path", str(root / "module-cache"),
            str(source), "-o", str(cls.binary),
        ], capture_output=True, text=True, timeout=90)
        if compiled.returncode:
            raise AssertionError(compiled.stdout + compiled.stderr)

    def run_host(self, mode="success", operation="apply"):
        with tempfile.TemporaryDirectory(prefix="lc-anisette-host-run-") as directory:
            execution = subprocess.run([str(self.binary), directory, mode, operation], capture_output=True,
                                       text=True, timeout=10)
            self.assertEqual(execution.returncode, 0, execution.stdout + execution.stderr)
            result = json.loads(execution.stdout)
            if mode != "metadata":
                self.assertTrue(all(result["leaseChecks"]), result)
                if mode not in ("busy", "ownership-replaced", "connection-admission-race"):
                    self.assertIsNone(result["activeMutation"], result)
                    self.assertIsNone(result["maintenanceOwner"], result)
            return result

    def test_metadata_urls_aliases_conflicts_header_limits_and_json_shape(self):
        report = self.run_host("metadata")
        self.assertTrue(report["passed"])
        self.assertGreaterEqual(report["checks"], 55)

    def test_apply_and_optional_user_agent_publish_only_the_allowed_payload(self):
        for operation in ("apply", "optional", "decoded"):
            with self.subTest(operation=operation):
                report = self.run_host(operation=operation)
                self.assertEqual(report["outcome"], "success")
                self.assertEqual((report["stopCount"], report["connectCount"]), (1, 1))
                self.assertFalse(report["requestExists"])
                self.assertFalse(report["resultExists"])
                self.assertEqual(len(report["requests"]), 1)
                request = report["requests"][0]
                expected = {"version", "requestID", "action", "serverURL", "clientInfo"}
                if operation != "optional":
                    expected.add("userAgent")
                self.assertEqual(set(request), expected)
                self.assertEqual(request["version"], 1)
                self.assertEqual(request["action"], "apply")
                self.assertEqual(request["clientInfo"], "selected-client")
                self.assertEqual(request["serverURL"], "https://selected.example.invalid/base/")
                self.assertRegex(request["requestID"], r"^[0-9A-F]{8}-(?:[0-9A-F]{4}-){3}[0-9A-F]{12}$")

    def test_reset_publishes_no_headers_or_identity_fields(self):
        report = self.run_host(operation="reset")
        self.assertEqual(report["outcome"], "success")
        self.assertFalse(report["requestExists"])
        self.assertFalse(report["resultExists"])
        request = report["requests"][0]
        self.assertEqual(set(request), {"version", "requestID", "action", "serverURL"})
        self.assertEqual(request["action"], "resetADI")
        self.assertEqual(request["serverURL"], "https://selected.example.invalid/base/")

    def test_busy_or_invalid_input_does_not_stop_or_start_the_service(self):
        for mode, error in (("busy", "busy"), ("invalid-server", "invalidServer"),
                            ("invalid-headers", "invalidHeaders")):
            with self.subTest(mode=mode):
                report = self.run_host(mode)
                self.assertEqual(report["outcome"], error)
                self.assertEqual((report["stopCount"], report["connectCount"], report["disconnectCount"]), (0, 0, 0))
                self.assertEqual(report["requests"], [])
                self.assertFalse(report["requestExists"])
                if mode == "busy":
                    self.assertEqual(report["activeMutation"], "existing-owner")

    def test_an_unconsumed_previous_request_is_preserved_without_restarting(self):
        report = self.run_host("existing-request")
        self.assertEqual(report["outcome"], "outcomeUnknown")
        self.assertEqual((report["stopCount"], report["connectCount"]), (0, 0))
        self.assertEqual(report["pendingRaw"], "earlier-request")

    def test_still_running_previous_pid_prevents_publication_and_relaunch(self):
        report = self.run_host("stuck-pid")
        self.assertEqual(report["outcome"], "serviceUnavailable")
        self.assertEqual((report["stopCount"], report["connectCount"]), (1, 0))
        self.assertFalse(report["requestExists"])
        self.assertEqual(report["requests"], [])

    def test_correlated_service_rejection_is_reported_with_allowlisted_codes(self):
        report = self.run_host("rejected")
        self.assertEqual(report["outcome"], "rejected:serverSelectionChanged")
        self.assertFalse(report["resultExists"])
        report = self.run_host("rejected-unknown-code")
        self.assertEqual(report["outcome"], "rejected:invalidRequest")

    def test_missing_mismatched_or_untrustworthy_receipts_are_unknown(self):
        modes = ("wrong-request-id", "wrong-action", "bool-version", "float-version", "string-success",
                 "integer-success", "integer-flags", "missing-flags", "wrong-flags", "wrong-user-agent-flag",
                 "missing-result", "malformed-result", "oversized-result")
        for operation in ("apply", "reset"):
            for mode in modes:
                with self.subTest(mode=mode, operation=operation):
                    report = self.run_host(mode, operation)
                    self.assertEqual(report["outcome"], "outcomeUnknown")
                    self.assertFalse(report["requestExists"])

    def test_connection_failure_cleans_up_only_the_matching_unconsumed_request(self):
        report = self.run_host("connect-failure")
        self.assertEqual(report["outcome"], "outcomeUnknown")
        self.assertFalse(report["requestExists"])
        report = self.run_host("foreign-request")
        self.assertEqual(report["outcome"], "outcomeUnknown")
        self.assertTrue(report["requestExists"])
        self.assertEqual(report["pendingRequest"]["requestID"], "23EC8C23-4600-4317-84E4-13607710C5C2")

    def test_success_receipt_survives_a_subsequent_readiness_failure(self):
        report = self.run_host("receipt-before-readiness-failure")
        self.assertEqual(report["outcome"], "success")
        self.assertFalse(report["requestExists"])
        self.assertFalse(report["resultExists"])

    def test_caller_cancellation_after_publication_waits_for_an_uncancelled_service_receipt(self):
        report = self.run_host("cancel-after-publish")
        self.assertEqual(report["outcome"], "success")
        self.assertTrue(report["cancelledAfterPublication"])
        self.assertTrue(report["callerCancelled"])
        self.assertFalse(report["handshakeCancelled"])
        self.assertFalse(report["requestExists"])
        self.assertFalse(report["resultExists"])
        self.assertEqual(len(report["requests"]), 1)

    def test_a_pending_old_launch_prevents_publication_until_it_has_settled(self):
        for mode in ("late-old-launch", "active-launch"):
            with self.subTest(mode=mode):
                report = self.run_host(mode)
                self.assertEqual(report["outcome"], "serviceUnavailable")
                self.assertEqual((report["stopCount"], report["connectCount"]), (1, 0))
                self.assertFalse(report["requestExists"])
                self.assertEqual(report["requests"], [])
        report = self.run_host("late-launch-settles")
        self.assertEqual(report["outcome"], "success")
        self.assertEqual((report["stopCount"], report["connectCount"]), (1, 1))

    def test_mutation_reservation_spans_service_retirement_and_blocks_a_racing_operation(self):
        report = self.run_host("race")
        self.assertEqual(report["outcome"], "success")
        self.assertEqual(report["raceOutcome"], "busy")
        self.assertTrue(report["raceOwnerPreserved"])
        self.assertEqual(report["ordinaryConnectionOutcome"], "busy")
        self.assertEqual(report["wrongOwnerOutcome"], "busy")
        self.assertTrue(report["matchingOwnerAllowed"])
        self.assertEqual((report["stopCount"], report["connectCount"]), (1, 1))
        self.assertEqual(len(report["requests"]), 1)
        self.assertGreaterEqual(len(report["leaseChecks"]), 6)

    def test_cleanup_does_not_release_another_mutation_owner(self):
        report = self.run_host("ownership-replaced")
        self.assertEqual(report["outcome"], "success")
        self.assertEqual(report["activeMutation"], "replacement-owner")
        self.assertEqual(report["maintenanceOwner"], "replacement-owner")

    def test_a_connection_admitted_before_maintenance_is_rechecked_before_launch(self):
        report = self.run_host("connection-admission-race")
        self.assertEqual(report["outcome"], "busy")
        self.assertEqual(report["connectCount"], 0)
        self.assertFalse(report["requestExists"])
        self.assertEqual(report["activeMutation"], "later-maintenance-owner")
        self.assertEqual(report["maintenanceOwner"], "later-maintenance-owner")


if __name__ == "__main__":
    unittest.main()
