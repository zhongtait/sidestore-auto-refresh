// LC_REFRESH_DASHBOARD_V6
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
    let app: V3SideStoreApp
    let date: Date
    var name: String { app.lcDisplayName }

    static func earliest(in apps: [V3SideStoreApp]) -> Self? {
        apps.lazy.compactMap { app -> Self? in
            guard let date = LCAppValidity.expiration(of: app, stale: false) else { return nil }
            return Self(app: app, date: date)
        }.min { $0.date < $1.date }
    }
}

private struct LCExpiryHeadline: View {
    @Environment(\.locale) private var locale
    @Environment(\.dynamicTypeSize) private var typeSize
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @ScaledMetric(relativeTo: .largeTitle) private var numeralSize: CGFloat = 48
    let placeholder: String

    var body: some View {
        TimelineView(.everyMinute) { context in
            let language = V3AppLanguage.resolve(locale.identifier)
            if !status.isStale, let expiry = LCAppExpiry.earliest(in: status.installedApps) {
                let validity = LCAppValidity(expiration: expiry.date, now: max(context.date, Date()))
                VStack(spacing: 8) {
                    HStack(spacing: 8) {
                        if !typeSize.isAccessibilitySize {
                            V3InstalledAppIcon(identifier: expiry.app.identifier, version: expiry.app.version, size: 30)
                        }
                        VStack(alignment: .leading, spacing: 2) {
                            if status.installedApps.count > 1 {
                                Text(verbatim: language.nextExpiryTitle).font(.footnote).modifier(LCDetailText())
                            }
                            Text(verbatim: expiry.name).font(.headline)
                        }
                        Image(systemName: "chevron.forward").font(.caption.bold())
                            .foregroundColor(.secondary).accessibilityHidden(true)
                    }
                    HStack(alignment: .firstTextBaseline, spacing: 8) {
                        if validity.urgent {
                            Image(systemName: "exclamationmark.triangle.fill").font(.title2)
                                .foregroundColor(validity == .expired ? .red : .orange)
                                .accessibilityHidden(true)
                        }
                        countdown(validity, language: language)
                    }
                    if let embedded = expiry.app.lcVerifiedProfileExpiry,
                       expiry.app.expirationDate != embedded {
                        Text(verbatim: language.verifiedProfileExpiry).font(.footnote).modifier(LCDetailText())
                    }
                    Text(verbatim: language.shortExpiry(LCAppValidity.dateText(expiry.date, language: language)))
                        .font(.subheadline).modifier(LCDetailText())
                    if let embedded = expiry.app.lcVerifiedProfileExpiry,
                       expiry.app.expirationDate != embedded {
                        Text(verbatim: language.installedPackageProfileExpiry(
                            LCAppValidity.dateText(expiry.app.expirationDate ?? embedded, language: language)))
                            .font(.caption).modifier(LCDetailText())
                    }
                }
                .multilineTextAlignment(.center)
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
            } else {
                VStack(spacing: 12) {
                    if status.loading {
                        ProgressView().accessibilityHidden(true)
                    } else {
                        Image(systemName: "app.dashed").font(.largeTitle).foregroundColor(.secondary)
                            .accessibilityHidden(true)
                    }
                    Text(verbatim: language.ui(placeholder)).font(.headline)
                }
                .multilineTextAlignment(.center)
                .padding(.vertical, 16)
                .accessibilityElement(children: .combine)
            }
        }
    }

    @ViewBuilder private func countdown(_ validity: LCAppValidity, language: V3AppLanguage) -> some View {
        let title = validity.title(language)
        let plain = Text(verbatim: title).font(.system(.title, design: .rounded).bold().monospacedDigit())
        if #available(iOS 16, *), !typeSize.isAccessibilitySize,
           case .remaining(let seconds) = validity, seconds >= 60 {
            ViewThatFits(in: .horizontal) {
                Text(emphasizingDigits(in: title)).font(.title3.weight(.medium)).fixedSize()
                plain
            }
        } else {
            plain
        }
    }

    // Preserve localized unit order, numeral shapes, spaces and direction marks.
    private func emphasizingDigits(in title: String) -> AttributedString {
        var text = AttributedString(title)
        let font = Font.system(size: numeralSize, weight: .semibold, design: .rounded).monospacedDigit()
        for index in text.characters.indices where text.characters[index].isNumber {
            text[index..<text.characters.index(after: index)].font = font
        }
        return text
    }
}

// A concise value in the list, with the complete date and context for VoiceOver.
private struct LCHomeValue {
    let text: String
    let spoken: String

    init(_ text: String, spoken: String? = nil) {
        self.text = text
        self.spoken = spoken ?? text
    }

    static func lastVerified(_ date: Date?, language: V3AppLanguage) -> Self {
        guard V3SharedRefreshStore.isAvailable else { return Self(V3Localization.string("Not available", language: language)) }
        guard let date, date > .distantPast, date < .distantFuture else {
            return Self(language.ui("Last verified refresh: none"))
        }
        return Self(language.recentVerification(language.homeDate(date)),
                    spoken: language.lastVerified(LCAppValidity.dateText(date, language: language)))
    }
}

