"""Unit tests for Anisette auto-sync patch (scripts/patch_anisette_autosync.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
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
    @State private var serverRequestOwners = V3AsyncRequestOwnerState()
    var body: some View {
        List {
            EmptyView()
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
        } catch {
            guard serverRequestOwners.owns(owner, bindingID: "anisette-servers") else { return }
            message = V3FailureGuidance.message(error)
        }
    }
    private func remote(_ operation: String) async {}
}
"""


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

            self.assertFalse(patch.patch_repository(root))
            self.assertEqual(content, shell_file.read_text(encoding="utf-8"))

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
