#!/usr/bin/env python3
"""Organize Home, Apps, Settings and refresh management in the shipped SwiftUI shell.

Apply after the scheduling and certificate patches. Move existing control groups
as units so the original bindings, authorization checks and actions stay together.
"""
from __future__ import annotations

from pathlib import Path
from string import Template
import sys
from textwrap import dedent, indent


MARKER = "LC_REFRESH_DASHBOARD_V6"
VIEWS = Path("LiveContainerSwiftUI/Views")
SHARED = VIEWS.parent / "Utilities/Shared.swift"
MULTITASK = Path("MultitaskSupport/AppSceneViewController.m")
SHELL = VIEWS / "V3UnifiedShell.swift"
APP_LIST = VIEWS / "AppList/LCAppListView.swift"
REFRESH = VIEWS / "Settings/LCEmbeddedSideStoreRefreshView.swift"
SETTINGS = VIEWS / "Settings/LCSettingsView.swift"
UI = Path(__file__).with_name("ui")
DASHBOARD = UI / "RefreshDashboard.swift"
APP_LIBRARY = UI / "AppLibrary.swift"
GUEST_LIBRARY = UI / "GuestLibrary.swift"
REFRESH_CONTROLS = UI / "RefreshControls.swift"
REFRESH_MANAGER = UI / "RefreshManager.swift"
PROBLEM_CARD = UI / "ProblemCard.swift"
CERTIFICATE_LIST = UI / "CertificateList.swift"
SETTINGS_HUB = UI / "SettingsHub.swift"
INTERFACE_COPY = UI / "InterfaceCopy.swift"


def unique(text: str, anchor: str) -> int:
    count = text.count(anchor)
    if count != 1:
        raise ValueError(f"Expected one dashboard anchor, found {count}: {anchor.strip()[:80]}")
    return text.index(anchor)


def region(text: str, start: str, end: str) -> str:
    a, b = unique(text, start), unique(text, end)
    if b <= a:
        raise ValueError(f"Dashboard anchors out of order: {start.strip()}, {end.strip()}")
    return text[a:b]


def replace(text: str, old: str, new: str) -> str:
    unique(text, old)
    return text.replace(old, new, 1)


def groups(text: str, **starts: str) -> dict[str, str]:
    """Slice adjacent Swift groups at their unique, ordered opening lines."""
    offsets = [unique(text, start) for start in starts.values()] + [len(text)]
    if offsets != sorted(offsets):
        raise ValueError("Settings groups are out of order; check the pinned SwiftUI source")
    return {name: text[a:b].rstrip() for name, a, b in zip(starts, offsets, offsets[1:])}


def account_value_row(source: str, title: str, symbol: str, inset: int) -> str:
    """Keep the pinned identity and translation branches, replacing only the layout."""
    label = "V3LocalizedLabel" if title == "Saved Apple ID" else "Label"
    pad = " " * inset
    start = pad + "HStack {\n" + pad + f'    {label}("{title}", systemImage: "{symbol}")\n' + pad + '    Spacer()\n'
    end = pad + '        .foregroundColor(.secondary)\n' + pad + '        .lineLimit(1)\n'
    a = unique(source, start)
    b = source.index(end, a)
    value = source[a + len(start):b]
    if 'HStack {' in value or 'NavigationLink {' in value:
        raise ValueError(f"Unexpected layout in {title}")
    if value.strip().startswith('Group {'):
        # The value builder handles the original if/else directly.
        value = indent(dedent('\n'.join(value.splitlines()[1:-1])), pad + '    ') + '\n'
    return replace(source, source[a:b + len(end)], pad + f'LCValueRow(Text("{title}")) {{\n' + value)


def patch_shell(shell: str, home: str) -> str:
    policy = region(home, "    /// Derived from the same authoritative facts",
                    "    var body: some View {\n        NavigationView {")
    links = region(home, '                Section("Status & Identity") {',
                   '                Section("Automatic Refresh") {')
    # The disclosure already indents the links. Keep a single parent icon.
    for title, symbol in (("Apple ID", "person.crop.circle"), ("Developer Team", "person.2"),
                          ("Signing Status", "signature"), ("Pairing Status", "link")):
        links = account_value_row(links, title, symbol, 24)
    links = replace(links, 'V3LocalizedText(V3PairingPresentationPolicy.displayText(statusConnected: status.connected,',
                    'V3LocalizedText(V3PairingPresentationPolicy.displayText(statusConnected: !status.isStale,')
    links = replace(links, 'if let date = status.certificateExpiration {',
                    'if !status.isStale, status.activeCertificatePresent, let date = status.certificateExpiration,\n'
                    '                       date > .distantPast, date < .distantFuture {')
    expiry = region(links, '                            HStack {\n                                Label("Certificate Expiry",',
                    '                            }\n                        }\n                    }')
    links = replace(links, expiry, """                            LCValueRow(Text("Certificate Expiry")) {
                                let language = V3AppLanguage.resolve(dateLocale.identifier)
                                Text(verbatim: V3Localization.date(date, date: .numeric, time: .shortened, language: language))
                                    .accessibilityLabel(Text(verbatim: LCAppValidity.dateText(date, language: language)))
""")
    links = dedent(links).replace('Section("Status & Identity") {',
                                  '@ViewBuilder private var accountLinks: some View {', 1)
    dashboard = DASHBOARD.read_text(encoding="utf-8")
    dashboard = replace(dashboard, "    // LC_HOME_SETUP_AND_ACCOUNT_LINKS",
                        policy + indent(links.rstrip(), "    "))
    shell = replace(shell, home, dashboard.rstrip() + "\n")
    installed = region(shell, "struct V3InstalledAppsSection: View {", "struct V3InstalledAppIcon: View {")
    shell = replace(shell, installed, APP_LIBRARY.read_text(encoding="utf-8") + "\n")
    shell = replace(shell, "    let expirationDate: Date?\n    let openURL: URL?",
                    "    let expirationDate: Date?\n    let refreshedDate: Date?\n"
                    "    var lcVerifiedProfileExpiry: Date?\n    let openURL: URL?")
    shell = replace(shell, '        expirationDate = row["expirationDate"] as? Date\n',
                    '        expirationDate = row["expirationDate"] as? Date\n'
                    '        refreshedDate = row["refreshedDate"] as? Date\n'
                    '        lcVerifiedProfileExpiry = nil\n')
    shell = replace(shell,
        '        installedApps = (snapshot["installedApps"] as? [[String: Any]] ?? []).compactMap(V3SideStoreApp.init)',
        '''        let refreshDefaults = V3SharedRefreshStore.defaults
        installedApps = LCHostProfileExpiry.resolving(
            (snapshot["installedApps"] as? [[String: Any]] ?? []).compactMap(V3SideStoreApp.init),
            retained: refreshDefaults.dictionary(forKey: V3RetainedHostProfileExpiry.key),
            installedBinding: V3HostMainProfileReadback.installedBinding(bundle: Bundle.main),
            activeRunID: refreshDefaults.string(forKey: "liveContainerAutoRefreshActiveRunID"),
            hostHandoffPending: refreshDefaults.bool(forKey: "liveContainerAutoRefreshHostHandoff"),
            uncertainMutationRunID: refreshDefaults.string(forKey: "liveContainerAutoRefreshUncertainMutationRunID"),
            identityStable: V3ServiceBridge.strictBool(snapshot["identityStable"]) == true,
            recoveryHold: V3ServiceBridge.strictBool(snapshot["recoveryHold"]) == true)''')
    icon = '''                        Image(systemName: "app.fill")
                            .font(.system(size: 48))
                            .foregroundColor(.accentColor)'''
    shell = replace(shell, icon, "                        V3InstalledAppIcon(identifier: app.identifier, version: app.version, size: 56)")
    detail = region(shell, "struct V3SideStoreAppDetail: View {", "struct V3SourcesView: View {")
    identity = region(detail, '                            Text(app.name)',
                      '                            Text(V3Localization.format("Version %@",')
    shell = replace(shell, identity, '''                            Text(verbatim: app.lcDisplayName)
                                .font(.title3.weight(.bold))
                                .fixedSize(horizontal: false, vertical: true)
                                .textSelection(.enabled)
                            if app.lcDisplayName != app.bundleID {
                                Text(verbatim: app.bundleID)
                                    .font(.footnote).modifier(LCDetailText())
                                    .textSelection(.enabled)
                            }
''')
    shell = replace(shell, '.navigationTitle(app?.name ?? V3Localization.string("App",',
                    '.navigationTitle(app?.lcDisplayName ?? V3Localization.string("App",')
    expiration = region(detail, '                    HStack {\n                        Label("Expires",',
                        '                }\n                Section("Actions")')
    shell = replace(shell, expiration, '''                    if let expiration = LCAppValidity.expiration(of: app, stale: status.isStale) {
                        Label {
                            LCAppExpiryInfo(expiration: expiration, language: .resolve(dateLocale.identifier),
                                embeddedExpiry: app.lcVerifiedProfileExpiry == nil ? nil : app.expirationDate)
                        } icon: { Image(systemName: "calendar.badge.clock") }
                    } else if app.isActive {
                        Label {
                            Text(verbatim: V3AppLanguage.resolve(dateLocale.identifier).ui("Not available"))
                        } icon: { Image(systemName: "calendar.badge.clock") }
                        .modifier(LCDetailText())
                    }
''')

    shell = patch_detail_rows(shell)
    shell = patch_refresh_controls(shell)
    shell = patch_operation_sheet(shell)
    shell = patch_sidestore_sections(patch_tabs(shell))
    return patch_expiry_labels(patch_certificate_list(patch_source_feedback(shell)))


