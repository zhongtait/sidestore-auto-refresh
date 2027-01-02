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
import unittest

from scripts import patch_anisette_client_config as client_config
from scripts import patch_cert_export_guidance as certificates
from scripts import patch_launch_refresh_policy as launch
from scripts import patch_refresh_dashboard as dashboard
from scripts import patch_signing_state_reset as signing
from tests.support.product_sources import declaration_end


OWNER = Path(__file__).resolve().parents[2] / "LiveContainer"
PIN = "3a56f3bef31f9bd5db2a30e6a5be289fa328cb34"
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
            "struct V3RefreshAllTargetRow:", "struct V3RefreshAllOutcomeCounts:",
            "enum V3MutationReconciliationPolicy {", "enum V3OperationPhase:",
            "struct V3RefreshAllAttemptState {", "enum V3RefreshAllFailureDiagnostics {",
            "enum V3RefreshPrerequisiteState:", "enum V3RefreshPrerequisiteKind:",
            "struct V3RefreshPrerequisite:", "enum V3RetryDisposition:", "struct V3OperationFailureDetails {",
            "enum V3HomeRefreshVerificationPolicy {", "enum LCHostProfileExpiry {",
            "private enum LCCertificatePresentation {",
            "enum V3AppIdentity:", "struct V3SideStoreApp:", "extension V3SideStoreApp {",
            "enum LCAppScope:", "enum LCAppRefreshTarget:",
        )),
        pinned("LiveContainerSwiftUI/Models/V3SignInReport.swift"),
        *(declaration(pinned("LiveContainerSwiftUI/Models/V3ConnectionGuide.swift"), signature) for signature in (
            "enum V3ConnectionProblem:", "enum V3WireGuardTip {", "enum V3ConnectionNextStep:",
            "enum V3ConnectionLink:", "struct V3OperationSteps:",
        )),
        dashboard.region(shell, "struct LCRefreshActivity:", "struct V3RefreshAllButton:"),
    ])


