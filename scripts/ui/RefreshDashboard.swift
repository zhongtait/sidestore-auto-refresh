// LC_REFRESH_DASHBOARD_V4
// Inserted into V3UnifiedShell.swift alongside the original setup policy and account links.
private extension V3UnifiedTabs {
    // Recovery actions and the Apps URL handler can also request the Sources tab.
    var visibleTab: LCTabIdentifier {
        (!showSources || V3ContainerPlacement.isSecondary) && sharedModel.selectedTab == .sources ? .settings : sharedModel.selectedTab
    }

    var showInlineIssue: Bool {
        !status.setupPresented && status.error != nil && !status.hasUncertainInstallCancellation &&
            status.unresolvedOperationRecovery == nil && status.unresolvedDirectRecovery == nil &&
            status.unresolvedRefreshRecoveryRunID == nil && !status.unresolvedRecoveryJournalUnreadable
    }

    var dashboardTabs: some View {
        TabView(selection: Binding(get: { visibleTab }, set: { sharedModel.selectedTab = $0 })) {
            Group {
                if V3ContainerPlacement.isSecondary {
                    V3SecondaryHomeView()
                } else {
                    V3HomeView(showSources: showSources) { scope in
                        appSearch.open(scope)
                        sharedModel.selectedTab = .apps
                    }
                }
            }
            .tabItem {
                Label {
                    Text(verbatim: V3AppLanguage.resolve(tabLocale.identifier).ui("Home"))
                } icon: { Image(systemName: "house.fill") }
            }.tag(LCTabIdentifier.home)
            LCAppListView().environmentObject(appSearch)
                .tabItem { Label("Apps", systemImage: "square.stack.3d.up.fill") }.tag(LCTabIdentifier.apps)
            if showSources && !V3ContainerPlacement.isSecondary {
                V3SourcesView(sourceOpenRequestLedger: $sourceOpenRequestLedger)
                    .tabItem { Label("Sources", systemImage: "books.vertical") }.tag(LCTabIdentifier.sources)
            }
            LCSettingsView(showSources: $showSources)
                .tabItem { Label("Settings", systemImage: "gearshape.fill") }.tag(LCTabIdentifier.settings)
        }
        .environmentObject(status.manualRefresh)
        .onChange(of: sharedModel.selectedTab != visibleTab) { needsFallback in
            if needsFallback {
                showSourcesHint = true
                sharedModel.selectedTab = visibleTab
            }
        }
        .onChange(of: showSources) { if $0 { showSourcesHint = false } }
        .onChange(of: sharedModel.selectedTab) { tab in
            if tab != .settings && tab != .sources { showSourcesHint = false }
        }
        .onChange(of: refreshActivity.health) { _ in status.reload(manual: false) }
        .onChange(of: refreshActivity.activeRun) { id in
            if id.isEmpty { status.reload(manual: false) }
        }
    }
}

private struct LCHiddenSourcesHint: View {
    @Environment(\.locale) private var locale
    let dismiss: () -> Void

    var body: some View {
        LCProblemCard(title: V3AppLanguage.resolve(locale.identifier).hiddenSourcesHelp, dismiss: dismiss) {}
            .padding(.horizontal, 12)
    }
}

@MainActor
struct LCScheduleDiagnostics: View {
    @Environment(\.locale) private var locale
    @Environment(\.scenePhase) private var scenePhase
    @State private var snapshot: LiveContainerAutoRefreshScheduler.ScheduleSnapshot?

    var body: some View {
        let language = V3AppLanguage.resolve(locale.identifier)
        DisclosureGroup {
            VStack(alignment: .leading, spacing: 8) {
                let strategy = V3SharedRefreshStore.defaults.string(forKey: "liveContainerAutoRefreshStrategy")
                let protection = strategy == "native_full" ? "Enhanced" :
                    (strategy == "native_without_alarmkit" ? "Standard" : "Limited")
                Text(verbatim: V3Localization.format("Protection: %@", language.ui(protection), language: language))
                    .font(.footnote)
                    Text(verbatim: language.catchUpHint).font(.footnote).modifier(LCDetailText())
                if let snapshot {
                    if !snapshot.backgroundAvailable {
                        Label {
                            Text(verbatim: language.backgroundUnavailable).foregroundColor(.primary)
                        } icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.orange) }
                        .font(.footnote)
                    }
                    Text(verbatim: language.refreshTimes(callback: snapshot.lastCallback, attempt: snapshot.lastAttempt))
                        .font(.footnote)
                    LCDiagnosticDisclosure(details: snapshot.details)
                } else {
                    ProgressView()
                }
            }
            .textSelection(.enabled)
            .fixedSize(horizontal: false, vertical: true)
            .task(id: scenePhase) {
                guard scenePhase == .active else { return }
                let current = await LiveContainerAutoRefreshScheduler.scheduleSnapshot()
                if !Task.isCancelled { snapshot = current }
            }
        } label: {
            Label {
                Text(verbatim: language.scheduleDiagnosticsTitle)
            } icon: { Image(systemName: "clock.badge.checkmark") }
        }
    }
}

