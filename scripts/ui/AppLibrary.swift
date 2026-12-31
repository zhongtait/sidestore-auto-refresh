// The list and Home shortcuts share one selection. Searching never changes refresh scope.
enum LCAppScope: Hashable {
    case all, sideloaded, guests

    static func matches(_ query: String, name: String, bundleID: String?) -> Bool {
        query.isEmpty || name.localizedCaseInsensitiveContains(query) ||
            bundleID?.localizedCaseInsensitiveContains(query) == true
    }
}

extension V3SideStoreApp {
    // The presented name may be empty even when the installed app has an ID.
    // Keep this fallback out of the service request and diagnostic payload.
    var lcDisplayName: String {
        let trimmed = name.trimmingCharacters(in: .whitespacesAndNewlines)
        return trimmed.isEmpty ? bundleID : trimmed
    }
}

// Small dates and status labels need more contrast than secondary gray on a
// light grouped surface. Use the system foreground at full strength on request.
struct LCDetailText: ViewModifier {
    @Environment(\.colorSchemeContrast) private var contrast

    func body(content: Content) -> some View {
        content.foregroundColor(.primary.opacity(contrast == .increased ? 1 : 0.8))
    }
}

enum LCAppRefreshTarget: Equatable {
    case selected(String), confirmAll, all

    static func resolve(_ app: V3SideStoreApp, in apps: [V3SideStoreApp], stale: Bool,
                        confirmed: Bool) -> Self? {
        guard !app.identifier.isEmpty, let current = apps.first(where: { $0.id == app.id }),
              current.bundleID == app.bundleID, current.isHost == app.isHost, current.isActive else { return nil }
        guard current.isHost else { return .selected(current.identifier) }
        if !confirmed && (stale || apps.contains { $0.isActive && !$0.isHost }) { return .confirmAll }
        return .all
    }
}

struct LCAppSectionTitle: View {
    let title: String
    let count: Int

    var body: some View {
        HStack(spacing: 8) {
            V3LocalizedText(title).font(.title3.bold())
                .fixedSize(horizontal: false, vertical: true)
            Text(verbatim: String(count))
                .font(.headline.monospacedDigit()).modifier(LCDetailText()).fixedSize()
        }
        .frame(minHeight: 44)
        .contentShape(Rectangle())
        .accessibilityElement(children: .combine)
        .accessibilityAddTraits(.isHeader)
    }
}

enum LCAppValidity: Equatable {
    case inactive, unknown, expired, remaining(TimeInterval)

    static func expiration(of app: V3SideStoreApp, stale: Bool) -> Date? {
        guard !stale, app.isActive, let date = app.expirationDate,
              date.timeIntervalSinceReferenceDate.isFinite, date > .distantPast, date < .distantFuture else { return nil }
        return date
    }

    init(_ app: V3SideStoreApp, now: Date, stale: Bool) {
        guard app.isActive else { self = .inactive; return }
        guard let date = Self.expiration(of: app, stale: stale) else { self = .unknown; return }
        self.init(expiration: date, now: now)
    }

    init(expiration: Date, now: Date) {
        // App IDs can supply a date without going through expiration(of:stale:).
        guard expiration > .distantPast, expiration < .distantFuture else { self = .unknown; return }
        let seconds = expiration.timeIntervalSince(now)
        self = seconds > 0 ? .remaining(seconds) : .expired
    }

    static func dateText(_ date: Date, language: V3AppLanguage) -> String {
        V3Localization.date(date, date: .abbreviated, time: .shortened, language: language)
    }

    var urgent: Bool {
        if case .remaining(let seconds) = self { return seconds <= 48 * 3600 }
        return self == .expired
    }

