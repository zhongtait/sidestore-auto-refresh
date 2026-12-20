"""Exercise the dashboard against the same LiveContainer revision used by the IPA job."""
from __future__ import annotations

import json
from pathlib import Path
import plistlib
import re
import shutil
import subprocess
import sys
import tempfile
from textwrap import indent
import unittest

from scripts import patch_cert_export_guidance as certificates
from scripts import patch_launch_refresh_policy as launch
from scripts import patch_refresh_dashboard as dashboard
from scripts import patch_signing_state_reset as signing
from tests.support.product_sources import declaration_end


OWNER = Path(__file__).resolve().parents[2] / "LiveContainer"
PIN = "5d2498d4dfffa14c031ca1481ab9f3417bfccc3f"
VIEWS = (dashboard.SHELL, dashboard.REFRESH, dashboard.SETTINGS, dashboard.APP_LIST)


def pinned(path):
    return subprocess.check_output(["git", "-C", str(OWNER), "show", f"{PIN}:{path}"]).decode()


def declaration(source, name):
    start = source.index(name)
    return source[start:declaration_end(source, start)]


def refresh_types(shell, support):
    # Use the actual wire/evidence readers and state machine, not a simulated success flag.
    return "\n".join([
        "import SwiftUI\nimport Foundation\nimport CoreFoundation",
        dashboard.region(support, "public struct CombinedRefreshTargetPlan:", "enum V3SharedAppGroup {"),
        *(declaration(shell, signature) for signature in (
            "enum V3RefreshAllPhase:", "enum V3RefreshAllTerminalEvidencePolicy {",
            "struct V3RefreshAllAttemptState {", "enum V3RefreshAllFailureDiagnostics {",
            "enum V3RefreshPrerequisiteState:", "enum V3RefreshPrerequisiteKind:",
            "struct V3RefreshPrerequisite:", "enum V3RetryDisposition:", "struct V3OperationFailureDetails {",
            "enum V3AppIdentity:", "struct V3SideStoreApp:", "enum LCAppScope:", "enum LCAppRefreshTarget:",
        )),
        dashboard.region(shell, "struct LCRefreshActivity:", "struct V3RefreshAllButton:"),
    ])


@unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
class RefreshDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = {path: pinned(path) for path in {*VIEWS, *launch.PATCHES, signing.HOOKS_REL}}

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        for path, text in self.original.items():
            (self.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.root / path).write_text(text, encoding="utf-8")
        launch.patch_repository(self.root)

    def views(self):
        return [(self.root / path).read_text(encoding="utf-8") for path in VIEWS]

    def test_composes_with_scheduler_and_preserves_refresh_ownership(self):
        old_shell, old_manager, _, _ = self.views()
        self.assertTrue(dashboard.patch_repository(self.root))
        shell, manager, settings, apps = self.views()
        self.assertFalse(dashboard.patch_repository(self.root))
        self.assertEqual(self.views(), [shell, manager, settings, apps])

        self.assertIn(declaration(old_shell, "static func completionInputs("), shell)
        self.assertIn(declaration(old_shell, "private func monitorRun("), shell)
        self.assertIn(declaration(old_shell, "private func renderFailure("), shell)
        self.assertIn(declaration(old_shell, "struct V3RefreshAllAttemptState"), shell)
        self.assertIn("status.manualRefresh.startSelected(target, status: status)", shell)
        self.assertIn('V3RefreshAllButton(origin: "refreshManager")', manager)
        self.assertIn(declaration(old_manager, "private func notifyManualRefresh()"), manager)
        self.assertIn(indent(launch.COPY_NEW, "    "), manager)
        self.assertIn(declaration(old_manager, "private var historySection:"), manager)
        home = declaration(shell, "private struct V3HomeView:")
        self.assertIn("V3RefreshAllButton()", home)
        self.assertIn("await status.reloadAndWait()", home)
        self.assertIn("openApps(.sideloaded)", home)
        self.assertIn("openApps(.guests)", home)
        self.assertNotIn("LiveContainerAutoRefreshRunNow", home)
        self.assertNotIn("LiveContainerAutoRefreshRunNow", apps)
        self.assertEqual(shell.count("NavigationLink(isActive: $status.refreshPresented)"), 1)
        self.assertEqual((shell + settings).count("NRG-Wardog on GitHub"), 1)
        if shutil.which("swiftc"):
            subprocess.run(["swiftc", "-frontend", "-parse", *(str(self.root / p) for p in VIEWS)],
                           check=True, timeout=60)

    def test_late_anchor_drift_does_not_leave_a_partial_dashboard(self):
        settings = self.root / dashboard.SETTINGS
        text = settings.read_text(encoding="utf-8").replace('Section("Build Candidate")', 'Section("Changed")')
        settings.write_text(text, encoding="utf-8")
        before = self.views()
        with self.assertRaisesRegex(ValueError, "Build Candidate"):
            dashboard.patch_repository(self.root)
        self.assertEqual(self.views(), before)

    def test_app_library_keeps_hidden_app_protection_and_install_actions(self):
        original = self.views()[-1]
        dashboard.patch_repository(self.root)
        shell, _, _, apps = self.views()
        for signature in ("func authenticateUser()", "func handleURL(url :", "func onAppear()"):
            self.assertIn(declaration(original, signature), apps)
        hidden = 'if LCUtils.appGroupUserDefault.bool(forKey: "LCStrictHiding")'
        self.assertEqual(declaration(original, hidden).split(), declaration(apps, hidden).split())
        self.assertIn("|| !sharedModel.isHiddenAppUnlocked", declaration(apps, "var filteredHiddenApps:"))
        for action in ("V3InstallButton()", "startInstallFromUrl()", "onOpenWebViewTapped()", "LCCustomSortView()"):
            self.assertEqual(original.count(action), apps.count(action))
        self.assertIn("Array(repeating: GridItem(.flexible()", declaration(apps, "private var gridColumns:"))
        self.assertIn("count: 4", declaration(apps, "private var gridColumns:"))
        self.assertIn("V3AppActions(app: app)", declaration(shell, "private struct LCSideloadedCard:"))
        self.assertIn("V3SideStoreAppDetail(identifier: app.identifier)", shell)
        self.assertEqual(shell.count('status.perform("refreshApp",'), 1)
        # Pre-library dashboards and partially applied updates cannot be mistaken for current ones.
        (self.root / dashboard.APP_LIST).write_text(original, encoding="utf-8")
        before = self.views()
        with self.assertRaisesRegex(ValueError, "Partial or outdated"):
            dashboard.patch_repository(self.root)
        self.assertEqual(self.views(), before)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "SwiftUI harness requires macOS")
    def test_single_and_all_refresh_dispatch_and_verification(self):
        dashboard.patch_repository(self.root)
        shell, _, _, apps = self.views()
        source = self.root / "actions.swift"
        source.write_text(refresh_types(shell, (self.root / launch.SUPPORT_PATH).read_text(encoding="utf-8"))
                          + declaration(apps, "class SearchContext:") + "\n"
                          + pinned("LiveContainerSwiftUI/Utilities/V3Localization.swift") + "\n"
                          + declaration(shell, "private enum LCAppValidity:") + "\n"
                          + Path(__file__).with_name("app_actions.swift").read_text(encoding="utf-8"),
                          encoding="utf-8")
        binary = self.root / "actions"
        subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], check=True, timeout=120)
        subprocess.run([str(binary)], check=True, timeout=30)

    def test_settings_keeps_destinations_bindings_and_certificate_routes(self):
        certificates.patch_repository(self.root)
        signing.patch_repository(self.root)
        old_shell, _, old_settings, _ = self.views()
        dashboard.patch_repository(self.root)
        shell, _, settings, _ = self.views()

        before = declaration(old_shell, "struct V3AccountSettings:") + old_settings
        after = declaration(shell, "struct V3AccountSettings:") + settings
        # The refresh wrapper adds a navigation title to the same manager.
        targets = r"\b(?:LC|V3)\w+View\(\)"
        self.assertCountEqual(re.findall(targets, before),
                              re.findall(targets, after.replace("V3RefreshDetailView()", "LCEmbeddedSideStoreRefreshView()")))
        bindings = r"\$[a-zA-Z]\w*"
        self.assertCountEqual(re.findall(bindings, before) + ["$showSources"], re.findall(bindings, after))
        self.assertIn(declaration(old_settings, "func handleURL(url: URL)"), settings)
        self.assertIn("await importCertificateFromSideStore(showSuccessAlert: true)", settings)
        self.assertIn("await nukeSideStore()", declaration(settings, "if sharedModel.developerMode {"))
        self.assertIn("sharedModel.developerMode = true", declaration(settings, ".onTapGesture(count: 5)"))
        self.assertNotIn("EmptyView()", declaration(settings, "var settingsHub: some View"))
        self.assertIn("NavigationLink(destination: LCJITLessDiagnoseView(), isActive: $v3OpenJITLessDiagnose)",
                      declaration(settings, "var body: some View"))

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_hidden_sources_routes_do_not_queue_an_add_or_select_a_missing_tab(self):
        dashboard.patch_repository(self.root)
        shell, _, _, _ = self.views()
        source = self.root / "tabs.swift"
        source.write_text("import Foundation\n"
                          + declaration(pinned("LiveContainerSwiftUI/Utilities/Shared.swift"), "public enum LCTabIdentifier:")
                          + TAB_HARNESS.replace("/*selection*/", declaration(shell, "var visibleTab: LCTabIdentifier"))
                          .replace("/*sourceURL*/", declaration(shell, 'if url.host?.lowercased() == "source"')),
                          encoding="utf-8")
        binary = self.root / "tabs"
        subprocess.run(["swiftc", str(source), "-o", str(binary)], check=True, timeout=60)
        subprocess.run([str(binary)], check=True, timeout=15)

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_active_expiry_and_localized_schedule_states(self):
        dashboard.patch_repository(self.root)
        shell, _, settings, _ = self.views()
        catalog = json.loads(pinned("Resources/Localizable.xcstrings"))["strings"]
        for language in ("en", "zh-Hans", "zh-Hant", "he", "ru"):
            translations = {key: unit["value"] for key, entry in catalog.items()
                            if (unit := entry.get("localizations", {}).get(language, {}).get("stringUnit"))}
            folder = self.root / (language + ".lproj")
            folder.mkdir()
            (folder / "Localizable.strings").write_bytes(plistlib.dumps(translations, fmt=plistlib.FMT_BINARY))

        source = self.root / "main.swift"
        source.write_text(pinned("LiveContainerSwiftUI/Utilities/V3Localization.swift") + "\n"
                          + declaration(shell, "enum V3HostSigningState:") + "\n"
                          + declaration(shell, "enum V3JITLessReadiness:") + "\n"
                          + declaration(shell, "enum LCProblemCardText {") + "\n"
                          + declaration(settings, "extension V3AppLanguage {") + "\n"
                          + declaration(settings, "private extension V3AppLanguage") + "\n"
                          + declaration(shell, "private struct LCAppExpiry") + "\n"
                          + ACCOUNT_HARNESS.replace("/*warning*/", declaration(settings, "private var certificateWarning:"))
                          + HARNESS.replace("/*summary*/", declaration(shell, "private var scheduleSummary:")),
                          encoding="utf-8")
        binary = self.root / "dashboard"
        subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], check=True, timeout=90)
        subprocess.run([str(binary)], check=True, timeout=30)


