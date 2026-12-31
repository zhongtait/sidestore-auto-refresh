#!/usr/bin/env python3
"""Legacy patch retained for comparison only. The IPA uses upstream sign-in.

Patch LiveContainerSwiftUI V3UnifiedShell.swift to auto-sync Anisette servers.

In upstream SideStore, useOnDeviceAnisette defaults to true, so AppDelegate's
daily boot sync (`if !useOnDeviceAnisette`) never runs on fresh installs, and
V3AnisetteView only calls `anisetteList` without triggering `anisetteSync`
when the server list is empty.

This patch makes:
1. V3SideStoreStatusStore trigger a background `anisetteSync` after connecting
   if remote Anisette is in use (On-Device Anisette and Offline Mode disabled)
   and `anisetteList` is empty (with 60s retry cooldown if transient
   network/startup errors fail at launch). `anisetteSync` takes the status write
   lease, so it is not started when nothing reads the server list.
2. V3SettingsStore trigger `anisetteSync` when disabling `useOnDeviceAnisette`
   or `isAnisetteOfflineMode` if the local server list is still empty.
3. V3AnisetteView auto-sync on load (or when turning off Offline Mode /
   On-Device Anisette after initial load) whenever the local server list is
   empty, and reload immediately on `V3AnisetteServersDidAutoSync`.
4. Render only `menuAnisetteURL` as selected and offer a switch action for
   other available servers; upstream's `active` list is availability, not
   the selected endpoint. Re-read settings after sync/reset.
5. Initialize the diagnostic login provider sequence when enabling it, show
   the actual selected providers, and explain/disable an invalid submission
   instead of silently returning. Fresh installs may only offer Remote Mac
   and On-Device until On-Device Anisette is turned off in settings.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_ANISETTE_AUTOSYNC_V1"
V3_SHELL_REL = Path("LiveContainerSwiftUI/Views/V3UnifiedShell.swift")

STATUS_FIELDS_OLD = """    private var authReadinessEventGeneration: UInt64 = 0
    private var authReadinessObservationTask: Task<Void, Never>?"""

STATUS_FIELDS_NEW = """    private var authReadinessEventGeneration: UInt64 = 0
    private var authReadinessObservationTask: Task<Void, Never>?
    // LC_ANISETTE_AUTOSYNC_V1
    private var anisetteAutoSyncCompleted = false
    private var anisetteAutoSyncLastAttemptAt: Date?
    private var anisetteAutoSyncTask: Task<Void, Never>?

    private func scheduleAnisetteAutoSyncIfNeeded() {
        guard !anisetteAutoSyncCompleted, anisetteAutoSyncTask == nil,
              connected, loadActivity == .idle, presentation == nil,
              !authenticationActive, !coordinatedMutationActive else { return }
        if let last = anisetteAutoSyncLastAttemptAt, Date().timeIntervalSince(last) < 60 { return }
        anisetteAutoSyncTask = Task { [weak self] in
            await self?.performAnisetteAutoSyncIfNeeded()
        }
    }

    private func performAnisetteAutoSyncIfNeeded() async {
        defer { anisetteAutoSyncTask = nil }
        do {
            // On-device and offline Anisette never read the server list, and the
            // sync holds the status write lease; turning either off syncs instead.
            let settingsReply = try await V3ServiceBridge.shared.request(operation: "settingsGet")
            let bools = settingsReply["bools"] as? [String: Bool] ?? [:]
            guard bools["useOnDeviceAnisette"] == false, bools["isAnisetteOfflineMode"] != true else {
                anisetteAutoSyncCompleted = true
                return
            }
            let listReply = try await V3ServiceBridge.shared.request(operation: "anisetteList")
            let existing = listReply["servers"] as? [[String: Any]] ?? []
            guard existing.isEmpty else {
                anisetteAutoSyncCompleted = true
                return
            }
            guard connected, loadActivity == .idle, presentation == nil,
                  !authenticationActive, !coordinatedMutationActive,
                  !V3ServiceBridge.shared.isMutating else {
                return
            }
            anisetteAutoSyncLastAttemptAt = Date()
            _ = try await V3ServiceBridge.shared.request(operation: "anisetteSync")
            anisetteAutoSyncCompleted = true
            NotificationCenter.default.post(name: Notification.Name("V3AnisetteServersDidAutoSync"), object: nil)
        } catch {
            anisetteAutoSyncLastAttemptAt = Date()
        }
    }"""

PERFORM_SNAPSHOT_OLD = """        // V3_SETUP_FACT_OBSERVATION_V1: only after an authoritative snapshot has
        // landed, so observation never runs against a disconnected store.
        observeSetupFactsIfNeeded()
        return outcome"""

PERFORM_SNAPSHOT_NEW = """        // V3_SETUP_FACT_OBSERVATION_V1: only after an authoritative snapshot has
        // landed, so observation never runs against a disconnected store.
        observeSetupFactsIfNeeded()
        scheduleAnisetteAutoSyncIfNeeded()
        return outcome"""

SETTINGS_BOOL_OLD = """                if writeGenerations.isCurrent(generation, for: key) {
                    confirmedBools[key] = value
                } else {
                    pendingWriteReconciliation.insert(key)
                }"""

SETTINGS_BOOL_NEW = """                if writeGenerations.isCurrent(generation, for: key) {
                    confirmedBools[key] = value
                    if (key == "useOnDeviceAnisette" || key == "isAnisetteOfflineMode") && !value {
                        Task {
                            try? await Task.sleep(nanoseconds: 50_000_000)
                            await autoSyncAnisetteIfEmpty()
                        }
                    }
                } else {
                    pendingWriteReconciliation.insert(key)
                }"""

SETTINGS_HELPERS_OLD = """    func setString(_ key: String, _ value: String) {"""

SETTINGS_HELPERS_NEW = """    @MainActor
    private func autoSyncAnisetteIfEmpty() async {
        guard !V3ServiceBridge.shared.isMutating else { return }
        do {
            let listReply = try await V3ServiceBridge.shared.request(operation: "anisetteList")
            let existing = listReply["servers"] as? [[String: Any]] ?? []
            guard existing.isEmpty else { return }
            let settingsReply = try await V3ServiceBridge.shared.request(operation: "settingsGet")
            let bools = settingsReply["bools"] as? [String: Bool] ?? [:]
            guard bools["isAnisetteOfflineMode"] != true,
                  !V3ServiceBridge.shared.isMutating else { return }
            _ = try await V3ServiceBridge.shared.request(operation: "anisetteSync")
            NotificationCenter.default.post(name: Notification.Name("V3AnisetteServersDidAutoSync"), object: nil)
        } catch {
            // Best-effort sync after toggling Anisette preferences.
        }
    }
    func setString(_ key: String, _ value: String) {"""

ANISETTE_STATE_OLD = """    @State private var remoteBusy = false
    @State private var confirmRemoteReset = false
    @State private var serverRequestOwners = V3AsyncRequestOwnerState()"""

ANISETTE_STATE_NEW = """    @State private var remoteBusy = false
    @State private var confirmRemoteReset = false
    @State private var selectedServerURL: String?
    @State private var didAutoSync = false
    @State private var didInitialLoad = false
    @State private var serverRequestOwners = V3AsyncRequestOwnerState()"""

ANISETTE_TASK_OLD = """        .task {
            await store.load()
            await reload()
        }
        .onDisappear { serverRequestOwners.invalidate() }"""

ANISETTE_TASK_NEW = """        .task {
            await store.load()
            await reload()
            await autoSyncIfNeeded()
            didInitialLoad = true
        }
        .onChange(of: store.bools["isAnisetteOfflineMode"]) { offline in
            guard didInitialLoad, offline != true else { return }
            Task {
                try? await Task.sleep(nanoseconds: 150_000_000)
                await autoSyncIfNeeded(force: true)
            }
        }
        .onChange(of: store.bools["useOnDeviceAnisette"]) { useOnDevice in
            guard didInitialLoad, useOnDevice == false else { return }
            Task {
                try? await Task.sleep(nanoseconds: 150_000_000)
                await autoSyncIfNeeded(force: true)
            }
        }
        .onReceive(NotificationCenter.default.publisher(for: Notification.Name("V3AnisetteServersDidAutoSync"))) { _ in
            Task { await reload() }
        }
        .onDisappear { serverRequestOwners.invalidate() }"""

ANISETTE_RELOAD_END_OLD = """        } catch {
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            message = V3FailureGuidance.message(error)
        }
    }
    private func remote(_ operation: String) async {"""

ANISETTE_RELOAD_END_NEW = """        } catch {
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            message = V3FailureGuidance.message(error)
        }
    }
    private func autoSyncIfNeeded(force: Bool = false) async {
        guard (force || !didAutoSync), !remoteBusy, servers.isEmpty, message.isEmpty,
              store.loaded, store.bools["isAnisetteOfflineMode"] != true,
              !V3ServiceBridge.shared.isMutating else { return }
        didAutoSync = true
        await remote("anisetteSync")
    }
    private func remote(_ operation: String) async {"""

ANISETTE_ROW_OLD = """                ForEach(servers) { server in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text(server.name).font(.headline)
                            Spacer()
                            if server.active {
                                Text("Active").font(.caption.weight(.bold)).foregroundColor(.green)
                            }
                        }"""

ANISETTE_ROW_NEW = """                ForEach(servers) { server in
                    // LC_ANISETTE_SELECTED_SERVER_V1: `active` means available;
                    // Read the saved selection separately from optimistic editor values.
                    let selected = !server.hidden && !server.address.isEmpty && selectedServerURL == server.address
                    VStack(alignment: .leading, spacing: 2) {
                        if selected {
                            Label {
                                Text(server.name).font(.headline)
                            } icon: {
                                Image(systemName: "checkmark.circle.fill").foregroundColor(.green)
                            }
                            Text("Active").font(.subheadline.weight(.medium))
                        } else {
                            Text(server.name).font(.headline)
                        }"""

ANISETTE_SELECTION_ACTION_OLD = "                        if !server.active && !server.hidden {"
ANISETTE_SELECTION_ACTION_NEW = "                        if server.active && !server.hidden && !selected {"

ANISETTE_LIST_RELOAD_OLD = '''            let reply = try await V3ServiceBridge.shared.request(operation: "anisetteList")
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            servers = (reply["servers"] as? [[String: Any]] ?? []).compactMap(V3AnisetteServerRow.init)'''

ANISETTE_LIST_RELOAD_NEW = '''            let reply = try await V3ServiceBridge.shared.request(operation: "anisetteList")
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            let settingsReply = try await V3ServiceBridge.shared.request(operation: "settingsGet")
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            servers = (reply["servers"] as? [[String: Any]] ?? []).compactMap(V3AnisetteServerRow.init)
            selectedServerURL = (settingsReply["strings"] as? [String: String])?["menuAnisetteURL"]'''

ANISETTE_REMOTE_RELOAD_OLD = """            let reply = try await V3ServiceBridge.shared.request(operation: operation)
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            servers = (reply["servers"] as? [[String: Any]] ?? []).compactMap(V3AnisetteServerRow.init)
            message = """

ANISETTE_REMOTE_RELOAD_NEW = """            let reply = try await V3ServiceBridge.shared.request(operation: operation)
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            // Sync/reset can change menuAnisetteURL when the old selection is unavailable.
            let settingsReply = try await V3ServiceBridge.shared.request(operation: "settingsGet")
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            servers = (reply["servers"] as? [[String: Any]] ?? []).compactMap(V3AnisetteServerRow.init)
            selectedServerURL = (settingsReply["strings"] as? [String: String])?["menuAnisetteURL"]
            message = """


LOGIN_SELECTION_HELPER_OLD = "struct V3PromptSection: View {"

LOGIN_SELECTION_HELPER_NEW = r'''// LC_ANISETTE_LOGIN_PROVIDER_SELECTION_V1: initialize from current service choices
// whenever diagnostics is enabled. An empty editor must not silently eat Submit.
enum LCAnisetteLoginProviderSelection {
    static func reconciled(_ order: [String], offered: V3DiagnosticProviderPlan?,
                           initializeWhenEmpty: Bool = false) -> [String] {
        guard let offered else { return [] }
        let available = offered.providers.map(\.rawValue)
        var seen = Set<String>()
        let retained = order.filter { available.contains($0) && seen.insert($0).inserted }
        return initializeWhenEmpty && retained.isEmpty ? available : retained
    }
}

struct V3PromptSection: View {'''

LOGIN_STATE_OLD = "    @State private var advancedDiagnosticsExpanded = false"
LOGIN_STATE_NEW = LOGIN_STATE_OLD + "\n    @State private var lcProviderSelectionError = false"

LOGIN_SELECTION_OLD = """    private var selectedDiagnosticProviders: V3DiagnosticProviderPlan? {
        offeredDiagnosticProviders?.selecting(diagnosticProviderOrder)
    }"""

LOGIN_SELECTION_NEW = LOGIN_SELECTION_OLD + """
    private var lcDiagnosticSubmitBlocked: Bool {
        diagnosticSequenceEnabled && selectedDiagnosticProviders == nil
    }
    private func lcReconcileDiagnosticProviders(initializeWhenEmpty: Bool = false) {
        diagnosticProviderOrder = LCAnisetteLoginProviderSelection.reconciled(
            diagnosticProviderOrder, offered: offeredDiagnosticProviders,
            initializeWhenEmpty: initializeWhenEmpty)
        lcProviderSelectionError = false
    }
    private func lcProviderCopy(_ english: String, _ simplified: String, _ traditional: String) -> String {
        switch V3AppLanguage.resolve(displayLocale.identifier) {
        case .simplifiedChinese: return simplified
        case .traditionalChinese: return traditional
        default: return english
        }
    }
    private func lcProviderTitle(_ provider: V3DiagnosticProvider) -> String {
        switch provider {
        case .remoteMac: return "Remote Mac"
        case .onDevice: return lcProviderCopy("On-Device", "设备端", "裝置端")
        case .remoteServer:
            return lcProviderCopy("Configured Remote Server", "已配置的远程服务器", "已設定的遠端伺服器")
        }
    }
    private var lcProviderSelectionFailure: String {
        lcProviderCopy("No valid sign-in provider is selected. Turn Try providers in order off and on, then select a provider before submitting.",
                       "尚未选择有效的登录提供程序。请关闭再打开「按顺序尝试提供程序」，选择后再提交。",
                       "尚未選擇有效的登入提供者。請關閉再開啟「依序嘗試提供者」，選擇後再提交。")
    }"""

LOGIN_SUMMARY_OLD = """    private var providerSelectionSummary: String? {
        if diagnosticSequenceEnabled {
            return "Diagnostic provider sequence is enabled."
        }
        if usesRemoteMacAnisetteForSubmit {
            return "Remote Mac is selected automatically for normal sign-in."
        }
        return nil
    }"""

LOGIN_SUMMARY_NEW = """    private var providerSelectionSummary: String? {
        if diagnosticSequenceEnabled {
            guard let plan = selectedDiagnosticProviders else { return lcProviderSelectionFailure }
            return lcProviderCopy("Sign-in sequence: ", "登录尝试顺序：", "登入嘗試順序：") +
                plan.providers.map { lcProviderTitle($0) }.joined(separator: " → ")
        }
        if usesRemoteMacAnisetteForSubmit {
            return lcProviderCopy("Normal sign-in uses Remote Mac. To use the server selected in Settings, choose Configured Remote Server under Advanced diagnostics.",
                                  "默认使用 Remote Mac。要使用自己选的服务器，请在「高级诊断」选择「已配置的远程服务器」。",
                                  "預設使用 Remote Mac。若要使用自行選擇的伺服器，請在「進階診斷」選擇「已設定的遠端伺服器」。")
        }
        return nil
    }"""

LOGIN_SUMMARY_VIEW_OLD = """            if let summary = providerSelectionSummary {
                V3LocalizedText(summary)"""
LOGIN_SUMMARY_VIEW_NEW = """            if let summary = providerSelectionSummary {
                Text(verbatim: summary)"""

LOGIN_CHOOSER_OLD = r'''                    if diagnosticSequenceEnabled {
                        Text("Submit tries each selected provider at most once. It stops on success or an account error and pauses for verification. If cleanup is delayed, no next provider starts.")
                            .font(.caption).foregroundColor(.secondary)
                        if let notice = ownedODASourceNotice {
                            V3LocalizedText(notice)
                                .font(.caption).foregroundColor(.secondary)
                                .accessibilityIdentifier("signin.diagnostic.on-device-source")
                        }
                        ForEach(Array(diagnosticProviderOrder.enumerated()), id: \.element) { index, raw in
                            HStack {
                                Text("\(index + 1). \(V3DiagnosticProvider(rawValue: raw)?.title ?? raw)")
                                Spacer()
                                Button {
                                    guard index > 0 else { return }
                                    diagnosticProviderOrder.swapAt(index, index - 1)
                                } label: { Image(systemName: "arrow.up") }
                                    .accessibilityLabel(Text(verbatim: V3Localization.prose("Move \(V3DiagnosticProvider(rawValue: raw)?.title ?? raw) earlier", language: .resolve(displayLocale.identifier))))
                                    .buttonStyle(.borderless)
                                    .disabled(index == 0 || isSubmitting || isSubmissionBlocked)
                                Button {
                                    guard index + 1 < diagnosticProviderOrder.count else { return }
                                    diagnosticProviderOrder.swapAt(index, index + 1)
                                } label: { Image(systemName: "arrow.down") }
                                    .accessibilityLabel(Text(verbatim: V3Localization.prose("Move \(V3DiagnosticProvider(rawValue: raw)?.title ?? raw) later", language: .resolve(displayLocale.identifier))))
                                    .buttonStyle(.borderless)
                                    .disabled(index + 1 == diagnosticProviderOrder.count || isSubmitting || isSubmissionBlocked)
                                Button {
                                    guard diagnosticProviderOrder.count > 1 else { return }
                                    diagnosticProviderOrder.removeAll { $0 == raw }
                                } label: { Image(systemName: "minus.circle") }
                                    .accessibilityLabel("Remove \(V3DiagnosticProvider(rawValue: raw)?.title ?? raw) from sequence")
                                    .buttonStyle(.borderless)
                                    .disabled(diagnosticProviderOrder.count == 1 || isSubmitting || isSubmissionBlocked)
                            }
                        }
                        ForEach((offeredDiagnosticProviders?.providers ?? []).filter {
                            !diagnosticProviderOrder.contains($0.rawValue)
                        }, id: \.rawValue) { provider in
                            Button("Add \(provider.title)", systemImage: "plus.circle") {
                                guard !diagnosticProviderOrder.contains(provider.rawValue) else { return }
                                diagnosticProviderOrder.append(provider.rawValue)
                            }
                            .disabled(isSubmitting || isSubmissionBlocked)
                        }
                    }'''

LOGIN_CHOOSER_NEW = """                    if diagnosticSequenceEnabled {
                        lcDiagnosticProviderChooser
                    }"""

LOGIN_CHOOSER_HELPER_OLD = "    private func copyDiagnostic(_ value: String) {"
LOGIN_CHOOSER_HELPER_NEW = r'''    // One container avoids separate lazy List rows for controls moving between
    // selected and available. The summary also stays visible when collapsed.
    private var lcDiagnosticProviderChooser: some View {
        VStack(alignment: .leading, spacing: 14) {
            Text(verbatim: lcProviderCopy(
                "Submit tries each selected provider at most once, in the order shown. It stops on success or an account error and pauses for verification. If cleanup is delayed, no next provider starts.",
                "提交后将按显示顺序尝试，每个提供程序最多一次。成功或遇到账户错误时停止，需要验证时暂停。若清理延迟，将不会启动下一个提供程序。",
                "提交後將依顯示順序嘗試，每個提供者最多一次。成功或遇到帳號錯誤時停止，需要驗證時暫停。若清理延遲，將不會啟動下一個提供者。"))
                .font(.caption).foregroundColor(.secondary)
            if let notice = ownedODASourceNotice {
                V3LocalizedText(notice)
                    .font(.caption).foregroundColor(.secondary)
                    .accessibilityIdentifier("signin.diagnostic.on-device-source")
            }
            ForEach(Array(diagnosticProviderOrder.enumerated()), id: \.element) { index, raw in
                if let provider = V3DiagnosticProvider(rawValue: raw) {
                    VStack(alignment: .leading, spacing: 2) {
                        Text(verbatim: "\(index + 1). \(lcProviderTitle(provider))")
                        HStack(spacing: 8) {
                            Button {
                                guard index > 0 else { return }
                                diagnosticProviderOrder.swapAt(index, index - 1)
                            } label: {
                                Image(systemName: "arrow.up")
                                    .frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                            }
                            .accessibilityLabel(Text(verbatim: lcProviderCopy("Move earlier", "提前", "提前")))
                            .buttonStyle(.borderless)
                            .disabled(index == 0 || isSubmitting || isSubmissionBlocked)
                            Button {
                                guard index + 1 < diagnosticProviderOrder.count else { return }
                                diagnosticProviderOrder.swapAt(index, index + 1)
                            } label: {
                                Image(systemName: "arrow.down")
                                    .frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                            }
                            .accessibilityLabel(Text(verbatim: lcProviderCopy("Move later", "延后", "延後")))
                            .buttonStyle(.borderless)
                            .disabled(index + 1 == diagnosticProviderOrder.count || isSubmitting || isSubmissionBlocked)
                            Button {
                                guard diagnosticProviderOrder.count > 1 else { return }
                                diagnosticProviderOrder.removeAll { $0 == raw }
                            } label: {
                                Image(systemName: "minus.circle")
                                    .frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                            }
                            .accessibilityLabel(Text(verbatim: lcProviderCopy("Remove from sequence", "从序列移除", "從序列移除")))
                            .buttonStyle(.borderless)
                            .disabled(diagnosticProviderOrder.count == 1 || isSubmitting || isSubmissionBlocked)
                        }
                    }
                    .id("signin.provider.selected.\(raw)")
                }
            }
            ForEach((offeredDiagnosticProviders?.providers ?? []).filter {
                !diagnosticProviderOrder.contains($0.rawValue)
            }, id: \.rawValue) { provider in
                Button {
                    guard !diagnosticProviderOrder.contains(provider.rawValue) else { return }
                    diagnosticProviderOrder.append(provider.rawValue)
                    lcProviderSelectionError = false
                } label: {
                    Label {
                        Text(verbatim: lcProviderCopy("Add ", "添加", "加入") + lcProviderTitle(provider))
                    } icon: { Image(systemName: "plus.circle") }
                }
                .id("signin.provider.available.\(provider.rawValue)")
                .disabled(isSubmitting || isSubmissionBlocked)
            }
            if offeredDiagnosticProviders?.providers.contains(.remoteServer) != true {
                Text(verbatim: lcProviderCopy(
                    "Configured Remote Server is not offered for this sign-in. To use it, go back, turn off On-Device Anisette in Settings → Services → Anisette Servers, then reopen Sign In.",
                    "要使用远程服务器，请先在「设置 → 服务 → Anisette 服务器」关闭「设备端 Anisette」，再重新打开登录页。",
                    "若要使用遠端伺服器，請先在「設定 → 服務 → Anisette 伺服器」關閉「裝置端 Anisette」，再重新開啟登入頁面。"))
                    .font(.caption).foregroundColor(.orange)
                    .accessibilityIdentifier("signin.diagnostic.remote-server-unavailable")
            }
        }
    }
    private func copyDiagnostic(_ value: String) {'''

LOGIN_BUTTON_OLD = """            if fieldDefs.count > 0 && options.isEmpty {
                Button("Submit") { submit(choice: "") }
                    .buttonStyle(.borderedProminent)
                    .disabled(isSubmitting || isSubmissionBlocked)
            }"""
LOGIN_BUTTON_NEW = """            if lcDiagnosticSubmitBlocked || lcProviderSelectionError {
                Text(verbatim: lcProviderSelectionFailure)
                    .font(.footnote).foregroundColor(.orange)
                    .accessibilityIdentifier("signin.diagnostic.selection-error")
            }
            if fieldDefs.count > 0 && options.isEmpty {
                Button("Submit") { submit(choice: "") }
                    .buttonStyle(.borderedProminent)
                    .disabled(isSubmitting || isSubmissionBlocked || lcDiagnosticSubmitBlocked)
            }"""

LOGIN_OBSERVERS_OLD = "        .task(id: copiedDiagnostic) {"
LOGIN_OBSERVERS_NEW = """        .onChange(of: diagnosticSequenceEnabled) { enabled in
            if enabled { lcReconcileDiagnosticProviders(initializeWhenEmpty: true) }
            else { lcProviderSelectionError = false }
        }
        .onChange(of: offeredDiagnosticProviders?.encoded ?? "") { _ in
            lcReconcileDiagnosticProviders()
        }
        .task(id: copiedDiagnostic) {"""

LOGIN_LOAD_OLD = r'''        diagnosticProviderOrder = offeredDiagnosticProviders?.providers.map(\.rawValue) ?? []
        loadedPromptID = prompt["id"] as? String'''
LOGIN_LOAD_NEW = """        diagnosticProviderOrder = LCAnisetteLoginProviderSelection.reconciled([], offered: offeredDiagnosticProviders, initializeWhenEmpty: true)
        lcProviderSelectionError = false
        loadedPromptID = prompt["id"] as? String"""

LOGIN_SUBMIT_OLD = """            guard let plan = selectedDiagnosticProviders else { return }
            answer["diagnosticProviderSequence"] = V3DiagnosticProviderPlan.capability"""
LOGIN_SUBMIT_NEW = """            guard let plan = selectedDiagnosticProviders else {
                lcProviderSelectionError = true
                return
            }
            lcProviderSelectionError = false
            answer["diagnosticProviderSequence"] = V3DiagnosticProviderPlan.capability"""

LOGIN_TOGGLE_OLD = '                    Toggle("Try providers in order", isOn: $diagnosticSequenceEnabled)'
LOGIN_TOGGLE_NEW = """                    Toggle(isOn: $diagnosticSequenceEnabled) {
                        Text(verbatim: lcProviderCopy("Try providers in order", "按顺序尝试提供程序", "依序嘗試提供者"))
                    }"""

LOGIN_PATCHES = (
    (LOGIN_SELECTION_HELPER_OLD, LOGIN_SELECTION_HELPER_NEW, "login provider initialization helper"),
    (LOGIN_STATE_OLD, LOGIN_STATE_NEW, "login provider validation state"),
    (LOGIN_SELECTION_OLD, LOGIN_SELECTION_NEW, "login provider reconciliation and copy"),
    (LOGIN_SUMMARY_OLD, LOGIN_SUMMARY_NEW, "login selected provider summary"),
    (LOGIN_SUMMARY_VIEW_OLD, LOGIN_SUMMARY_VIEW_NEW, "verbatim login provider summary"),
    (LOGIN_CHOOSER_OLD, LOGIN_CHOOSER_NEW, "login diagnostic provider controls"),
    (LOGIN_TOGGLE_OLD, LOGIN_TOGGLE_NEW, "verbatim login provider toggle"),
    (LOGIN_CHOOSER_HELPER_OLD, LOGIN_CHOOSER_HELPER_NEW, "login provider row container"),
    (LOGIN_BUTTON_OLD, LOGIN_BUTTON_NEW, "login invalid selection feedback"),
    (LOGIN_OBSERVERS_OLD, LOGIN_OBSERVERS_NEW, "login provider capability and enable changes"),
    (LOGIN_LOAD_OLD, LOGIN_LOAD_NEW, "initial login provider choice"),
    (LOGIN_SUBMIT_OLD, LOGIN_SUBMIT_NEW, "login invalid submission feedback"),
)


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"Could not find unique {label} anchor (found {count})")
    return text.replace(old, new, 1)


def patch_repository(target_dir: Path) -> bool:
    shell_path = target_dir / V3_SHELL_REL
    if not shell_path.is_file():
        raise FileNotFoundError(f"Missing V3UnifiedShell.swift at {shell_path}")

    text = shell_path.read_text(encoding="utf-8")
    if MARKER in text:
        required = (
            "scheduleAnisetteAutoSyncIfNeeded()",
            "autoSyncAnisetteIfEmpty()",
            "await autoSyncIfNeeded()",
            "V3AnisetteServersDidAutoSync",
            "LC_ANISETTE_SELECTED_SERVER_V1",
            "if server.active && !server.hidden && !selected {",
            "Sync/reset can change menuAnisetteURL",
            ANISETTE_ROW_NEW,
            ANISETTE_LIST_RELOAD_NEW,
            ANISETTE_REMOTE_RELOAD_NEW,
            *(new for _, new, _ in LOGIN_PATCHES),
        )
        if any(token not in text for token in required):
            raise ValueError("Previous Anisette auto-sync patch is partial")
        return False

    for old, new, label in (
        (STATUS_FIELDS_OLD, STATUS_FIELDS_NEW, "V3SideStoreStatusStore authReadiness fields"),
        (PERFORM_SNAPSHOT_OLD, PERFORM_SNAPSHOT_NEW, "V3SideStoreStatusStore performSnapshot"),
        (SETTINGS_BOOL_OLD, SETTINGS_BOOL_NEW, "V3SettingsStore setBool"),
        (SETTINGS_HELPERS_OLD, SETTINGS_HELPERS_NEW, "V3SettingsStore setString"),
        (ANISETTE_STATE_OLD, ANISETTE_STATE_NEW, "V3AnisetteView state fields"),
        (ANISETTE_TASK_OLD, ANISETTE_TASK_NEW, "V3AnisetteView task lifecycle"),
        (ANISETTE_RELOAD_END_OLD, ANISETTE_RELOAD_END_NEW, "V3AnisetteView remote helper"),
        (ANISETTE_ROW_OLD, ANISETTE_ROW_NEW, "V3AnisetteView selected server state"),
        (ANISETTE_SELECTION_ACTION_OLD, ANISETTE_SELECTION_ACTION_NEW, "V3AnisetteView server selection action"),
        (ANISETTE_LIST_RELOAD_OLD, ANISETTE_LIST_RELOAD_NEW, "V3AnisetteView saved selection reload"),
        (ANISETTE_REMOTE_RELOAD_OLD, ANISETTE_REMOTE_RELOAD_NEW, "V3AnisetteView selection reconciliation after sync/reset"),
        *LOGIN_PATCHES,
    ):
        text = replace_once(text, old, new, label)

    shell_path.write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: patch_anisette_autosync.py <path-to-LiveContainer>", file=sys.stderr)
        sys.exit(1)
    applied = patch_repository(Path(sys.argv[1]))
    print(f"Patch applied: {applied}")