def patch_detail_rows(shell: str) -> str:
    detail = region(shell, "struct V3SideStoreAppDetail: View {", "struct V3SourcesView: View {")
    status = region(detail, '                    HStack {\n                        Label("State",',
                    '                    if let expiration = LCAppValidity.expiration(')
    shell = replace(shell, status, """                    LCValueRow(Text("State")) {
                        V3LocalizedText(app.isActive ? "Active" : "Inactive")
                    }
                    LCValueRow(Text("Certificate")) {
                        V3LocalizedText(app.certificateStatus.capitalized)
                    }
""")
    shell = replace(shell, '                            Text(V3Localization.format("Version %@", app.version, language: .resolve(dateLocale.identifier)))\n'
                    '                                .font(.caption)\n                                .foregroundColor(.secondary)',
                    """                            if !app.version.isEmpty {
                                Text(verbatim: V3Localization.format("Version %@", app.version, language: .resolve(dateLocale.identifier)))
                                    .font(.footnote).modifier(LCDetailText())
                            }""")
    shell = replace(shell, """        HStack(alignment: .firstTextBaseline) {
            V3LocalizedText(label)
            Spacer(minLength: 12)
            Text(verbatim: value).foregroundColor(.secondary).multilineTextAlignment(.trailing)
        }""", """        LCValueRow(V3LocalizedText(label)) { Text(verbatim: value) }""")
    pairing = region(shell, '                HStack {\n                    Text("Pairing Status")',
                     '                V3LocalizedText(V3PairingSelectionPresentation.detail(')
    shell = replace(shell, pairing, """                LCValueRow(Text("Pairing Status")) {
                    V3LocalizedText(V3PairingPresentationPolicy.displayText(statusConnected: !status.isStale,
                        pairingStatus: status.pairing))
                }
""")
    start = unique(shell, 'struct V3HealthView: View {')
    health = shell[start:shell.index('    private func reload() async {', start)]
    values = '                    HStack {\n                        V3LocalizedText(row.0)\n                        Spacer()\n'
    suffix = '.foregroundColor(.secondary).multilineTextAlignment(.trailing)'
    if health.count(values) != 2 or health.count(suffix) != 3:
        raise ValueError('Review health and certificate value rows')
    updated = health.replace(values, '                    LCValueRow(V3LocalizedText(row.0)) {\n').replace(suffix, '')
    updated = replace(updated, '                HStack {\n                    Text("Status")\n                    Spacer()',
                      '                LCValueRow(Text("Status")) {')
    shell = replace(shell, health, updated)
    # Keep destructive and non-destructive commands in separate native List rows.
    for action, end in (('remoteBusy ? "Working..." : "Sync with Remote"', '            }\n            // V3_REMOTE_IDENTITY_RESET_V1'),
                        ('busy ? "Saving..." : "Save"', '            } header: {\n                V3LocalizedText("Configuration JSON")')):
        controls = region(shell, '                HStack {\n                    Button(LocalizedStringKey(' + action + '))', end)
        buttons = region(controls, '                    Button(LocalizedStringKey(', '                }\n                .font(.caption)')
        shell = replace(shell, controls, indent(dedent(replace(buttons, '                    Spacer()\n', '')), '                '))
    server = region(shell, '                            Button("Use This Server") {', '                    .padding(.vertical, 2)\n                }\n                Button(LocalizedStringKey(remoteBusy')
    return replace(shell, server, replace(server, '.font(.caption)', '.font(.subheadline)\n                            .frame(minHeight: 44)'))


def patch_source_feedback(shell: str) -> str:
    sources = region(shell, 'struct V3SourcesView: View {', '    private func dismissKeyboard()')
    notice = region(sources, '                if addSucceeded && !notice.isEmpty {',
                    '                if isAddSourcePresented {\n                    Section("Add Source") {')
    updated = replace(sources, notice, '''                if !notice.isEmpty {
                    Section {
                        Label { V3LocalizedText(notice) } icon: {
                            Image(systemName: addSucceeded ? V3StatusSeverity.completed.icon : "info.circle.fill")
                                .foregroundColor(addSucceeded ? .green : .secondary)
                        }
                        .font(.subheadline)
                        .fixedSize(horizontal: false, vertical: true)
                    }
                }
                if let sourceFailure {
                    Section {
                        let language = V3AppLanguage.resolve(displayLocale.identifier)
                        LCProblemCard(title: LCProblemCardText.summary(sourceFailure.whatHappened, language: language),
                            failed: true, guidance: V3Localization.prose(sourceFailure.whatToDo, language: language),
                            diagnostics: sourceFailure.technicalDetails) {}
                            .listRowInsets(EdgeInsets())
                    }
                }
''')
    updated = replace(updated, '                                    Text(url)\n                                        .lineLimit(1)\n                                        .truncationMode(.middle)',
                      """                                    Text(verbatim: url)
                                        .font(.subheadline)
                                        .lineLimit(nil).fixedSize(horizontal: false, vertical: true)
                                        .multilineTextAlignment(.leading)
                                        .environment(\\.layoutDirection, .leftToRight)""")
    updated = replace(updated, """                        status.refreshSources()
                    } label: {
                        Image(systemName: "arrow.clockwise")
                    }""", """                        status.refreshSources()
                    } label: {
                        if status.loading { ProgressView() }
                        else { Image(systemName: "arrow.clockwise") }
                    }
                    .accessibilityLabel(Text("Reload Sources"))""")
    shell = replace(shell, sources, updated)
    catalog = region(shell, 'struct V3CatalogView: View {', '    private func installedGuest(for app: V3CatalogApp)')
    error = region(catalog, '                Section("What happened") {',
                   '                    if failure?.safeCause == CombinedFailure.SafeCause.catalogSourceUnavailable.rawValue')
    view = replace(catalog, error, """                Section {
                    let language = V3AppLanguage.resolve(displayLocale.identifier)
                    LCProblemCard(title: LCProblemCardText.summary(failure?.whatHappened ?? error, language: language),
                        failed: true, guidance: failure.map { V3Localization.prose($0.whatToDo, language: language) },
                        diagnostics: failure?.technical) {}
                        .listRowInsets(EdgeInsets())
""")
    # Only the catalog row changes. Reuse the installed/guest visibility branches verbatim.
    row = region(view, '                    HStack(spacing: 12) {\n                        Image(systemName: "app.fill")',
                 '                    .padding(.vertical, 2)\n                }\n            }\n        }\n        .listStyle')
    badges = region(row, '                        if let installed = status.installedApps.first(', '\n                    }\n')
    view = replace(view, row, """                    LCAdaptivePair {
                        VStack(alignment: .leading, spacing: 3) {
                            Text(verbatim: app.name).font(.headline)
                            let version = app.version.isEmpty || app.version.hasPrefix("v") ? app.version : "v" + app.version
                            let subtitle = [app.developer, version].filter { !$0.isEmpty }.joined(separator: " · ")
                            if !subtitle.isEmpty {
                                Text(verbatim: subtitle).font(.footnote).modifier(LCDetailText())
                            }
                        }
                    } trailing: {
""" + badges + "\n                    }\n")
    return replace(shell, catalog, view)