private struct LCAppExpiry {
    let name: String
    let date: Date

    static func earliest(in apps: [V3SideStoreApp]) -> Self? {
        apps.lazy.compactMap { app -> Self? in
            guard let date = LCAppValidity.expiration(of: app, stale: false) else { return nil }
            return Self(name: app.lcDisplayName, date: date)
        }.min { $0.date < $1.date }
    }
}

private struct LCExpiryHeadline: View {
    @Environment(\.locale) private var locale
    @EnvironmentObject private var status: V3SideStoreStatusStore
    let placeholder: String

    var body: some View {
        TimelineView(.everyMinute) { context in
            if !status.isStale, let expiry = LCAppExpiry.earliest(in: status.installedApps) {
                let language = V3AppLanguage.resolve(locale.identifier)
                let validity = LCAppValidity(expiration: expiry.date, now: max(context.date, Date()))
                VStack(alignment: .leading, spacing: 6) {
                    heading(validity)
                    Text(verbatim: validity.title(language))
                        .font(.system(.largeTitle, design: .rounded).bold().monospacedDigit())
                    let name = Text(verbatim: expiry.name).font(.headline)
                    let date = Text(verbatim: language.shortExpiry(LCAppValidity.dateText(expiry.date, language: language)))
                        .font(.subheadline).modifier(LCDetailText())
                    if #available(iOS 16, *) {
                        ViewThatFits(in: .horizontal) {
                            HStack(alignment: .firstTextBaseline, spacing: 12) {
                                name.fixedSize()
                                Spacer(minLength: 0)
                                date.fixedSize()
                            }
                            VStack(alignment: .leading, spacing: 3) { name; date }
                        }
                    } else {
                        VStack(alignment: .leading, spacing: 3) { name; date }
                    }
                }
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
            } else {
                VStack(alignment: .leading, spacing: 6) {
                    heading(.unknown)
                    Text(verbatim: V3AppLanguage.resolve(locale.identifier).ui(placeholder)).font(.title3.weight(.semibold))
                }
                .accessibilityElement(children: .combine)
            }
        }
    }

    private func heading(_ validity: LCAppValidity) -> some View {
        HStack(spacing: 6) {
            Image(systemName: validity.urgent ? "exclamationmark.triangle.fill" : "calendar.badge.clock")
                .foregroundColor(validity == .expired ? .red : (validity.urgent ? .orange : .secondary))
                .accessibilityHidden(true)
            Text(verbatim: V3AppLanguage.resolve(locale.identifier).nextExpiryTitle)
                .modifier(LCDetailText())
            Spacer(minLength: 0)
            Image(systemName: "chevron.forward").font(.caption.bold())
                .foregroundColor(.secondary).accessibilityHidden(true)
        }
        .font(.subheadline.weight(.medium))
    }
}

private struct V3HomeView: View {
    let showSources: Bool
    let openApps: (LCAppScope) -> Void
    @Environment(\.locale) private var dateLocale
    @Environment(\.dynamicTypeSize) private var typeSize
    @EnvironmentObject private var sharedModel: SharedModel
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @EnvironmentObject private var refresh: LCManualRefresh
    var activity = LCRefreshActivity()
    @AppStorage("liveContainerAutoRefreshEnabled", store: V3SharedRefreshStore.defaults) private var enabled = false
    @AppStorage("liveContainerAutoRefreshFrequency", store: V3SharedRefreshStore.defaults) private var frequency = "interval"
    @AppStorage("liveContainerAutoRefreshLastError", store: V3SharedRefreshStore.defaults) private var lastError = ""
    private let defaults = V3SharedRefreshStore.defaults
    private var refreshState: String { activity.health }
    private var refreshing: Bool { refresh.isBusy || activity.running }

