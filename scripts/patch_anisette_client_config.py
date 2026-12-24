#!/usr/bin/env python3
"""Expose the embedded service's existing Anisette client-header preferences.

The service binary is retained from the official v6.0.1 IPA. Its exact source
is SideStore dc3f5d7ffc8a21e8ee0fbc1137572e782f0bd223 (official builder
02eef205's ci/issues-native/candidate-graph.json). Its AnisetteConfigManager
reads customAnisetteClientInfo/customAnisetteUserAgent before file/default
values. A one-shot startup request writes those existing preferences inside
the service process; no changes to the embedded service binary are needed.

Run after patch_signing_state_reset.py, which installs the device-local
Keychain rewrite and the bounded service-retirement helper.
"""
from __future__ import annotations

from pathlib import Path
import sys

try:
    from ._anisette_client_config_service import HOOK_HELPERS
    from ._anisette_client_config_ui import ROW_OLD, ROW_NEW, SHELL_INSERT_ANCHOR, SHELL_ADDITIONS
except ImportError:
    from _anisette_client_config_service import HOOK_HELPERS
    from _anisette_client_config_ui import ROW_OLD, ROW_NEW, SHELL_INSERT_ANCHOR, SHELL_ADDITIONS

MARKER = "LC_ANISETTE_CLIENT_CONFIG_V1"
HOOKS_REL = Path("SideStoreSupport/SideStoreHooks.m")
BRIDGE_REL = Path("SideStoreSupport/SideStore.swift")
SHELL_REL = Path("LiveContainerSwiftUI/Views/V3UnifiedShell.swift")

