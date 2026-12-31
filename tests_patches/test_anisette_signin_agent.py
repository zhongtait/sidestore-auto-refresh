"""Run the inactive fork SideSign comparison, save and restore against a local service double."""
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

from scripts import patch_anisette_client_config as patch
from tests.support.product_sources import declaration_end


def declaration(signature):
    source = patch.SHELL_ADDITIONS
    start = source.index(signature)
    return source[start:declaration_end(source, start)]


HARNESS = r'''
import Foundation
__SUPPORT__
__AGENT__

private enum CombinedFailure {
    static func validatedSigningContext(_ raw: [String: String]) -> [String: String]? {
        raw["invalid"] == nil ? raw : nil
    }
}
private enum Guidance {
    __HINT__
}

private typealias Document = [String: [String: String]]
private let original: Document = [
    "grandSlam": ["service": "service", "headerVersion": "version", "authApp": "app", "userAgent": "before"],
    "appleAuth": ["appIDKey": "key", "userAgent": "apple-agent"],
    "developerServices": ["clientID": "client", "protocolVersion": "version",
                          "servicesProtocolVersion": "v1", "userAgent": "developer-agent"]
]

@MainActor private final class V3ServiceBridge {
    static let shared = V3ServiceBridge()
    var config = original
    var operations: [String] = []
    var isMutating = false
    var mode = ""
    func applyEmbeddedAnisetteClientHeaders(_ headers: LCAnisetteClientHeaders) async throws {
        operations.append("apply")
        if mode == "failed-save" { throw LCAnisetteClientConfigError.outcomeUnknown }
    }
    func request(operation: String, payload: [String: Any]? = nil) async throws -> [String: Any] {
        operations.append(operation)
        switch operation {
        case "sidesignGet":
            precondition(payload == nil)
            if mode == "malformed" { return ["config": "{}"] }
            if mode == "busy-during-read" { isMutating = true }
        case "sidesignSet":
            precondition(payload?.count == 1)
            let json = payload!["config"] as! String
            precondition(json.utf8.count <= 8192)
            config = try JSONDecoder().decode(Document.self, from: Data(json.utf8))
            if mode == "lost-reply" { throw LCAnisetteClientConfigError.outcomeUnknown }
            if mode == "wrong-field" { config["appleAuth"]?["userAgent"] = "unexpected" }
            if mode == "not-saved" { config = original }
        default: fatalError("Unexpected operation")
        }
        return ["config": String(decoding: try JSONEncoder().encode(config), as: UTF8.self)]
    }
}

@MainActor private final class Editor {
    let store = Settings()
    let status = Status()
    var editorServerURL: String? = "https://selected.example.invalid"
    var clientInfo = "test-client"
    var userAgent = "after"
    var busy = false
    var message = ""
    var notice = ""
    var signInAgent: LCAnisetteSignInAgent?
    final class Settings {
        var loaded = true
        var message = ""
        var strings = ["menuAnisetteURL": "https://selected.example.invalid"]
        var bools = ["useOnDeviceAnisette": false]
        func load() async {}
    }
    final class Status {
        var authenticationActive = false
        var loading = false
        func reload() {}
    }
    func copy(_ en: String, _ cn: String, _ tw: String) -> String { en }
    func errorMessage(_ error: Error) -> String { "error" }
    __EDITOR_METHODS__
    func save() async { await saveHeaders() }
    func confirm() async { await changeSignInAgent(signInAgent!) }
}

@main private struct Test {
    @MainActor static func main() async {
        var failure: [String: Any] = ["stage": "authentication", "sourceStep": "appleAuthentication"]
        let fields = ["typed_error": "sideSignServerReportedError", "server_code": "-29004"]
        precondition(!Guidance.showSignInHint(failure))
        failure["signingContext"] = fields
        precondition(Guidance.showSignInHint(failure))
        for (key, value) in [("invalid", "true"), ("server_code", "-22406"), ("typed_error", "other")] {
            var changed = fields
            changed[key] = value
            failure["signingContext"] = changed
            precondition(!Guidance.showSignInHint(failure))
        }
        failure["signingContext"] = fields
        failure["sourceStep"] = "anisetteFetch"
        precondition(!Guidance.showSignInHint(failure))

        let bridge = V3ServiceBridge.shared
        func reset(_ mode: String = "") -> Editor {
            bridge.mode = mode
            bridge.isMutating = false
            bridge.operations = []
            bridge.config = original
            return Editor()
        }
        let editor = reset()
        await editor.save()
        precondition(bridge.operations == ["apply", "sidesignGet"] && bridge.config == original)
        precondition(editor.signInAgent?.current == "before" && editor.signInAgent?.proposed == "after")
        bridge.config["appleAuth"]?["appIDKey"] = "edited-elsewhere"
        var expected = bridge.config
        expected["grandSlam"]?["userAgent"] = "after"
        await editor.confirm()
        precondition(bridge.config == expected && editor.signInAgent?.restoring == true)
        precondition(bridge.operations == ["apply", "sidesignGet", "sidesignGet", "sidesignSet"])
        expected["grandSlam"]?["userAgent"] = "before"
        await editor.confirm()
        precondition(bridge.config == expected && editor.signInAgent?.restoring == false)
        precondition(editor.message.isEmpty && !editor.busy)

        for mode in ["empty", "failed-save", "malformed", "unsupported", "too-large", "invalid-agent"] {
            let e = reset(mode)
            switch mode {
            case "empty": e.userAgent = ""
            case "unsupported": bridge.config["grandSlam"]?["unknown"] = "new-field"
            case "too-large": bridge.config["appleAuth"]?["appIDKey"] = String(repeating: "x", count: 8193)
            case "invalid-agent": bridge.config["grandSlam"]?["userAgent"] = "invalid\nvalue"
            default: break
            }
            await e.save()
            precondition(e.signInAgent == nil && !bridge.operations.contains("sidesignSet"))
            precondition(e.message.isEmpty == (mode == "empty"))
            if mode == "empty" || mode == "failed-save" { precondition(bridge.operations == ["apply"]) }
        }
        for mode in ["server", "offline", "on-device", "client", "agent", "busy", "busy-during-read",
                     "changed", "already-equal", "encoded-too-large"] {
            let e = reset()
            if mode == "already-equal" { e.userAgent = "before" }
            if mode == "encoded-too-large" { e.userAgent = String(repeating: "x", count: 512) }
            await e.save()
            bridge.mode = mode
            switch mode {
            case "server": e.store.strings["menuAnisetteURL"] = "https://other.example.invalid"
            case "offline": e.store.bools["isAnisetteOfflineMode"] = true
            case "on-device": e.store.bools["useOnDeviceAnisette"] = true
            case "client": e.clientInfo = "changed"
            case "agent": e.userAgent = "changed"
            case "busy": bridge.isMutating = true
            case "changed": bridge.config["grandSlam"]?["userAgent"] = "changed"
            case "encoded-too-large": bridge.config["appleAuth"]?["appIDKey"] = String(repeating: "x", count: 7600)
            default: break
            }
            let before = bridge.config
            await e.confirm()
            precondition(!bridge.operations.contains("sidesignSet") && !e.message.isEmpty, mode)
            precondition(bridge.config == before && !e.busy)
        }
        for mode in ["lost-reply", "wrong-field", "not-saved"] {
            let e = reset(mode)
            await e.save()
            await e.confirm()
            precondition(e.signInAgent == nil && !e.message.isEmpty && e.notice.isEmpty)
            precondition(bridge.operations == ["apply", "sidesignGet", "sidesignGet", "sidesignSet"])
        }
        print("Sign-in User-Agent checks passed")
    }
}
'''