TAB_HARNESS = r'''
struct Tabs {
    final class Model { var selectedTab = LCTabIdentifier.home }
    final class Requests {
        var requests: [String?] = []
        func requestSourceForm(prefilledURL: String?) { requests.append(prefilledURL) }
    }
    let sharedModel = Model()
    let status = Requests()
    var showSources = false
    var showSourcesHint = false
    /*selection*/
    mutating func open(_ url: URL) { /*sourceURL*/ }
}
var tabs = Tabs()
for tab in [LCTabIdentifier.home, .apps, .settings, .sources] {
    tabs.sharedModel.selectedTab = tab
    precondition(tabs.visibleTab == (tab == .sources ? .settings : tab))
}
let link = URL(string: "sidestore://source?url=https://example.org/catalog.json")!
tabs.sharedModel.selectedTab = .apps
tabs.open(link)
precondition(tabs.sharedModel.selectedTab == .settings && tabs.status.requests.isEmpty && tabs.showSourcesHint)
tabs.showSources = true
precondition(tabs.visibleTab == .settings)
tabs.open(link)
precondition(tabs.visibleTab == .sources && tabs.status.requests == ["https://example.org/catalog.json"])
'''


ACCOUNT_HARNESS = r'''
struct Account {
    var activeCertificatePresent = true
    var jitlessReadiness: V3JITLessReadiness?
    var certificateExpiration: Date?
    private var sideStoreStatus: Self { self }
    /*warning*/

    static func check(now: Date) {
        precondition(Account(activeCertificatePresent: false).certificateWarning == "No active certificate")
        precondition(Account(certificateExpiration: now.addingTimeInterval(-1)).certificateWarning == "Active certificate expired")
        precondition(Account(jitlessReadiness: .activeCertificateRevoked).certificateWarning == "Active certificate revoked")
        // A revoked guest JIT-Less copy does not mean the active SideStore certificate was revoked.
        precondition(Account(jitlessReadiness: .revoked).certificateWarning == nil)
    }
}
'''


