"""Exercise the dashboard against the same LiveContainer revision used by the IPA job."""
from __future__ import annotations

import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile
import unittest

from scripts import patch_launch_refresh_policy as launch
from scripts import patch_refresh_dashboard as dashboard
from tests.support.product_sources import declaration_end


OWNER = Path(__file__).resolve().parents[2] / "LiveContainer"
PIN = "5d2498d4dfffa14c031ca1481ab9f3417bfccc3f"
VIEWS = (dashboard.SHELL, dashboard.REFRESH, dashboard.SETTINGS)


def pinned(path):
    return subprocess.check_output(["git", "-C", str(OWNER), "show", f"{PIN}:{path}"]).decode()


def declaration(source, name):
    start = source.index(name)
    return source[start:declaration_end(source, start)]


@unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
class RefreshDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = {path: pinned(path) for path in {*VIEWS, *launch.PATCHES}}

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
        old_shell, old_manager, _ = self.views()
        self.assertTrue(dashboard.patch_repository(self.root))
        shell, manager, settings = self.views()
        self.assertFalse(dashboard.patch_repository(self.root))
        self.assertEqual(self.views(), [shell, manager, settings])

        self.assertIn(declaration(old_shell, "static func completionInputs("), shell)
        self.assertIn(declaration(old_shell, "struct V3TargetedRefreshSection:"), shell)
        self.assertIn(declaration(old_manager, "private func notifyManualRefresh()"), manager)
        self.assertIn(launch.COPY_NEW, manager)
        self.assertIn(declaration(old_manager, "private var historySection:"), manager)
        home = declaration(shell, "private struct V3HomeView:")
        self.assertIn("V3RefreshAllButton()", home)
        self.assertNotIn("LiveContainerAutoRefreshRunNow", home)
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

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_active_expiry_and_localized_schedule_states(self):
        dashboard.patch_repository(self.root)
        shell, _, _ = self.views()
        catalog = json.loads(pinned("Resources/Localizable.xcstrings"))["strings"]
        for language in ("en", "zh-Hans", "zh-Hant", "he", "ru"):
            translations = {key: unit["value"] for key, entry in catalog.items()
                            if (unit := entry.get("localizations", {}).get(language, {}).get("stringUnit"))}
            folder = self.root / (language + ".lproj")
            folder.mkdir()
            (folder / "Localizable.strings").write_bytes(plistlib.dumps(translations, fmt=plistlib.FMT_BINARY))

        source = self.root / "main.swift"
        source.write_text(pinned("LiveContainerSwiftUI/Utilities/V3Localization.swift") + "\n"
                          + declaration(shell, "private struct LCAppExpiry") + "\n"
                          + HARNESS.replace("/*summary*/", declaration(shell, "private var scheduleSummary:")),
                          encoding="utf-8")
        binary = self.root / "dashboard"
        subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], check=True, timeout=90)
        subprocess.run([str(binary)], check=True, timeout=30)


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