@unittest.skipUnless((OWNER / ".git").exists(), "Pinned LiveContainer checkout unavailable")
class RefreshDashboardTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = {path: pinned(path) for path in {*VIEWS, dashboard.SHARED, dashboard.MULTITASK, *launch.PATCHES, signing.HOOKS_REL}}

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
        self.assertFalse(launch.patch_repository(self.root))
        self.assertEqual(self.views(), [shell, manager, settings, apps])
        return_source = (self.root / dashboard.MULTITASK).read_text()
        self.assertIn("LCStyleGuestReturn((UIView<LCGuestReturnLayout> *)self)", return_source)
        self.assertIn("44, 44", return_source)

        self.assertIn(declaration(old_shell, "static func completionInputs("), shell)
        self.assertIn(declaration(old_shell, "private func monitorRun("), shell)
        self.assertIn(declaration(old_shell, "private func renderFailure("), shell)
        self.assertIn(declaration(old_shell, "struct V3RefreshAllAttemptState"), shell)
        self.assertIn("refresh.startSelected(target.identifier, status: status)", shell)
        self.assertIn('V3RefreshAllButton(origin: "refreshManager", route: route)', manager)
        self.assertIn(declaration(old_manager, "private func notifyManualRefresh()"), manager)
        self.assertIn(launch.COPY_V602_NEW, manager)
        self.assertIn('V3DiagnosticPreviewSheet(title: "Refresh Diagnostics", text: refreshDiagnostics())', manager)
        self.assertNotIn('Button("Preview Diagnostics")', manager)
        self.assertIn('let result = defaults.string(forKey: "liveContainerAutoRefreshLastResult")', manager)
        history = declaration(manager, "private var historySection:")
        self.assertIn("ForEach(history) { entry in historyRow(entry) }", history)
        self.assertNotIn(".prefix(", history)
        self.assertIn("action: deleteSelectedHistory", history)
        self.assertIn("showClearHistoryConfirmation = true", history)
        self.assertIn("if !history.isEmpty { Text(verbatim: language.ui(", history)
        for signature in ("private func historyRow(", "private func toggleSelection(",
                          "private func deleteSelectedHistory(", "private func clearHistory(",
                          "private func deleteHistoryEntry(", '.confirmationDialog("Clear all refresh history?'):
            self.assertIn(declaration(old_manager, signature), manager)
        self.assertIn("LCProblemCardText.historyDetails(entry.values)", manager)
        self.assertIn("language.ui(LiveContainerRefreshHistoryPresentation.resultKey", manager)
        self.assertNotIn("healthState.replacingOccurrences", manager)
        for token in ("language.backgroundHint", "language.scheduleHint", "language.catchUpHint",
                      "LCDiagnosticDisclosure(details: snapshot.details)", "language.ui(\"Target time (local)\")"):
            self.assertIn(token, shell + manager)
        for action in ("notifyScheduleChanged()", "requestNotificationPermission()", "requestAuthorization()"):
            self.assertEqual(old_manager.count(action), manager.count(action))
        home = declaration(shell, "private struct V3HomeView:")
        self.assertIn("V3RefreshAllButton()", home)
        self.assertIn("await status.reloadAndWait()", home)
        self.assertIn("openApps(.sideloaded)", home)
        self.assertIn("openApps(.guests)", home)
        self.assertNotIn("LiveContainerAutoRefreshRunNow", home)
        self.assertNotIn("LiveContainerAutoRefreshRunNow", apps)
        self.assertNotIn("refreshTarget", shell)
        self.assertEqual(re.findall(r"\.tag\(LCTabIdentifier\.(\w+)\)", shell),
                         ["home", "apps", "sources", "settings"])
        self.assertIn("NavigationLink(isActive: $status.refreshPresented)", shell)
        self.assertNotIn("LCEmbeddedSideStoreRefreshView(route: $status.refreshRoute)", shell)
        self.assertIn("V3RefreshDetailView(status: status, initialRoute: status.refreshRoute)", shell)
        self.assertIn("LCEmbeddedSideStoreRefreshView(route: $route)", declaration(shell, "struct V3RefreshDetailView:"))
        self.assertIn("func openRefresh(on model: SharedModel", shell)
        self.assertIn("refreshPresented = true", shell)
        self.assertNotIn("case refresh", (self.root / dashboard.SHARED).read_text())
        self.assertIn("V3RefreshDetailView(status: status, initialRoute: LCRefreshRoute(app: app.isHost ? nil : app))", shell)
        self.assertIn("V3AppActions(app: app, openRefresh: { showRefresh = true })", shell)
        self.assertIn("page: .history", home)
        self.assertIn("page: .schedule", home)
        self.assertIn('else { Text("Reload Status") }', home)
        self.assertIn('Section { overview }', home)
        self.assertNotIn("LinearGradient", home)
        headline = declaration(shell, "private struct LCExpiryHeadline:")
        self.assertIn("ViewThatFits(in: .horizontal)", headline)
        self.assertIn(".monospacedDigit()", headline)
        self.assertIn(".modifier(LCDetailText())", headline)
        self.assertIn("contrast == .increased ? 1", declaration(shell, "struct LCDetailText:"))
        self.assertNotIn(".lineLimit(2)", headline)
        self.assertIn("if route.page == .history", manager)
        menu = declaration(manager, "private struct LCRefreshAppMenu:")
        self.assertIn("if status.isStale", menu)
        self.assertIn("Button { selection = app }", menu)
        self.assertNotIn("startSelected", menu)
        self.assertIn("guard !status.isStale", declaration(shell, "private func selectedAction("))
        self.assertIn("if route.app != nil || activity.running || activity.uncertain", manager)
        self.assertIn("guard route?.app == nil", declaration(shell, "private func retry()"))
        self.assertIn("route?.app == nil && !busy", declaration(shell, "private var canStart: Bool"))
        start = declaration(declaration(shell, "struct V3RefreshAllButton:"), "private func start()")
        self.assertIn("guard route?.app == nil else { return }\n        refresh.start(", start)
        self.assertIn("selectedHistoryIDs.removeAll()", declaration(manager, ".onChange(of: route.page)"))
        self.assertEqual((shell + settings).count("NRG-Wardog on GitHub"), 1)
        if shutil.which("swiftc"):
            subprocess.run(["swiftc", "-frontend", "-parse", *(str(self.root / p) for p in (*VIEWS, dashboard.SHARED))],
                           check=True, timeout=60)

    def test_home_keeps_the_app_identity_and_time_together_at_narrow_widths(self):
        dashboard.patch_repository(self.root)
        shell, _, settings, _ = self.views()
        home = declaration(shell, "private struct V3HomeView:")
        headline = declaration(shell, "private struct LCExpiryHeadline:")
        self.assertIn("!status.isStale, let expiry = LCAppExpiry.earliest", headline)
        self.assertIn("V3InstalledAppIcon(identifier: expiry.app.identifier, version: expiry.app.version", headline)
        self.assertIn("status.installedApps.count > 1", headline)
        self.assertIn("if validity.urgent", headline)
        self.assertIn("!typeSize.isAccessibilitySize", headline)
        self.assertIn("@ScaledMetric(relativeTo: .largeTitle)", headline)
        self.assertIn("seconds >= 60", headline)
        self.assertIn("text.characters[index].isNumber", headline)
        self.assertNotIn(".minimumScaleFactor", headline)
        self.assertNotIn(".lineLimit(1)", headline)
        row = declaration(shell, "struct LCListRow:")
        self.assertIn("LCValueRow(title, minimumHeight: minimumHeight)", row)
        self.assertIn("spokenValue ?? value", row)
        self.assertIn(".accessibilityElement(children: .combine)", row)
        for owner in (declaration(home, "private func refreshLink("), declaration(home, "private func shortcut("),
                      declaration(settings, "func row(_ title:")):
            self.assertIn("LCListRow(", owner)
        self.assertNotIn("Divider()", declaration(home, "private var shortcuts:"))
        self.assertIn("status.isStale ? nil : status.installedAppCount", home)
        self.assertIn("if showSources", declaration(home, "private var shortcuts:"))

    def test_expanded_account_uses_one_adaptive_column_pair_and_keeps_destinations(self):
        dashboard.patch_repository(self.root)
        shell = self.views()[0]
        home = declaration(shell, "private struct V3HomeView:")
        links = declaration(home, "private var accountLinks:")
        self.assertIn('DisclosureGroup(isExpanded: $accountExpanded)', home)
        self.assertIn('} footer: {\n                    if accountExpanded, let date = status.updatedAt', home)
        self.assertIn('accountLinks.padding(.leading, homeTypeSize.isAccessibilitySize ? 0 : 16)', home)
        self.assertNotIn('status.updatedAt', links)
        self.assertNotIn('Label("', links)
        self.assertNotIn('Spacer()', links)
        self.assertEqual(links.count('NavigationLink {'), 5)
        for title, target in (("Apple ID", "SignIn"), ("Developer Team", "DeveloperServices"),
                              ("Signing Status", "Certificates"), ("Pairing Status", "Pairing"),
                              ("Certificate Expiry", "Certificates")):
            destination = links.split(f'LCValueRow(Text("{title}"))')[0].rsplit('NavigationLink {', 1)[1]
            self.assertIn(f'V3{target}View().environmentObject(status)', destination)
        for guard in ('status.activeAccountPresent', 'status.activeTeamPresent', 'V3LocalizedText(status.signing)',
                      'displayText(statusConnected: !status.isStale', '!status.isStale, status.activeCertificatePresent',
                      'date > .distantPast, date < .distantFuture', 'date: .numeric, time: .shortened',
                      'LCAppValidity.dateText(date, language: language)'):
            self.assertIn(guard, links)
        self.assertEqual(declaration(shell, 'struct V3AccountSettings:').count('LCValueRow('), 4)
        row = declaration(shell, 'struct LCValueRow<') + declaration(shell, 'struct LCAdaptivePair<')
        for token in ('ViewThatFits(in: .horizontal)', 'VStack(alignment: .leading', '!typeSize.isAccessibilitySize',
                      'alignment: .firstTextBaseline', 'alignment: .trailing', 'minimumHeight: CGFloat = 44',
                      '.lineLimit(nil)', '.accessibilityElement(children: .combine)'):
            self.assertIn(token, row)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "SwiftUI layout requires macOS")
    def test_status_row_fits_short_values_and_wraps_long_values(self):
        dashboard.patch_repository(self.root)
        shell = self.views()[0]
        source = self.root / 'layout.swift'
        readable = declaration(shell, 'struct LCReadableContent:').replace(
            'Color(uiColor: .systemGroupedBackground)', 'Color.gray.opacity(0.1)')
        source.write_text('\n'.join(['import SwiftUI\nimport AppKit', readable, declaration(shell, 'struct LCDetailText:'),
                                      declaration(shell, 'struct LCAdaptivePair<'),
                                      declaration(shell, 'struct LCValueRow<'), declaration(shell, 'struct LCListRow:'),
                                      Path(__file__).with_name('status_layout.swift').read_text(encoding='utf-8')]),
                          encoding='utf-8')
        binary = self.root / 'layout'
        subprocess.run(['swiftc', '-parse-as-library', str(source), '-o', str(binary)], check=True, timeout=90)
        subprocess.run([str(binary)], check=True, timeout=30)

    def test_history_selection_separates_clear_all_and_respects_motion_preferences(self):
        dashboard.patch_repository(self.root)
        manager = self.views()[1]
        section = declaration(manager, "private var historySection:")
        actions = declaration(section, "historyActions {")
        self.assertIn("withAnimation(reduceMotion ? nil : .default)", actions)
        self.assertIn('if !isSelectingHistory { selectedHistoryIDs.removeAll() }', actions)
        self.assertIn('Text("Clear All")', actions)
        self.assertNotIn('showClearHistoryConfirmation', declaration(actions, 'if isSelectingHistory {'))
        self.assertIn('showClearHistoryConfirmation = true', declaration(actions, 'else {'))
        self.assertIn('action: deleteSelectedHistory', section)
        self.assertIn('.disabled(selectedHistoryIDs.isEmpty)', section)
        self.assertIn('typeSize.isAccessibilitySize', declaration(manager, 'func historyActions<'))
        self.assertIn('ViewThatFits(in: .horizontal)', declaration(manager, 'func historyActions<'))
        self.assertIn('if typeSize >= .xxLarge', declaration(manager, 'var pagePicker:'))
        content = declaration(manager, 'private func historyContent(')
        self.assertIn('LiveContainerRefreshHistoryPresentation.title(', content)
        self.assertEqual(content.count('.font(.subheadline).modifier(LCDetailText())'), 2)
        self.assertIn('LCDiagnosticDisclosure(details: details)', content)

    def test_source_feedback_keeps_one_copy_path_and_the_original_preview_checks(self):
        original = declaration(self.views()[0], 'struct V3SourcesView:')
        dashboard.patch_repository(self.root)
        source = declaration(self.views()[0], 'struct V3SourcesView:')
        for marker in ('private func startPreviewSource()', 'private func confirmAdd(',
                       'private func cancelSourceEditing()', 'private func dismissKeyboard()'):
            self.assertIn(declaration(original, marker), source)
        self.assertIn('addSucceeded ? V3StatusSeverity.completed.icon : "info.circle.fill"', source)
        error = declaration(source, 'if let sourceFailure {')
        self.assertIn('LCProblemCardText.summary(sourceFailure.whatHappened', error)
        self.assertIn('V3Localization.prose(sourceFailure.whatToDo', error)
        self.assertIn('diagnostics: sourceFailure.technicalDetails', error)
        self.assertNotIn('UIPasteboard', error)
        self.assertNotIn('DisclosureGroup(', error)

    def test_secondary_pages_adapt_without_changing_actions_or_presenting_a_batch(self):
        before = self.views()[0]
        dashboard.patch_repository(self.root)
        shell, _, settings, apps = self.views()
        detail = declaration(shell, 'struct V3SideStoreAppDetail:')
        self.assertIn('LCValueRow(Text("State"))', detail)
        self.assertIn('LCValueRow(Text("Certificate"))', detail)
        self.assertIn('if !app.version.isEmpty', detail)
        self.assertIn('LCValueRow(V3LocalizedText(label))', declaration(shell, 'private func capacityRow('))
        self.assertEqual(declaration(shell, 'struct V3HealthView:').count('LCValueRow('), 3)
        self.assertIn('displayText(statusConnected: !status.isStale', declaration(shell, 'struct V3PairingView:'))
        self.assertIn('LCAdaptivePair {', declaration(apps, 'var library:'))
        selected = declaration(shell, 'private func selectedAction(')
        busy = declaration(selected, 'else if busy {')
        self.assertIn('buttonLabel', busy)
        self.assertNotIn('Button(', busy)
        self.assertNotIn('Text("Refresh All")', selected)
        self.assertIn('refresh.startSelected(target.identifier, status: status)', selected)
        self.assertIn('.accessibilityValue(Text(verbatim: percent))', declaration(settings, 'struct LCGuestReturnSettings:'))
        for name, key, lock in [('Anisette', 'anisetteReset', 'remoteBusy'), ('SideSign', 'sidesignReset', 'busy')]:
            section = declaration(shell, f'struct V3{name}View:')
            reset = f'Button("Reset to Defaults", role: .destructive) {{ Task {{ await remote("{key}") }} }}'
            self.assertIn(reset, before)
            self.assertIn('\n                ' + reset + f'\n                    .disabled({lock})', section)
            self.assertEqual(section.count(reset), 1)

    def test_catalog_layout_preserves_visibility_and_retry_policy(self):
        original = declaration(self.views()[0], 'struct V3CatalogView:')
        dashboard.patch_repository(self.root)
        shell = self.views()[0]
        source = declaration(shell, 'struct V3SourcesView:')
        self.assertIn('.accessibilityLabel(Text("Reload Sources"))', source)
        self.assertIn('Text(verbatim: url)', source)
        self.assertNotIn('.truncationMode(.middle)', source)
        catalog = declaration(shell, 'struct V3CatalogView:')
        for marker in ('private func installedGuest(', 'private func guestHasUpdate(', 'private func load()',
                       'switch V3CatalogRetryPresentationPolicy.action('):
            self.assertIn(declaration(original, marker), catalog)
        self.assertIn('diagnostics: failure?.technical', catalog)
        self.assertNotIn('UIPasteboard.general', catalog)
        self.assertIn('LCAdaptivePair {', catalog)
        self.assertIn('[app.developer, version].filter { !$0.isEmpty }', catalog)
        self.assertIn('if let installed = status.installedApps.first(', catalog)
        self.assertIn('else if guestHasUpdate(app)', catalog)
        self.assertIn('else if installedGuest(for: app) != nil', catalog)

    def test_verified_feedback_is_separate_from_warnings_and_preserves_details(self):
        dashboard.patch_repository(self.root)
        shell = self.views()[0]
        button = declaration(shell, "struct V3RefreshAllButton:")
        feedback = declaration(button, "private var feedback:")
        verified = declaration(feedback, "if refresh.showsVerifiedSuccess && !activity.uncertain {")
        self.assertIn("} else if showsBatchAction {", button)
        self.assertIn("LCAdaptivePair { heading } trailing: { compactButton }", button)
        self.assertIn("UIAccessibility.post(notification: .announcement", shell)
        self.assertIn('Image(systemName: "checkmark.circle.fill").foregroundColor(.green)', verified)
        self.assertIn('language.ui("Refresh verified")', verified)
        self.assertIn("V3RefreshResultText.spokenCounts", verified)
        self.assertIn("resultDetails = refresh.resultDetails()", verified)
        self.assertNotIn(".background(", verified)
        self.assertIn("minHeight: 52", verified)
        activity = declaration(declaration(button, "else if showsBatchAction {"), "if busy {")
        self.assertIn("buttonLabel", activity)
        self.assertNotIn("Button(action: start)", activity)
        self.assertNotIn("LCProblemCard", verified)
        self.assertIn(verified + " else if refresh.isTerminal && !refresh.showsVerifiedSuccess {", feedback)
        warning = declaration(feedback, "else if refresh.isTerminal && !refresh.showsVerifiedSuccess {")
        self.assertIn("LCProblemCard(", warning)
        self.assertIn("failed: refresh.attempt.phase == .failed && !activity.uncertain && refresh.skipped == 0", warning)
        self.assertIn("refresh.acknowledge()", warning)
        self.assertIn("recoveryActions", warning)
        self.assertIn("resultDetails = refresh.resultDetails()", warning)
        self.assertNotIn("Preview Diagnostics", button)
        self.assertNotIn("ForEach(refresh.attempt.targets)", warning)
        self.assertNotIn("diagnostics:", warning)
        self.assertIn(".frame(minWidth: 44, minHeight: 44)", declaration(shell, "struct LCProblemCard<"))
        sheet = declaration(button, ".sheet(item: $resultDetails)")
        self.assertIn("ShareLink(item: details.diagnostics)", sheet)
        self.assertIn("LCDiagnosticText(details: details.diagnostics)", sheet)
        self.assertIn("UIPasteboard.general.string = details", declaration(shell, "struct LCDiagnosticText:"))
        self.assertIn("ForEach(details.targets)", sheet)
        self.assertIn("LCDiagnosticDisclosure(details: details.diagnostics)", sheet)
        self.assertNotIn("refresh.diagnostics", sheet)
        row = declaration(button, "private func targetRow(")
        self.assertIn("row.displayName(in: status.isStale ? [] : status.installedApps)", row)
        self.assertIn("Text(verbatim: displayName.isEmpty ? row.bundleID", row)
        self.assertNotIn(".lineLimit(3)", row)
        self.assertIn("displayName.isEmpty ? row.bundleID : displayName", row)
        self.assertIn(r"name=\(row.name) outcome=\(row.outcome)", declaration(shell, "private func renderAttempt("))

        # A partial application must never count as a successful patch.
        (self.root / dashboard.SHELL).write_text(shell.replace(verified + " else ", ""), encoding="utf-8")
        before = self.views()
        with self.assertRaisesRegex(ValueError, "Partial or outdated"):
            dashboard.patch_repository(self.root)
        self.assertEqual(self.views(), before)

    def test_consistent_expiry_and_schedule_across_views(self):
        dashboard.patch_repository(self.root)
        shell, _, _, _ = self.views()
        for view in ("private struct LCExpiryHeadline:", "private struct LCSideloadedCard:", "struct LCAppExpiryInfo:"):
            body = declaration(shell, view)
            self.assertIn("validity.title(language)", body)
            self.assertIn("language.shortExpiry(LCAppValidity.dateText(", body)
        self.assertEqual(shell.count("LCAppExpiryInfo(expiration:"), 3)
        self.assertIn("!status.isStale", declaration(shell, "private func requestRefresh(confirmed:"))
        for view in ("func localizedScheduleState(", "private var scheduleSummary:"):
            self.assertIn(".scheduleDescription(", declaration(shell, view))

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_home_uses_only_the_run_verified_host_profile_expiry(self):
        dashboard.patch_repository(self.root)
        shell, _, _, _ = self.views()
        source = self.root / "host_expiry.swift"
        support = (self.root / launch.SUPPORT_PATH).read_text(encoding="utf-8")
        source.write_text("import Foundation\nimport CoreFoundation\n" +
            dashboard.region(support, "public struct CombinedRefreshTargetPlan:", "enum V3SharedAppGroup {") + "\n" +
            "\n".join(declaration(shell, signature) for signature in (
                "enum V3RefreshAllTerminalEvidencePolicy {", "enum V3HomeRefreshVerificationPolicy {",
                "enum V3AppIdentity:", "struct V3SideStoreApp:", "extension V3SideStoreApp {",
                "enum LCHostProfileExpiry {")) + r'''

func instant(_ value: String) -> Date {
    ISO8601DateFormatter().date(from: value)!
}

@main struct HostExpiryTest {
    static func main() {
        let hostID = V3HostProfileRenewalProof.originalHostID
        let runID = UUID().uuidString
        let baseline = instant("2027-01-08T14:50:48Z")
        let issued = instant("2027-01-01T20:01:00Z")
        let verifiedAt = instant("2027-01-01T20:01:03Z")
        let expiry = instant("2027-01-08T20:01:00Z")
        let binding = String(repeating: "a", count: 64)
        let row: [String: Any] = ["identifier": "host-row", "bundleID": hostID,
            "name": "LiveContainer", "version": "6.0.2", "certificateStatus": "valid",
            "isActive": true, "hasUpdate": false, "isHost": true,
            "expirationDate": baseline, "refreshedDate": issued]
        let app = V3SideStoreApp(row)!
        let entry: [String: Any] = ["bundle_id": hostID, "success": true,
            "previous_expiration_date": baseline, "expiration_date": expiry, "refreshed_date": issued,
            "verification": ["version": 1, "mutationDispatched": true,
                "installAcknowledged": true, "profileStore": "matched",
                "renewal": "extended", "certificate": "valid"]]
        let manifest: [String: Any] = ["version": 2, "schema": "LiveContainerRefreshManifestV2",
            "run_id": runID, "date": verifiedAt, "requested_ids": [hostID],
            "expected_ids": [hostID], "skipped_ids": [String](), "results": [entry],
            "host_main_profile_readback": ["version": 1, "run_id": runID, "installed_binding": binding,
                "previous_expiration": baseline, "expiration": expiry, "creation": issued,
                "certificate_expiration": expiry.addingTimeInterval(86400),
                "before_at": issued.addingTimeInterval(-1), "after_at": verifiedAt]]
        let retained = V3RetainedHostProfileExpiry.record(manifest, runID: runID,
            embeddedExpiration: baseline, installedBinding: binding)!
        let resolved = LCHostProfileExpiry.resolving([app], retained: retained, installedBinding: binding,
            activeRunID: nil, hostHandoffPending: false, uncertainMutationRunID: nil,
            identityStable: true, recoveryHold: false)
        precondition(resolved[0].lcVerifiedProfileExpiry == expiry)
        precondition(resolved[0].expirationDate == baseline)

        func unchanged(_ candidate: V3SideStoreApp, saved value: [String: Any]? = retained,
                       active: String? = nil, handoff: Bool = false,
                       uncertain: String? = nil, stable: Bool = true, recovery: Bool = false,
                       installed: String? = binding) -> Bool {
            LCHostProfileExpiry.resolving([candidate], retained: value, installedBinding: installed,
                activeRunID: active, hostHandoffPending: handoff,
                uncertainMutationRunID: uncertain, identityStable: stable,
                recoveryHold: recovery)[0].lcVerifiedProfileExpiry == nil
        }
        precondition(unchanged(app, active: runID))
        precondition(unchanged(app, handoff: true))
        precondition(unchanged(app, uncertain: runID))
        precondition(unchanged(app, stable: false))
        precondition(unchanged(app, recovery: true))
        precondition(unchanged(app, saved: nil))
        precondition(unchanged(app, installed: nil))
        precondition(unchanged(app, installed: String(repeating: "b", count: 64)))
        var missingBaseline = retained
        missingBaseline.removeValue(forKey: "embedded_expiration")
        precondition(unchanged(app, saved: missingBaseline))
        var staleRow = row
        staleRow["refreshedDate"] = issued.addingTimeInterval(1)
        let staleApp = V3SideStoreApp(staleRow)!
        precondition(unchanged(staleApp))
        var replacementRow = row
        replacementRow["expirationDate"] = baseline.addingTimeInterval(60)
        let replacement = V3SideStoreApp(replacementRow)!
        precondition(unchanged(replacement))

        // A longer-lived extension cannot make an unchanged host profile look renewed.
        var unchangedHost = entry
        unchangedHost["expiration_date"] = baseline
        unchangedHost["verification"] = ["version": 1, "mutationDispatched": true,
            "installAcknowledged": true, "profileStore": "matched",
            "renewal": "extended", "certificate": "valid"]
        var falsePositive = manifest
        falsePositive["results"] = [unchangedHost]
        precondition(V3RetainedHostProfileExpiry.record(falsePositive, runID: runID,
            embeddedExpiration: baseline, installedBinding: binding) == nil)
        var aggregateOnly = manifest
        aggregateOnly.removeValue(forKey: "host_main_profile_readback")
        precondition(V3RetainedHostProfileExpiry.record(aggregateOnly, runID: runID,
            embeddedExpiration: baseline, installedBinding: binding) == nil)

        // The latest attempt can clear its manifest and trim the old ledger.
        // Historical validity remains usable independently of both.
        let defaults = UserDefaults(suiteName: "host-expiry-test.\(UUID().uuidString)")!
        defaults.set(retained, forKey: V3RetainedHostProfileExpiry.key)
        defaults.removeObject(forKey: "liveContainerAutoRefreshVerification")
        defaults.set([UUID().uuidString: ["state": "failed", "stage": "network"]],
            forKey: "liveContainerAutoRefreshRunLedger")
        let afterPreflightFailure = LCHostProfileExpiry.resolving([app],
            retained: defaults.dictionary(forKey: V3RetainedHostProfileExpiry.key), installedBinding: binding,
            activeRunID: nil, hostHandoffPending: false, uncertainMutationRunID: nil,
            identityStable: true, recoveryHold: false)
        precondition(afterPreflightFailure[0].lcDisplayExpiry == expiry)
    }
}
''', encoding="utf-8")
        binary = self.root / "host_expiry"
        subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], check=True, timeout=120)
        subprocess.run([str(binary)], check=True, timeout=30)

    def test_guide_uses_current_menu_names_and_links(self):
        root = Path(__file__).resolve().parents[1]
        guide = (root / "docs/USER_GUIDE.zh-CN.md").read_text(encoding="utf-8")
        readme = (root / "README.zh-CN.md").read_text(encoding="utf-8")
        self.assertIn("docs/USER_GUIDE.zh-CN.md", readme)
        for anchor in re.findall(r"\((?:docs/USER_GUIDE.zh-CN.md)?#([^)]+)\)", readme + guide):
            if not anchor.isascii():
                self.assertIn("## " + anchor + "\n", guide)
        for anchor in re.findall(r"\.\./README\.zh-CN\.md#([^)]+)", guide):
            self.assertIn(f'<a id="{anchor}"></a>', readme)
        catalog = json.loads(pinned("Resources/Localizable.xcstrings"))["strings"]
        for key in ("Account and Signing", "Sign In with Apple ID", "Apps and Data", "Guest Runtime",
                    "Refresh, Schedule and History", "Import Pairing File", "Scheduled refresh",
                    "Install with SideStore", "Add to LiveContainer", "lc.appList.installFromUrl",
                    "lc.appSettings.lockApp", "lc.appSettings.hideApp", "lc.settings.strictHiding",
                    "lc.appBanner.copyLaunchUrl", "lc.appBanner.addToHomeScreen", "Collapse Return Button",
                    "Developer Settings", "Nuke SideStore", "Copy Details", "Copy Diagnostics",
                    "Technical details", "Sign-in diagnostics", "Retry Provisioning", "Test Refresh"):
            self.assertIn(catalog[key]["localizations"]["zh-Hans"]["stringUnit"]["value"], guide)
        for path in ("设置 → 账户与签名 → 使用 Apple ID 登录", "设置 → 外观与语言 → 显示源",
                     "应用 → 已侧载", "首页 → 历史记录", "首页 → 计划 → 后台调度诊断",
                     "首页 → 计划 → 选择单个应用", "取消选择"):
            self.assertIn(path, guide)

    def test_guide_diagnostics_match_the_retained_service_and_shell(self):
        guide = (Path(__file__).resolve().parents[1] / "docs/USER_GUIDE.zh-CN.md").read_text(encoding="utf-8")
        support, shell = self.original[launch.SUPPORT_PATH], self.original[dashboard.SHELL]
        self.assertIn("SS-AUTH-C11-S03-T01-A00", guide)
        for code in re.findall(r"`(SS-[A-Z]+-D\d+)`", guide):
            self.assertIn(code, shell)
        for token in re.findall(r"`([ACFST]\d{2})`", guide):
            if token.startswith("A"):
                self.assertIn(f'kindToken = "{token}"', declaration(shell, "static func diagnosticCode(for failure:"))
            else:
                self.assertIn(f'return "{token}"', support)
        for key in ("source_step", "server_code", "retryable", "typed_error", "http_status"):
            self.assertIn(key + "=", declaration(shell, "enum V3AuthFailureDiagnosticsPolicy"))
            self.assertIn(key + "=", guide)

    def test_late_anchor_drift_does_not_leave_a_partial_dashboard(self):
        settings = self.root / dashboard.SETTINGS
        text = settings.read_text(encoding="utf-8").replace('Section("Build Candidate")', 'Section("Changed")')
        settings.write_text(text, encoding="utf-8")
        before = self.views()
        with self.assertRaisesRegex(ValueError, "Build Candidate"):
            dashboard.patch_repository(self.root)
        self.assertEqual(self.views(), before)
        self.assertEqual((self.root / dashboard.SHARED).read_text(), self.original[dashboard.SHARED])

    def test_rejects_older_dashboard_without_adding_a_tab(self):
        path = self.root / dashboard.SHELL
        original = path.read_text()
        for version in (1, 4):
            path.write_text(original + f"\n// LC_REFRESH_DASHBOARD_V{version}\n")
            before = self.views()
            with self.assertRaisesRegex(ValueError, "Partial or outdated"):
                dashboard.patch_repository(self.root)
            self.assertEqual(self.views(), before)
        self.assertEqual((self.root / dashboard.SHARED).read_text(), self.original[dashboard.SHARED])

    def test_existing_dashboard_with_old_app_cards_is_not_accepted_as_current(self):
        dashboard.patch_repository(self.root)
        path = self.root / dashboard.SHELL
        shell = path.read_text(encoding="utf-8")
        old = shell.replace("countdown(compact: true).fixedSize()", "countdown.fixedSize()")
        self.assertNotEqual(old, shell)
        path.write_text(old, encoding="utf-8")
        before = self.views()
        with self.assertRaisesRegex(ValueError, "Partial or outdated"):
            dashboard.patch_repository(self.root)
        self.assertEqual(self.views(), before)

    def test_app_library_keeps_hidden_app_protection_and_install_actions(self):
        original = self.views()[-1]
        dashboard.patch_repository(self.root)
        shell, _, _, apps = self.views()
        for signature in ("func authenticateUser()", "func handleURL(url :", "func onAppear()"):
            self.assertIn(declaration(original, signature), apps)
        hidden = 'if LCUtils.appGroupUserDefault.bool(forKey: "LCStrictHiding")'
        expected = declaration(original, hidden)
        for key in ("hiddenApps", "hideAppTip"):
            expected = expected.replace(f'Text("lc.appList.{key}".loc)',
                                        f'Text(verbatim: displayLanguage.ui("lc.appList.{key}"))')
        self.assertEqual(expected.split(), declaration(apps, hidden).split())
        self.assertRegex(apps, r'LCAppSectionTitle\(title: "Guests", count: guestCount\)\s*'
                               r'\.onTapGesture\(count: 3\) \{ Task \{ await authenticateUser\(\)')
        self.assertIn("await authenticateUser()", declaration(apps, "if searchContext.debouncedQuery.isEmpty &&"))
        self.assertIn("|| !sharedModel.isHiddenAppUnlocked", declaration(apps, "var filteredHiddenApps:"))
        for action in ("V3InstallButton()", "startInstallFromUrl()", "onOpenWebViewTapped()", "LCCustomSortView()"):
            self.assertEqual(original.count(action), apps.count(action))
        self.assertIn("Array(repeating: GridItem(.flexible()", declaration(apps, "private var gridColumns:"))
        self.assertIn("count: 4", declaration(apps, "private var gridColumns:"))
        self.assertIn("V3AppActions(app: app, openRefresh: { showRefresh = true })", declaration(shell, "private struct LCSideloadedCard:"))
        self.assertIn("V3SideStoreAppDetail(identifier: app.identifier)", shell)
        self.assertEqual(shell.count('status.perform("refreshApp",'), 1)
        # Pre-library dashboards and partially applied updates cannot be mistaken for current ones.
        (self.root / dashboard.APP_LIST).write_text(original, encoding="utf-8")
        before = self.views()
        with self.assertRaisesRegex(ValueError, "Partial or outdated"):
            dashboard.patch_repository(self.root)
        self.assertEqual(self.views(), before)

    def test_app_rows_prioritize_name_expiry_and_scope_without_shrinking_type(self):
        dashboard.patch_repository(self.root)
        shell, manager, _, apps = self.views()
        row = declaration(shell, "private struct LCSideloadedCard:")
        for owner in (row, declaration(shell, "private struct LCAppExpiry {"),
                      declaration(shell, "struct V3SideStoreAppDetail:"),
                      declaration(shell, "private func selectedAction("),
                      declaration(manager, "private struct LCRefreshAppMenu:")):
            self.assertIn("app.lcDisplayName", owner)
        self.assertIn(".modifier(LCDetailText())", row)
        self.assertIn('ViewThatFits(in: .horizontal)', row)
        section = declaration(shell, "struct V3InstalledAppsSection:")
        self.assertIn('LazyVGrid(columns: typeSize.isAccessibilitySize', section)
        self.assertNotIn('Divider()', section)
        self.assertIn('.fill(cardColor.opacity(validity.urgent ? 0.14 : 0.11))', row)
        self.assertIn('case .remaining: return validity.urgent ? .orange : .blue', row)
        self.assertIn('if let expiration {', row)
        self.assertIn('V3Localization.date(expiration, date: .numeric, time: .shortened', row)
        self.assertIn('language.shortExpiry(LCAppValidity.dateText(expiration', row)
        self.assertIn('language.hostBadge', row)
        self.assertIn('countdown(compact: true).fixedSize()', row)
        countdown = declaration(row, 'private func countdown(')
        self.assertIn('.frame(minWidth: 44, minHeight: 44)', countdown)
        self.assertIn('language.remainingTitle', countdown)
        self.assertIn('if case .remaining = validity, busy == nil', countdown)
        self.assertIn('.fill(actionable ? actionColor : cardColor.opacity(0.16))', countdown)
        self.assertIn('else if actionable {', countdown)
        self.assertIn('Image(systemName: "arrow.clockwise")', countdown)
        self.assertNotIn('exclamationmark.triangle', countdown)
        self.assertIn('.accessibilityValue(Text(verbatim: fullValue))', countdown)
        self.assertIn('app.isHost ? language.ui("Refresh All")', row)
        self.assertIn('if actionable {', row)
        self.assertIn('Button { requestRefresh(confirmed: false) }', row)
        self.assertIn('requestRefresh(confirmed: true)', row)
        self.assertIn('validity != .unknown, validity != .inactive', row)
        self.assertNotIn('.minimumScaleFactor', row)
        self.assertIn('contrast == .increased', row)
        self.assertIn('if reduceMotion { transaction.disablesAnimations = true }', apps)
        self.assertIn('.frame(minWidth: 44, minHeight: 44)', declaration(apps, 'var sortMenu:'))

    def test_expiry_action_colors_distinguish_states_and_contrast_with_white_type(self):
        dashboard.patch_repository(self.root)
        row = declaration(self.views()[0], 'private struct LCSideloadedCard:')
        colors = declaration(row, 'private var actionColor:')
        self.assertIn('case .expired:', colors)
        self.assertIn('validity.urgent ?', colors)
        self.assertIn('scheme == .dark ? .white : .black', colors)
        self.assertIn('contrast == .increased && scheme == .dark ? .black : .white', row)
        rgb = re.findall(r'Color\(red: ([\d.]+), green: ([\d.]+), blue: ([\d.]+)\)', colors)
        self.assertEqual(len(set(rgb)), 3)
        gray = re.search(r'Color\(white: ([\d.]+)\)', colors).group(1)
        for triple in rgb + [(gray, gray, gray)]:
            channels = [v / 12.92 if v <= 0.04045 else ((v + 0.055) / 1.055) ** 2.4 for v in map(float, triple)]
            luminance = sum(v * w for v, w in zip(channels, (0.2126, 0.7152, 0.0722)))
            self.assertGreaterEqual(1.05 / (luminance + 0.05), 4.5, triple)

    @unittest.skipUnless(sys.platform == "darwin" and shutil.which("swiftc"), "SwiftUI harness requires macOS")
    def test_single_and_all_refresh_dispatch_and_verification(self):
        dashboard.patch_repository(self.root)
        shell, _, _, apps = self.views()
        source = self.root / "actions.swift"
        source.write_text(refresh_types(shell, (self.root / launch.SUPPORT_PATH).read_text(encoding="utf-8"))
                          + declaration(apps, "class SearchContext:") + "\n"
                          + pinned("LiveContainerSwiftUI/Utilities/V3Localization.swift") + "\n"
                          + "enum V3AuthFailureDiagnosticsPolicy {\n"
                          + declaration(shell, "static func diagnosticCode(for failure:") + "\n}\n"
                          + declaration(client_config.SHELL_ADDITIONS, "private enum LCAnisetteClientConfigCopy") + "\n"
                          + declaration(shell, "enum LCAppValidity:") + "\n"
                          + Path(__file__).with_name("app_actions.swift").read_text(encoding="utf-8"),
                          encoding="utf-8")
        binary = self.root / "actions"
        subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], check=True, timeout=120)
        subprocess.run([str(binary)], check=True, timeout=30)

    def test_certificate_rows_preserve_portal_ownership_mutations_and_confirmations(self):
        certificates.patch_repository(self.root)
        old = declaration(self.views()[0], "struct V3CertificatesView:")
        dashboard.patch_repository(self.root)
        shell = self.views()[0]
        view = declaration(shell, "struct V3CertificatesView:")
        rows = declaration(shell, "private extension V3CertificatesView {")
        for marker in ("private func loadPortal()", "private func reload()", "private func setActive(",
                       "private func runConfirmed(", "private func presentCertificateFailure(",
                       '.confirmationDialog("Are you sure?"', '.onChange(of: status.identityStamp)',
                       '.onChange(of: status.authenticationActive)'):
            self.assertIn(declaration(old, marker), view)
        self.assertIn("LC_CERT_EXPORT_GUIDANCE_V2", view)
        self.assertIn("certificateRow(cert, onDevice: true)", view)
        self.assertIn("certificateRow(cert, onDevice: false)", view)
        self.assertLess(rows.index("certificateLanguage.shortExpiry"), rows.index("Text(verbatim: cert.serial)"))
        self.assertIn("if onDevice && !cert.active", rows)
        self.assertIn('confirm = (onDevice ? "delete" : "revoke", cert.serial)', rows)
        self.assertIn(".buttonStyle(.borderless)", rows)
        self.assertIn("failure.diagnosticCode", rows)
        self.assertIn("technical: failure.technicalDetails", rows)
        self.assertIn("errorID: failure.diagnosticCode", rows)
        self.assertNotIn('"Error ID:"', rows)
        self.assertIn('if let errorID', declaration(shell, 'struct LCDiagnosticDisclosure:'))
        self.assertIn('if reviewAccount && !status.needsSignIn', rows)
        self.assertIn('Button { reviewingAccount = true }', rows)
        self.assertIn('.background { accountReviewLink }', view)
        self.assertIn('NavigationLink(isActive: $reviewingAccount)', rows)
        self.assertIn('page: .account)', declaration(rows, 'var accountReviewLink:'))
        self.assertNotIn('reviewingAccount', declaration(view, '.onDisappear {'))
        self.assertNotIn("status.signOut()", rows)
        self.assertNotIn("V3ServiceBridge.shared.request", rows)

    def test_optional_sheets_offer_close_without_unlocking_the_operation_sheet(self):
        dashboard.patch_repository(self.root)
        shell = self.views()[0]
        close = declaration(shell, 'private struct LCSheetClose:')
        self.assertIn('Button("Close") { dismiss() }', close)
        for page, count in (("Pairing", 2), ("Connection", 1), ("Certificates", 1), ("Anisette", 1)):
            self.assertEqual(shell.count(f'NavigationView {{ V3{page}View().environmentObject(status).modifier(LCSheetClose()) }}'), count)
        self.assertEqual(shell.count('.modifier(LCSheetClose())'), 5)
        self.assertIn('.interactiveDismissDisabled(true)', declaration(shell, 'struct V3OperationSheet:'))

    def test_settings_keeps_destinations_bindings_and_certificate_routes(self):
        certificates.patch_repository(self.root)
        signing.patch_repository(self.root)
        old_shell, _, old_settings, _ = self.views()
        dashboard.patch_repository(self.root)
        shell, _, settings, _ = self.views()

        before = declaration(old_shell, "struct V3AccountSettings:") + old_settings
        after = declaration(shell, "struct V3AccountSettings:") + settings
        # Settings pushes the refresh detail view, which embeds the manager.
        targets = r"\b(?:LC|V3)\w+View\(\)"
        self.assertCountEqual(re.findall(targets, before), re.findall(targets, after) + ["LCEmbeddedSideStoreRefreshView()"])
        hub = declaration(settings, "var settingsHub: some View")
        self.assertIn("V3RefreshDetailView(status: sideStoreStatus)", hub)
        self.assertIn("V3ConnectionView().environmentObject(sideStoreStatus)", hub)
        for title in ("refreshGroupTitle", "appsGroupTitle", "behaviorTitle", "interfaceTitle"):
            self.assertIn("displayLanguage." + title, hub)
        self.assertIn("$showSources", declaration(settings, "var appearance: some View"))
        behavior = declaration(settings, "var behavior: some View")
        for key in ("silentSwitchAppDesc", "strictHidingDesc"):
            self.assertIn(f'displayLanguage.ui("lc.settings.{key}")', behavior)
        self.assertIn('V3OnScreenText.of("lc.settings.dontSignDesc".loc, language: .selected)', behavior)
        bindings = r"\$[a-zA-Z]\w*"
        self.assertCountEqual(re.findall(bindings, before) + ["$showSources", "$fullResetAlert", "$confirmingSignOut", "$mode", "$delay",
            "$style", "$opacity", "$confirmReset", "$returnTintRGB", "$returnBackgroundRGB"], re.findall(bindings, after))
        self.assertIn("LCGuestReturnSettings()", hub)
        self.assertIn(declaration(old_settings, "private func returnColorBinding("), settings)
        self.assertIn(declaration(old_settings, "func handleURL(url: URL)"), settings)
        self.assertIn("await importCertificateFromSideStore(showSuccessAlert: true)", settings)
        self.assertIn('page(Text("Developer Settings")', declaration(hub, "if sharedModel.developerMode {"))
        developer = declaration(settings, "var developerSettings: some View")
        self.assertNotIn("await nukeSideStore()", declaration(developer, "Section {"))
        self.assertIn("await nukeSideStore()", developer)
        self.assertIn("@Environment(\\.accessibilityReduceTransparency)", settings)
        self.assertNotIn("LinearGradient", declaration(settings, "var accountLink:"))
        self.assertIn("LCListRow(", declaration(settings, "func row(_ title:"))
        self.assertIn("minimumHeight: CGFloat = 44", declaration(shell, "struct LCListRow:"))
        account = declaration(shell, "struct V3AccountSettings:")
        self.assertIn("if !status.isStale, status.activeCertificatePresent", account)
        self.assertNotIn(".lineLimit(1)", declaration(account, "case .account:\n            Section {"))
        self.assertIn('Button("Sign Out", role: .destructive) { status.signOut() }',
                      declaration(account, '.confirmationDialog("Sign Out"'))
        self.assertIn(".onChange(of: status.identityStamp) { _ in confirmingSignOut = false }", account)
        self.assertIn(declaration(old_settings, "func removeCertificate()"), settings)
        self.assertIn(declaration(old_settings, "func nukeSideStore()").replace(
            "certificateRemoveAlert.open()", "fullResetAlert.open()"), settings)
        self.assertEqual(settings.count("fullResetAlert.open()"), 1)
        self.assertEqual(settings.count("certificateRemoveAlert.open()"), 1)
        self.assertIn('.alert(Text("Nuke SideStore"), isPresented: $fullResetAlert.show)', settings)
        for result in ("true", "false"):
            self.assertIn(f"fullResetAlert.close(result: {result})", settings)
        self.assertIn("Text(verbatim: displayLanguage.fullResetWarning)", settings)
        self.assertIn("sharedModel.developerMode = true", declaration(settings, ".onTapGesture(count: 5)"))
        self.assertNotIn("EmptyView()", declaration(settings, "var settingsHub: some View"))
        self.assertIn("NavigationLink(destination: LCJITLessDiagnoseView(), isActive: $v3OpenJITLessDiagnose)",
                      declaration(settings, "var body: some View"))

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_operation_sheet_is_constructible_by_the_shell(self):
        dashboard.patch_repository(self.root)
        shell = self.views()[0]
        sheet = declaration(shell, "struct V3OperationSheet: View {")
        self.assertIn("V3OperationSheet(request: request).environmentObject(status)", shell)
        source = self.root / "Sheet.swift"
        members = [next(line for line in sheet.splitlines() if token in line)
                   for token in ("let request: V3OperationRequest", "var refreshActivity = LCRefreshActivity()")]
        begin = sheet.index("init(request: V3OperationRequest)")
        members.append(sheet[sheet.rfind("\n", 0, begin) + 1:declaration_end(sheet, begin)])
        source.write_text("struct V3OperationRequest {}\nstruct LCRefreshActivity {}\n"
                          + "struct V3OperationSheet {\n" + "\n".join(members) + "\n}\n"
                          + "let request = V3OperationRequest()\nlet sheet = V3OperationSheet(request: request)\n")
        subprocess.run(["swiftc", "-typecheck", str(source)], check=True, timeout=60)

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_hidden_sources_routes_do_not_queue_an_add_or_select_a_missing_tab(self):
        dashboard.patch_repository(self.root)
        shell, manager, _, _ = self.views()
        source = self.root / "tabs.swift"
        source.write_text("import Foundation\n"
                          + declaration((self.root / dashboard.SHARED).read_text(), "public enum LCTabIdentifier:") + "\n"
                          + declaration(pinned("LiveContainerSwiftUI/Utilities/Shared.swift"),
                                        "enum V3ContainerPlacement:") + "\n"
                          + declaration(manager, "struct LCRefreshRoute") + "\n"
                          + declaration(manager, "private enum LCRefreshResultStyle") + "\n"
                          + TAB_HARNESS.replace("/*selection*/", declaration(shell, "var visibleTab: LCTabIdentifier"))
                          .replace("/*openRefresh*/", declaration(shell, "func openRefresh(on model:"))
                          .replace("/*refreshURL*/", dashboard.region(
                              declaration(shell, "private func dispatchURL("),
                              '            case "refresh":', '            default: return'))
                          .replace("/*sourceURL*/", declaration(shell, 'if url.host?.lowercased() == "source"')),
                          encoding="utf-8")
        binary = self.root / "tabs"
        subprocess.run(["swiftc", str(source), "-o", str(binary)], check=True, timeout=60)
        subprocess.run([str(binary)], check=True, timeout=15)

    @unittest.skipUnless(shutil.which("swiftc"), "Swift compiler unavailable")
    def test_active_expiry_and_localized_schedule_states(self):
        dashboard.patch_repository(self.root)
        shell, manager, settings, _ = self.views()
        catalog = json.loads(pinned("Resources/Localizable.xcstrings"))["strings"]
        for language in ("en", "zh-Hans", "zh-Hant", "he", "ru"):
            translations = {key: unit["value"] for key, entry in catalog.items()
                            if (unit := entry.get("localizations", {}).get(language, {}).get("stringUnit"))}
            folder = self.root / (language + ".lproj")
            folder.mkdir()
            (folder / "Localizable.strings").write_bytes(plistlib.dumps(translations, fmt=plistlib.FMT_BINARY))

        source = self.root / "main.swift"
        support = (self.root / launch.SUPPORT_PATH).read_text(encoding="utf-8")
        source.write_text("import CoreFoundation\n" + pinned("LiveContainerSwiftUI/Utilities/V3Localization.swift") + "\n"
                          + declaration(support, "public enum V3RefreshRenewalOutcome:") + "\n"
                          + declaration(support, "public struct V3RefreshUncertaintyTicket") + "\n"
                          + declaration(support, "public enum V3RefreshUncertaintyAcknowledgmentPolicy") + "\n"
                          + dashboard.INTERFACE_COPY.read_text(encoding="utf-8") + "\n"
                          + declaration(manager, "enum LiveContainerRefreshHistoryPresentation {") + "\n"
                          + declaration(shell, "extension V3SideStoreApp {") + "\n"
                          + declaration(shell, "enum LCAppValidity:") + "\n"
                          + declaration(shell, "enum V3HostSigningState:") + "\n"
                          + declaration(shell, "enum V3JITLessReadiness:") + "\n"
                          + declaration(shell, "enum LCProblemCardText {") + "\n"
                          + declaration(settings, "extension V3AppLanguage {") + "\n"
                          + declaration(settings, "private extension V3AppLanguage") + "\n"
                          + declaration(shell, "private struct LCAppExpiry") + "\n"
                          + declaration(shell, "private struct LCHomeValue") + "\n"
                          + ACCOUNT_HARNESS.replace("/*warning*/", declaration(settings, "private var certificateWarning:"))
                          + HARNESS.replace("/*summary*/", declaration(shell, "private var scheduleSummary:")),
                          encoding="utf-8")
        binary = self.root / "dashboard"
        subprocess.run(["swiftc", "-parse-as-library", str(source), "-o", str(binary)], check=True, timeout=90)
        # The dashboard overrides several Chinese strings from the retained catalog.
        # Check the actual on-screen labels against the guide, scoped to the relevant sections.
        labels = subprocess.check_output([str(binary)], text=True, timeout=30).splitlines()
        guide = (Path(__file__).resolve().parents[1] / "docs/USER_GUIDE.zh-CN.md").read_text(encoding="utf-8")
        self.assertEqual(len(labels), 4)
        for title, label in zip(("核对结果和排查", "核对结果和排查", "看懂剩余时间", "连接、签名和刷新"), labels):
            section = guide.split(f"### {title}\n", 1)[1].split("\n##", 1)[0]
            self.assertIn(f"「{label}」", section)


