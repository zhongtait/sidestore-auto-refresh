#!/usr/bin/env python3
"""Patch LCSettingsView.swift and V3UnifiedShell.swift for cert refresh UX & SS-SIGN-C01 guidance.

1. Shows a localized success alert ("Active certificate updated.") when manually
   tapping "Import/Refresh Certificate from SideStore" in Settings so refreshing
   an existing certificate no longer appears unresponsive.
2. When `certExportActive` fails with `CombinedFailure.Code.unavailable` (SS-SIGN-C01),
   queries `snapshot` to distinguish missing Apple ID sign-in vs missing local active
   certificate and renders localized text directly (avoiding fail-closed prose truncation),
   pointing to the real paths inside LiveContainer Settings.
3. Shows an explanatory localized note inside `V3CertificatesView` when `On This Device (0)`
   is empty, including multi-device sharing via Settings -> Apps and Data -> SideStore Backups.
"""
from __future__ import annotations

from pathlib import Path
import sys

MARKER = "LC_CERT_EXPORT_GUIDANCE_V2"
SETTINGS_REL = Path("LiveContainerSwiftUI/Views/Settings/LCSettingsView.swift")
V3_SHELL_REL = Path("LiveContainerSwiftUI/Views/V3UnifiedShell.swift")

SETTINGS_STATE_OLD = """    @State private var certificateImportDiagnostic: (message: String, details: String)?"""

SETTINGS_STATE_NEW = """    @State private var certificateImportDiagnostic: (message: String, details: String)?
    @State private var customCertGuidance: String?"""

SETTINGS_BUTTON_OLD = """                        if store == .AltStore || store == .SideStore {
                            Button {
                                Task{ await importCertificateFromSideStore() }
                            } label: {"""

SETTINGS_BUTTON_NEW = """                        if store == .AltStore || store == .SideStore {
                            Button {
                                Task{ await importCertificateFromSideStore(showSuccessAlert: true) }
                            } label: {"""

SETTINGS_ALERT_OLD = """            .alert("lc.common.error".loc, isPresented: $errorShow){
            Button("lc.common.ok".loc, role: .cancel) {}
            Button("lc.common.copy".loc) {
                UIPasteboard.general.string = LCNativeErrorPresentation.details(errorInfo, site: .settings)
                    + V3CertificateImportFailureDetails.copySuffix(message: errorInfo, captured: certificateImportDiagnostic)
            }
            } message: {
                V3LocalizedText(errorDisplay.appendingDiagnostic(LCNativeErrorSite.settings.rawValue))
            }"""

SETTINGS_ALERT_NEW = """            .alert("lc.common.error".loc, isPresented: $errorShow){
            Button("lc.common.ok".loc, role: .cancel) {
                customCertGuidance = nil
            }
            Button("lc.common.copy".loc) {
                let baseDetails = customCertGuidance.map { $0 + "\\nError ID: " + LCNativeErrorSite.settings.rawValue }
                    ?? LCNativeErrorPresentation.details(errorInfo, site: .settings)
                UIPasteboard.general.string = baseDetails
                    + V3CertificateImportFailureDetails.copySuffix(message: errorInfo, captured: certificateImportDiagnostic)
            }
            } message: {
                if let customCertGuidance {
                    let errLabel = V3Localization.string("Error ID:", language: V3AppLanguage.resolve(selectedDisplayLocale.identifier))
                    Text(customCertGuidance + "\\n" + errLabel + " " + LCNativeErrorSite.settings.rawValue)
                } else {
                    V3LocalizedText(errorDisplay.appendingDiagnostic(LCNativeErrorSite.settings.rawValue))
                }
            }
            .onChange(of: errorShow) { shown in
                if !shown { customCertGuidance = nil }
            }"""

SETTINGS_FUNC_OLD = """    func importCertificateFromSideStore() async {
        certificateImportDiagnostic = nil"""

