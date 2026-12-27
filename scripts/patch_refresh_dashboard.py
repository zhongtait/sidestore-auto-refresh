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


MARKER = "LC_REFRESH_DASHBOARD_V3"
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


def patch_shell(shell: str, home: str) -> str:
    policy = region(home, "    /// Derived from the same authoritative facts",
                    "    var body: some View {\n        NavigationView {")
    links = region(home, '                Section("Status & Identity") {',
                   '                Section("Background Refresh") {')
    for label, icon in (("Signing Status", "signature"), ("Pairing Status", "link")):
        title = f'                            Label("{label}", systemImage: "{icon}")'
        links = replace(links, '                        HStack {\n' + title + '\n                            Spacer()',
                        '                        VStack(alignment: .leading, spacing: 4) {\n' + title)
    links = replace(links, 'V3LocalizedText(V3PairingPresentationPolicy.displayText(statusConnected: status.connected,',
                    'V3LocalizedText(V3PairingPresentationPolicy.displayText(statusConnected: !status.isStale,')
    links = links.replace(".lineLimit(1)", ".lineLimit(nil).fixedSize(horizontal: false, vertical: true)")
    links = dedent(links).replace('Section("Status & Identity") {',
                                  '@ViewBuilder private var accountLinks: some View {', 1)
    dashboard = DASHBOARD.read_text(encoding="utf-8")
    dashboard = replace(dashboard, "    // LC_HOME_SETUP_AND_ACCOUNT_LINKS",
                        policy + indent(links.rstrip(), "    "))
    shell = replace(shell, home, dashboard.rstrip() + "\n")
    installed = region(shell, "struct V3InstalledAppsSection: View {", "struct V3InstalledAppIcon: View {")
    shell = replace(shell, installed, APP_LIBRARY.read_text(encoding="utf-8") + "\n")
    icon = '''                        Image(systemName: "app.fill")
                            .font(.system(size: 48))
                            .foregroundColor(.accentColor)'''
    shell = replace(shell, icon, "                        V3InstalledAppIcon(identifier: app.identifier, version: app.version, size: 56)")
    detail = region(shell, "struct V3SideStoreAppDetail: View {", "struct V3SourcesView: View {")
    expiration = region(detail, "                    if let expiration = app.expirationDate {",
                        '                }\n                Section("Actions")')
    shell = replace(shell, expiration, '''                    if let expiration = LCAppValidity.expiration(of: app, stale: status.isStale) {
                        Label {
                            LCAppExpiryInfo(expiration: expiration, language: .resolve(dateLocale.identifier))
                        } icon: { Image(systemName: "calendar.badge.clock") }
                    } else if app.isActive {
                        Label {
                            Text(verbatim: V3AppLanguage.resolve(dateLocale.identifier).ui("Not available"))
                        } icon: { Image(systemName: "calendar.badge.clock") }
                        .foregroundColor(.secondary)
                    }
''')

    shell = patch_refresh_controls(shell)
    shell = patch_operation_sheet(shell)
    shell = patch_sidestore_sections(patch_tabs(shell))
    return patch_expiry_labels(shell)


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
    # A certificate's lifetime is distinct from the installed app's validity.
    # Share formatting without substituting certificate dates for app dates.
    language = 'V3AppLanguage.resolve(dateLocale.identifier)'
    for value, style, label, method, count in (
        ("date", "shortened", "Expires %@", "shortExpiry", 1),
        ("expiry", "omitted", "Expires %@", "shortExpiry", 2),
        ("date", "shortened", "Last verified %@", "lastVerified", 1),
    ):
        date = f'V3Localization.date({value}, date: .abbreviated, time: .{style}, language: {language})'
        old = f'Text(V3Localization.format("{label}", {date}, language: .resolve(dateLocale.identifier)))'
        if shell.count(old) != count:
            raise ValueError(f"Unexpected count for {method}({value})")
        shell = shell.replace(old, f'Text(verbatim: {language}.{method}(LCAppValidity.dateText({value}, language: {language})))')
    host = region(shell, '                ForEach(status.installedApps.filter { $0.isHost }) { app in',
                  '                // V3_PROVISIONING_NEEDS_ATTENTION_V1')
    shell = replace(shell, host, '''                ForEach(status.installedApps.filter { $0.isHost }) { app in
                    let language = V3AppLanguage.resolve(dateLocale.identifier)
                    Label {
                        VStack(alignment: .leading, spacing: 4) {
                            Text(verbatim: language.hostBadge + " · " + app.name)
                            V3LocalizedText(app.certificateStatus.capitalized).foregroundColor(.secondary)
                            if let expiration = LCAppValidity.expiration(of: app, stale: status.isStale) {
                                LCAppExpiryInfo(expiration: expiration, language: language).font(.footnote)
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
    monitor = region(original, "    private func monitorRun(", "    private func retryFailedAttempt()")
    monitor = replace(monitor, "    private func acknowledge()", "    func acknowledge()")
    monitor = replace(monitor, "        copied = false", "        skipped = 0")
    monitor = replace(monitor, "            message = attempt.terminalMessage\n",
                      "            message = attempt.terminalMessage\n            verified(skipping: skippedCount)\n")
    dialog = region(original, '        .confirmationDialog("Acknowledge this uncertain attempt?',
                    "        .onChange(of: health)")
    dialog = replace(dialog, "V3LocalizedText(V3RefreshUncertaintyAcknowledgmentPolicy.blockedMessage)",
                     "Text(verbatim: language.uncertainHelp)")
    dialog = replace(dialog, '.confirmationDialog("Acknowledge this uncertain attempt?",',
                     '.confirmationDialog(Text(verbatim: language.ui("Acknowledge this uncertain attempt?")),')
    check = region(original, '        if defaults.string(forKey: "liveContainerAutoRefreshUncertainMutationRunID")',
                   "        guard attempt.phase == .idle")
    recovery = region(original, "    private func openFailureRecovery(", "\n}\n")
    recovery = replace(recovery, "        default: break", '''        case "sources": status.sourcesPresented = true
        default: break''')
    controls = REFRESH_CONTROLS.read_text(encoding="utf-8")
    for key, block in {
        "        // LC_BEGIN_REQUEST": begin,
        "    // LC_CORRELATED_MONITOR": monitor,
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
    # Poll, cancel and retry replies must use the same evidence rules. Never
    # change the command in the backend request or its recovery record.
    for check, count in (("blocksRetry", 3), ("requiresDeviceCheck", 5), ("stopTerminalPolling", 1)):
        call = f"V3DirectProfileVerificationPolicy.{check}(reply, operation: request.operation)"
        if sheet.count(call) != count:
            raise ValueError(f"Unexpected number of {check} checks in the operation sheet")
        sheet = sheet.replace(call, call.replace("request.operation", "profileOperation(reply)"))
    sheet = replace(sheet, "    @State private var copied = false", '''    @State private var recordedSelectionCompletion = false
    var refreshActivity = LCRefreshActivity()
    private func profileOperation(_ reply: [String: Any]) -> String {
        LCSelectedRefresh.profileOperation(request.operation, reply: reply)
    }
    private var selectedResult: V3RefreshRenewalOutcome {
        guard terminalBackendSettled == true, !needsDeviceConfirmation else { return .unconfirmed }
        return directRenewalOutcome ?? .unconfirmed
    }
    private var verifiedSelection: Bool {
        request.operation == "refreshApp" && state == "completed" && selectedResult.isVerified
    }''')
    sheet = replace(sheet, "                whatToDo = cancellation.whatToDo",
                    '''                whatToDo = request.operation == "refreshApp" && profileMutationObserved
                    ? "Review the observed profile validity and signing setup before another action. No automatic retry will occur."
                    : cancellation.whatToDo''')
    sheet = replace(sheet, '    private var retryAllowed: Bool {', '''    private var retryAllowed: Bool {
        if request.operation == "refreshApp" && (needsDeviceConfirmation || !refreshActivity.canSelectApp ||
            status.refreshPrerequisite.blocksTargetedRefresh || status.manualRefresh.isBusy) { return false }''')
    sheet = replace(sheet, '        case "connection": return "Open Connection Settings"',
                    '''        case "connection": return "Open Connection Settings"
        case "pairing": return "Open Pairing File"''')
    sheet = replace(sheet, "                        if let outcome = directRenewalOutcome, !outcome.isVerified {",
                    '''                        if request.operation == "refreshApp", state == "completed" {
                            Label {
                                Text(verbatim: V3AppLanguage.resolve(displayLocale.identifier).ui(
                                    terminalBackendSettled == true ? selectedResult.title : "Checking result..."))
                            } icon: {
                                Image(systemName: verifiedSelection ? "checkmark.circle.fill" : "exclamationmark.circle")
                            }
                                .foregroundColor(verifiedSelection ? .green : .orange)
                        } else if let outcome = directRenewalOutcome, !outcome.isVerified {''')
    settlement = "        switch V3OperationCompletionPolicy.disposition(state: \"completed\","
    sheet = replace(sheet, settlement, '''        if request.operation == "refreshApp" {
            directRenewalOutcome = LCSelectedRefresh.outcome(reply, settled: terminalBackendSettled, uncertain: outcomeUnknown)
        }
''' + settlement)
    sheet = replace(sheet, '''            if wasAwaitingSettlement && !completionAwaitingSettlement { status.reload() }''',
                    '''            if wasAwaitingSettlement && !completionAwaitingSettlement {
                recordRefresh("completed", message)
                status.reload()
            }''')
    sheet = replace(sheet, '''            // Terminal success stays visible until the user presses Done.
            // Auto-dismissing here made successful fast operations look like
            // nothing happened.''', '''            // Only verified, settled single-app renewals close automatically.''')
    sheet = replace(sheet, '        .interactiveDismissDisabled(true)', '''        .interactiveDismissDisabled(true)
        .task(id: verifiedSelection) {
            guard verifiedSelection else { return }
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            guard !Task.isCancelled, verifiedSelection, !isTransitioning, !isDismissing,
                  !userRequestedCancellation, !UIAccessibility.isVoiceOverRunning else { return }
            acknowledgeAndDismiss()
        }''')
    sheet = replace(sheet, '        NotificationCenter.default.post(name: Notification.Name("V3TargetedRefreshResult"), object: nil,',
                    '''        if result == "completed" {
            // A final poll and the Done path can both return the same completion.
            guard !recordedSelectionCompletion, !completionAwaitingSettlement else { return }
            recordedSelectionCompletion = true
        }
        let outcome = selectedResult
        let result = result == "completed" ? (outcome == .renewed ? "verified" : outcome.rawValue) : result
        let detail = state == "completed" ? outcome.message : detail
        NotificationCenter.default.post(name: Notification.Name("V3TargetedRefreshResult"), object: nil,''')
    sheet = replace(sheet, '''                if !message.isEmpty {
                    Section("What happened") {''', '''                if !message.isEmpty && !verifiedSelection {
                    Section("What happened") {''')
    sheet = replace(sheet, '''                        V3LocalizedText(message)
                            .font(.footnote)''', '''                        let summary = request.operation == "refreshApp" && state == "completed"
                            && !needsDeviceConfirmation ? selectedResult.message : message
                        Text(verbatim: LCProblemCardText.summary(summary, language: .resolve(displayLocale.identifier)))
                            .font(.footnote)''')
    sheet = replace(sheet, '''                            V3LocalizedText(whatToDo).font(.footnote)''',
                    '''                            if request.operation == "refreshApp", state == "completed",
                               terminalBackendSettled == true, !needsDeviceConfirmation {
                                // The existing Done path drains the deferred snapshot after dismissal.
                                Button("Reload Status") { acknowledgeAndDismiss() }.disabled(isTransitioning)
                            } else {
                                V3LocalizedText(whatToDo).font(.footnote)
                            }''')
    diagnostics = region(sheet, "                    if !technicalDetails.isEmpty {", "                }\n            }\n            .listStyle(.insetGrouped)")
    sheet = replace(sheet, diagnostics, r'''                    if !technicalDetails.isEmpty || message.contains("\nError ID: ") {
                        Section {
                            LCDiagnosticDisclosure(details: V3DiagnosticCopy.details(visibleMessage: message,
                                technical: technicalDetails.isEmpty ? message : technicalDetails))
                        }
                    }
''')
    return replace(shell, original, sheet)


def patch_tabs(shell: str) -> str:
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
    shell = replace(shell, 'isPresented: Binding(get: { status.error != nil },',
                    'isPresented: Binding(get: { status.error != nil && !showInlineIssue },')
    route = '        if url.host?.lowercased() == "source" {\n'
    return replace(shell, route, route + '''            guard showSources else {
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
    view = replace(view, "                V3InstalledAppsSection(query: searchContext.debouncedQuery)",
                   "                library")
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
    pages = '''    enum Page { case account, apps, services, diagnostics, runtime }
    let page: Page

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
        "APPEARANCE": native["appearance"],
        "DATA_MANAGEMENT": native["storage"] + "\n" + native["notifications"],
        "RUNTIME": native["runtime"],
        "BEHAVIOR": native["behavior"],
        "ABOUT": build + "\n" + native["about"],
        "DEVELOPER_SETTINGS": native["developer"],
    }
    for name, content in blocks.items():
        hub = replace(hub, f"        // LC_{name}", indent(dedent(content.rstrip()), "        "))
    hub = replace(hub, '''                Button {
                    Task { await nukeSideStore() }
                } label: {
                    Text("Nuke SideStore")
                }''', '''                Button(role: .destructive) {
                    Task { await nukeSideStore() }
                } label: {
                    Text("Nuke SideStore")
                }
                .alert(Text("Nuke SideStore"), isPresented: $fullResetAlert.show) {
                    Button(role: .destructive) {
                        fullResetAlert.close(result: true)
                    } label: { Text("Nuke SideStore") }
                    Button("lc.common.cancel".loc, role: .cancel) {
                        fullResetAlert.close(result: false)
                    }
                } message: {
                    Text(verbatim: displayLanguage.fullResetWarning)
                }''')
    # Preserve the upstream controls, translating only their labels and footers.
    for key in ("jitlessDiagnose", "dynamicColors.desc", "FrameIcon", "FrameIconDesc", "multiLC",
                "multiLCDesc", "multitaskDesc", "jitEnabler", "JitDesc", "silentSwitchApp",
                "silentSwitchAppDesc", "silentOpenWebPage", "silentOpenWebPageDesc", "strictHidingDesc",
                "dontSign", "dontSignDesc"):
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


REFRESH_SECTIONS = Template(r'''            // LC_REFRESH_DASHBOARD_V3
            Section {
                lastResult
                refreshAction
                if route.app == nil && !activity.running && !lastError.isEmpty && (v3Status?.manualRefresh.attempt.phase ?? .idle) == .idle {
                    DisclosureGroup {
                        Text(verbatim: lastError).font(.caption2).textSelection(.enabled)
$copy
                    } label: {
                        Text(verbatim: LCProblemCardText.summary(lastError, language: .resolve(dateLocale.identifier)))
                            .font(.footnote).foregroundColor(.red)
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
''')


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

    init(route: Binding<LCRefreshRoute>) {
        _route = route
    }
""")
    view = replace(view, '        .navigationTitle("SideStore refresh")', r'''        .navigationTitle("Refresh")
        .onChange(of: route.page) { _ in
            isSelectingHistory = false
            selectedHistoryIDs.removeAll()
            showClearHistoryConfirmation = false
        }''')
    view = replace(view, "    private var manualRefreshBlocked: Bool {", '''    private var manualRefreshBlocked: Bool {
        if route.app != nil || activity.running || activity.uncertain { return true }''')
    old = region(view, '            Section("Status") {', "            historySection\n")
    copy = region(old, "                    // LC_LAUNCH_REFRESH_POLICY_V4: do not attach",
                  "                }\n                if !uncertainMutation.isEmpty")
    gate = "                // V3_REFRESH_PREREQUISITE_POLICY_V1: manual refresh"
    toggle = region(old, '                Toggle("Scheduled refresh"', gate)
    controls = region(old, '                Picker("Frequency"',
                      '                if frequency != "interval" {\n                    let language =')
    controls = replace(controls, 'DatePicker("Target time (local)", selection: time, displayedComponents: .hourAndMinute).disabled(!enabled)',
                       '''DatePicker(selection: time, displayedComponents: .hourAndMinute) {
                        Text(verbatim: language.ui("Target time (local)"))
                    }''')
    weekly = "A weekly schedule can be too late for free-account signing. Prefer daily refresh."
    controls = replace(controls, f'Text("{weekly}")', f'Text(verbatim: language.ui("{weekly}"))')
    warnings = region(old, '                Button("Allow refresh notifications")',
                      '            }\n            if let result = defaults.string')
    warning = ("Warnings require permission. A deadline warning asks you to check an unconfirmed refresh; "
               "it cannot diagnose a task that never ran.")
    warnings = replace(warnings, f'Text("{warning}")', f'Text(verbatim: language.ui("{warning}"))')
    warnings = replace(warnings, 'Button("Enable optional deadline alarm")',
                       'Button(language.ui("Enable optional deadline alarm"))')
    schedule = SCHEDULE_SECTIONS.substitute(
        toggle=toggle.rstrip(),
        controls=indent(controls.rstrip(), "    "), warnings=indent(warnings.rstrip(), "    "),
    )
    manager = replace(REFRESH_MANAGER.read_text(encoding="utf-8"), "    // LC_SCHEDULE_SECTIONS", schedule)
    view = replace(view, old + "            historySection\n",
                   REFRESH_SECTIONS.substitute(copy=indent(copy.rstrip(), "    "))) + "\n" + manager
    view = replace(view, "                    .accessibilityHidden(true)\n            }\n            VStack(alignment: .leading, spacing: 2) {",
                   '''                    .accessibilityHidden(true)
            } else {
                LCRefreshResultIcon(result: entry.values["result"])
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
                    Text(verbatim: summary).font(.footnote).foregroundColor(.secondary)
                }
                if !isSelectingHistory, let details = LCProblemCardText.historyDetails(entry.values) {
                    LCDiagnosticDisclosure(details: details)
                }
''')
    return replace(view, '''                HStack(spacing: 4) {
                    V3LocalizedText(LiveContainerRefreshHistoryPresentation.sourceKey(entry.values["source"]))
                    Text(verbatim: "-")
                    V3LocalizedText(LiveContainerRefreshHistoryPresentation.resultKey(entry.values["result"]))
                }''', '''                Text(verbatim: language.ui(LiveContainerRefreshHistoryPresentation.resultKey(entry.values["result"])))
                    .font(.subheadline.weight(.semibold))
                Text(verbatim: language.ui(LiveContainerRefreshHistoryPresentation.sourceKey(entry.values["source"])))
                    .font(.caption).foregroundColor(.secondary)''')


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
        if all(text.count(MARKER) == 1 for text in sources.values()) and "LC_SETTINGS_HUB_V3" in sources[SETTINGS]:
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
    for path, text in patched.items():
        (target_dir / path).write_text(text, encoding="utf-8")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: patch_refresh_dashboard.py <path-to-LiveContainer>")
    print(f"Patch applied: {patch_repository(Path(sys.argv[1]))}")
