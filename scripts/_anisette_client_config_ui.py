"""SwiftUI fragments for the explicit remote Anisette client configuration editor."""

SHELL_INSERT_ANCHOR = "struct V3SideSignView: View {"
ROW_OLD = '                V3TextRow(store: store, title: "Custom Anisette URL Override", key: "customAnisetteURL")'
ROW_NEW = ROW_OLD + "\n                LCAnisetteClientConfigLink()"
LOGIN_OLD = "        if !auth.diagnosticProviderResults.isEmpty {"
LOGIN_NEW = r'''        if !auth.isSignedIn,
           let failure = auth.state == "failed" ? auth.terminalDiagnosticFailure : visiblePromptFailure,
           let hint = LCAnisetteClientConfigCopy.signInHelp(failure, locale: displayLocale) {
            Text(verbatim: hint)
                .font(.footnote).foregroundColor(.secondary)
        }
''' + LOGIN_OLD

SHELL_ADDITIONS = r'''// LC_ANISETTE_CLIENT_CONFIG_V1: explicit configuration for the selected server.
// These strings are absent from the shipped host catalog. Render them verbatim.
private enum LCAnisetteClientConfigCopy {
    static func signInHelp(_ failure: [String: Any], locale: Locale) -> String? {
        if showSignInHint(failure) {
            return text(
                "Apple rejected sign-in (-29004). If you used Configured Remote Server, compare the Anisette and SideSign User-Agents in Settings → Services → Anisette Servers → Client configuration. Keep your account and pairing data.",
                "Apple 拒绝了登录（-29004）。若使用「已配置的远程服务器」，可在「设置 → 服务 → Anisette 服务器 → 客户端配置」中对照 Anisette 和 SideSign 的 User-Agent。请保留账户和配对数据。",
                "Apple 拒絕登入（-29004）。若使用「已設定的遠端伺服器」，可在「設定 → 服務 → Anisette 伺服器 → 用戶端設定」中比對 Anisette 和 SideSign 的 User-Agent。請保留帳號和配對資料。",
                locale: locale)
        }
        // The canonical encoder validates signingContext. Do not infer a cause
        // from the message or from its fallback stage/code for missing fields.
        guard failure["stage"] as? String == "authentication",
              failure["code"] as? String == "failed",
              V3AuthFailureDiagnosticsPolicy.diagnosticCode(for: failure) == "SS-AUTH-C11-S03-T01-A00"
        else { return nil }
        return text(
            "The server reported an error during Apple sign-in. This ID alone does not indicate a wrong password. Check server_code in Technical details.",
            "Apple 登录时服务器返回错误。仅凭此编号无法判断密码是否有误。请展开「技术详细信息」查看 server_code。",
            "Apple 登入時伺服器回報錯誤。僅憑此編號無法判斷密碼是否有誤。請展開「技術詳細資訊」查看 server_code。",
            locale: locale)
    }

    static func showSignInHint(_ failure: [String: Any]) -> Bool {
        guard failure["stage"] as? String == "authentication",
              failure["sourceStep"] as? String == "appleAuthentication",
              let raw = failure["signingContext"] as? [String: String],
              let fields = CombinedFailure.validatedSigningContext(raw) else { return false }
        return fields["typed_error"] == "sideSignServerReportedError" && fields["server_code"] == "-29004"
    }

    static func text(_ english: String, _ simplified: String, _ traditional: String, locale: Locale) -> String {
        switch V3AppLanguage.resolve(locale.identifier) {
        case .simplifiedChinese: return simplified
        case .traditionalChinese: return traditional
        default: return english
        }
    }
}

private struct LCAnisetteClientConfigLink: View {
    @Environment(\.locale) private var displayLocale
    var body: some View {
        NavigationLink { LCAnisetteClientConfigView() } label: {
            Text(verbatim: LCAnisetteClientConfigCopy.text(
                "Client configuration", "客户端配置", "用戶端設定", locale: displayLocale))
        }
    }
}

// SideSign 3036cfb7 Authentication.swift takes the configured remote login's
// User-Agent from grandSlam, independently of Anisette's User-Agent. Use the
// existing service commands. Never give a metadata server a SideSign document.
@MainActor
private struct LCAnisetteSignInAgent: Equatable {
    let headers: LCAnisetteClientHeaders
    let current: String
    let proposed: String
    let restoring: Bool

    enum Failure: Error { case unavailable, changed, unverified }
    private typealias Config = [String: [String: String]]

    private static func decode(_ reply: [String: Any]) throws -> Config {
        guard let json = reply["config"] as? String, json.utf8.count <= 8192,
              let config = try? JSONDecoder().decode(Config.self, from: Data(json.utf8)),
              config.count == 3,
              let grandSlam = config["grandSlam"], let apple = config["appleAuth"],
              let services = config["developerServices"],
              Set(grandSlam.keys) == ["service", "headerVersion", "authApp", "userAgent"],
              Set(apple.keys) == ["appIDKey", "userAgent"],
              Set(services.keys) == ["clientID", "protocolVersion", "servicesProtocolVersion", "userAgent"] else {
            throw Failure.unavailable
        }
        return config
    }

    private static func read() async throws -> Config {
        let bridge = V3ServiceBridge.shared
        guard !bridge.isMutating else { throw LCAnisetteClientConfigError.busy }
        let reply = try await bridge.request(operation: "sidesignGet")
        return try decode(reply)
    }

    static func review(_ headers: LCAnisetteClientHeaders) async throws -> Self {
        guard let proposed = headers.userAgent,
              LCAnisetteClientMetadata.validHeaders(clientInfo: headers.clientInfo, userAgent: proposed) else {
            throw Failure.unavailable
        }
        let config = try await read()
        guard let current = config["grandSlam"]?["userAgent"],
              LCAnisetteClientMetadata.validHeaders(clientInfo: headers.clientInfo, userAgent: current) else {
            throw Failure.unavailable
        }
        return Self(headers: headers, current: current, proposed: proposed, restoring: false)
    }

    func apply() async throws -> Self {
        // Merge into a fresh document, never replay a snapshot from the editor.
        var config = try await Self.read()
        guard current != proposed, config["grandSlam"]?["userAgent"] == current else {
            throw Failure.changed
        }
        config["grandSlam"]?["userAgent"] = proposed
        // Match the service's JSONEncoder so its readback fits the same limit.
        let data = try JSONEncoder().encode(config)
        guard data.count <= 8192 else { throw Failure.unavailable }
        try Task.checkCancellation()
        guard !V3ServiceBridge.shared.isMutating else { throw LCAnisetteClientConfigError.busy }
        // The packaged sidesignSet command reloads the saved file for its reply.
        // A lost or mismatched reply must not cause an automatic retry or undo.
        guard let reply = try? await V3ServiceBridge.shared.request(operation: "sidesignSet",
                  payload: ["config": String(decoding: data, as: UTF8.self)]),
              (try? Self.decode(reply)) == config else { throw Failure.unverified }
        return Self(headers: headers, current: proposed, proposed: current, restoring: !restoring)
    }
}

@MainActor
struct LCAnisetteClientConfigView: View {
    @Environment(\.locale) private var displayLocale
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @StateObject private var store = V3SettingsStore()
    @State private var clientInfo = ""
    @State private var userAgent = ""
    @State private var editorServerURL: String?
    @State private var message = ""
    @State private var notice = ""
    @State private var busy = false
    @State private var confirmReset = false
    @State private var signInAgent: LCAnisetteSignInAgent?
    @State private var confirmAgent = false

    private var selectedServerURL: String { store.strings["menuAnisetteURL"] ?? "" }
    private var remoteReady: Bool {
        store.loaded && store.message.isEmpty && !selectedServerURL.isEmpty &&
            store.bools["useOnDeviceAnisette"] == false && store.bools["isAnisetteOfflineMode"] != true
    }
    private var anotherOperationActive: Bool {
        status.authenticationActive || status.loading || V3ServiceBridge.shared.isMutating
    }
    private var optionalUserAgent: String? { userAgent.isEmpty ? nil : userAgent }
    private var validDraft: Bool {
        editorServerURL == selectedServerURL &&
            LCAnisetteClientMetadata.validHeaders(clientInfo: clientInfo, userAgent: optionalUserAgent)
    }
    private func matchesDraft(_ agent: LCAnisetteSignInAgent) -> Bool {
        remoteReady && validDraft && agent.headers.serverURL == selectedServerURL &&
            agent.headers.clientInfo == clientInfo && agent.headers.userAgent == optionalUserAgent
    }
    private func copy(_ english: String, _ simplified: String, _ traditional: String) -> String {
        LCAnisetteClientConfigCopy.text(english, simplified, traditional, locale: displayLocale)
    }

    var body: some View {
        List {
            if !message.isEmpty {
                Section { Text(verbatim: message).font(.footnote).foregroundColor(.red).textSelection(.enabled) }
            }
            if !notice.isEmpty {
                Section { Text(verbatim: notice).font(.footnote).foregroundColor(.secondary).textSelection(.enabled) }
            }
            connectionSection
            editorSection
            if let agent = signInAgent, matchesDraft(agent) {
                signInSection(agent)
            }
            resetSection
        }
        .listStyle(.insetGrouped)
        .navigationTitle(copy("Client configuration", "客户端配置", "用戶端設定"))
        .task { await reloadSettings() }
        .onChange(of: selectedServerURL) { newValue in
            signInAgent = nil
            clientInfo = ""
            userAgent = ""
            editorServerURL = newValue.isEmpty ? nil : newValue
            notice = ""
        }
        .confirmationDialog(
            Text(verbatim: copy("Reset local adi.pb?", "重置本机 adi.pb？", "重設此裝置的 adi.pb？")),
            isPresented: $confirmReset, titleVisibility: .visible
        ) {
            Button(role: .destructive) { Task { await resetADI() } } label: {
                Text(verbatim: copy("Reset adi.pb", "重置 adi.pb", "重設 adi.pb"))
            }
            Button(role: .cancel) {} label: {
                Text(verbatim: copy("Cancel", "取消", "取消"))
            }
        } message: {
            Text(verbatim: copy(
                "This clears only this device's saved adi.pb and restarts the service to clear its cache. Your account, certificate, device identifier and saved request headers are preserved. The next sign-in acquires new Anisette data.",
                "仅清除本机保存的 adi.pb，并重启服务以清空其缓存。保留账户、证书、设备标识符和已保存的请求头。下次登录会重新获取 Anisette 数据。",
                "只清除此裝置儲存的 adi.pb，並重新啟動服務以清空其快取。保留帳號、憑證、裝置識別碼和已儲存的要求標頭。下次登入會重新取得 Anisette 資料。"))
        }
    }

    private var connectionSection: some View {
        Section {
            if busy { ProgressView() }
            if !selectedServerURL.isEmpty {
                Text(verbatim: selectedServerURL).font(.footnote).textSelection(.enabled)
            }
            if !remoteReady && !busy {
                Text(verbatim: copy(
                    "Return to Anisette Servers, turn off On-Device Anisette and Offline Mode, then select a remote server.",
                    "请返回 Anisette 服务器页面，关闭设备端 Anisette 和离线模式，再选择远程服务器。",
                    "請返回 Anisette 伺服器頁面，關閉裝置端 Anisette 和離線模式，再選擇遠端伺服器。"))
                    .font(.footnote).foregroundColor(.secondary)
            }
            if anotherOperationActive && !busy {
                Text(verbatim: copy(
                    "Wait for the current sign-in, refresh or other operation to finish.",
                    "请等待当前登录、刷新或其他操作完成。",
                    "請等待目前的登入、重新整理或其他操作完成。"))
                    .font(.footnote).foregroundColor(.secondary)
            }
            Button { Task { await fetchHeaders() } } label: {
                Text(verbatim: copy("Fetch from selected server", "从所选服务器获取", "從所選伺服器取得"))
            }
            .disabled(busy || !remoteReady || anotherOperationActive)
            Button { Task { await reloadSettings() } } label: {
                Text(verbatim: copy("Reload server selection", "重新读取服务器选择", "重新讀取伺服器選擇"))
            }
            .disabled(busy || anotherOperationActive)
        } header: {
            Text(verbatim: copy("Selected server", "所选服务器", "所選伺服器"))
        } footer: {
            Text(verbatim: copy(
                "Fetch loads the server's Client Info for review. You can edit it before saving. Saving applies these headers to remote Anisette; it does not start a sign-in.",
                "获取后会显示服务器的 Client Info，保存前可以编辑。保存会将请求头用于远程 Anisette，不会自动发起登录。",
                "取得後會顯示伺服器的 Client Info，儲存前可以編輯。儲存會將要求標頭用於遠端 Anisette，不會自動發起登入。"))
        }
    }

    private var editorSection: some View {
        Section {
            Text(verbatim: "Client Info").font(.subheadline)
            TextEditor(text: $clientInfo)
                .font(.system(.caption, design: .monospaced))
                .frame(minHeight: 90)
                .autocapitalization(.none)
                .disableAutocorrection(true)
                .disabled(busy || !remoteReady || anotherOperationActive)
                .accessibilityLabel(Text(verbatim: "Client Info"))
            Text(verbatim: "User-Agent").font(.subheadline)
            TextField(copy("Leave blank to keep the current value", "留空以保留当前值", "留空以保留目前的值"), text: $userAgent)
                .font(.system(.caption, design: .monospaced))
                .autocapitalization(.none)
                .disableAutocorrection(true)
                .disabled(busy || !remoteReady || anotherOperationActive)
                .accessibilityLabel(Text(verbatim: "User-Agent"))
            Button { Task { await saveHeaders() } } label: {
                Text(verbatim: copy("Save overrides", "保存覆盖配置", "儲存覆寫設定"))
            }
            .disabled(busy || !remoteReady || anotherOperationActive || !validDraft)
        } header: {
            Text(verbatim: copy("Request headers", "请求头", "要求標頭"))
        } footer: {
            Text(verbatim: copy(
                "Saving restarts SideStore. Leave User-Agent blank to keep its current value. Save a nonempty value to compare it with the separate SideSign sign-in setting below.",
                "保存会重启 SideStore。User-Agent 留空会保留当前值。填入并保存后，可在下方与 SideSign 单独使用的登录 User-Agent 对照。",
                "儲存會重新啟動 SideStore。User-Agent 留空會保留目前的值。填入並儲存後，可在下方與 SideSign 個別使用的登入 User-Agent 比對。"))
        }
    }

    private func signInSection(_ agent: LCAnisetteSignInAgent) -> some View {
        let action = agent.restoring
            ? copy("Restore previous User-Agent", "恢复原登录 User-Agent", "還原原本的登入 User-Agent")
            : copy("Use saved User-Agent for sign-in", "将已保存的 User-Agent 用于登录", "將已儲存的 User-Agent 用於登入")
        return Section {
            Text(verbatim: agent.current).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
            if agent.current == agent.proposed {
                Text(verbatim: copy("Matches the saved Anisette value.", "与已保存的 Anisette 值一致。", "與已儲存的 Anisette 值一致。"))
                    .font(.footnote).foregroundColor(.secondary)
            } else {
                Text(verbatim: agent.restoring ? copy("Previous value", "原值", "原本的值") :
                        copy("Saved Anisette value", "已保存的 Anisette 值", "已儲存的 Anisette 值"))
                    .font(.subheadline)
                Text(verbatim: agent.proposed).font(.system(.caption, design: .monospaced)).textSelection(.enabled)
                Button { confirmAgent = true } label: { Text(verbatim: action) }
                    .disabled(busy || anotherOperationActive)
                    .confirmationDialog(Text(verbatim: action), isPresented: $confirmAgent, titleVisibility: .visible) {
                        Button { Task { await changeSignInAgent(agent) } } label: { Text(verbatim: action) }
                        Button(role: .cancel) {} label: { Text(verbatim: copy("Cancel", "取消", "取消")) }
                    } message: {
                        Text(verbatim: copy(
                            "Only grandSlam.userAgent in SideSign will change. This setting applies across servers. No sign-in or reset will run.",
                            "只修改 SideSign 的 grandSlam.userAgent。此设置在不同服务器间共用，不会发起登录或重置。",
                            "只修改 SideSign 的 grandSlam.userAgent。此設定在不同伺服器間共用，不會啟動登入或重設。"))
                    }
            }
        } header: {
            Text(verbatim: copy("Current SideSign sign-in User-Agent", "当前 SideSign 登录 User-Agent", "目前的 SideSign 登入 User-Agent"))
        } footer: {
            Text(verbatim: copy(
                "Configured Remote Server uses this SideSign setting. Remote Mac manages its own value. Keep a copy of your original value before leaving this page.",
                "「已配置的远程服务器」登录使用此设置。Remote Mac 使用自己的值。离开本页前请记下原值，以便之后恢复。",
                "「已設定的遠端伺服器」登入使用此設定。Remote Mac 使用自己的值。離開本頁前請記下原本的值，以便之後還原。"))
        }
    }

    private var resetSection: some View {
        Section {
            Button(role: .destructive) { confirmReset = true } label: {
                Text(verbatim: copy("Reset only adi.pb", "仅重置 adi.pb", "只重設 adi.pb"))
            }
            .disabled(busy || !remoteReady || anotherOperationActive)
        } footer: {
            Text(verbatim: copy(
                "Use this after saving a different client configuration when you need newly acquired Anisette data. Account credentials, certificates and saved headers are retained. Retry sign-in manually afterward.",
                "保存不同的客户端配置后，如需重新获取 Anisette 数据，可使用此操作。保留账户凭据、证书和已保存的请求头，完成后请手动重试登录。",
                "儲存不同的用戶端設定後，如需重新取得 Anisette 資料，可使用此操作。保留帳號登入資料、簽署憑證和已儲存的要求標頭，完成後請手動重試登入。"))
        }
    }

    private func reloadSettings() async {
        guard !busy else {
            message = errorMessage(LCAnisetteClientConfigError.busy)
            return
        }
        busy = true
        defer { busy = false }
        await store.load()
        if store.loaded && store.message.isEmpty {
            editorServerURL = selectedServerURL.isEmpty ? nil : selectedServerURL
            message = ""
        } else {
            message = copy("Could not read the server selection. Try Reload server selection again.",
                           "无法读取服务器选择，请再次点击「重新读取服务器选择」。",
                           "無法讀取伺服器選擇，請再次點選「重新讀取伺服器選擇」。")
        }
    }

    private func beginAction() -> Bool {
        guard !busy && !anotherOperationActive else {
            message = errorMessage(LCAnisetteClientConfigError.busy)
            return false
        }
        message = ""
        notice = ""
        busy = true
        return true
    }

    private func refreshSelectedServer() async throws -> String {
        await store.load()
        guard store.loaded && store.message.isEmpty else { throw LCAnisetteClientConfigError.serviceUnavailable }
        guard remoteReady else { throw LCAnisetteClientConfigError.invalidServer }
        return selectedServerURL
    }

    private func fetchHeaders() async {
        guard beginAction() else { return }
        defer { busy = false }
        do {
            let selected = try await refreshSelectedServer()
            let headers = try await LCAnisetteClientMetadata.fetch(serverURL: selected)
            guard try await refreshSelectedServer() == selected, headers.serverURL == selected else {
                throw LCAnisetteClientConfigError.invalidServer
            }
            signInAgent = nil
            editorServerURL = selected
            clientInfo = headers.clientInfo
            userAgent = headers.userAgent ?? ""
            notice = copy("Fetched. Review or edit the values, then choose Save overrides.",
                          "已获取。请检查或编辑内容，再点击「保存覆盖配置」。",
                          "已取得。請檢查或編輯內容，再點選「儲存覆寫設定」。")
        } catch { message = errorMessage(error) }
    }

    private func saveHeaders() async {
        guard beginAction() else { return }
        defer { busy = false }
        let capturedServer = editorServerURL
        let capturedClientInfo = clientInfo
        let capturedUserAgent = optionalUserAgent
        do {
            let selected = try await refreshSelectedServer()
            guard capturedServer == selected else { throw LCAnisetteClientConfigError.invalidServer }
            guard LCAnisetteClientMetadata.validHeaders(clientInfo: capturedClientInfo, userAgent: capturedUserAgent) else {
                throw LCAnisetteClientConfigError.invalidHeaders
            }
            let headers = LCAnisetteClientHeaders(serverURL: selected, clientInfo: capturedClientInfo, userAgent: capturedUserAgent)
            signInAgent = nil
            try await V3ServiceBridge.shared.applyEmbeddedAnisetteClientHeaders(headers)
            notice = copy("Anisette overrides saved. SideSign sign-in settings are unchanged.",
                          "Anisette 覆盖配置已保存，SideSign 登录设置未更改。",
                          "Anisette 覆寫設定已儲存，SideSign 登入設定未變更。")
            if headers.userAgent != nil {
                do {
                    signInAgent = try await LCAnisetteSignInAgent.review(headers)
                } catch {
                    message = copy("Could not compare the sign-in User-Agent. Check grandSlam.userAgent in SideSign Configuration.",
                                   "无法对照登录 User-Agent，请在「SideSign 配置」中检查 grandSlam.userAgent。",
                                   "無法比對登入 User-Agent，請在「SideSign 設定」中檢查 grandSlam.userAgent。")
                }
            }
            status.reload()
        } catch { message = errorMessage(error) }
    }

    private func changeSignInAgent(_ agent: LCAnisetteSignInAgent) async {
        guard beginAction() else { return }
        defer { busy = false }
        do {
            guard try await refreshSelectedServer() == agent.headers.serverURL,
                  signInAgent == agent, matchesDraft(agent) else {
                throw LCAnisetteClientConfigError.invalidServer
            }
            signInAgent = try await agent.apply()
            notice = copy("SideSign sign-in User-Agent saved and verified. To test it, select only Configured Remote Server under Advanced diagnostics.",
                          "SideSign 登录 User-Agent 已保存并核验。测试时请在「高级诊断」中只选「已配置的远程服务器」。",
                          "SideSign 登入 User-Agent 已儲存並驗證。測試時請在「進階診斷」中只選「已設定的遠端伺服器」。")
        } catch let error as LCAnisetteClientConfigError {
            message = errorMessage(error)
        } catch {
            signInAgent = nil
            message = copy("SideSign could not confirm the change. Check grandSlam.userAgent in SideSign Configuration before trying again.",
                           "未能确认 SideSign 的更改。请先在「SideSign 配置」中核对 grandSlam.userAgent，再决定是否重试。",
                           "無法確認 SideSign 的變更。請先在「SideSign 設定」中核對 grandSlam.userAgent，再決定是否重試。")
        }
    }

    private func resetADI() async {
        guard beginAction() else { return }
        defer { busy = false }
        do {
            let selected = try await refreshSelectedServer()
            try await V3ServiceBridge.shared.resetEmbeddedAnisetteADI(serverURL: selected)
            status.reload()
            notice = copy("Local adi.pb cleared and the service restarted. Saved request headers were kept. Retry sign-in with Configured Remote Server.",
                          "本机 adi.pb 已清除，服务已重启，并保留已保存的请求头。请选择「已配置的远程服务器」重试登录。",
                          "此裝置的 adi.pb 已清除，服務已重新啟動，並保留已儲存的要求標頭。請選擇「已設定的遠端伺服器」重試登入。")
        } catch { message = errorMessage(error) }
    }

    private func errorMessage(_ error: Error) -> String {
        guard let error = error as? LCAnisetteClientConfigError else {
            return copy("The operation could not be completed. Reload the server selection and try again.",
                        "操作未能完成，请重新读取服务器选择后重试。",
                        "操作無法完成，請重新讀取伺服器選擇後重試。")
        }
        switch error {
        case .invalidServer:
            return copy("The selected remote server is missing, unavailable, or changed. Reload the server selection, then fetch or enter the configuration again.",
                        "所选远程服务器未设置、不可用或已改变。请重新读取服务器选择，再次获取或输入配置。",
                        "所選遠端伺服器未設定、無法使用或已變更。請重新讀取伺服器選擇，再次取得或輸入設定。")
        case .invalidResponse:
            return copy("The server did not return a supported client configuration. You can enter Client Info manually.",
                        "服务器未返回支持的客户端配置，可以手动输入 Client Info。",
                        "伺服器未傳回支援的用戶端設定，可以手動輸入 Client Info。")
        case .invalidHeaders:
            return copy("Client Info is missing, or a value is too long or contains unsupported characters. Remove line breaks and check the values.",
                        "Client Info 未填写，或某个值过长、包含不支持的字符。请去除换行并检查内容。",
                        "Client Info 未填寫，或某個值過長、包含不支援的字元。請移除換行並檢查內容。")
        case .httpStatus(let code):
            return copy("Configuration fetch failed with HTTP ", "获取配置失败，HTTP ", "取得設定失敗，HTTP ") + String(code) + "."
        case .network(let code):
            return copy("Could not connect to the selected server. Network code: ", "无法连接所选服务器，网络代码：", "無法連接所選伺服器，網路代碼：") + String(code)
        case .busy:
            return copy("Wait for the current sign-in, refresh or other operation to finish, then try again.",
                        "请等待当前登录、刷新或其他操作完成后重试。",
                        "請等待目前的登入、重新整理或其他操作完成後重試。")
        case .serviceUnavailable:
            return copy("Could not read the SideStore service settings. Reload the server selection and try again.",
                        "无法读取 SideStore 服务设置，请重新读取服务器选择后重试。",
                        "無法讀取 SideStore 服務設定，請重新讀取伺服器選擇後重試。")
        case .outcomeUnknown:
            return copy("The service did not confirm the result. Reopen this page before retrying; do not assume the operation succeeded.",
                        "服务未能确认操作结果。请重新打开此页面后再尝试，不应视为操作已成功。",
                        "服務未能確認操作結果。請重新開啟此頁面後再嘗試，不應視為操作已成功。")
        case .rejected(let code):
            return copy("The service rejected the operation. Code: ", "服务拒绝了操作，代码：", "服務拒絕了操作，代碼：") + String(code.prefix(48))
        }
    }
}

'''