def patch_certificate_list(shell: str) -> str:
    # Retain the original certificate reads, mutation handlers, identity
    # transitions, confirmation dialog and the earlier empty-state patch.
    original = region(shell, "struct V3CertificatesView: View {", "    private func presentCertificateFailure(")
    error = region(original, '            if !message.isEmpty {', '            if !notice.isEmpty {')
    local = region(original, '                ForEach(local) { cert in', '            }\n            Section("Developer Portal") {')
    portal = region(original, '                    ForEach(portal) { cert in', '                    Button("Request New Certificate")')
    view = replace(original, '    @State private var diagnosticFailure: CombinedFailure?',
                   '    @State private var diagnosticFailure: CombinedFailure?\n    @State private var reviewingAccount = false')
    view = replace(view, '        .navigationTitle("Certificates")', '''        .navigationTitle("Certificates")
        .background { accountReviewLink }''')
    view = replace(view, error, '''            if !message.isEmpty {
                Section { certificateProblem }
            }
''')
    view = replace(view, local, '''                ForEach(local.filter { $0.active } + local.filter { !$0.active }) { cert in
                    certificateRow(cert, onDevice: true)
                }
''')
    view = replace(view, portal, '''                    ForEach(portal) { cert in
                        certificateRow(cert, onDevice: false)
                    }
''')
    view = replace(view, '                        .disabled(!busy.isEmpty)\n                } else {',
                   '                        .disabled(!busy.isEmpty || !status.authenticated || status.identityStamp == nil)\n                } else {')
    return replace(shell, original, CERTIFICATE_LIST.read_text(encoding="utf-8") + "\n" + view)


def patch_expiry_labels(shell: str) -> str:
    shell = replace(shell, "                        V3LocalizedText(setup.verificationGuidance).font(.footnote)",
                    '''                        if let help = V3AppLanguage.resolve(dateLocale.identifier).setupHelp(setup.verificationGuidance) {
                            Text(verbatim: help).font(.footnote)
                        } else {
                            V3LocalizedText(setup.verificationGuidance).font(.footnote)
                        }''')
    shell = replace(shell, "                    else if let owned = V3SetupConnectionCopy(rawValue: state.detail) {",
                    '''                    else if let help = V3AppLanguage.resolve(dateLocale.identifier).setupHelp(state.detail) {
                        Text(verbatim: help)
                    } else if let owned = V3SetupConnectionCopy(rawValue: state.detail) {''')
    schedule = region(shell, "    func localizedScheduleState(language: V3AppLanguage)",
                      "    @Published var verification = V3SetupStepState()")
    shell = replace(shell, schedule, '''    func localizedScheduleState(language: V3AppLanguage) -> V3SetupStepState {
        guard schedule.state == "complete" || schedule.detail == "Scheduled refresh disabled" else { return schedule }
        let detail = schedule.state == "complete"
            ? language.scheduleDescription(scheduleFrequency, deadline: scheduleDeadline)
            : language.ui("Scheduled refresh disabled")
        return V3SetupStepState(state: schedule.state, detail: detail, detailIsOpaque: true)
    }
''')
    language = 'V3AppLanguage.resolve(dateLocale.identifier)'
    date = f'V3Localization.date(date, date: .abbreviated, time: .shortened, language: {language})'
    shell = replace(shell, f'Text(V3Localization.format("Last verified %@", {date}, language: .resolve(dateLocale.identifier)))',
                    f'Text(verbatim: {language}.lastVerified(LCAppValidity.dateText(date, language: {language})))')
    host = region(shell, '                ForEach(status.installedApps.filter { $0.isHost }) { app in',
                  '                // V3_PROVISIONING_NEEDS_ATTENTION_V1')
    shell = replace(shell, host, '''                ForEach(status.installedApps.filter { $0.isHost }) { app in
                    let language = V3AppLanguage.resolve(dateLocale.identifier)
                    Label {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(verbatim: language.hostBadge + " · " + app.lcDisplayName)
                            V3LocalizedText(app.certificateStatus.capitalized).foregroundColor(.secondary)
                            if let expiration = LCAppValidity.expiration(of: app, stale: status.isStale) {
                                LCAppExpiryInfo(expiration: expiration, language: language,
                                    embeddedExpiry: app.lcVerifiedProfileExpiry == nil ? nil : app.expirationDate).font(.footnote)
                            }
                        }
                        .fixedSize(horizontal: false, vertical: true)
                    } icon: { Image(systemName: "app.badge.fill") }
                }
''')
    return replace(shell, '''                                    HStack(spacing: 4) {
                                        Text("Expires in")
                                        Text(expiration, style: .relative)
                                    }.font(.caption).foregroundColor(.secondary)''',
                   '''                                    let language = V3AppLanguage.resolve(displayLocale.identifier)
                                    let validity = LCAppValidity(expiration: expiration, now: timeline.date)
                                    Text(verbatim: language.remainingTitle + " " + validity.title(language))
                                        .font(.caption).foregroundColor(.secondary)''')