    func title(_ language: V3AppLanguage) -> String {
        switch self {
        case .inactive: return V3Localization.string("Inactive", language: language)
        case .unknown: return V3Localization.string("Unknown", language: language)
        case .expired: return V3Localization.string("Expired", language: language)
        case .remaining(let seconds):
            // Show completed units only. Even 24 h + 1 s must not look like two days.
            if seconds < 60 {
                switch language {
                case .simplifiedChinese: return "不足 1 分钟"
                case .traditionalChinese: return "不到 1 分鐘"
                case .english: return "< 1 min"
                case .hebrew: return "פחות מדקה"
                case .russian: return "Меньше минуты"
                }
            }
            let minutes = Int(seconds / 60)
            if language == .simplifiedChinese || language == .traditionalChinese {
                let hour = language == .simplifiedChinese ? "小时" : "小時"
                let minute = language == .simplifiedChinese ? "分钟" : "分鐘"
                let days = minutes / 1440, hours = minutes / 60 % 24, rest = minutes % 60
                if days > 0 {
                    return "\(days) 天" + (hours > 0 ? " \(hours) \(hour)" : "")
                }
                if hours > 0 {
                    return "\(hours) \(hour)" + (rest > 0 ? " \(rest) \(minute)" : "")
                }
                return "\(rest) \(minute)"
            }
            let formatter = DateComponentsFormatter()
            var calendar = Calendar(identifier: .gregorian)
            calendar.locale = Locale(identifier: language.rawValue)
            calendar.timeZone = TimeZone(secondsFromGMT: 0)!
            formatter.calendar = calendar
            formatter.unitsStyle = .short
            formatter.zeroFormattingBehavior = .dropAll
            formatter.allowedUnits = minutes >= 1440 ? [.day, .hour] : [.hour, .minute]
            let wholeMinutes = minutes >= 1440 ? (minutes / 60) * 60 : minutes
            return formatter.string(from: TimeInterval(wholeMinutes * 60))
                ?? V3Localization.string("Unknown", language: language)
        }
    }
}

// Used by both app details and the single-app refresh confirmation.
struct LCAppExpiryInfo: View {
    @EnvironmentObject private var status: V3SideStoreStatusStore
    let expiration: Date
    let language: V3AppLanguage

    var body: some View {
        TimelineView(.everyMinute) { tick in
            if status.isStale {
                Text(verbatim: language.ui("Not available")).modifier(LCDetailText())
            } else {
                let validity = LCAppValidity(expiration: expiration, now: max(tick.date, Date()))
                VStack(alignment: .leading, spacing: 3) {
                    HStack(alignment: .firstTextBaseline, spacing: 5) {
                        if validity.urgent {
                            Image(systemName: "exclamationmark.triangle.fill")
                                .foregroundColor(validity == .expired ? .red : .orange)
                                .accessibilityHidden(true)
                        }
                        if case .remaining = validity {
                            Text(verbatim: language.remainingTitle + " " + validity.title(language))
                        } else {
                            Text(verbatim: validity.title(language))
                        }
                    }
                    .foregroundColor(.primary).font(.body.weight(.medium).monospacedDigit())
                    Text(verbatim: language.shortExpiry(LCAppValidity.dateText(expiration, language: language)))
                        .font(.subheadline).modifier(LCDetailText())
                }
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
            }
        }
    }
}

struct V3InstalledAppsSection: View {
    @Environment(\.locale) private var locale
    @Environment(\.dynamicTypeSize) private var typeSize
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @EnvironmentObject private var refresh: LCManualRefresh
    var activity = LCRefreshActivity()
    let apps: [V3SideStoreApp]
    let searching: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            V3RefreshAllButton(installedCount: apps.count)
            TimelineView(.everyMinute) { context in
                if status.isStale && !activity.running && !refresh.isBusy {
                    if status.loading {
                        ProgressView("Loading apps...")
                    } else {
                        Button { status.reload() } label: {
                            Label("Reconnect to SideStore", systemImage: "arrow.clockwise")
                        }
                    }
                } else if apps.isEmpty && !searching {
                    Text(verbatim: V3AppLanguage.resolve(locale.identifier).ui("No sideloaded apps"))
                        .font(.subheadline).foregroundColor(.secondary)
                }
                // The first tick can be the start of this minute, before the snapshot.
                let now = max(context.date, Date())
                let progress = refresh.progressTitle(activity)
                LazyVStack(spacing: 0) {
                    ForEach(apps) { app in
                        LCSideloadedCard(app: app, validity: LCAppValidity(app, now: now, stale: status.isStale),
                            enabled: !status.isStale && activity.canSelectApp &&
                                refresh.attempt.phase == .idle && status.canRefreshSelectedApp,
                            progress: progress)
                        if app.id != apps.last?.id {
                            Divider().padding(.leading, typeSize.isAccessibilitySize ? 16 : 76)
                        }
                    }
                }
                .background(RoundedRectangle(cornerRadius: 20, style: .continuous)
                    .fill(Color(uiColor: .secondarySystemBackground)))
            }
        }
        .padding(.horizontal)
    }
}

private struct LCSideloadedCard: View {
    @Environment(\.locale) private var locale
    @Environment(\.dynamicTypeSize) private var typeSize
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @EnvironmentObject private var refresh: LCManualRefresh
    @State private var confirmAll = false
    @State private var showRefresh = false
    let app: V3SideStoreApp
    let validity: LCAppValidity
    let enabled: Bool
    let progress: String?