TAB_HARNESS = r'''
enum Color { case green, red, orange, secondary }
enum LCUtils {
    static var scheme = "livecontainer"
    static func appUrlScheme() -> String? { scheme }
}
struct V3SideStoreApp {
    let identifier: String
    var bundleID = "org.example.one"
    var isHost = false
    var isActive = true
}
final class SharedModel { var selectedTab = LCTabIdentifier.home }
struct Tabs {
    final class Requests {
        var refreshRoute = LCRefreshRoute()
        var refreshPresented = false
        /*openRefresh*/
        var requests: [String?] = []
        func requestSourceForm(prefilledURL: String?) { requests.append(prefilledURL) }
    }
    let sharedModel = SharedModel()
    let status = Requests()
    var showSources = false
    var showSourcesHint = false
    /*selection*/
    mutating func open(_ url: URL) {
        /*sourceURL*/
        switch url.host?.lowercased() {
        /*refreshURL*/
        default: return
        }
    }
}
var tabs = Tabs()
for tab in [LCTabIdentifier.home, .apps, .sources, .settings] {
    tabs.sharedModel.selectedTab = tab
    precondition(tabs.visibleTab == (tab == .sources ? .settings : tab))
}
let app = V3SideStoreApp(identifier: "one")
let choices = LCRefreshRoute.choices(in: [app, .init(identifier: "host", isHost: true),
                                          .init(identifier: "inactive", isActive: false), .init(identifier: "")])
precondition(choices.map(\.identifier) == ["one"])
tabs.status.openRefresh(on: tabs.sharedModel, app: app)
let route = tabs.status.refreshRoute
precondition(tabs.visibleTab == .home && tabs.status.refreshPresented && route.page == .schedule)
precondition(route.selectedApp(in: [app])?.identifier == "one")
precondition(route.selectedApp(in: []) == nil && route.app != nil)
precondition(route.selectedApp(in: [.init(identifier: "one", isHost: true)]) == nil)
precondition(route.selectedApp(in: [.init(identifier: "one", bundleID: "changed")]) == nil)
precondition(route.selectedApp(in: [.init(identifier: "one", isActive: false)])?.isActive == false)
tabs.status.refreshPresented = false
tabs.sharedModel.selectedTab = .apps
tabs.open(URL(string: "livecontainer://refresh")!)
precondition(tabs.visibleTab == .home && tabs.status.refreshPresented && tabs.status.refreshRoute.app == nil)
precondition(tabs.status.refreshRoute.id != route.id)
tabs.status.openRefresh(on: tabs.sharedModel, page: .history)
precondition(tabs.status.refreshRoute.page == .history && tabs.status.refreshRoute.app == nil)
for token in ["verified", "renewed", "hostProfileAdvanced", "profileOnlyRenewed"] {
    precondition(LCRefreshResultStyle(token) == .verified)
    precondition(LCRefreshResultStyle(token, skipped: 1) == .attention)
}
for token in ["completed", "coalesced", "unknown", "user_acknowledged_uncertainty"] {
    precondition(LCRefreshResultStyle(token) == .event)
}
for token in ["missed_window", "host_handoff_awaiting_relaunch", "mutationUnconfirmed", "installedUnchanged"] {
    precondition(LCRefreshResultStyle(token) == .attention)
}
precondition(LCRefreshResultStyle("failed") == .failure)
let link = URL(string: "sidestore://source?url=https://example.org/catalog.json")!
tabs.sharedModel.selectedTab = .apps
tabs.open(link)
precondition(tabs.sharedModel.selectedTab == .settings && tabs.status.requests.isEmpty && tabs.showSourcesHint)
tabs.showSources = true
precondition(tabs.visibleTab == .settings)
tabs.open(link)
precondition(tabs.visibleTab == .sources && tabs.status.requests == ["https://example.org/catalog.json"])
LCUtils.scheme = "livecontainer2"
precondition(tabs.visibleTab == .settings)
tabs.open(link)
precondition(tabs.status.requests.count == 1)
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
    var bundleID = "com.example.app"
    var refreshedDate: Date? = nil
    var lcVerifiedProfileExpiry: Date? = nil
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
                    V3SideStoreApp(name: "sentinel", isActive: true, expirationDate: .distantPast),
                    V3SideStoreApp(name: "sentinel", isActive: true, expirationDate: .distantFuture),
                    V3SideStoreApp(name: "invalid", isActive: true, expirationDate: Date(timeIntervalSinceReferenceDate: .nan))]
        precondition(LCAppExpiry.earliest(in: apps) == nil)
        let unnamed = V3SideStoreApp(name: " \n\t", isActive: true, expirationDate: future)
        precondition(LCAppExpiry.earliest(in: [unnamed])?.name == unnamed.bundleID)
        precondition(V3SideStoreApp(name: "  测试  ", isActive: true, expirationDate: nil).lcDisplayName == "测试")
        apps.append(.init(name: "active", isActive: true, expirationDate: future))
        precondition(LCAppExpiry.earliest(in: apps)?.name == "active")
        apps.append(.init(name: "expired", isActive: true, expirationDate: past))
        precondition(LCAppExpiry.earliest(in: apps)?.name == "expired")
        let first = V3SideStoreApp(name: "same", isActive: true, expirationDate: future, bundleID: "first")
        let second = V3SideStoreApp(name: "same", isActive: true, expirationDate: past, bundleID: "second")
        precondition(LCAppExpiry.earliest(in: [first, second])?.app.bundleID == "second")
        precondition(LCAppValidity.remaining(59).title(.simplifiedChinese) == "不足 1 分钟")
        precondition(LCAppValidity(expiration: Date(timeIntervalSinceReferenceDate: 1e100), now: Date()) == .unknown)
        precondition(LCAppValidity.remaining(60).title(.simplifiedChinese) == "1 分钟")
        precondition(LCAppValidity.remaining(3660).title(.simplifiedChinese) == "1 小时 1 分钟")
        precondition(LCAppValidity.remaining(86399).title(.traditionalChinese) == "23 小時 59 分鐘")
        precondition(LCAppValidity.remaining(86401).title(.simplifiedChinese) == "1 天")
        precondition(LCAppValidity.remaining(48 * 3600).title(.simplifiedChinese) == "2 天")
        precondition(LCAppValidity.remaining(51 * 3600).title(.simplifiedChinese) == "2 天 3 小时")
        precondition(LCAppValidity.remaining(167 * 3600 + 59).title(.simplifiedChinese, compact: true) == "6天23小时")
        precondition(LCAppValidity.remaining(86399).title(.traditionalChinese, compact: true) == "23小時59分鐘")
        precondition(LCAppValidity.remaining(48 * 3600).urgent && !LCAppValidity.remaining(48 * 3600 + 1).urgent)
        for language in V3AppLanguage.allCases {
            for state in [LCAppValidity.expired, .inactive, .unknown, .remaining(59)] {
                precondition(state.title(language, compact: true) == state.title(language))
            }
            precondition(!LCAppValidity.remaining(167 * 3600).title(language, compact: true).isEmpty)
        }
        precondition(V3AppLanguage.simplifiedChinese.ui("Home") == "首页")
        precondition(V3AppLanguage.simplifiedChinese.ui("Profile renewal verified") == "续签已验证")
        precondition(V3AppLanguage.simplifiedChinese.ui("Refresh verified") == "续签已验证")
        precondition(V3AppLanguage.traditionalChinese.ui("Refresh verified") == "續簽已驗證")
        let hans = V3AppLanguage.simplifiedChinese
        for label in [hans.ui("Refresh verified"), hans.ui("Technical details"), hans.ui("Not available"), hans.portalSignInTitle] {
            print(label)
        }
        precondition(V3AppLanguage.traditionalChinese.ui("Clear Selection") == "取消選擇")
        let skipped = "Profile renewal was verified for the attempted targets; 2 running app(s) were skipped. Future launch and certificate trust are not guaranteed."
        let record = ["result": "profileOnlyRenewed", "detail": V3RefreshRenewalOutcome.profileOnlyRenewed.message + "\n" + skipped,
                      "technical": "code=1", "post_check_callback": "true"]
        precondition(LCProblemCardText.historyDetails(record) == record["detail"]! + "\ncode=1\npost_check_callback=true")
        precondition(LCProblemCardText.skippedCount(record) == 2)
        precondition(LCProblemCardText.skippedCount(["result": "failed", "detail": skipped]) == 0)
        var latest = record
        latest["date"] = ISO8601DateFormatter().string(from: past)
        precondition(LCProblemCardText.lastSkippedCount(result: "profileOnlyRenewed", date: past, entry: latest) == 2)
        precondition(LCProblemCardText.lastSkippedCount(result: "profileOnlyRenewed", date: future, entry: latest) == 0)
        precondition(LCProblemCardText.lastSkippedCount(result: "verified", date: past, entry: latest) == 0)
        precondition(LCProblemCardText.lastSkippedCount(result: "verified", date: past, entry: nil) == 0)

        let suite = "test.refresh.dashboard." + UUID().uuidString
        let defaults = UserDefaults(suiteName: suite)!
        defer { defaults.removePersistentDomain(forName: suite) }
        var screen = Dashboard(defaults: defaults)
        defaults.set(future, forKey: "liveContainerAutoRefreshTargetDeadline")
        precondition(Set(V3AppLanguage.allCases.map(\.chooseRefreshApp)).count == 5)
        precondition(Set(V3AppLanguage.allCases.map(\.portalSignInTitle)).count == 5)
        precondition(Set(V3AppLanguage.allCases.map(\.portalSignInHelp)).count == 5)
        precondition(V3AppLanguage.simplifiedChinese.portalSignInHelp.contains("设置 → 账户与签名"))
        precondition(V3AppLanguage.traditionalChinese.portalSignInHelp.contains("設定 → 帳號與簽署"))
        precondition(Set(V3AppLanguage.allCases.map(\.scheduleScope)).count == 5)
        for language in V3AppLanguage.allCases {
            screen.dateLocale = Locale(identifier: language.rawValue)
            let noResult = "No verified result yet. Check Refresh Manager for progress.\nError ID: SS-VERIFY-D046"
            precondition(language.setupHelp(noResult)?.hasSuffix("SS-VERIFY-D046") == true)
            precondition(language.setupHelp(noResult + " extra") == nil)
            precondition(language.setupHelp("Check Refresh Manager, then try Test Refresh again.") != nil)
            precondition(language.fullResetWarning.contains("Apps"))
            let sources = V3Localization.string("Sources", language: language)
            precondition(language.showSourcesTitle.lowercased().contains(sources.lowercased()))
            let state = language.signingSummary(.compatible)
            precondition(!state.isEmpty && state != language.signingSummary(.refreshRequired))
            precondition(language.shortExpiry("12/25").contains("12/25"))
            precondition(language.deadlineChecked("07:16").contains("07:16"))
            // The result snapshot outlives history. Neither the snapshot nor
            // an older watchdog row proves that a whole day has elapsed.
            typealias History = LiveContainerRefreshHistoryPresentation
            let missed = language.ui(History.resultKey("missed_window"))
            let row = History.title(source: "watchdog", result: "missed_window", language: language)
            precondition(missed == language.ui("Refresh Deadline Missed"))
            precondition(row.contains(missed) && row.contains(language.ui("Reminder")))
            precondition(!row.contains(language.ui("No refresh for more than a day")))
            precondition(History.resultKey("verified") == "Profile renewal verified")
            let times = language.refreshTimes(callback: nil, attempt: past)
            let formatted = LCAppValidity.dateText(past, language: language)
            precondition(language.lastVerified(formatted).contains(formatted))
            precondition(LCProblemCardText.historySummary(record, language: language) == language.skippedRefresh(2))
            precondition(LCProblemCardText.historySummary(["result":"verified","detail":V3RefreshRenewalOutcome.renewed.message], language: language) == nil)
            precondition(LCProblemCardText.historySummary(["result":"failed","detail":"provider_dump"], language: language) == nil)
            let lines = times.split(separator: "\n")
            precondition(lines.count == 2 && !lines[0].contains(formatted) && lines[1].contains(formatted))
            precondition(language.missedWindowSummary(nil) == nil)
            precondition(language.missedWindowSummary("true")! != language.missedWindowSummary("false")!)
            let raw = "The pairing file is invalid or unreadable."
            let title = LCProblemCardText.summary(raw + "\nError ID: SS-PAIR-D043", language: language)
            precondition(title == V3Localization.string(raw, language: language))
            precondition(!title.contains("SS-PAIR") && !title.isEmpty)
            for (frequency, key) in [("daily", "Daily"), ("weekly", "Weekly"), ("interval", "Every six hours")] {
                screen.frequency = frequency
                let summary = screen.scheduleSummary
                let text = summary.spoken
                precondition(summary.text.contains(V3Localization.string(key, language: language)))
                precondition(summary.text.contains(language.homeDate(future)))
                precondition(!summary.text.contains(V3Localization.string("Automatic Refresh", language: language)))
                precondition(text.contains(V3Localization.string("Automatic Refresh", language: language)))
                precondition(text.contains(V3Localization.string(key, language: language)))
                precondition(text.contains(V3Localization.date(future, date: .abbreviated,
                    time: .shortened, language: language)), "Missing schedule translation: \(text)")
            }
            let recent = LCHomeValue.lastVerified(past, language: language)
            precondition(recent.text == language.recentVerification(language.homeDate(past)))
            precondition(recent.spoken == language.lastVerified(formatted))
            for absent in [nil, Date.distantPast, Date.distantFuture, Date(timeIntervalSinceReferenceDate: .nan)] {
                let empty = LCHomeValue.lastVerified(absent, language: language)
                precondition(empty.text == language.ui("Last verified refresh: none") && empty.spoken == empty.text)
            }
        }
        screen.dateLocale = Locale(identifier: "en")
        defaults.set(true, forKey: "liveContainerAutoRefreshHostHandoff")
        precondition(screen.scheduleSummary.text == "Host Refresh Awaiting Relaunch")
        precondition(screen.scheduleSummary.spoken == screen.scheduleSummary.text)
        defaults.set(false, forKey: "liveContainerAutoRefreshHostHandoff")
        defaults.set(true, forKey: "liveContainerAutoRefreshManualOnlyAfterUncertainty")
        precondition(screen.scheduleSummary.text == "Automatic refresh needs checking")
        defaults.set(false, forKey: "liveContainerAutoRefreshManualOnlyAfterUncertainty")
        defaults.set("previous", forKey: "liveContainerAutoRefreshUncertainMutationRunID")
        precondition(screen.scheduleSummary.spoken == "Automatic refresh needs checking")
        defaults.removeObject(forKey: "liveContainerAutoRefreshUncertainMutationRunID")
        defaults.set(past, forKey: "liveContainerAutoRefreshTargetDeadline")
        precondition(screen.scheduleSummary.spoken == "Automatic Refresh · Every six hours")
        precondition(screen.scheduleSummary.text == "Every six hours")
        screen.enabled = false
        precondition(screen.scheduleSummary.text == "Scheduled refresh disabled")
        V3SharedRefreshStore.isAvailable = false
        precondition(screen.scheduleSummary.text == "Scheduled Refresh Unavailable")
        precondition(LCHomeValue.lastVerified(past, language: .english).text == "Not available")
    }
}
'''