def patch_refresh_controls(shell: str) -> str:
    # Lift the original request/ledger monitor out of the transient buttons.
    # No refresh request is constructed by a tab, a card or a timer.
    original = region(shell, "struct V3RefreshAllButton: View {", "struct V3InstallButton: View {")
    begin = region(original, "        let newRequestID = UUID().uuidString",
                   "\n    }\n\n    private func monitorRun(")
    begin = replace(begin, '"origin": "home"', '"origin": origin')
    begin = replace(begin, " origin=home health=", r" origin=\(origin) health=")
    begin = replace(begin, "            return\n        }\n        steps =", "            return\n        }\n        self.origin = origin\n        steps =")
    monitor = region(original, "    private func monitorRun(", "    private func retryFailedAttempt()")
    monitor = replace(monitor, "    private func acknowledge()", "    func acknowledge()")
    monitor = replace(monitor, "        copied = false", "        skipped = 0")
    monitor = replace(monitor, "        wentOnWithVPN = false\n", "")
    # A bounded or empty list of display IDs must not hide a reported skip.
    monitor = replace(monitor, '''            let skippedCount = (manifest["skipped_ids"] as? [String])?.count ??
                V3RefreshAllTerminalEvidencePolicy.count("skipped_count", in: manifest) ?? 0''',
                      '''            let summary = record["manifest_summary"] as? [String: Any] ?? manifest
            let skippedCount = max((manifest["skipped_ids"] as? [String])?.count ?? 0,
                V3RefreshAllTerminalEvidencePolicy.count("skipped_count", in: summary) ?? 0)''')
    monitor = replace(monitor, "            message = attempt.terminalMessage\n",
                      "            message = attempt.terminalMessage\n            skipped = skippedCount\n")
    monitor = replace(monitor, "            diagnostics = completedDiagnostics",
                      "            diagnostics = completedDiagnostics\n            dismissVerifiedSuccessLater()")
    monitor = replace(monitor, "    private func inspectSchedulerState()", "    func inspectSchedulerState()")
    dialog = region(original, '        .confirmationDialog("Acknowledge this uncertain attempt?',
                    "        .sheet(isPresented: $showDiagnosticsPreview)")
    dialog = replace(dialog, '.confirmationDialog("Acknowledge this uncertain attempt?",',
                     '.confirmationDialog(Text(verbatim: language.ui("Acknowledge this uncertain attempt?")),')
    check = region(original, '        if defaults.string(forKey: "liveContainerAutoRefreshUncertainMutationRunID")',
                   "        guard attempt.phase == .idle")
    recovery = region(original, "    private func openFailureRecovery(", "\n}\n")
    recovery = replace(recovery, "            acknowledge() // Refresh All is free again as soon as the file is there.",
                       "            refresh.acknowledge() // Let pairing return to an idle action.")
    recovery = replace(recovery, "        default: break", '''        case "sources": status.sourcesPresented = true
        default: break''')
    rows = region(original, "    @ViewBuilder\n    private func targetRow(", "    private func checkAgain()")
    # Apply the same fallback to the visible row and its VoiceOver label.
    rows = replace(rows, "        let expiration = expirationPresentation(row)",
                   "        let expiration = expirationPresentation(row)\n"
                   "        let displayName = row.displayName(in: status.isStale ? [] : status.installedApps)")
    # Keep names and expiration dates readable at large text sizes. The
    # technical identifier is useful for disambiguation, but not the title.
    row_label = region(rows, '                Text(row.name.isEmpty ?', '                if !reason.isEmpty {')
    rows = replace(rows, row_label, '''                Text(verbatim: displayName.isEmpty ? row.bundleID : displayName)
                    .font(.headline)
                if !displayName.isEmpty && !row.bundleID.isEmpty && displayName != row.bundleID {
                    Text(verbatim: row.bundleID).font(.footnote).modifier(LCDetailText())
                }
                Text(verbatim: outcome).font(.subheadline.weight(.medium))
''')
    rows = replace(rows, 'VStack(alignment: .leading, spacing: 1)', 'VStack(alignment: .leading, spacing: 4)')
    rows = replace(rows, '                .font(.caption)\n', '                .font(.headline)\n')
    rows = rows.replace('.font(.caption2)', '.font(.footnote)')
    rows = replace(rows, "row.name.isEmpty ? row.bundleID : row.name",
                   "displayName.isEmpty ? row.bundleID : displayName")
    actions = region(original, "    private func checkAgain()", "    private func start()")
    actions = actions.replace("private func ", "func ")
    controls = REFRESH_CONTROLS.read_text(encoding="utf-8")
    for key, block in {
        "        // LC_BEGIN_REQUEST": begin,
        "    // LC_CORRELATED_MONITOR": actions + monitor,
        "    // LC_TARGET_ROWS": rows,
        "        // LC_UNCERTAINTY_DIALOG": dialog,
        "        // LC_UNCERTAINTY_CHECK": replace(check, "if defaults.string(",
                                                   "if activity.uncertain || V3SharedRefreshStore.defaults.string("),
        "    // LC_FAILURE_RECOVERY": recovery,
    }.items():
        controls = replace(controls, key, block.rstrip())
    shell = replace(shell, original, PROBLEM_CARD.read_text(encoding="utf-8") + "\n" + controls + "\n")
    store = "final class V3SideStoreStatusStore: ObservableObject {"
    shell = replace(shell, store, store + "\n    let manualRefresh = LCManualRefresh()")
    shell = replace(shell, "destination: AnyView(V3RefreshDetailView())",
                    "destination: AnyView(V3RefreshDetailView(status: status))")

    # Each push owns its selection. The presenter above the tabs still owns the run.
    shell = replace(shell, """struct V3RefreshDetailView: View {
    var body: some View {
        LCEmbeddedSideStoreRefreshView()""", """struct V3RefreshDetailView: View {
    let status: V3SideStoreStatusStore
    @State private var route: LCRefreshRoute

    init(status: V3SideStoreStatusStore, initialRoute: LCRefreshRoute = LCRefreshRoute()) {
        self.status = status
        _route = State(initialValue: initialRoute)
    }

    var body: some View {
        LCEmbeddedSideStoreRefreshView(route: $route)
            .environment(\\.v3StatusStore, status)""")
    shell = replace(shell, """    @Published var refreshTarget: String?
    @Published var refreshPresented = false""", """    @Published var refreshRoute = LCRefreshRoute()
    @Published var refreshPresented = false

    func openRefresh(on model: SharedModel, page: LCRefreshRoute.Page = .schedule,
                     app: V3SideStoreApp? = nil) {
        refreshRoute = LCRefreshRoute(page: page, app: app)
        model.selectedTab = .home
        refreshPresented = true
    }""")
    shell = replace(shell, '''            case "refresh":
                sharedModel.selectedTab = .home
                status.refreshPresented = true''', '''            case "refresh":
                status.openRefresh(on: sharedModel)
                return''')
    # Menus require a Button. The containing card performs the push in Apps.
    shell = replace(shell, '''struct V3AppActions: View {
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @EnvironmentObject private var sharedModel: SharedModel
    let app: V3SideStoreApp''', '''struct V3AppActions: View {
    @EnvironmentObject private var status: V3SideStoreStatusStore
    let app: V3SideStoreApp
    var openRefresh: (() -> Void)? = nil''')
    shell = replace(shell, '''        Button("Refresh") {
            sharedModel.selectedTab = .home
            status.refreshTarget = app.isHost ? nil : app.identifier
            status.refreshPresented = true
        }''', '''        let refreshTitle = LocalizedStringKey(app.isHost ? "Refresh All" : "Refresh")
        if let openRefresh {
            Button(refreshTitle, action: openRefresh).disabled(!app.isActive)
        } else {
            NavigationLink {
                V3RefreshDetailView(status: status, initialRoute: LCRefreshRoute(app: app.isHost ? nil : app))
            } label: { Text(refreshTitle) }
            .disabled(!app.isActive)
        }''')
    selected = region(shell, "struct V3TargetedRefreshSection: View {", "struct V3OperationSheet: View {")
    return replace(shell, selected, "")


def patch_operation_sheet(shell: str) -> str:
    original = region(shell, "struct V3OperationSheet: View {", "struct V3PromptSection: View {")
    sheet = original
    # The upstream verifier now recognizes refreshApp directly. Keep its
    # retry, reconciliation, VPN and diagnostic paths for every operation.
    # A private stored DynamicProperty makes the synthesized memberwise
    # initializer private. The shell still presents this sheet by request.
    sheet = replace(sheet, "    let request: V3OperationRequest", '''    let request: V3OperationRequest
    init(request: V3OperationRequest) { self.request = request }''')
    sheet = replace(sheet, "    @State private var copied = false", "\n".join((
        "    @State private var copied = false",
        "    @State private var recordedSelectionCompletion = false",
        "    private var refreshActivity = LCRefreshActivity()",
        "    private var verifiedSelection: Bool {",
        '        request.operation == "refreshApp" && state == "completed" &&',
        "            resultConfirmed && terminalBackendSettled == true && !completionAwaitingSettlement &&",
        "            directRenewalOutcome?.isVerified == true",
        "    }",
    )))
    sheet = replace(sheet, '    private var retryAllowed: Bool {', '''    private var retryAllowed: Bool {
        if request.operation == "refreshApp" && (needsDeviceConfirmation || !refreshActivity.canSelectApp ||
            status.refreshPrerequisite.blocksTargetedRefresh || status.manualRefresh.isBusy) { return false }''')
    sheet = replace(sheet, '        .interactiveDismissDisabled(true)', '''        .interactiveDismissDisabled(true)
        .task(id: verifiedSelection) {
            guard verifiedSelection else { return }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            guard !Task.isCancelled, verifiedSelection, !isTransitioning, !isDismissing,
                  !userRequestedCancellation, !UIAccessibility.isVoiceOverRunning else { return }
            acknowledgeAndDismiss()
        }''')
    sheet = replace(sheet, '        NotificationCenter.default.post(name: Notification.Name("V3TargetedRefreshResult"), object: nil,',
                    '''        let settledCompletion = state == "completed" && !completionAwaitingSettlement && terminalBackendSettled == true
        if state == "completed" {
            guard settledCompletion, !recordedSelectionCompletion else { return }
            recordedSelectionCompletion = true
        }
        let result = verifiedSelection && directRenewalOutcome == .renewed ? "verified" : result
        NotificationCenter.default.post(name: Notification.Name("V3TargetedRefreshResult"), object: nil,''')
    sheet = replace(sheet, "            if wasAwaitingSettlement && !completionAwaitingSettlement { status.reload() }",
                    '''            if wasAwaitingSettlement && !completionAwaitingSettlement {
                recordRefresh(directRenewalOutcome?.rawValue ?? "completed", message)
                status.reload()
            }''')
    return replace(shell, original, sheet)


