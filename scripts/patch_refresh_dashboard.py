#!/usr/bin/env python3
"""Organize Home, Settings and refresh management in the shipped SwiftUI shell.

Apply after the scheduling and certificate patches. Move existing control groups
as units so the original bindings, authorization checks and actions stay together.
"""
from __future__ import annotations

from pathlib import Path
from string import Template
import sys
from textwrap import dedent, indent


MARKER = "LC_REFRESH_DASHBOARD_V1"
VIEWS = Path("LiveContainerSwiftUI/Views")
SHELL = VIEWS / "V3UnifiedShell.swift"
REFRESH = VIEWS / "Settings/LCEmbeddedSideStoreRefreshView.swift"
SETTINGS = VIEWS / "Settings/LCSettingsView.swift"
UI = Path(__file__).with_name("ui")
DASHBOARD = UI / "RefreshDashboard.swift"
SETTINGS_HUB = UI / "SettingsHub.swift"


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


def patch_shell(shell: str, home: str) -> str:
    policy = region(home, "    /// Derived from the same authoritative facts",
                    "    var body: some View {\n        NavigationView {")
    links = region(home, '                Section("Status & Identity") {',
                   '                Section("Background Refresh") {')
    links = dedent(links).replace('Section("Status & Identity") {',
                                  '@ViewBuilder private var accountLinks: some View {', 1)
    dashboard = DASHBOARD.read_text(encoding="utf-8")
    dashboard = replace(dashboard, "    // LC_HOME_SETUP_AND_ACCOUNT_LINKS",
                        policy + indent(links.rstrip(), "    "))
    shell = replace(shell, home, dashboard.rstrip() + "\n")

    # Style the start button only. Recovery, retry, copy and dismiss must remain
    # separate tap targets when V3RefreshAllButton lives in a List row.
    button = region(shell, "            Button(action: start) {\n                HStack(spacing: 8) {",
                    "            .disabled(isBusy || isTerminal || !activeRun.isEmpty")
    shell = replace(shell, button, '''            Button(action: start) {
                HStack(spacing: 8) {
                    if isBusy { ProgressView() }
                    else { Image(systemName: "arrow.clockwise").accessibilityHidden(true) }
                    V3LocalizedText(buttonTitle)
                        .lineLimit(nil)
                        .fixedSize(horizontal: false, vertical: true)
                        .multilineTextAlignment(.center)
                }
                .font(.headline)
                .frame(maxWidth: .infinity, minHeight: 24)
            }
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
''')

    return patch_sidestore_sections(patch_tabs(shell))


def patch_tabs(shell: str) -> str:
    # The request ledger must outlive the conditional tab, otherwise showing
    # Sources again would replay the last URL that opened the add-source form.
    ledger = "    @State private var sourceOpenRequestLedger = V3SourceFormOpenRequestLedger()"
    shell = replace(shell, ledger, "    @Binding var sourceOpenRequestLedger: V3SourceFormOpenRequestLedger")
    tabs = region(shell, "        TabView(selection: $sharedModel.selectedTab) {",
                  "        .environmentObject(status)\n        .environment(\\.v3StatusStore, status)")
    shell = replace(shell, "    var body: some View {\n" + tabs, ledger + '''
    @AppStorage("LCShowSourcesTab", store: LCUtils.appGroupUserDefault) private var showSources = true
    var body: some View {
        dashboardTabs
''')
    route = '        if url.host?.lowercased() == "source" {\n'
    return replace(shell, route, route + '''            guard showSources else {
                sharedModel.selectedTab = .settings
                return
            }
''')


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
    # Pairing is now a single status + import link on the root screen.
    device = sections.pop("device")
    connection = device[unique(device, '            link("Connection"'):]
    sections["services"] = '        Section("Device") {\n' + connection + "\n" + sections["services"]
    pages = '''    enum Page { case account, apps, services, diagnostics, runtime }
    let page: Page

    var body: some View {
        switch page {
'''
    for name, section in sections.items():
        # The navigation title already names single-section pages.
        if name != "services":
            section = '        Section {' + section[section.index("\n"):]
        pages += f"        case .{name}:\n" + indent(section, "    ") + "\n"
    return replace(shell, owner, replace(owner, body, pages + "        }\n    }\n"))