// Measure both columns inside the space left by the list's indentation,
// icon and disclosure indicator. Never wrap a title to make room for a value.
struct LCAdaptivePair<Leading: View, Trailing: View>: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    var alignment: VerticalAlignment = .center
    @ViewBuilder var leading: () -> Leading
    @ViewBuilder var trailing: () -> Trailing

    var body: some View {
        Group {
            if #available(iOS 16, *), !typeSize.isAccessibilitySize {
                ViewThatFits(in: .horizontal) {
                    HStack(alignment: alignment, spacing: 12) {
                        leading().fixedSize()
                        trailing().fixedSize().frame(maxWidth: .infinity, alignment: .trailing)
                    }
                    stacked
                }
            } else {
                stacked
            }
        }
        .lineLimit(nil)
        .fixedSize(horizontal: false, vertical: true)
    }

    private var stacked: some View {
        VStack(alignment: .leading, spacing: 4) {
            leading()
            trailing()
        }
        .padding(.vertical, 4)
        .frame(maxWidth: .infinity, alignment: .leading)
    }
}

struct LCValueRow<Title: View, Value: View>: View {
    let title: Title
    let value: Value
    var minimumHeight: CGFloat

    init(_ title: Title, minimumHeight: CGFloat = 44, @ViewBuilder value: () -> Value) {
        self.title = title
        self.minimumHeight = minimumHeight
        self.value = value()
    }