def patch_tabs(shell: str) -> str:
    # Pairing can be opened from Setup or the main shell. A normal push to
    # these pages still uses the system Back button and interactive gesture.
    for destination, count in (("Pairing", 2), ("Connection", 1), ("Certificates", 1), ("Anisette", 1)):
        root = f'NavigationView {{ V3{destination}View().environmentObject(status) }}'
        if shell.count(root) != count:
            raise ValueError(f"Unexpected number of {destination} sheets")
        shell = shell.replace(root, root.removesuffix(' }') + '.modifier(LCSheetClose()) }')
    # The request ledger must outlive the conditional tab, otherwise showing
    # Sources again would replay the last URL that opened the add-source form.
    ledger = "    @State private var sourceOpenRequestLedger = V3SourceFormOpenRequestLedger()"
    shell = replace(shell, ledger, "    @Binding var sourceOpenRequestLedger: V3SourceFormOpenRequestLedger")
    tabs = region(shell, "        TabView(selection: $sharedModel.selectedTab) {",
                  "        .environmentObject(status)\n        .environment(\\.v3StatusStore, status)")
    shell = replace(shell, "    var body: some View {\n" + tabs, ledger + '''
    @StateObject private var appSearch = SearchContext()
    @Environment(\\.locale) private var tabLocale
    @State private var showSourcesHint = false
    private var refreshActivity = LCRefreshActivity()
    @AppStorage("LCShowSourcesTab", store: LCUtils.appGroupUserDefault) private var showSources = true
    var body: some View {
        dashboardTabs
''')
    shell = replace(shell, '        case "sources": sharedModel.selectedTab = .sources',
                    '''        case "pairing": status.pairingPresented = true
        case "sources": sharedModel.selectedTab = .sources''')
    # Use the existing bounded, scrollable area instead of stacking alerts over
    # the TabView. Unresolved operations and cancellation still take priority.
    shell = replace(shell, "private struct V3RecoveryBannerLayout<", "struct V3RecoveryBannerLayout<")
    shell = replace(shell, "|| status.unresolvedRecoveryJournalUnreadable) {",
                    "|| status.unresolvedRecoveryJournalUnreadable || showInlineIssue || showSourcesHint) {")
    shell = replace(shell, '''            }
        })
        .fullScreenCover(item: $status.presentation''', '''            } else if showInlineIssue {
                LCSideStoreIssue(status: status)
            } else if showSourcesHint {
                LCHiddenSourcesHint { showSourcesHint = false }
            }
        })
        .fullScreenCover(item: $status.presentation''')
    shell = replace(shell, 'isEnabled: !status.setupPresented))',
                    'isEnabled: !status.setupPresented && !showInlineIssue))')
    route = '        if url.host?.lowercased() == "source" {\n'
    return replace(shell, route, route + '''            guard !V3ContainerPlacement.isSecondary else { return }
            guard showSources else {
                showSourcesHint = true
                sharedModel.selectedTab = .settings
                return
            }
''')


def patch_app_list(view: str) -> str:
    view = replace(view, '.navigationTitle("My Apps")', '.navigationTitle("Apps")')
    view = replace(view, "class SearchContext: ObservableObject {", '''class SearchContext: ObservableObject {
    @Published var scope = LCAppScope.all
    @Published private(set) var routeID = UUID()

    func open(_ scope: LCAppScope) {
        query = ""
        debouncedQuery = ""
        self.scope = scope
        routeID = UUID()
    }
''')
    view = replace(view, "self?.debouncedQuery = value",
                   "self?.debouncedQuery = value.trimmingCharacters(in: .whitespacesAndNewlines)")
    view = replace(view, "    @ObservedObject var searchContext: SearchContext = SearchContext()", r'''    @EnvironmentObject private var searchContext: SearchContext
    @EnvironmentObject private var sideStoreStatus: V3SideStoreStatusStore
    @Environment(\.horizontalSizeClass) private var horizontalSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion
    @Environment(\.dynamicTypeSize) private var typeSize''')
    for start, end in (("    var filteredApps:", "    var filteredHiddenApps:"),
                       ("    var filteredHiddenApps:", "    init() {\n        _installOptions")):
        collection = region(view, start, end)
        matches = '''                app.appInfo.displayName().localizedCaseInsensitiveContains(searchContext.debouncedQuery) ||
                app.appInfo.bundleIdentifier()!.localizedCaseInsensitiveContains(searchContext.debouncedQuery)'''
        view = replace(view, collection, replace(collection, matches,
                       '''                LCAppScope.matches(searchContext.debouncedQuery, name: app.displayName,
                                   bundleID: app.appInfo.bundleIdentifier())'''))
    view = replace(view, "    private var gridColumns: [GridItem] {\n        [GridItem(.adaptive(",
                   '''    private var gridColumns: [GridItem] {
        if horizontalSize == .compact, !typeSize.isAccessibilitySize, gridSize.iconSize <= 60 {
            return Array(repeating: GridItem(.flexible(), spacing: 8, alignment: .top), count: 4)
        }
        return [GridItem(.adaptive(''')
    view = replace(view, "LazyVGrid(columns: gridColumns, spacing: 16)",
                   "LazyVGrid(columns: gridColumns, spacing: typeSize.isAccessibilitySize ? 16 : 8)")
    view = replace(view, '''                if !V3ContainerPlacement.isSecondary {
                    V3InstalledAppsSection(query: searchContext.debouncedQuery)
                }''', "                library")
    collection = region(view, "                renderAppCollection(apps: filteredApps)\n",
                        "            }\n            .navigationBarProgressBar(show:$installprogressVisible")
    view = replace(view, collection, "")
    # Keep the original unlock gesture on the footer in strict hiding mode.
    hidden = collection[unique(collection, '                VStack {\n                    if LCUtils.appGroupUserDefault.bool(forKey: "LCStrictHiding")'):]
    for key, count in (("hiddenApps", 2), ("hideAppTip", 1)):
        label = f'Text("lc.appList.{key}".loc)'
        if hidden.count(label) != count:
            raise ValueError(f"Unexpected number of hidden app labels for {key}")
        hidden = hidden.replace(label, f'Text(verbatim: displayLanguage.ui("lc.appList.{key}"))')
    footer = region(hidden, "                    let appCount = ", "                }.animation(searchContext.isTyping")
    hidden = replace(hidden, footer, '''                    if searchContext.debouncedQuery.isEmpty &&
                        (filteredApps.isEmpty || LCUtils.appGroupUserDefault.bool(forKey: "LCStrictHiding")) {
''' + indent(footer, "    ") + "                    }\n")

    toolbar = region(view, "                ToolbarItem(placement: .topBarLeading) {\n                    if sharedModel.multiLCStatus",
                     "            }\n        }\n        .navigationViewStyle(StackNavigationViewStyle())")
    sort = region(toolbar, '                        Picker("Sort by", selection:',
                  '                    } label: {\n                        Label("Sort by"')
    tool_start = '                ToolbarItem(placement: .topBarTrailing) {\n'
    link = region(toolbar, tool_start + '                    Button("lc.appList.openLink"',
                  tool_start + '                    Menu {')
    add = toolbar[:unique(toolbar, link)]
    view = replace(view, toolbar, link.rstrip() + "\n\n" + replace(add, ".topBarLeading", ".topBarTrailing"))
    view = replace(view, '        .searchable(text: $searchContext.query)', '''        .searchable(text: $searchContext.query, placement: .navigationBarDrawer(displayMode: .always),
                    prompt: Text(verbatim: displayLanguage.appSearchPrompt))''')
    alert = region(view, '        .alert("lc.common.error".loc, isPresented: $errorShow)',
                   "        .betterFileImporter(isPresented: $choosingIPA")
    view = replace(view, alert, '''        .id(searchContext.routeID)
        .onChange(of: searchContext.routeID) { _ in closeNavigationView() }
        .modifier(V3RecoveryBannerLayout(isPresented: errorShow) {
            LCProblemCard(title: errorDisplay.rendered(language: displayLanguage),
                          diagnostics: LCNativeErrorPresentation.details(errorInfo, site: .appList),
                          dismiss: { errorShow = false }) {}
                .padding(.horizontal)
        })
''')
    view = replace(view, region(view, "    func copyError() {", "    func handleURL(url : URL) {"), "")
    library = GUEST_LIBRARY.read_text(encoding="utf-8")
    library = replace(library, "            // LC_SORT_PICKER", indent(dedent(sort.rstrip()), "            "))
    library = replace(library, "            // LC_HIDDEN_COLLECTION", indent(dedent(hidden.rstrip()), "            "))
    return view + "\n" + library