def patch_settings(settings: str, home: str) -> str:
    settings = replace(settings, "    init() {\n        _certificateDataFound", '''    @Binding private var showSources: Bool

    init(showSources: Binding<Bool>) {
        _showSources = showSources
        _certificateDataFound''')
    original = region(settings, "                V3LanguageSettingsSection()\n",
                      "            }\n            // Recreate only native Form layout")
    native = groups(
        original,
        controls='                Section {\n                    Toggle("Show Return Button"',
        refresh='                Section {\n                    NavigationLink { LCEmbeddedSideStoreRefreshView()',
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
    blocks = {
        "CERTIFICATE_CONTROLS": region(native["certificates"], "                        if !certificateDataFound {",
                                       "                    } header: {"),
        "APPEARANCE": native["appearance"] + "\n" + native["controls"],
        "DATA_MANAGEMENT": native["storage"] + "\n" + native["notifications"],
        "RUNTIME": native["runtime"] + "\n" + native["behavior"],
        "ABOUT": build + "\n" + native["about"],
        "DEVELOPER_SETTINGS": native["developer"],
    }
    for name, content in blocks.items():
        hub = replace(hub, f"        // LC_{name}", indent(dedent(content.rstrip()), "        "))
    return replace(settings, original, f"                // {MARKER}\n                settingsHub\n") + "\n" + hub


REFRESH_SECTIONS = Template(r'''            // LC_REFRESH_DASHBOARD_V1
            Section {
                if healthState == "REFRESH_IN_PROGRESS" {
                    ProgressView("Refresh In Progress")
                } else if let result = defaults.string(forKey: "liveContainerAutoRefreshLastResult") {
                    VStack(alignment: .leading, spacing: 4) {
                        Text("Last result").font(.caption).foregroundColor(.secondary)
                        V3LocalizedText(LiveContainerRefreshHistoryPresentation.resultKey(result))
                            .font(.headline)
                        if let date = defaults.object(forKey: "liveContainerAutoRefreshLastDate") as? Date {
                            Text(verbatim: V3Localization.date(date, date: .abbreviated, time: .shortened,
                                language: .resolve(dateLocale.identifier)))
                                .font(.subheadline).foregroundColor(.secondary)
                        }
                    }
                    .padding(.vertical, 4)
                    .accessibilityElement(children: .combine)
                }
$errors
$pairing
                Button(action: notifyManualRefresh) {
                    Label("Refresh SideStore now", systemImage: "arrow.clockwise")
                        .lineLimit(nil).fixedSize(horizontal: false, vertical: true)
                        .font(.headline).frame(maxWidth: .infinity, minHeight: 24)
                }
                .buttonStyle(.bordered)
                .controlSize(.large)
                .disabled(manualRefreshBlocked)
            }
            Section {
$toggle
                if enabled && !sharedStoreUnavailable {
$controls
                }
            } footer: {
                if !sharedStoreUnavailable {
                    VStack(alignment: .leading, spacing: 4) {
                        if healthState == "REFRESH_UNCONFIRMED" {
                            Text("Renewal not confirmed")
                        } else if healthState != "UNKNOWN" && healthState != "REFRESH_IN_PROGRESS" {
                            V3LocalizedText("Refresh: \(healthState.replacingOccurrences(of: "_", with: " ").capitalized)")
                        }
                        if enabled {
$protection
$notice
                        }
                    }
                }
            }
            Section {
                DisclosureGroup {
$warnings
                } label: {
                    Label("Notifications", systemImage: "bell.badge")
                }
            }
''')


def patch_refresh(view: str) -> str:
    old = region(view, '            Section("Status") {', "            historySection\n")
    strategy = region(old, "                let strategy =", '                V3LocalizedText("Refresh: ')
    notice = region(old, '                Text("Background execution', "                if !lastError.isEmpty")
    errors = region(old, "                if !lastError.isEmpty", '            }\n            Section {\n                Toggle(')
    gate = "                // V3_REFRESH_PREREQUISITE_POLICY_V1: manual refresh"
    toggle = region(old, '                Toggle("Scheduled refresh"', gate)
    pairing = region(old, gate, '                Button("Refresh SideStore now"')
    controls = region(old, '                Picker("Frequency"', '            }\n            Section("Warnings")')
    warnings = region(old, '                Button("Allow refresh notifications")',
                      '            }\n            if let result = defaults.string')
    new = REFRESH_SECTIONS.substitute(
        errors=errors.rstrip(), pairing=pairing.rstrip(), toggle=toggle.rstrip(),
        controls=indent(controls.rstrip(), "    "), warnings=indent(warnings.rstrip(), "    "),
        protection=indent(strategy.rstrip(), "            "), notice=indent(notice.rstrip(), "            "),
    )
    view = replace(view, old, new)
    return replace(view, '''                HStack(spacing: 4) {
                    V3LocalizedText(LiveContainerRefreshHistoryPresentation.sourceKey(entry.values["source"]))
                    Text(verbatim: "-")
                    V3LocalizedText(LiveContainerRefreshHistoryPresentation.resultKey(entry.values["result"]))
                }''', '''                V3LocalizedText(LiveContainerRefreshHistoryPresentation.resultKey(entry.values["result"]))
                    .font(.subheadline.weight(.semibold))
                V3LocalizedText(LiveContainerRefreshHistoryPresentation.sourceKey(entry.values["source"]))
                    .font(.caption).foregroundColor(.secondary)''')


def patch_repository(target_dir: Path) -> bool:
    sources = {path: (target_dir / path).read_text(encoding="utf-8") for path in (SHELL, REFRESH, SETTINGS)}
    if any(MARKER in text for text in sources.values()):
        if all(text.count(MARKER) == 1 for text in sources.values()) and "LC_SETTINGS_HUB_V1" in sources[SETTINGS]:
            return False
        raise ValueError(f"Partial or outdated {MARKER} patch; use a clean pinned checkout")

    home = region(sources[SHELL], "struct V3HomeServiceHeader: View {", "// V3_UNIFIED_SHELL_V1_END")
    patched = {
        SHELL: patch_shell(sources[SHELL], home),
        REFRESH: patch_refresh(sources[REFRESH]),
        SETTINGS: patch_settings(sources[SETTINGS], home),
    }
    for path, text in patched.items():
        (target_dir / path).write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: patch_refresh_dashboard.py <path-to-LiveContainer>")
    print(f"Patch applied: {patch_repository(Path(sys.argv[1]))}")