    var body: some View {
        LCAdaptivePair(alignment: .firstTextBaseline) {
            title
        } trailing: {
            value.font(.subheadline).modifier(LCDetailText())
        }
        .multilineTextAlignment(.leading)
        .foregroundColor(.primary)
        .frame(maxWidth: .infinity, minHeight: minimumHeight, alignment: .leading)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

struct LCListRow: View {
    @Environment(\.dynamicTypeSize) private var typeSize
    let title: Text
    let icon: String
    var color: Color = .accentColor
    var value: String? = nil
    var spokenValue: String? = nil
    var showsChevron = false
    // Form adds its own vertical insets and maintains the full row hit area.
    var minimumHeight: CGFloat = 44

    var body: some View {
        HStack(spacing: 12) {
            if !typeSize.isAccessibilitySize {
                Image(systemName: icon).font(.body.weight(.medium))
                    .frame(width: 24).foregroundColor(color).accessibilityHidden(true)
            }
            if let value {
                LCValueRow(title, minimumHeight: minimumHeight) {
                    Text(verbatim: value).accessibilityLabel(Text(verbatim: spokenValue ?? value))
                }
            } else {
                title.frame(maxWidth: .infinity, alignment: .leading)
            }
            if showsChevron {
                Image(systemName: "chevron.forward").font(.caption.weight(.semibold))
                    .foregroundColor(.secondary).accessibilityHidden(true)
            }
        }
        .lineLimit(nil)
        .multilineTextAlignment(.leading)
        .foregroundColor(.primary)
        .frame(maxWidth: .infinity, minHeight: minimumHeight, alignment: .leading)
        .fixedSize(horizontal: false, vertical: true)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
    }
}

// Keep bars and presentation owners full width while forms remain easy to scan
// in an iPad window. Compact windows use all the available width.
struct LCReadableContent: ViewModifier {
    var maximumWidth: CGFloat = 760

    func body(content: Content) -> some View {
        content
            .frame(maxWidth: maximumWidth)
            .frame(maxWidth: .infinity)
            .background(Color(uiColor: .systemGroupedBackground))
    }
}

private struct V3HomeView: View {
    let showSources: Bool
    let openApps: (LCAppScope) -> Void
    @Environment(\.locale) private var dateLocale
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

    @Environment(\.dynamicTypeSize) private var homeTypeSize
    @State private var accountExpanded = false

    // LC_HOME_SETUP_AND_ACCOUNT_LINKS

    var body: some View {
        NavigationView {
            List {
                if let diagnosis = status.startupDiagnosis, status.error == nil {
                    V3StartupDiagnosisCard(diagnosis: diagnosis)
                }
                Section { overview }
                    .listRowBackground(Color.clear)
                    .listRowInsets(EdgeInsets(top: 4, leading: 0, bottom: 0, trailing: 0))
                    .listRowSeparator(.hidden)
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
                    shortcuts
                }
                Section {
                    if status.isStale && !refreshing && !status.loading {
                        Button { status.reload() } label: {
                            Label("Reconnect to SideStore", systemImage: "arrow.clockwise")
                        }
                    }
                    DisclosureGroup(isExpanded: $accountExpanded) {
                        // The native disclosure supplies the first indent. Align the
                        // child labels with the title, allowing large type the full row.
                        accountLinks.padding(.leading, homeTypeSize.isAccessibilitySize ? 0 : 16)
                    } label: {
                        LCListRow(title: Text("Account and Signing"), icon: "person.crop.circle")
                    }
                    .listRowInsets(rowInsets)
                } footer: {
                    if accountExpanded, let date = status.updatedAt {
                        let language = V3AppLanguage.resolve(dateLocale.identifier)
                        Text(verbatim: V3Localization.format("Status last updated %@",
                            language.homeDate(date), language: language))
                            .font(.footnote).fixedSize(horizontal: false, vertical: true)
                            .accessibilityLabel(Text(verbatim: V3Localization.format("Status last updated %@",
                                LCAppValidity.dateText(date, language: language), language: language)))
                    }
                }
            }
            .listStyle(.insetGrouped)
            .modifier(LCReadableContent())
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
        VStack(spacing: 20) {
            Button { openApps(.sideloaded) } label: {
                LCExpiryHeadline(placeholder: expiryPlaceholder)
                    .frame(maxWidth: .infinity, minHeight: 44)
                    .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityHint(Text("Sideloaded"))
            V3RefreshAllButton()
                .buttonStyle(.borderless)
                .frame(maxWidth: 420)
        }
        .padding(.vertical, 8)
        .accessibilityElement(children: .contain)
        .accessibilityIdentifier("LC_HOME_REFRESH_OVERVIEW")
    }

    @ViewBuilder private var refreshLinks: some View {
        refreshLink("Schedule", icon: "calendar", page: .schedule)
        refreshLink("History", icon: "clock.arrow.circlepath", page: .history)
    }

    private var rowInsets: EdgeInsets { EdgeInsets(top: 4, leading: 16, bottom: 4, trailing: 16) }

    private func refreshLink(_ title: String, icon: String, page: LCRefreshRoute.Page) -> some View {
        Button { status.openRefresh(on: sharedModel, page: page) } label: {
            TimelineView(.everyMinute) { _ in
                let language = V3AppLanguage.resolve(dateLocale.identifier)
                let value = page == .schedule ? scheduleSummary : LCHomeValue.lastVerified(
                    defaults.object(forKey: "liveContainerAutoRefreshLastSuccessfulRefresh") as? Date, language: language)
                LCListRow(title: Text(verbatim: language.ui(title)), icon: icon, value: value.text,
                          spokenValue: value.spoken, showsChevron: true)
            }
        }
        .buttonStyle(.plain)
        .listRowInsets(rowInsets)
    }

    private var expiryPlaceholder: String {
        if status.loading { return "Loading apps..." }
        if !status.connected { return "Not Connected" }
        if status.isStale { return "Not available" }
        return status.installedApps.isEmpty ? "No sideloaded apps" : "Not available"
    }

    private var scheduleSummary: LCHomeValue {
        let language = V3AppLanguage.resolve(dateLocale.identifier)
        guard V3SharedRefreshStore.isAvailable else { return LCHomeValue(language.ui("Scheduled Refresh Unavailable")) }
        guard enabled else { return LCHomeValue(language.ui("Scheduled refresh disabled")) }
        if defaults.bool(forKey: "liveContainerAutoRefreshHostHandoff") ||
            refreshState == "HOST_REFRESH_AWAITING_RELAUNCH" { return LCHomeValue(language.ui("Host Refresh Awaiting Relaunch")) }
        if defaults.string(forKey: "liveContainerAutoRefreshUncertainMutationRunID") != nil ||
            defaults.bool(forKey: "liveContainerAutoRefreshManualOnlyAfterUncertainty") {
            return LCHomeValue(language.ui("Automatic refresh needs checking"))
        }
        let deadline = defaults.object(forKey: "liveContainerAutoRefreshTargetDeadline") as? Date
        return LCHomeValue(language.scheduleDescription(frequency, deadline: deadline, compact: true),
            spoken: language.ui("Automatic Refresh") + " · " + language.scheduleDescription(frequency, deadline: deadline))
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
        shortcut("Sideloaded", icon: "app.badge", count: status.isStale ? nil : status.installedAppCount) { openApps(.sideloaded) }
        shortcut("Guests", icon: "square.stack.3d.up", count: sharedModel.apps.count) { openApps(.guests) }
        if showSources {
            shortcut("Sources", icon: "books.vertical", count: status.isStale ? nil : status.sources.count) { sharedModel.selectedTab = .sources }
        }
    }

    private func shortcut(_ title: String, icon: String, count: Int?, action: @escaping () -> Void) -> some View {
        Button(action: action) {
            let language = V3AppLanguage.resolve(dateLocale.identifier)
            LCListRow(title: Text(verbatim: language.ui(title)), icon: icon, value: count.map { String($0) } ?? "—",
                      spokenValue: count == nil ? language.ui("Unknown") : nil, showsChevron: true)
        }
        .buttonStyle(.plain)
        .listRowInsets(rowInsets)
    }
}