HARNESS = r'''
struct V3SideStoreApp {
    let name: String
    let isActive: Bool
    let expirationDate: Date?
}
enum V3SharedRefreshStore { static var isAvailable = true }

@main struct Dashboard {
    let defaults: UserDefaults
    var enabled = true, frequency = "daily", refreshState = "UNKNOWN"
    var dateLocale = Locale(identifier: "en")
    /*summary*/

    static func main() {
        Account.check(now: Date())
        let past = Date(timeIntervalSinceNow: -3600), future = Date(timeIntervalSinceNow: 3600)
        var apps = [V3SideStoreApp(name: "inactive", isActive: false, expirationDate: past),
                    V3SideStoreApp(name: "unknown", isActive: true, expirationDate: nil),
                    V3SideStoreApp(name: "sentinel", isActive: true, expirationDate: .distantPast)]
        precondition(LCAppExpiry.earliest(in: apps) == nil)
        apps.append(.init(name: "active", isActive: true, expirationDate: future))
        precondition(LCAppExpiry.earliest(in: apps)?.name == "active")
        apps.append(.init(name: "expired", isActive: true, expirationDate: past))
        precondition(LCAppExpiry.earliest(in: apps)?.name == "expired")

        let suite = "test.refresh.dashboard." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        var screen = Dashboard(defaults: defaults)
        defaults.set(future, forKey: "liveContainerAutoRefreshTargetDeadline")
        for language in V3AppLanguage.allCases {
            screen.dateLocale = Locale(identifier: language.rawValue)
            let sources = V3Localization.string("Sources", language: language)
            precondition(language.showSourcesTitle.lowercased().contains(sources.lowercased()))
            let state = language.signingSummary(.compatible)
            precondition(!state.isEmpty && state != language.signingSummary(.refreshRequired))
            precondition(language.shortExpiry("12/25").contains("12/25"))
            precondition(language.deadlineChecked("07:16").contains("07:16"))
            let times = language.refreshTimes(callback: nil, attempt: past)
            let formatted = V3Localization.date(past, date: .abbreviated, time: .standard, language: language)
            let lines = times.split(separator: "\n")
            precondition(lines.count == 2 && !lines[0].contains(formatted) && lines[1].contains(formatted))
            precondition(language.missedWindowSummary(nil) == nil)
            precondition(language.missedWindowSummary("true")! != language.missedWindowSummary("false")!)
            let raw = "The pairing file is invalid or unreadable."
            let title = LCProblemCardText.summary(raw + "\nError ID: SS-PAIR-D043", language: language)
            precondition(title == V3Localization.string(raw, language: language))
            precondition(!title.contains("SS-PAIR") && !title.isEmpty)
            for frequency in ["daily", "weekly", "interval"] {
                screen.frequency = frequency
                let text = V3Localization.prose(screen.scheduleSummary, language: language)
                precondition(text.contains(V3Localization.date(future, date: .abbreviated,
                    time: .shortened, language: language)), "Missing schedule translation: \(text)")
            }
        }
        defaults.set(true, forKey: "liveContainerAutoRefreshHostHandoff")
        precondition(screen.scheduleSummary == "Host Refresh Awaiting Relaunch")
        defaults.set(false, forKey: "liveContainerAutoRefreshHostHandoff")
        defaults.set(true, forKey: "liveContainerAutoRefreshManualOnlyAfterUncertainty")
        precondition(screen.scheduleSummary == "Automatic refresh needs checking")
        defaults.set(false, forKey: "liveContainerAutoRefreshManualOnlyAfterUncertainty")
        defaults.set(past, forKey: "liveContainerAutoRefreshTargetDeadline")
        precondition(!screen.scheduleSummary.contains("next expected"))
        screen.enabled = false
        precondition(screen.scheduleSummary == "Scheduled refresh disabled")
        V3SharedRefreshStore.isAvailable = false
        precondition(screen.scheduleSummary == "Scheduled Refresh Unavailable")
    }
}
'''
