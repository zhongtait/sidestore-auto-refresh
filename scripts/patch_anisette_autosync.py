#!/usr/bin/env python3
"""Patch LiveContainerSwiftUI V3UnifiedShell.swift to auto-sync Anisette servers.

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
    @State private var serverRequestOwners = V3AsyncRequestOwnerState()"""

ANISETTE_STATE_NEW = """    @State private var remoteBusy = false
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
                        HStack {
                            Text(server.name).font(.headline)
                            Spacer()
                            if selected {
                                Text("Active").font(.caption.weight(.bold)).foregroundColor(.green)
                            }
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