SWIFT_SUPPORT = r'''// LC_ANISETTE_CLIENT_CONFIG_V1: established metadata configuration only.
public struct LCAnisetteClientHeaders: Equatable {
    public let serverURL: String
    public let clientInfo: String
    public let userAgent: String?

    public init(serverURL: String, clientInfo: String, userAgent: String?) {
        self.serverURL = serverURL
        self.clientInfo = clientInfo
        self.userAgent = userAgent
    }
}

public enum LCAnisetteClientConfigError: Error, LocalizedError {
    case invalidServer, invalidResponse, invalidHeaders, busy
    case serviceUnavailable, outcomeUnknown
    case httpStatus(Int), network(Int), rejected(String)

    public var errorDescription: String? {
        switch self {
        case .invalidServer: return "Select an HTTPS Anisette server without a username, password, query or fragment."
        case .invalidResponse: return "The server did not return a supported client configuration."
        case .invalidHeaders: return "Client Info is required. Header values must contain printable ASCII without newlines (Client Info: 1024 bytes; User-Agent: 512 bytes)."
        case .busy: return "Wait for the current sign-in, refresh or settings operation to finish."
        case .serviceUnavailable: return "The previous SideStore service has not stopped. Try again after it exits."
        case .outcomeUnknown: return "The service did not confirm the change. Read the next sign-in diagnostic before trying again."
        case .httpStatus(let status): return "Fetching the client configuration returned HTTP \(status)."
        case .network(let code): return "Unable to fetch the client configuration (network code \(code))."
        case .rejected(let code): return "The service could not complete the change (\(code))."
        }
    }
}

private final class LCAnisetteMetadataRedirectPolicy: NSObject, URLSessionTaskDelegate {
    func urlSession(_ session: URLSession, task: URLSessionTask,
                    willPerformHTTPRedirection response: HTTPURLResponse,
                    newRequest request: URLRequest,
                    completionHandler: @escaping (URLRequest?) -> Void) {
        completionHandler(nil)
    }
}

public enum LCAnisetteClientMetadata {
    public static func validHeaders(clientInfo: String, userAgent: String?) -> Bool {
        validHeader(clientInfo, maximum: 1024) &&
            (userAgent.map { validHeader($0, maximum: 512) } ?? true)
    }

    private static func validHeader(_ value: String, maximum: Int) -> Bool {
        !value.trimmingCharacters(in: .whitespaces).isEmpty && value.utf8.count <= maximum &&
            value.utf8.allSatisfy { $0 >= 32 && $0 <= 126 }
    }

    public static func configurationURL(serverURL: String) throws -> URL {
        guard validHeader(serverURL, maximum: 2048),
              let parts = URLComponents(string: serverURL),
              parts.scheme?.lowercased() == "https",
              let host = parts.host, !host.isEmpty,
              parts.user == nil, parts.password == nil,
              parts.query == nil, parts.fragment == nil,
              parts.port.map({ (1...65535).contains($0) }) ?? true,
              let base = parts.url else { throw LCAnisetteClientConfigError.invalidServer }
        return base.appendingPathComponent("v3").appendingPathComponent("client_info")
    }

    public static func decode(_ data: Data, serverURL: String) throws -> LCAnisetteClientHeaders {
        _ = try configurationURL(serverURL: serverURL)
        guard !data.isEmpty, data.count <= 16_384,
              let object = (try? JSONSerialization.jsonObject(with: data)) as? [String: Any] else {
            throw LCAnisetteClientConfigError.invalidResponse
        }
        func value(_ keys: [String], required: Bool) throws -> String? {
            var found: String?
            for key in keys where object[key] != nil {
                guard let next = object[key] as? String else { throw LCAnisetteClientConfigError.invalidHeaders }
                if let found, next != found { throw LCAnisetteClientConfigError.invalidHeaders }
                found = next
            }
            if required && found == nil { throw LCAnisetteClientConfigError.invalidHeaders }
            return found
        }
        let clientInfo = try value(["client_info", "clientInfo", "X-Mme-Client-Info"], required: true)!
        let userAgent = try value(["user_agent", "userAgent", "User-Agent"], required: false)
        guard validHeaders(clientInfo: clientInfo, userAgent: userAgent) else {
            throw LCAnisetteClientConfigError.invalidHeaders
        }
        return LCAnisetteClientHeaders(serverURL: serverURL, clientInfo: clientInfo, userAgent: userAgent)
    }

    public static func fetch(serverURL: String) async throws -> LCAnisetteClientHeaders {
        let url = try configurationURL(serverURL: serverURL)
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 10
        config.timeoutIntervalForResource = 15
        config.httpShouldSetCookies = false
        config.urlCache = nil
        let session = URLSession(configuration: config, delegate: LCAnisetteMetadataRedirectPolicy(),
                                 delegateQueue: nil)
        defer { session.invalidateAndCancel() }
        var request = URLRequest(url: url)
        request.setValue("application/json", forHTTPHeaderField: "Accept")
        do {
            let (bytes, response) = try await session.bytes(for: request)
            defer { bytes.task.cancel() }
            guard let http = response as? HTTPURLResponse else { throw LCAnisetteClientConfigError.invalidResponse }
            guard http.statusCode == 200 else { throw LCAnisetteClientConfigError.httpStatus(http.statusCode) }
            guard http.url == url,
                  http.expectedContentLength <= 16_384,
                  http.mimeType == "application/json" || http.mimeType?.hasSuffix("+json") == true else {
                throw LCAnisetteClientConfigError.invalidResponse
            }
            var data = Data()
            for try await byte in bytes {
                try Task.checkCancellation()
                guard data.count < 16_384 else { throw LCAnisetteClientConfigError.invalidResponse }
                data.append(byte)
            }
            return try decode(data, serverURL: serverURL)
        } catch let error as LCAnisetteClientConfigError {
            throw error
        } catch is CancellationError {
            throw CancellationError()
        } catch {
            throw LCAnisetteClientConfigError.network((error as NSError).code)
        }
    }
}

'''