def patch_sidestore_sections(shell: str) -> str:
    owner = region(shell, "struct V3AccountSettings: View {", "    private func link<Destination: View>(")
    body = owner[unique(owner, "    var body: some View {"):]
    sections = groups(
        body.removesuffix("    }\n"),
        account='        Section("Account and Signing") {',
        device='        Section("Device") {',
        apps='        Section("Apps and Data") {',
        services='        Section("Services") {',
        diagnostics='        Section("Diagnostics") {',
        runtime='        Section("Guest Runtime") {',
    )
    # Pairing and Connection are adjacent on the Settings root.
    device = sections.pop("device")
    unique(device, 'link("Connection", icon: "network") { V3ConnectionView().environmentObject(status) }')
    account = sections["account"]
    for title, symbol, inset in (("Saved Apple ID", "person.crop.circle.fill", 20),
                                 ("Apple ID", "person.crop.circle.fill", 16),
                                 ("Team", "person.2.fill", 12), ("Signing", "signature", 12)):
        account = account_value_row(account, title, symbol, inset)
        account = replace(account, f'LCValueRow(Text("{title}"))',
                          f'LCValueRow(Text("{title}"), minimumHeight: 28)')
    # The date and the certificate destination belong to the same row. Only
    # show a date from a current snapshot, never an app's profile expiry here.
    date = region(account, '            if let date = status.certificateExpiration {',
                  '            ForEach(status.installedApps.filter { $0.isHost }) { app in')
    account = replace(account, date, '''            NavigationLink {
                V3CertificatesView().environmentObject(status)
            } label: {
                Label {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("Certificates")
                        if !status.isStale, status.activeCertificatePresent,
                           let date = status.certificateExpiration, date > .distantPast, date < .distantFuture {
                            let language = V3AppLanguage.resolve(dateLocale.identifier)
                            Text(verbatim: language.shortExpiry(LCAppValidity.dateText(date, language: language)))
                                .font(.subheadline).modifier(LCDetailText())
                        }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                } icon: { Image(systemName: "doc.text") }
            }
''')
    account = replace(account, '            link("Certificates", icon: "doc.text") { V3CertificatesView().environmentObject(status) }\n', '')
    account = replace(account, '''            if identityPresentation.showSignOut {
                Button(role: .destructive) {
                    status.signOut()
                } label: {
                    Label("Sign Out", systemImage: "rectangle.portrait.and.arrow.right")
                }
            }
        }''', '''        }
        if identityPresentation.showSignOut {
            Section {
                Button(role: .destructive) {
                    confirmingSignOut = true
                } label: {
                    Label("Sign Out", systemImage: "rectangle.portrait.and.arrow.right")
                }
                .confirmationDialog("Sign Out", isPresented: $confirmingSignOut, titleVisibility: .visible) {
                    Button("Sign Out", role: .destructive) { status.signOut() }
                    Button("Cancel", role: .cancel) {}
                } message: {
                    Text("Sign Out does not remove signing certificates. Open Certificates to review or remove a saved certificate.")
                }
                .onChange(of: status.identityStamp) { _ in confirmingSignOut = false }
            }
        }''')
    sections["account"] = account
    pages = '''    enum Page { case account, apps, services, diagnostics, runtime }
    let page: Page
    @State private var confirmingSignOut = false

    var body: some View {
        switch page {
'''
    for name, section in sections.items():
        # The navigation title already names single-section pages.
        section = '        Section {' + section[section.index("\n"):]
        pages += f"        case .{name}:\n" + indent(section, "    ") + "\n"
    return replace(shell, owner, replace(owner, body, pages + "        }\n    }\n"))


def patch_settings(settings: str, home: str) -> str:
    # Full reset deletes the local database and Apps directory as well. Keep
    # its confirmation separate from the JIT-less certificate removal dialog.
    helper = "    @StateObject private var certificateRemoveAlert = YesNoHelper()"
    settings = replace(settings, helper, helper + "\n    @StateObject private var fullResetAlert = YesNoHelper()")
    guard = "    func nukeSideStore() async {\n        guard let doRemove = await certificateRemoveAlert.open(), doRemove else {"
    settings = replace(settings, guard, guard.replace("certificateRemoveAlert", "fullResetAlert"))
    settings = replace(settings, '            .id(selectedDisplayDirection == .rightToLeft)',
                       r'''            .id(selectedDisplayDirection == .rightToLeft)
            .environment(\.defaultMinListRowHeight, 44)
            .modifier(LCReadableContent())''')
    settings = replace(settings, "    init() {\n        _certificateDataFound", r'''    @Binding private var showSources: Bool
    @Environment(\.dynamicTypeSize) private var settingsTypeSize

    init(showSources: Binding<Bool>) {
        _showSources = showSources
        _certificateDataFound''')
    original = region(settings, "                V3LanguageSettingsSection()\n",
                      "            }\n            // Recreate only native Form layout")
    native = groups(
        original,
        controls='                Section {\n                    Toggle("Show Return Button"',
        refresh='                if !V3ContainerPlacement.isSecondary {\n                    Section {\n                        NavigationLink { LCEmbeddedSideStoreRefreshView()',
        certificates='                if sharedModel.multiLCStatus != 2 {\n                    Section{',
        runtime='                if (store != .Unknown && store != .ADP)',
        appearance='                Section{\n                    // LC_APP_LAYOUT_PATCH_V1',
        behavior='                Section {\n                    Toggle(isOn: $silentSwitchApp)',
        notifications='                Section {\n                    Button {\n                        clearNotifications()',
        storage='                Section {\n                    if sharedModel.multiLCStatus != 2',
        about='                Section {\n                    HStack {\n                        Image("GitHub")',
        version='                VStack{\n                    Text(LCUtils.getVersionInfo())',
        build='                Section("Build Candidate") {',
        developer='                if sharedModel.developerMode {',
    )
    credits = region(home, '                Section("About") {', '                    if let product = Bundle.main.')
    build = replace(native["build"], '                Section("Build Candidate") {\n',
                    '                Section("Build Candidate") {\n' + credits.split("\n", 1)[1])
    hub = SETTINGS_HUB.read_text(encoding="utf-8")
    version = region(native["version"], "                    Text(LCUtils.getVersionInfo())",
                     "                }\n                    .frame(maxWidth:").rstrip()
    hub = replace(hub, "            // LC_VERSION", indent(dedent(version), "            "))
    developer = region(native["developer"], '                        Toggle(isOn: $injectToLCItelf)',
                       '                    } header: {\n                        Text("Developer Settings")')
    developer = replace(developer, '''                        Button {
                            Task { await nukeSideStore() }
                        } label: {
                            Text("Nuke SideStore")
                        }
''', '')
    hub = replace(hub, '            // LC_DEVELOPER_SETTINGS', indent(dedent(developer.rstrip()), '            '))
    blocks = {
        "CERTIFICATE_CONTROLS": region(native["certificates"], "                        if !certificateDataFound {",
                                       "                    } header: {"),
        "APPEARANCE": native["appearance"],
        "DATA_MANAGEMENT": native["storage"] + "\n" + native["notifications"],
        "RUNTIME": native["runtime"],
        "BEHAVIOR": native["behavior"],
        "ABOUT": build + "\n" + native["about"],
    }
    for name, content in blocks.items():
        hub = replace(hub, f"        // LC_{name}", indent(dedent(content.rstrip()), "        "))
    hub = replace(hub, '            Button {\n                Task{ await removeCertificate() }',
                  '            Button(role: .destructive) {\n                Task{ await removeCertificate() }')
    # Preserve the upstream controls, translating only their labels and footers.
    for key in ("jitlessDiagnose", "dynamicColors.desc", "FrameIcon", "FrameIconDesc", "multiLC",
                "multiLCDesc", "multitaskDesc", "jitEnabler", "JitDesc", "silentSwitchApp",
                "silentSwitchAppDesc", "silentOpenWebPage", "silentOpenWebPageDesc", "strictHidingDesc",
                "dontSign"):
        old = f'Text("lc.settings.{key}".loc)'
        if hub.count(old) != (2 if key == "jitlessDiagnose" else 1):
            raise ValueError(f"Unexpected number of Settings labels for {key}")
        hub = hub.replace(old, f'Text(verbatim: displayLanguage.ui("lc.settings.{key}"))')
    hub = replace(hub, 'Picker("Default Launch Screen", selection: $launchTab)',
                  'Picker(selection: $launchTab)')
    hub = replace(hub, 'V3LocalizedText(tab.displayName).tag(tab)\n                }\n            }',
                  '''Text(verbatim: displayLanguage.ui(tab == .apps ? "Apps" : tab.displayName)).tag(tab)
                }
            } label: { Text(verbatim: displayLanguage.ui("Default Launch Screen")) }''')
    # Move the original bindings and RGB conversion intact to the dedicated page.
    bindings = region(settings, '    @AppStorage("LCHideReturnControl"', '    @State var errorShow = false')
    colors = region(settings, "    private func returnColorBinding(", "    var body: some View {\n        let _ = selectedDisplayLocale.identifier")
    settings = replace(replace(settings, bindings, ""), colors, "")
    controls = (UI / "GuestReturnSettings.swift").read_text(encoding="utf-8")
    controls = replace(controls, "    // LC_RETURN_BINDINGS", bindings.rstrip())
    controls = replace(controls, "    // LC_RETURN_COLOR_BINDING", colors.rstrip())
    hub += "\n" + controls
    return (replace(settings, original, f"                // {MARKER}\n                settingsHub\n")
            + "\n" + hub + "\n" + INTERFACE_COPY.read_text(encoding="utf-8"))


