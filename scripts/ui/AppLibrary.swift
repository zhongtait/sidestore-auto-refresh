// The list and Home shortcuts share one selection. Searching never changes refresh scope.
enum LCAppScope: Hashable {
    case all, sideloaded, guests

    static func matches(_ query: String, name: String, bundleID: String?) -> Bool {
        query.isEmpty || name.localizedCaseInsensitiveContains(query) ||
            bundleID?.localizedCaseInsensitiveContains(query) == true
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
                .font(.caption.weight(.semibold)).foregroundColor(.secondary)
                .padding(.horizontal, 7).padding(.vertical, 3)
                .background(Capsule().fill(Color.secondary.opacity(0.12)))
        }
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
                Text(verbatim: language.ui("Not available")).foregroundColor(.secondary)
            } else {
                let validity = LCAppValidity(expiration: expiration, now: max(tick.date, Date()))
                VStack(alignment: .leading, spacing: 3) {
                    if case .remaining = validity {
                        Text(verbatim: language.remainingTitle + " " + validity.title(language))
                            .foregroundColor(validity.urgent ? .orange : .primary)
                    } else {
                        Text(verbatim: validity.title(language)).foregroundColor(.red)
                    }
                    Text(verbatim: language.shortExpiry(LCAppValidity.dateText(expiration, language: language)))
                        .foregroundColor(.secondary)
                }
                .fixedSize(horizontal: false, vertical: true)
                .accessibilityElement(children: .combine)
            }
        }
    }
}

struct V3InstalledAppsSection: View {
    @Environment(\.locale) private var locale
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
                LazyVStack(spacing: 10) {
                    ForEach(apps) { app in
                        LCSideloadedCard(app: app, validity: LCAppValidity(app, now: now, stale: status.isStale),
                            enabled: !status.isStale && activity.canSelectApp &&
                                refresh.attempt.phase == .idle && status.canRefreshSelectedApp,
                            progress: progress)
                    }
                }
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
    private var stacked: Bool { typeSize >= .xLarge }
    private var tint: Color {
        switch validity {
        case .inactive, .unknown: return .gray
        case .expired: return Color(red: 0.78, green: 0.13, blue: 0.18)
        case .remaining:
            return validity.urgent ? Color(red: 0.73, green: 0.33, blue: 0) :
                Color(red: 0.07, green: 0.52, blue: 0.29)
        }
    }

    private var cardColor: Color {
        switch validity {
        case .expired: return .red
        case .unknown, .inactive: return .secondary
        case .remaining: return validity.urgent ? .orange : .blue
        }
    }

    private var subtitle: String {
        var parts = [String]()
        if !app.version.isEmpty {
            parts.append(app.version.hasPrefix("v") ? app.version : "v" + app.version)
        }
        if let date = app.expirationDate, validity != .unknown, validity != .inactive {
            parts.append(language.shortExpiry(LCAppValidity.dateText(date, language: language)))
        }
        return parts.joined(separator: " \u{b7} ")
    }

    var body: some View {
        Group {
            if #available(iOS 16, *), !stacked {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) {
                        details.frame(minWidth: 165, idealWidth: 185, maxWidth: .infinity, alignment: .leading)
                        countdown.fixedSize(horizontal: true, vertical: false)
                    }
                    verticalCard
                }
            } else {
                verticalCard
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 13)
        .background(RoundedRectangle(cornerRadius: 21, style: .continuous)
            .fill(cardColor.opacity(validity.urgent ? 0.14 : 0.11)))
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
        VStack(alignment: .leading, spacing: 8) { details; countdown }
    }

    private var details: some View {
        NavigationLink(destination: V3SideStoreAppDetail(identifier: app.identifier)) {
            HStack(spacing: 9) {
                V3InstalledAppIcon(identifier: app.identifier, version: app.version, size: 56)
                VStack(alignment: .leading, spacing: 5) {
                    if stacked {
                        name
                        if app.isHost { badge }
                    } else if #available(iOS 16, *), app.isHost {
                        ViewThatFits(in: .horizontal) {
                            HStack(spacing: 5) { name; badge }
                            VStack(alignment: .leading, spacing: 4) { name; badge }
                        }
                    } else {
                        HStack(spacing: 5) { name; if app.isHost { badge } }
                    }
                    Text(verbatim: subtitle).font(.caption).foregroundColor(.secondary)
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
            .contentShape(Rectangle())
        }
        .buttonStyle(.plain)
        .contextMenu { V3AppActions(app: app, openRefresh: { showRefresh = true }) }
    }

    private var name: some View {
        Text(verbatim: app.name).font(.headline).lineLimit(stacked ? nil : 2)
            .allowsTightening(true).minimumScaleFactor(stacked ? 1 : 0.85)
    }

    private var badge: some View {
        Text(verbatim: language.hostBadge).font(.caption2.weight(.semibold))
            .padding(.horizontal, 4).padding(.vertical, 2)
            .foregroundColor(.accentColor)
            .background(RoundedRectangle(cornerRadius: 5).fill(Color.accentColor.opacity(0.12)))
    }

    @ViewBuilder private var countdown: some View {
        let busy = app.isActive ? progress : nil
        let value = busy.map { V3Localization.string($0, language: language) } ?? validity.title(language)
        let actionable = enabled && app.isActive && busy == nil
        let label = VStack(spacing: 4) {
            if case .remaining = validity, busy == nil {
                Text(verbatim: language.remainingTitle).font(.caption2).foregroundColor(.secondary)
            }
            HStack(spacing: 4) {
                if busy != nil {
                    ProgressView().controlSize(.small)
                } else if actionable {
                    Image(systemName: "arrow.clockwise").font(.caption.bold())
                }
                Text(verbatim: value).font(.subheadline.bold())
                    .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, 10).padding(.vertical, 6)
            .frame(minWidth: 80, minHeight: 34)
            .foregroundColor(actionable ? .white : .primary)
            .background(RoundedRectangle(cornerRadius: 17, style: .continuous)
                .fill(actionable ? tint : cardColor.opacity(0.16)))
        }
        .frame(minHeight: 44).contentShape(Rectangle())
        if actionable {
            Button { requestRefresh(confirmed: false) } label: { label }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(verbatim: V3Localization.format("Refresh %@", app.name, language: language)))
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