SETTINGS_FUNC_NEW = """    func importCertificateFromSideStore(showSuccessAlert: Bool = false) async {
        certificateImportDiagnostic = nil
        customCertGuidance = nil"""

SETTINGS_SUCCESS_OLD = """                v3CompleteSideStoreCertificateImport(certificateData: data, password: password,
                    requestID: requestID)
            } catch {
                guard V3CertificateImportOwnership.cancel(requestID) else { return }
                errorInfo = "The active SideStore certificate could not be imported. Check Certificates and try again."
                // Preserve only the already-sanitized wire failure and a fixed local
                // boundary. Never copy P12 bytes, passwords or arbitrary NSError data.
                certificateImportDiagnostic = (errorInfo, V3CertificateImportFailureDetails.capture(error, step: importStep))
                errorShow = true
            }"""

SETTINGS_SUCCESS_NEW = """                v3CompleteSideStoreCertificateImport(certificateData: data, password: password,
                    requestID: requestID)
                if showSuccessAlert {
                    successInfo = "Active certificate updated."
                    successShow = true
                }
            } catch {
                guard V3CertificateImportOwnership.cancel(requestID) else { return }
                // LC_CERT_EXPORT_GUIDANCE_V2
                let lang = V3AppLanguage.resolve(selectedDisplayLocale.identifier)
                if importStep == .exportActive,
                   let combined = error as? CombinedFailure,
                   combined.code == .unavailable,
                   let statusReply = try? await V3ServiceBridge.shared.request(operation: "snapshot") {
                    let isAuthenticated = V3ServiceBridge.strictBool(statusReply["authenticated"]) == true
                    let hasAccount = V3ServiceBridge.strictBool(statusReply["activeAccountPresent"]) == true
                    let hasTeam = V3ServiceBridge.strictBool(statusReply["activeTeamPresent"]) == true
                    let hasActiveCert = V3ServiceBridge.strictBool(statusReply["activeCertificatePresent"]) == true
                    if !isAuthenticated || !hasAccount || !hasTeam {
                        switch lang {
                        case .simplifiedChinese:
                            customCertGuidance = "内置 SideStore 尚未登录。请在「账户与签名」登录，或到「应用与数据 → SideStore 备份」导入账户，再重试。"
                        case .traditionalChinese:
                            customCertGuidance = "內建 SideStore 尚未登入。請在「帳號與簽署」登入，或到「應用程式與資料 → SideStore 備份」匯入帳號，再試一次。"
                        default:
                            customCertGuidance = "Embedded SideStore is not signed in yet. Open Settings -> Account and Signing to sign in (or import an account backup under Settings -> Apps and Data -> SideStore Backups), then try importing or refreshing the certificate again."
                        }
                    } else if !hasActiveCert {
                        switch lang {
                        case .simplifiedChinese:
                            customCertGuidance = "本机尚未选用签名证书。请到「账户与签名 → 证书」选择已有证书或申请新证书。"
                        case .traditionalChinese:
                            customCertGuidance = "此裝置尚未選用簽署憑證。請到「帳號與簽署 → 憑證」選擇現有憑證或申請新憑證。"
                        default:
                            customCertGuidance = "No signing certificate is selected on this device. Open Settings -> Account and Signing -> Certificates to choose an existing certificate or request a new one."
                        }
                    }
                }
                errorInfo = "The active SideStore certificate could not be imported. Check Certificates and try again."
                // Preserve only the already-sanitized wire failure and a fixed local
                // boundary. Never copy P12 bytes, passwords or arbitrary NSError data.
                certificateImportDiagnostic = (errorInfo, V3CertificateImportFailureDetails.capture(error, step: importStep))
                errorShow = true
            }"""

CERTS_EMPTY_OLD = """            Section(V3Localization.text("On This Device (\\(local.count))", language: .resolve(dateLocale.identifier))) {
                if loading { ProgressView("Loading certificates...") }
                ForEach(local) { cert in"""