    private var language: V3AppLanguage { .resolve(locale.identifier) }
    private var subtitle: String {
        let version = app.version.isEmpty || app.version.hasPrefix("v") ? app.version : "v" + app.version
        return [app.isHost ? language.hostBadge : "", version].filter { !$0.isEmpty }.joined(separator: " · ")
    }

    var body: some View {
        Group {
            if #available(iOS 16, *), !typeSize.isAccessibilitySize {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 12) {
                        details
                        countdown.fixedSize()
                    }
                    verticalCard
                }
            } else {
                verticalCard
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.vertical, 12).padding(.horizontal, 16)
        .background {
            NavigationLink(isActive: $showRefresh) {
                V3RefreshDetailView(status: status, initialRoute: LCRefreshRoute(app: app.isHost ? nil : app))
            } label: { EmptyView() }
            .hidden()
        }
        .alert("Refresh All Apps", isPresented: $confirmAll) {
            Button("Refresh All") { requestRefresh(confirmed: true) }
            Button("Cancel", role: .cancel) {}
        } message: { Text(verbatim: language.hostRefreshScope) }
    }

    private var verticalCard: some View {
        VStack(alignment: .leading, spacing: 4) {
            details
            countdown.frame(maxWidth: .infinity, alignment: typeSize.isAccessibilitySize ? .leading : .trailing)
        }
    }

    private var details: some View {
        NavigationLink(destination: V3SideStoreAppDetail(identifier: app.identifier)) {
            HStack(spacing: 12) {
                if !typeSize.isAccessibilitySize {
                    V3InstalledAppIcon(identifier: app.identifier, version: app.version, size: 48)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text(verbatim: app.lcDisplayName).font(.headline)
                    if !subtitle.isEmpty {
                        Text(verbatim: subtitle).font(.footnote).modifier(LCDetailText())
                    }
                }
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
            .accessibilityValue(Text(verbatim: spokenExpiration))
        }
        .buttonStyle(.plain)
        .contextMenu { V3AppActions(app: app, openRefresh: { showRefresh = true }) }
    }

    // The exact date is also shown in the app detail screen. Don't read a
    // stale timestamp when the visible countdown says the date is unknown.
    private var spokenExpiration: String {
        guard let date = app.expirationDate, validity != .unknown, validity != .inactive else { return "" }
        return language.shortExpiry(LCAppValidity.dateText(date, language: language))
    }

    @ViewBuilder private var countdown: some View {
        let busy = app.isActive ? progress : nil
        let value = busy.map { V3Localization.string($0, language: language) } ?? validity.title(language)
        let actionable = enabled && app.isActive && busy == nil
        let label = HStack(spacing: 8) {
            if busy != nil {
                ProgressView().controlSize(.small)
            } else if validity.urgent {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundColor(validity == .expired ? .red : .orange)
                    .accessibilityHidden(true)
            }
            Text(verbatim: value).font(.subheadline.weight(.medium).monospacedDigit())
                .foregroundColor(.primary).multilineTextAlignment(.leading)
                .fixedSize(horizontal: false, vertical: true)
            if actionable {
                Image(systemName: "arrow.clockwise").font(.body.weight(.semibold))
                    .foregroundColor(.blue)
                    .frame(minWidth: 32, minHeight: 32)
                    .background(Circle().fill(Color.blue.opacity(0.09)))
                    .accessibilityHidden(true)
            }
        }
        .frame(minWidth: 44, minHeight: 44)
        .contentShape(Rectangle())
        if actionable {
            Button { requestRefresh(confirmed: false) } label: { label }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(verbatim: app.isHost ? language.ui("Refresh All") :
                    V3Localization.format("Refresh %@", app.lcDisplayName, language: language)))
                .accessibilityValue(Text(verbatim: value))
        } else {
            label.accessibilityElement(children: .combine)
        }
    }

    private func requestRefresh(confirmed: Bool) {
        guard enabled else { return }
        guard !status.isStale else { status.reload(); return }
        switch LCAppRefreshTarget.resolve(app, in: status.installedApps, stale: status.isStale, confirmed: confirmed) {
        case .selected(let identifier): refresh.startSelected(identifier, status: status)
        case .confirmAll: confirmAll = true
        case .all: refresh.start(status: status, origin: "home")
        case nil: status.reload()
        }
    }
}