BRIDGE_METHODS = r'''    // LC_ANISETTE_CLIENT_CONFIG_V1: the service owns its preferences and Keychain.
    fileprivate var lcAnisetteClientMaintenanceOwner: String?

    fileprivate func lcCheckAnisetteClientMaintenanceAccess(owner: String? = nil) throws {
        guard lcAnisetteClientMaintenanceOwner == nil || lcAnisetteClientMaintenanceOwner == owner else {
            throw LCAnisetteClientConfigError.busy
        }
    }

    public func applyEmbeddedAnisetteClientHeaders(_ headers: LCAnisetteClientHeaders) async throws {
        _ = try LCAnisetteClientMetadata.configurationURL(serverURL: headers.serverURL)
        guard LCAnisetteClientMetadata.validHeaders(clientInfo: headers.clientInfo, userAgent: headers.userAgent) else {
            throw LCAnisetteClientConfigError.invalidHeaders
        }
        var payload: [String: Any] = ["serverURL": headers.serverURL, "clientInfo": headers.clientInfo]
        if let userAgent = headers.userAgent { payload["userAgent"] = userAgent }
        try await performEmbeddedAnisetteClientMaintenance(action: "apply", payload: payload)
    }

    public func resetEmbeddedAnisetteADI(serverURL: String) async throws {
        guard !serverURL.isEmpty else { throw LCAnisetteClientConfigError.invalidServer }
        try await performEmbeddedAnisetteClientMaintenance(action: "resetADI", payload: ["serverURL": serverURL])
    }

    private func performEmbeddedAnisetteClientMaintenance(action: String, payload: [String: Any]) async throws {
        guard !isMutating else { throw LCAnisetteClientConfigError.busy }
        let requestID = UUID().uuidString
        // Reserve before the first suspension so login/refresh cannot start while
        // a service carrying the old preferences is being retired.
        activeMutation = requestID
        lcAnisetteClientMaintenanceOwner = requestID
        defer {
            if activeMutation == requestID { activeMutation = nil }
            if lcAnisetteClientMaintenanceOwner == requestID { lcAnisetteClientMaintenanceOwner = nil }
        }
        let home = getenv("LC_HOME_PATH").flatMap { String(validatingUTF8: $0) }
        let storage = try CombinedServiceConnection.resolveHost(home)
            .appendingPathComponent("Documents/SideStore", isDirectory: true)
        let requestURL = storage.appendingPathComponent(".LCAnisetteClientConfigRequestV1.plist")
        let resultURL = storage.appendingPathComponent(".LCAnisetteClientConfigResultV1.plist")
        try FileManager.default.createDirectory(at: storage, withIntermediateDirectories: true)
        // Do not overwrite an unconsumed earlier request whose outcome is unknown.
        guard !FileManager.default.fileExists(atPath: requestURL.path) else {
            throw LCAnisetteClientConfigError.outcomeUnknown
        }
        let quietUntil = Date().addingTimeInterval(3)
        while !pending.isEmpty && Date() < quietUntil {
            try await Task.sleep(nanoseconds: 50_000_000)
        }
        guard pending.isEmpty else { throw LCAnisetteClientConfigError.busy }
        RefreshHandler.shared.v3_stopService()
        disconnected()
        guard await RefreshHandler.shared.lc_waitForAnisetteClientMaintenanceRetirement() else {
            throw LCAnisetteClientConfigError.serviceUnavailable
        }
        // Cancellation before publishing this request is harmless. Once published,
        // finish the handshake rather than ambiguously cancelling a local change.
        try Task.checkCancellation()
        try? FileManager.default.removeItem(at: resultURL)
        var request = payload
        request["version"] = 1
        request["requestID"] = requestID
        request["action"] = action
        let encoded = try PropertyListSerialization.data(fromPropertyList: request, format: .binary, options: 0)
        guard encoded.count <= 8192 else { throw LCAnisetteClientConfigError.invalidHeaders }
        try encoded.write(to: requestURL, options: .atomic)
        let handshake = Task { @MainActor in
            do {
                try await RefreshHandler.shared.ensureServiceConnected(lcAnisetteMaintenanceOwner: requestID)
            } catch {
                // A failed readiness handshake can follow a completed startup
                // action. Its correlated receipt still proves that local change.
            }
        }
        // This unstructured task does not inherit caller cancellation. Keep the
        // reservation until startup has finished and its receipt can be read.
        await handshake.value
        guard let data = try? Data(contentsOf: resultURL), data.count <= 8192,
              let result = (try? PropertyListSerialization.propertyList(from: data, format: nil)) as? [String: Any],
              Self.strictInt(result["version"]) == 1,
              result["requestID"] as? String == requestID,
              result["action"] as? String == action,
              let succeeded = Self.strictBool(result["success"]) else {
            // Remove only an unconsumed request from this exact attempt. A future
            // process must never apply it after the user has seen an unknown result.
            if let bytes = try? Data(contentsOf: requestURL), bytes == encoded {
                try? FileManager.default.removeItem(at: requestURL)
            }
            throw LCAnisetteClientConfigError.outcomeUnknown
        }
        try? FileManager.default.removeItem(at: resultURL)
        guard succeeded else {
            let known = ["invalidRequest", "serverSelectionChanged", "remoteDisabled",
                         "preferencesWriteFailed", "preferencesRollbackFailed", "keychainRecoveryPending",
                         "keychainReadFailed", "keychainDeleteFailed", "keychainVerificationFailed",
                         "requestReadFailed", "requestTooLarge", "requestConsumeFailed"]
            let reported = result["errorCode"] as? String ?? "invalidRequest"
            throw LCAnisetteClientConfigError.rejected(known.contains(reported) ? reported : "invalidRequest")
        }
        guard (action == "apply" && Self.strictBool(result["clientInfoApplied"]) == true &&
                Self.strictBool(result["userAgentApplied"]) == (payload["userAgent"] != nil) &&
                Self.strictBool(result["adiReset"]) == false) ||
              (action == "resetADI" && Self.strictBool(result["adiReset"]) == true &&
                Self.strictBool(result["clientInfoApplied"]) == false &&
                Self.strictBool(result["userAgentApplied"]) == false) else {
            throw LCAnisetteClientConfigError.outcomeUnknown
        }
    }

'''