CERTS_EMPTY_NEW = """            Section(V3Localization.text("On This Device (\\(local.count))", language: .resolve(dateLocale.identifier))) {
                if loading { ProgressView("Loading certificates...") }
                // LC_CERT_EXPORT_GUIDANCE_V2
                if !loading && local.isEmpty && message.isEmpty {
                    let lang = V3AppLanguage.resolve(dateLocale.identifier)
                    let note: String = {
                        switch lang {
                        case .simplifiedChinese:
                            return "本机暂无证书。用 iLoader 安装后，登录即可复用安装证书。也可在下方申请证书，或到「设置 → 应用与数据 → SideStore 备份」导入账户。"
                        case .traditionalChinese:
                            return "此裝置尚無憑證。透過 iLoader 安裝後，登入即可沿用安裝憑證。也可在下方申請憑證，或到「設定 → 應用程式與資料 → SideStore 備份」匯入帳號。"
                        default:
                            return "No active certificate is stored on this device. After signing in, an iLoader install reuses its installation certificate; otherwise request one from Developer Portal below, or export the account from another device under Settings -> Apps and Data -> SideStore Backups and import it here."
                        }
                    }()
                    Text(note)
                        .font(.caption)
                        .foregroundColor(.secondary)
                }
                ForEach(local) { cert in"""


def replace_once(text: str, old: str, new: str, label: str) -> str:
    count = text.count(old)
    if count != 1:
        raise ValueError(f"Could not find unique {label} anchor (found {count})")
    return text.replace(old, new, 1)


def patch_repository(target_dir: Path) -> bool:
    settings_path = target_dir / SETTINGS_REL
    shell_path = target_dir / V3_SHELL_REL
    if not settings_path.is_file():
        raise FileNotFoundError(f"Missing LCSettingsView.swift at {settings_path}")
    if not shell_path.is_file():
        raise FileNotFoundError(f"Missing V3UnifiedShell.swift at {shell_path}")

    settings_text = settings_path.read_text(encoding="utf-8")
    shell_text = shell_path.read_text(encoding="utf-8")

    changed = False
    if MARKER in settings_text:
        required = ("customCertGuidance", "showSuccessAlert", "Active certificate updated.")
        if any(token not in settings_text for token in required):
            raise ValueError("Previous cert export guidance patch in LCSettingsView.swift is partial")
    else:
        for old, new, label in (
            (SETTINGS_STATE_OLD, SETTINGS_STATE_NEW, "certificateImportDiagnostic state in LCSettingsView.swift"),
            (SETTINGS_BUTTON_OLD, SETTINGS_BUTTON_NEW, "importCertificateFromSideStore button in LCSettingsView.swift"),
            (SETTINGS_ALERT_OLD, SETTINGS_ALERT_NEW, "errorShow alert in LCSettingsView.swift"),
            (SETTINGS_FUNC_OLD, SETTINGS_FUNC_NEW, "importCertificateFromSideStore signature in LCSettingsView.swift"),
            (SETTINGS_SUCCESS_OLD, SETTINGS_SUCCESS_NEW, "importCertificateFromSideStore body in LCSettingsView.swift"),
        ):
            settings_text = replace_once(settings_text, old, new, label)
        settings_path.write_text(settings_text, encoding="utf-8")
        changed = True

    if MARKER in shell_text:
        if "No active certificate is stored on this device." not in shell_text:
            raise ValueError("Previous cert export guidance patch in V3UnifiedShell.swift is partial")
    else:
        shell_text = replace_once(
            shell_text,
            CERTS_EMPTY_OLD,
            CERTS_EMPTY_NEW,
            "V3CertificatesView empty local list in V3UnifiedShell.swift",
        )
        shell_path.write_text(shell_text, encoding="utf-8")
        changed = True

    return changed


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: patch_cert_export_guidance.py <path-to-LiveContainer>", file=sys.stderr)
        sys.exit(1)
    applied = patch_repository(Path(sys.argv[1]))
    print(f"Patch applied: {applied}")