    // LC_HOME_SETUP_AND_ACCOUNT_LINKS

    var body: some View {
        NavigationView {
            List {
                if let diagnosis = status.startupDiagnosis, status.error == nil {
                    V3StartupDiagnosisCard(diagnosis: diagnosis)
                }
                Section { overview }
                Section {
                    refreshLinks
                    if !refreshing && !refresh.isTerminal && !activity.uncertain && !status.refreshPrerequisite.blocksRefresh {
                        if !lastError.isEmpty {
                            Button { status.openRefresh(on: sharedModel, page: .history) } label: {
                                Label {
                                    Text(verbatim: LCProblemCardText.summary(lastError, language: .resolve(dateLocale.identifier)))
                                        .font(.footnote).fixedSize(horizontal: false, vertical: true)
                                } icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.orange) }
                                .foregroundColor(.primary)
                            }
                        } else if refreshState == "REFRESH_DEADLINE_MISSED" {
                            Button { status.openRefresh(on: sharedModel, page: .history) } label: {
                                Label {
                                    Text(verbatim: V3AppLanguage.resolve(dateLocale.identifier).ui("Refresh Deadline Missed"))
                                } icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.orange) }
                                .foregroundColor(.primary)
                            }
                        }
                    }
                }
                Section {
                    if !refreshing && !refresh.isTerminal && !activity.uncertain && !status.refreshPrerequisite.blocksRefresh,
                       let step = Self.completionInputs(status: status, defaults: defaults).outstanding().first {
                        setupButton(step)
                    }
                    if typeSize.isAccessibilitySize {
                        VStack { shortcuts }
                    } else {
                        HStack(alignment: .top, spacing: 0) { shortcuts }
                    }
                }
                Section {
                    if status.isStale && !refreshing && !status.loading {
                        Button { status.reload() } label: {
                            Label("Reconnect to SideStore", systemImage: "arrow.clockwise")
                        }
                    }
                    DisclosureGroup {
                        if let date = status.updatedAt {
                            let language = V3AppLanguage.resolve(dateLocale.identifier)
                            Text(verbatim: V3Localization.format("Status last updated %@",
                                V3Localization.date(date, date: .abbreviated, time: .shortened, language: language),
                                language: language))
                                .font(.caption).foregroundColor(.secondary)
                        }
                        accountLinks
                    } label: {
                        Label("Account and Signing", systemImage: "person.crop.circle")
                    }
                }
            }
            .listStyle(.insetGrouped)
            // Keep the link outside lazy rows so URLs also work when Home is scrolled.
            .background {
                NavigationLink(isActive: $status.refreshPresented) {
                    V3RefreshDetailView(status: status, initialRoute: status.refreshRoute)
                        .id(status.refreshRoute.id)
                } label: { EmptyView() }
                .hidden()
            }
            .navigationTitle(Text(verbatim: V3AppLanguage.resolve(dateLocale.identifier).ui("Home")))
            .toolbar {
                ToolbarItem(placement: .navigationBarTrailing) {
                    Button { status.reload() } label: {
                        if status.loading { ProgressView() }
                        else { Text("Reload Status") }
                    }
                    .accessibilityLabel(Text(LocalizedStringKey(status.loading ? "Reloading Status..." : "Reload Status")))
                    .accessibilityHint("Reloads the latest SideStore connection and account status. This does not refresh installed apps.")
                    .disabled(status.loading || refreshing)
                }
            }
            .refreshable {
                if !refreshing { _ = await status.reloadAndWait() }
            }
        }
        .navigationViewStyle(StackNavigationViewStyle())
    }

    private var overview: some View {
        VStack(alignment: .leading, spacing: 16) {
            Button { openApps(.sideloaded) } label: {
                LCExpiryHeadline(placeholder: expiryPlaceholder)
                    .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint(Text("Sideloaded"))
            V3RefreshAllButton()
                .buttonStyle(.borderless)
        }
        .padding(.vertical, 10)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("LC_HOME_REFRESH_OVERVIEW")
    }

    @ViewBuilder private var refreshLinks: some View {
        refreshLink("Schedule", icon: "clock", page: .schedule) {
            TimelineView(.everyMinute) { _ in Text(verbatim: scheduleSummary) }
        }
        refreshLink("History", icon: "clock.arrow.circlepath", page: .history) {
            LCLastVerifiedRefresh(date: defaults.object(forKey: "liveContainerAutoRefreshLastSuccessfulRefresh") as? Date)
        }
    }

    private func refreshLink<Detail: View>(_ title: String, icon: String, page: LCRefreshRoute.Page,
                                           @ViewBuilder detail: () -> Detail) -> some View {
        Button { status.openRefresh(on: sharedModel, page: page) } label: {
            HStack(spacing: 12) {
                Image(systemName: icon).foregroundColor(.accentColor)
                    .frame(width: 24).accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 3) {
                    V3LocalizedText(title).font(.body.weight(.medium))
                    detail().font(.footnote).modifier(LCDetailText())
                }
                .fixedSize(horizontal: false, vertical: true)
                Spacer(minLength: 0)
                Image(systemName: "chevron.forward").font(.caption.bold())
                    .foregroundColor(.secondary).accessibilityHidden(true)
            }
            .frame(minHeight: 44).contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
    }

    private var expiryPlaceholder: String {
        if status.loading { return "Loading apps..." }
        if !status.connected { return "Not Connected" }
        if status.isStale { return "Not available" }
        return status.installedApps.isEmpty ? "No sideloaded apps" : "Not available"
    }

    private var scheduleSummary: String {
        let language = V3AppLanguage.resolve(dateLocale.identifier)
        guard V3SharedRefreshStore.isAvailable else { return language.ui("Scheduled Refresh Unavailable") }
        guard enabled else { return language.ui("Scheduled refresh disabled") }
        if defaults.bool(forKey: "liveContainerAutoRefreshHostHandoff") ||
            refreshState == "HOST_REFRESH_AWAITING_RELAUNCH" { return language.ui("Host Refresh Awaiting Relaunch") }
        if defaults.string(forKey: "liveContainerAutoRefreshUncertainMutationRunID") != nil ||
            defaults.bool(forKey: "liveContainerAutoRefreshManualOnlyAfterUncertainty") {
            return language.ui("Automatic refresh needs checking")
        }
        let schedule = language.scheduleDescription(frequency,
            deadline: defaults.object(forKey: "liveContainerAutoRefreshTargetDeadline") as? Date)
        return language.ui("Automatic Refresh") + " · " + schedule
    }

    private func setupButton(_ step: V3SetupOutstandingItem) -> some View {
        Button {
            NSLog("[V3_SETUP] OPEN source=home")
            status.setupPresented = true
        } label: {
            HStack {
                Label {
                    VStack(alignment: .leading, spacing: 3) {
                        Text("Finish Setup").font(.headline)
                        if status.connected && !status.loading {
                            V3LocalizedText(step.title).font(.subheadline).foregroundColor(.secondary)
                        }
                    }
                    .fixedSize(horizontal: false, vertical: true)
                } icon: { Image(systemName: "checklist").foregroundColor(.accentColor) }
                Spacer()
                Image(systemName: "chevron.forward").font(.caption.bold()).foregroundColor(.secondary)
            }
            .frame(minHeight: 44)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }

    @ViewBuilder private var shortcuts: some View {
        shortcut("Guests", icon: "square.stack.3d.up.fill", count: sharedModel.apps.count) { openApps(.guests) }
        Divider()
        shortcut("Sideloaded", icon: "app.badge", count: status.isStale ? nil : status.installedAppCount) { openApps(.sideloaded) }
        if showSources {
            Divider()
            shortcut("Sources", icon: "books.vertical.fill", count: status.isStale ? nil : status.sources.count) { sharedModel.selectedTab = .sources }
        }
    }

    private func shortcut(_ title: String, icon: String, count: Int?, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            VStack(spacing: 3) {
                HStack(spacing: 6) {
                    if !typeSize.isAccessibilitySize {
                        Image(systemName: icon).font(.subheadline).accessibilityHidden(true)
                    }
                    if let count {
                        Text(verbatim: String(count)).font(.system(.title2, design: .rounded).bold())
                    } else {
                        Text(verbatim: "—").accessibilityLabel(Text("Unknown"))
                    }
                }
                .foregroundColor(.accentColor)
                V3LocalizedText(title).font(.caption).modifier(LCDetailText())
            }
            .multilineTextAlignment(.center)
            .fixedSize(horizontal: false, vertical: true)
            .frame(maxWidth: .infinity, minHeight: 48, alignment: .top)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
    }
}