CONNECTION_OLD = "    func ensureServiceConnected() async throws {"
CONNECTION_NEW = """    func ensureServiceConnected(lcAnisetteMaintenanceOwner: String? = nil) async throws {
        try V3ServiceBridge.shared.lcCheckAnisetteClientMaintenanceAccess(owner: lcAnisetteMaintenanceOwner)"""
CONNECTION_FINISH_OLD = "        try await service.ensureConnected()"
CONNECTION_FINISH_NEW = """        // A read may have entered before maintenance began and then suspended
        // while an earlier launch retired. Recheck immediately before launching.
        try V3ServiceBridge.shared.lcCheckAnisetteClientMaintenanceAccess(owner: lcAnisetteMaintenanceOwner)
        try await service.ensureConnected()"""
RETIREMENT_HELPER = """    // LC_ANISETTE_CLIENT_CONFIG_V1: late launch callbacks can still create a
    // process after cancellation. Both that callback and the old PID must settle
    // before a request for the replacement process is published.
    func lc_waitForAnisetteClientMaintenanceRetirement() async -> Bool {
        let until = Date().addingTimeInterval(3)
        while Date() < until &&
            (retiringRequestPending != nil || (retiringPID > 0 && getpgid(retiringPID) > 0)) {
            try? await Task.sleep(nanoseconds: 50_000_000)
            if Task.isCancelled { return false }
        }
        return retiringRequestPending == nil &&
            (retiringPID <= 0 || getpgid(retiringPID) <= 0) && sideStorePid == 0
    }

"""


def replace_once(text: str, old: str, new: str, label: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"{label}: expected one anchor, found {text.count(old)}")
    return text.replace(old, new, 1)


def patch_repository(root: Path) -> bool:
    paths = [HOOKS_REL, BRIDGE_REL, SHELL_REL]
    original = {rel: (root / rel).read_text(encoding="utf-8") for rel in paths}
    hooks, bridge, shell = (original[rel] for rel in paths)
    if any(MARKER in text for text in original.values()):
        complete = (HOOK_HELPERS in hooks and
                    "LCPerformRequestedAnisetteClientMaintenance(container);" in hooks and
                    SWIFT_SUPPORT in bridge and BRIDGE_METHODS in bridge and
                    CONNECTION_NEW in bridge and CONNECTION_FINISH_NEW in bridge and RETIREMENT_HELPER in bridge and
                    SHELL_ADDITIONS in shell and ROW_NEW in shell)
        if not complete:
            raise ValueError("Partial Anisette client configuration patch; use pristine pinned inputs")
        return False
    hooks = replace_once(hooks, "static void LCPrepareEmbeddedSideStoreKeychain(void) {",
                         HOOK_HELPERS + "\nstatic void LCPrepareEmbeddedSideStoreKeychain(void) {", "service helpers")
    call = "        LCPerformRequestedSigningStateReset(container, migrated);"
    hooks = replace_once(hooks, call, call + "\n        LCPerformRequestedAnisetteClientMaintenance(container);", "service startup")
    anchor = "// V3_HOST_COMMAND_BRIDGE_V1\n@MainActor\npublic final class V3ServiceBridge {"
    bridge = replace_once(bridge, anchor, SWIFT_SUPPORT + anchor, "host support")
    anchor = "    public func resetEmbeddedSigningState(fullReset: Bool,"
    bridge = replace_once(bridge, anchor, BRIDGE_METHODS + anchor, "host bridge")
    bridge = replace_once(bridge, CONNECTION_OLD, RETIREMENT_HELPER + CONNECTION_NEW, "connection admission")
    bridge = replace_once(bridge, CONNECTION_FINISH_OLD, CONNECTION_FINISH_NEW, "connection recheck")
    shell = replace_once(shell, ROW_OLD, ROW_NEW, "settings entry")
    shell = replace_once(shell, SHELL_INSERT_ANCHOR, SHELL_ADDITIONS + "\n" + SHELL_INSERT_ANCHOR, "settings view")
    # Compute all outputs before writing, so upstream anchor drift cannot leave a
    # partially patched tree that the following workflow step could compile.
    for rel, text in zip(paths, [hooks, bridge, shell]):
        (root / rel).write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Usage: patch_anisette_client_config.py <LiveContainer source>")
    changed = patch_repository(Path(sys.argv[1]))
    print("Anisette client configuration patch " + ("applied" if changed else "already applied"))