class AnisetteSignInAgentTests(unittest.TestCase):
    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_review_explicit_change_restore_and_stale_or_unverified_results(self):
        methods = "\n".join(declaration("private " + name) for name in (
            "var selectedServerURL:", "var remoteReady:", "var anotherOperationActive:",
            "var optionalUserAgent:", "var validDraft:", "func matchesDraft(",
            "func beginAction(", "func refreshSelectedServer(", "func saveHeaders(",
            "func changeSignInAgent(",
        ))
        source = (HARNESS.replace("__SUPPORT__", patch.SWIFT_SUPPORT)
                  .replace("__AGENT__", declaration("@MainActor\nprivate struct LCAnisetteSignInAgent:"))
                  .replace("__HINT__", declaration("static func showSignInHint("))
                  .replace("__EDITOR_METHODS__", methods))
        with tempfile.TemporaryDirectory(prefix="lc-signin-agent-") as tmp:
            root = Path(tmp)
            harness = root / "agent.swift"
            binary = root / "agent"
            harness.write_text(source, encoding="utf-8")
            result = subprocess.run(["swiftc", "-parse-as-library", "-module-cache-path", str(root / "cache"),
                                     str(harness), "-o", str(binary)], capture_output=True, text=True, timeout=90)
            self.assertEqual(result.returncode, 0, result.stderr)
            run = subprocess.run([str(binary)], capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stdout + run.stderr)
            self.assertIn("Sign-in User-Agent checks passed", run.stdout)