REFRESH_SECTIONS = r'''            // LC_REFRESH_DASHBOARD_V6
            Section {
                lastResult
                refreshAction
                if route.app == nil && !activity.running && !lastError.isEmpty && (v3Status?.manualRefresh.attempt.phase ?? .idle) == .idle {
                    Button { showDiagnosticsPreview = true } label: {
                        VStack(alignment: .leading, spacing: 6) {
                            Text(verbatim: LCProblemCardText.summary(lastError, language: language))
                                .font(.subheadline).foregroundColor(.primary)
                            Text(verbatim: language.ui("Technical details")).font(.subheadline)
                        }
                        .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                        .fixedSize(horizontal: false, vertical: true)
                        .contentShape(Rectangle())
                    }
                }
                if v3Status == nil && !uncertainMutation.isEmpty {
                    Text(verbatim: language.uncertainHelp)
                        .font(.footnote).foregroundColor(.orange)
                }
            }
            pagePicker
            if route.page == .history {
                historySection
            } else {
                scheduleSections
            }
'''


SCHEDULE_SECTIONS = Template(r'''    @ViewBuilder var scheduleSections: some View {
        Group {
            Section {
$toggle
                if route.app != nil && !sharedStoreUnavailable {
                    Text(verbatim: V3AppLanguage.resolve(dateLocale.identifier).scheduleScope)
                        .font(.footnote).foregroundColor(.secondary)
                }
                if enabled && !sharedStoreUnavailable {
$controls
                }
            } footer: {
                if !sharedStoreUnavailable {
                    VStack(alignment: .leading, spacing: 4) {
                        if healthState == "REFRESH_UNCONFIRMED" {
                            Text(verbatim: language.ui("Renewal not confirmed")).foregroundColor(.orange)
                        }
                        if enabled {
                            if frequency != "interval" { Text(verbatim: language.scheduleHint) }
                            Text(verbatim: language.backgroundHint)
                        }
                    }
                }
            }
            Section {
                if enabled && !sharedStoreUnavailable {
                    LCScheduleDiagnostics().id("\(frequency):\(weekday):\(minutes)")
                }
                DisclosureGroup {
$warnings
                } label: {
                    Label("Notifications", systemImage: "bell.badge")
                }
            }
        }
    }''')


