"""Unit tests for Anisette auto-sync patch (scripts/patch_anisette_autosync.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
OWNER = ROOT.parent / "LiveContainer"
PIN = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"
SPEC = importlib.util.spec_from_file_location(
    "anisette_autosync_patch", ROOT / "scripts/patch_anisette_autosync.py"
)
patch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(patch)

FIXTURE_SHELL = """import SwiftUI

final class V3SideStoreStatusStore: ObservableObject {
    private var authReadinessEventGeneration: UInt64 = 0
    private var authReadinessObservationTask: Task<Void, Never>?

    private func performSnapshot() async -> V3ReloadOutcome {
        // V3_SETUP_FACT_OBSERVATION_V1: only after an authoritative snapshot has
        // landed, so observation never runs against a disconnected store.
        observeSetupFactsIfNeeded()
        return outcome
    }
}

final class V3SettingsStore: ObservableObject {
    func setBool(_ key: String, _ value: Bool) {
        Task {
            do {
                if writeGenerations.isCurrent(generation, for: key) {
                    confirmedBools[key] = value
                } else {
                    pendingWriteReconciliation.insert(key)
                }
            } catch {}
        }
    }
    func setString(_ key: String, _ value: String) {
        Task { await setStringAndWait(key, value) }
    }
}

struct V3AnisetteView: View {
    @State private var remoteBusy = false
    @State private var confirmRemoteReset = false
    @State private var serverRequestOwners = V3AsyncRequestOwnerState()
    var body: some View {
        List {
            Section("Servers") {
                ForEach(servers) { server in
                    VStack(alignment: .leading, spacing: 2) {
                        HStack {
                            Text(server.name).font(.headline)
                            Spacer()
                            if server.active {
                                Text("Active").font(.caption.weight(.bold)).foregroundColor(.green)
                            }
                        }
                        if !server.active && !server.hidden {
                            Button("Use This Server") {}
                        }
                    }
                }
            }
        }
        .listStyle(.insetGrouped)
        .navigationTitle("Anisette Servers")
        .task {
            await store.load()
            await reload()
        }
        .onDisappear { serverRequestOwners.invalidate() }
    }
    private func reload() async {
        do {
            let reply = try await V3ServiceBridge.shared.request(operation: "anisetteList")
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            servers = (reply["servers"] as? [[String: Any]] ?? []).compactMap(V3AnisetteServerRow.init)
        } catch {
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            message = V3FailureGuidance.message(error)
        }
    }
    private func remote(_ operation: String) async {
        do {
            let reply = try await V3ServiceBridge.shared.request(operation: operation)
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            servers = (reply["servers"] as? [[String: Any]] ?? []).compactMap(V3AnisetteServerRow.init)
            message = ""
        } catch {}
    }
}
"""


# These tests isolate server sync/selection anchors; the login regression suite
# uses the complete pinned prompt view and executes its Swift selection/submit code.
FIXTURE_SHELL += "\n\n".join(old for old, _, _ in patch.LOGIN_PATCHES)


class AnisetteAutoSyncPatchTests(unittest.TestCase):
    def test_patch_applies_cleanly_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            shell_dir = root / "LiveContainerSwiftUI/Views"
            shell_dir.mkdir(parents=True)
            shell_file = shell_dir / "V3UnifiedShell.swift"
            shell_file.write_text(FIXTURE_SHELL, encoding="utf-8")

            self.assertTrue(patch.patch_repository(root))
            content = shell_file.read_text(encoding="utf-8")
            self.assertIn(patch.MARKER, content)
            self.assertIn("scheduleAnisetteAutoSyncIfNeeded()", content)
            self.assertIn("performAnisetteAutoSyncIfNeeded()", content)
            self.assertIn("anisetteAutoSyncLastAttemptAt", content)
            self.assertIn('guard bools["useOnDeviceAnisette"] == false, bools["isAnisetteOfflineMode"] != true else {', content)
            sync = content[content.index("private func performAnisetteAutoSyncIfNeeded() async {"):]
            self.assertLess(sync.index('request(operation: "settingsGet")'), sync.index('request(operation: "anisetteList")'))
            self.assertIn("autoSyncAnisetteIfEmpty()", content)
            self.assertIn("await autoSyncIfNeeded()", content)
            self.assertIn("didInitialLoad = true", content)
            self.assertIn("V3AnisetteServersDidAutoSync", content)
            self.assertIn('onChange(of: store.bools["useOnDeviceAnisette"])', content)
            self.assertIn('onChange(of: store.bools["isAnisetteOfflineMode"])', content)
            self.assertIn("let selected = !server.hidden && !server.address.isEmpty && selectedServerURL == server.address", content)
            self.assertIn("if selected {", content)
            self.assertIn("if server.active && !server.hidden && !selected {", content)
            self.assertNotIn("if !server.active && !server.hidden {", content)
            remote = content[content.index("private func remote(_ operation: String) async {"): ]
            self.assertLess(remote.index('request(operation: "settingsGet")'), remote.index('selectedServerURL ='))
            self.assertIn(patch.ANISETTE_LIST_RELOAD_NEW, content)

            self.assertFalse(patch.patch_repository(root))
            self.assertEqual(content, shell_file.read_text(encoding="utf-8"))

    @unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
    def test_patch_applies_to_pinned_shell_and_parses(self):
        original = subprocess.check_output([
            "git", "-C", str(OWNER), "show",
            f"{PIN}:LiveContainerSwiftUI/Views/V3UnifiedShell.swift",
        ], text=True)
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            shell_dir = root / "LiveContainerSwiftUI/Views"
            shell_dir.mkdir(parents=True)
            shell_file = shell_dir / "V3UnifiedShell.swift"
            shell_file.write_text(original, encoding="utf-8")

            self.assertTrue(patch.patch_repository(root))
            content = shell_file.read_text(encoding="utf-8")
            self.assertIn("selectedServerURL = (settingsReply[\"strings\"] as? [String: String])?[\"menuAnisetteURL\"]", content)
            self.assertIn("if server.active && !server.hidden && !selected {", content)
            self.assertIn('Image(systemName: "checkmark.circle.fill")', patch.ANISETTE_ROW_NEW)
            self.assertIn('Text("Active")', patch.ANISETTE_ROW_NEW)
            sequence = content.split('if let provider = V3DiagnosticProvider(rawValue: raw) {')[-1].split('.id("signin.provider.selected.')[0]
            for symbol in ("arrow.up", "arrow.down", "minus.circle"):
                self.assertRegex(sequence, rf'Image\(systemName: "{re.escape(symbol)}"\)\s*\.frame\(minWidth: 44, minHeight: 44\)')
            self.assertEqual(sequence.count('.buttonStyle(.borderless)'), 3)
            self.assertFalse(patch.patch_repository(root))
            if shutil.which("swiftc"):
                subprocess.run(["swiftc", "-frontend", "-parse", str(shell_file)], check=True, timeout=60)

    def test_fails_closed_on_missing_anchor(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            shell_dir = root / "LiveContainerSwiftUI/Views"
            shell_dir.mkdir(parents=True)
            shell_file = shell_dir / "V3UnifiedShell.swift"
            shell_file.write_text(
                FIXTURE_SHELL.replace("observeSetupFactsIfNeeded()", "// changed"),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                patch.patch_repository(root)


if __name__ == "__main__":
    unittest.main()
