"""Unit tests for cert refresh UX & SS-SIGN-C01 guidance patch (scripts/patch_cert_export_guidance.py)."""
from __future__ import annotations

import importlib.util
from pathlib import Path
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
SPEC = importlib.util.spec_from_file_location(
    "cert_export_guidance_patch", ROOT / "scripts/patch_cert_export_guidance.py"
)
patch = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(patch)

FIXTURE_SETTINGS = """import SwiftUI
import UserNotifications

struct LCSettingsView: View {
    @State var errorShow = false
    @State private var certificateImportDiagnostic: (message: String, details: String)?

    var body: some View {
        Form {
                        if store == .AltStore || store == .SideStore {
                            Button {
                                Task{ await importCertificateFromSideStore() }
                            } label: {
                                Text("Refresh")
                            }
                        }
        }
            .alert("lc.common.error".loc, isPresented: $errorShow){
            Button("lc.common.ok".loc, role: .cancel) {}
            Button("lc.common.copy".loc) {
                UIPasteboard.general.string = LCNativeErrorPresentation.details(errorInfo, site: .settings)
                    + V3CertificateImportFailureDetails.copySuffix(message: errorInfo, captured: certificateImportDiagnostic)
            }
            } message: {
                V3LocalizedText(errorDisplay.appendingDiagnostic(LCNativeErrorSite.settings.rawValue))
            }
    }

    func importCertificateFromSideStore() async {
        certificateImportDiagnostic = nil
        do {
            let reply = try await V3ServiceBridge.shared.request(operation: "certExportActive")
                v3CompleteSideStoreCertificateImport(certificateData: data, password: password,
                    requestID: requestID)
            } catch {
                guard V3CertificateImportOwnership.cancel(requestID) else { return }
                errorInfo = "The active SideStore certificate could not be imported. Check Certificates and try again."
                // Preserve only the already-sanitized wire failure and a fixed local
                // boundary. Never copy P12 bytes, passwords or arbitrary NSError data.
                certificateImportDiagnostic = (errorInfo, V3CertificateImportFailureDetails.capture(error, step: importStep))
                errorShow = true
            }
    }

    func nukeSideStore() async {
        guard let doRemove = await certificateRemoveAlert.open(), doRemove else {
            return
        }
        do {
            let fm = FileManager.default
            let sidestoreAppGroupURL = LCPath.lcGroupDocPath.deletingLastPathComponent()
            try fm.removeItem(at: sidestoreAppGroupURL.appendingPathComponent("Database"))
            try fm.removeItem(at: sidestoreAppGroupURL.appendingPathComponent("Apps"))
        } catch {
            print("wtf \\(error)")
        }
    }
}
"""

FIXTURE_SHELL = """import SwiftUI

struct V3CertificatesView: View {
    var body: some View {
        List {
            Section(V3Localization.text("On This Device (\\(local.count))", language: .resolve(dateLocale.identifier))) {
                if loading { ProgressView("Loading certificates...") }
                ForEach(local) { cert in
                    EmptyView()
                }
            }
        }
    }
}
"""


class CertExportGuidancePatchTests(unittest.TestCase):
    def test_patch_applies_cleanly_and_is_idempotent(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            settings_dir = root / "LiveContainerSwiftUI/Views/Settings"
            settings_dir.mkdir(parents=True)
            settings_file = settings_dir / "LCSettingsView.swift"
            settings_file.write_text(FIXTURE_SETTINGS, encoding="utf-8")

            shell_dir = root / "LiveContainerSwiftUI/Views"
            shell_dir.mkdir(parents=True, exist_ok=True)
            shell_file = shell_dir / "V3UnifiedShell.swift"
            shell_file.write_text(FIXTURE_SHELL, encoding="utf-8")

            self.assertTrue(patch.patch_repository(root))
            settings_content = settings_file.read_text(encoding="utf-8")
            shell_content = shell_file.read_text(encoding="utf-8")

            self.assertIn(patch.MARKER, settings_content)
            self.assertIn("importCertificateFromSideStore(showSuccessAlert: true)", settings_content)
            self.assertIn('successInfo = "Active certificate updated."', settings_content)
            self.assertIn("successShow = true", settings_content)
            self.assertIn("@State private var customCertGuidance: String?", settings_content)
            self.assertIn('request(operation: "snapshot")', settings_content)
            self.assertIn("Settings -> Account and Signing", settings_content)
            self.assertIn("Settings -> Apps and Data -> SideStore Backups", settings_content)
            self.assertIn("内置 SideStore 尚未登录", settings_content)
            self.assertIn("账户与签名 → 证书", settings_content)
            signed_in = settings_content.split("else if !hasActiveCert {")[1].split("errorInfo =")[0]
            for prompt in ("登录", "登入", "Sign in"):
                self.assertNotIn(prompt, signed_in)
            self.assertIn("「帳號與簽署」", settings_content)
            self.assertIn("應用程式與資料 → SideStore 備份", settings_content)
            self.assertNotIn("帳戶與簽署", settings_content)
            self.assertNotIn("App 與資料", settings_content)
            # Nuke SideStore belongs to patch_signing_state_reset.py.
            self.assertIn('print("wtf \\(error)")', settings_content)
            self.assertNotIn("SecItemDelete", settings_content)
            self.assertNotIn("SideStore tab", settings_content)
            self.assertNotIn("SideStore -> Settings", settings_content)

            self.assertIn(patch.MARKER, shell_content)
            self.assertIn("No active certificate is stored on this device.", shell_content)
            self.assertIn("Settings -> Apps and Data -> SideStore Backups", shell_content)
            self.assertNotIn("SideStore -> Settings", shell_content)

            self.assertFalse(patch.patch_repository(root))
            self.assertEqual(settings_content, settings_file.read_text(encoding="utf-8"))
            self.assertEqual(shell_content, shell_file.read_text(encoding="utf-8"))

    def test_fails_closed_on_missing_anchor(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            settings_dir = root / "LiveContainerSwiftUI/Views/Settings"
            settings_dir.mkdir(parents=True)
            settings_file = settings_dir / "LCSettingsView.swift"
            settings_file.write_text(
                FIXTURE_SETTINGS.replace("Check Certificates and try again.", "changed"),
                encoding="utf-8",
            )
            shell_dir = root / "LiveContainerSwiftUI/Views"
            shell_dir.mkdir(parents=True, exist_ok=True)
            shell_file = shell_dir / "V3UnifiedShell.swift"
            shell_file.write_text(FIXTURE_SHELL, encoding="utf-8")

            with self.assertRaises(ValueError):
                patch.patch_repository(root)


if __name__ == "__main__":
    unittest.main()