def patch_refresh(view: str) -> str:
    view = replace(view, '    @Environment(\\.v3StatusStore) private var v3Status',
                   '    @Environment(\\.v3StatusStore) private var v3Status\n    private var activity = LCRefreshActivity()')
    view = replace(view, "            V3TargetedRefreshSection()\n", "")
    view = replace(view, "struct LCEmbeddedSideStoreRefreshView: View {", r"""struct LCEmbeddedSideStoreRefreshView: View {
    @Binding var route: LCRefreshRoute
    @Environment(\.dynamicTypeSize) private var typeSize
    @Environment(\.accessibilityReduceMotion) private var reduceMotion

    init(route: Binding<LCRefreshRoute>) {
        _route = route
    }
""")
    view = replace(view, '        .navigationTitle("SideStore refresh")', r'''        .modifier(LCReadableContent())
        .navigationTitle("Refresh")
        .onChange(of: route.page) { _ in
            isSelectingHistory = false
            selectedHistoryIDs.removeAll()
            showClearHistoryConfirmation = false
        }''')
    view = replace(view, "    private var manualRefreshBlocked: Bool {", '''    private var manualRefreshBlocked: Bool {
        if route.app != nil || activity.running || activity.uncertain { return true }''')
    old = region(view, '            Section("Status") {', "            historySection\n")
    # The existing preview owns Copy and Export. Keep its original, bounded
    # diagnostic payload intact, including plan and missed-window evidence.
    view = replace(view, '    @State private var copied = false\n', '')
    view = replace(view, '            copied = false\n', '')
    toggle = region(old, '                Toggle("Refresh automatically"', '                Picker("How often"')
    controls = region(old, '                Picker("How often"',
                      '                if frequency != "interval" {\n                    DatePicker')
    controls += '''                if frequency != "interval" {
                    DatePicker(selection: time, displayedComponents: .hourAndMinute) {
                        Text(verbatim: language.ui("Target time (local)"))
                    }
                }
'''
    warnings = old[unique(old, '                Button("Allow refresh notifications")'):].rstrip().removesuffix('            }')
    needs = region(old, '            Section {\n                V3NumberedSteps(steps: V3AutomaticRefreshNeeds.steps(',
                   '            Section("Notifications")')
    schedule = SCHEDULE_SECTIONS.substitute(
        toggle=toggle.rstrip(),
        controls=indent(controls.rstrip(), "    "), warnings=indent(warnings.rstrip(), "    "),
    )
    schedule = replace(schedule, '            Section {\n                if enabled && !sharedStoreUnavailable {',
                       needs + '            Section {\n                if enabled && !sharedStoreUnavailable {')
    manager = replace(REFRESH_MANAGER.read_text(encoding="utf-8"), "    // LC_SCHEDULE_SECTIONS", schedule)
    view = replace(view, old + "            historySection\n", REFRESH_SECTIONS) + "\n" + manager
    view = replace(view, "                    .accessibilityHidden(true)\n            }\n            VStack(alignment: .leading, spacing: 2) {",
                   '''                    .accessibilityHidden(true)
            } else {
                LCRefreshResultIcon(result: entry.values["result"], skipped: LCProblemCardText.skippedCount(entry.values))
            }
            VStack(alignment: .leading, spacing: 2) {''')
    view = replace(view, '                    Text(V3Localization.date(date, date: .abbreviated, time: .shortened, language: .resolve(dateLocale.identifier)))',
                   '''                    let language = V3AppLanguage.resolve(dateLocale.identifier)
                    let time = V3Localization.date(date, date: .abbreviated, time: .shortened, language: language)
                    Text(verbatim: entry.values["result"] == "missed_window" ? language.deadlineChecked(time) : time)''')
    footer = ("Swipe right to reveal Delete, or use Select to delete several entries. "
              "Deleting history does not change refresh status or scheduled tasks.")
    view = replace(view, f'Text("{footer}")', f'if !history.isEmpty {{ Text(verbatim: language.ui("{footer}")) }}')
    detail = region(view, '                if let detail = entry.values["detail"], !detail.isEmpty {',
                    '            }\n            .frame(maxWidth: .infinity, alignment: .leading)')
    view = replace(view, detail, r'''                if let summary = LCProblemCardText.historySummary(entry.values, language: language) {
                    Text(verbatim: summary).font(.footnote).modifier(LCDetailText())
                }
                if !isSelectingHistory, let details = LCProblemCardText.historyDetails(entry.values) {
                    LCDiagnosticDisclosure(details: details)
                }
''')
    controls = region(view, '            if !history.isEmpty {\n                HStack {', '            if history.isEmpty {')
    view = replace(view, controls, r'''            if !history.isEmpty {
                historyActions {
                    Button {
                        withAnimation(reduceMotion ? nil : .default) {
                            isSelectingHistory.toggle()
                            if !isSelectingHistory { selectedHistoryIDs.removeAll() }
                        }
                    } label: {
                        V3LocalizedText(isSelectingHistory ? "Done" : "Select")
                            .frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                    }
                    if !typeSize.isAccessibilitySize { Spacer(minLength: 0).frame(height: 0) }
                    if isSelectingHistory {
                        V3LocalizedText("\(selectedHistoryIDs.count) selected").modifier(LCDetailText())
                    } else {
                        Button(role: .destructive) { showClearHistoryConfirmation = true } label: {
                            Text("Clear All").frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
                        }
                    }
                }
                if isSelectingHistory {
                    Button(role: .destructive, action: deleteSelectedHistory) {
                        Text("Delete Selected").frame(minHeight: 44)
                    }
                    .disabled(selectedHistoryIDs.isEmpty)
                }
            }
''')
    content = region(view, '    private func historyContent(', '    private func toggleSelection(')
    dates = '.font(.caption).foregroundColor(.secondary)'
    if content.count(dates) != 2:
        raise ValueError("Review the history timestamp layout")
    view = replace(view, content, content.replace(dates, '.font(.subheadline).modifier(LCDetailText())'))
    # Let VoiceOver reach the disclosure and copy action outside selection mode.
    view = replace(view, '        .accessibilityElement(children: .combine)\n        .contentShape(Rectangle())',
                   '        .accessibilityElement(children: isSelectingHistory ? .combine : .contain)\n'
                   '        .contentShape(Rectangle())')
    # The fork can report a missed window well before a day has elapsed.
    # Use the same neutral key for saved results (even after history is
    # cleared) and rows. Keep the interval watchdog's detail and the
    # direction isolation around each half of the upstream title.
    view = replace(view, '"missed_window": "No refresh for more than a day"',
                   '"missed_window": "Refresh Deadline Missed"')
    view = replace(view, r'''            "\u{2068}" + V3Localization.prose($0, language: language) + "\u{2069}"''',
                   r'''            let text = $0 == "Refresh Deadline Missed" ? language.ui($0) : V3Localization.prose($0, language: language)
            return "\u{2068}" + text + "\u{2069}"''')
    return view


def patch_return_control(source: str) -> str:
    style = (UI / "GuestReturnStyle.m").read_text(encoding="utf-8")
    style = style.replace("LCGuestPillController", "LCMultitaskPillController")
    anchor = "@interface LCReturnControl : UIView"
    source = replace(source, anchor, f"// {MARKER}\n{style}\n{anchor}")
    visibility = "    self.lcReturnControl.hidden = LCReturnShouldHide(self.isAppRunning, decorated, maximized);"
    source = replace(source, visibility, visibility + "\n    [self.lcReturnControl setNeedsLayout];")
    end = "                                    LCReturnAxisCenter(rect.origin.y, rect.size.height, self.position.y));"
    source = replace(source, end, end + "\n    LCStyleGuestReturn((UIView<LCGuestReturnLayout> *)self);")
    return replace(source, "    if (self.button.hidden) return;",
                   "    if (self.button.hidden) { LCStyleGuestReturn((UIView<LCGuestReturnLayout> *)self); return; }")


def patch_repository(target_dir: Path) -> bool:
    sources = {path: (target_dir / path).read_text(encoding="utf-8")
               for path in (SHELL, REFRESH, SETTINGS, APP_LIST, MULTITASK)}
    if any("LC_REFRESH_DASHBOARD_" in text for text in sources.values()):
        if (all(text.count(MARKER) == 1 for text in sources.values()) and "LC_SETTINGS_HUB_V4" in sources[SETTINGS]
                and "if refresh.showsVerifiedSuccess && !activity.uncertain {" in sources[SHELL]
                and APP_LIBRARY.read_text(encoding="utf-8") in sources[SHELL]
                and "var lcVerifiedProfileExpiry: Date?" in sources[SHELL]
                and "LCHostProfileExpiry.resolving(" in sources[SHELL]
                and "retained: refreshDefaults.dictionary(forKey: V3RetainedHostProfileExpiry.key)" in sources[SHELL]
                and '"missed_window": "Refresh Deadline Missed"' in sources[REFRESH]
                and "Text(verbatim: app.lcDisplayName)" in sources[REFRESH]):
            return False
        raise ValueError(f"Partial or outdated {MARKER} patch; use a clean pinned checkout")

    home = region(sources[SHELL], "struct V3HomeServiceHeader: View {", "// V3_UNIFIED_SHELL_V1_END")
    patched = {
        MULTITASK: patch_return_control(sources[MULTITASK]),
        SHELL: patch_shell(sources[SHELL], home),
        APP_LIST: patch_app_list(sources[APP_LIST]),
        REFRESH: patch_refresh(sources[REFRESH]),
        SETTINGS: patch_settings(sources[SETTINGS], home),
    }
    # Restrict layout changes to these content pages. The upstream sign-in and
    # operation/prompt owners are deliberately outside this presentation pass.
    shell = patched[SHELL]
    for name in ("V3SideStoreAppDetail", "V3SourcesView", "V3CatalogView", "V3CertificatesView",
                 "V3DeveloperServicesView", "V3PairingView", "V3ConnectionView", "V3AnisetteView",
                 "V3SideSignView", "V3CustomizationsView", "V3HealthView", "V3BackupsView",
                 "V3SideJITView", "V3DiagnosticsView", "V3LogsView", "V3ExperimentalView"):
        start = unique(shell, f"struct {name}: View {{")
        end = shell.index("\n}\n", start) + len("\n}")
        page = shell[start:end]
        lines = page.splitlines()
        layout = []
        for line in lines:
            if line.lstrip().startswith(".navigationTitle("):
                layout.append(line[:len(line) - len(line.lstrip())] + ".modifier(LCReadableContent())")
            layout.append(line)
        shell = replace(shell, page, "\n".join(layout))
    patched[SHELL] = shell
    for path, text in patched.items():
        (target_dir / path).write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: patch_refresh_dashboard.py <path-to-LiveContainer>")
    print(f"Patch applied: {patch_repository(Path(sys.argv[1]))}")
