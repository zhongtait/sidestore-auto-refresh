#!/usr/bin/env python3
"""Put refresh and expiry first in the shipped SwiftUI shell.

Apply after the launch policy: move the patched schedule controls and diagnostics
as units, without taking ownership of scheduler bindings or actions.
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
DASHBOARD = Path(__file__).with_name("ui") / "RefreshDashboard.swift"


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

    setup = '                Label("Setup Assistant", systemImage: "list.clipboard.fill")\n            }\n'
    shell = replace(shell, setup, setup + '''            link("Refresh, Schedule and History", icon: "clock.arrow.circlepath") {
                V3RefreshDetailView().environmentObject(status)
            }
''')
    advanced = region(shell, '        Section("Services") {', '        Section("Guest Runtime") {')
    split = unique(advanced, '        Section("Diagnostics") {')
    groups = []
    for rows, title, icon in ((advanced[:split], "Services", "server.rack"),
                              (advanced[split:], "Diagnostics", "waveform.path.ecg")):
        group = replace(rows.rstrip(), f'Section("{title}") {{', "DisclosureGroup {")
        groups.append(indent(group, "    ") + f' label: {{ Label("{title}", systemImage: "{icon}") }}')
    return replace(shell, advanced, "        Section {\n" + "\n".join(groups) + "\n        }\n\n")


def patch_settings(settings: str, home: str) -> str:
    settings = replace(settings, '''                Section {
                    NavigationLink { LCEmbeddedSideStoreRefreshView() } label: { Text("Refresh, Schedule and History") }
                }
''', "")
    about = region(home, '                Section("About") {', '                    if let product = Bundle.main.')
    build = '                Section("Build Candidate") {\n'
    return replace(settings, build, f"                // {MARKER}\n" + build + about.split("\n", 1)[1])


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
        if all(text.count(MARKER) == 1 for text in sources.values()):
            return False
        raise ValueError(f"Partial {MARKER} patch; use a clean pinned checkout")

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
