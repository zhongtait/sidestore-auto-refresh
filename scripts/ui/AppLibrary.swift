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

private enum LCAppValidity: Equatable {
    case inactive, unknown, expired, remaining(TimeInterval)

    init(_ app: V3SideStoreApp, now: Date, stale: Bool) {
        guard app.isActive else { self = .inactive; return }
        guard !stale, let date = app.expirationDate, date != .distantPast,
              date.timeIntervalSinceReferenceDate.isFinite else { self = .unknown; return }
        let seconds = date.timeIntervalSince(now)
        self = seconds > 0 ? .remaining(seconds) : .expired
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
            let formatter = DateComponentsFormatter()
            var calendar = Calendar(identifier: .gregorian)
            calendar.locale = Locale(identifier: language.rawValue)
            formatter.calendar = calendar
            formatter.unitsStyle = .short
            let unit: TimeInterval
            if seconds >= 86400 {
                formatter.allowedUnits = .day
                unit = 86400
            } else if seconds >= 3600 {
                formatter.allowedUnits = .hour
                unit = 3600
            } else {
                formatter.allowedUnits = .minute
                unit = 60
            }
            return formatter.string(from: ceil(seconds / unit) * unit)
                ?? V3Localization.string("Unknown", language: language)
        }
    }
}

struct V3InstalledAppsSection: View {
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @EnvironmentObject private var refresh: LCManualRefresh
    var activity = LCRefreshActivity()
    let apps: [V3SideStoreApp]
    let searching: Bool

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            V3RefreshAllButton(installedCount: apps.count)
            if status.isStale && !activity.running && !refresh.isBusy {
                if status.loading {
                    ProgressView("Loading apps...")
                } else {
                    Button { status.reload() } label: {
                        Label("Reconnect to SideStore", systemImage: "arrow.clockwise")
                    }
                }
            } else if apps.isEmpty && !searching {
                Text("No sideloaded apps").font(.subheadline).foregroundColor(.secondary)
            }
            TimelineView(.everyMinute) { context in
                // The first tick can be the start of this minute, before the snapshot.
                let now = max(context.date, Date())
                let progress = refresh.progressTitle(activity)
                LazyVStack(spacing: 10) {
                    ForEach(apps) { app in
                        LCSideloadedCard(app: app, validity: LCAppValidity(app, now: now, stale: status.isStale),
                            enabled: activity.canSelectApp && refresh.attempt.phase == .idle && status.canRefreshSelectedApp,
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
    let app: V3SideStoreApp
    let validity: LCAppValidity
    let enabled: Bool
    let progress: String?

    private var language: V3AppLanguage { .resolve(locale.identifier) }
    private var stacked: Bool { typeSize >= .xxLarge }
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
            let format = DateFormatter()
            format.locale = Locale(identifier: language.rawValue)
            let sameYear = Calendar.current.isDate(date, equalTo: Date(), toGranularity: .year)
            format.setLocalizedDateFormatFromTemplate(sameYear ? (validity.urgent ? "MMMdjm" : "MMMd") : "yMMMd")
            parts.append(language.shortExpiry(format.string(from: date)))
        }
        return parts.joined(separator: " \u{b7} ")
    }

    var body: some View {
        Group {
            if stacked {
                VStack(alignment: .leading, spacing: 8) { details; countdown }
            } else {
                HStack(spacing: 8) { details; countdown }
            }
        }
        .padding(.horizontal, 14).padding(.vertical, 13)
        .background(RoundedRectangle(cornerRadius: 21, style: .continuous)
            .fill(cardColor.opacity(validity.urgent ? 0.14 : 0.11)))
        .alert("Refresh All Apps", isPresented: $confirmAll) {
            Button("Refresh All") { requestRefresh(confirmed: true) }
            Button("Cancel", role: .cancel) {}
        } message: { Text(verbatim: language.hostRefreshScope) }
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
        .contextMenu { V3AppActions(app: app) }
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
            .frame(minWidth: 80, minHeight: 32)
            .foregroundColor(actionable ? .white : .primary)
            .background(Capsule().fill(actionable ? tint : cardColor.opacity(0.16)))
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
        switch LCAppRefreshTarget.resolve(app, in: status.installedApps, stale: status.isStale, confirmed: confirmed) {
        case .selected(let identifier): refresh.startSelected(identifier, status: status)
        case .confirmAll: confirmAll = true
        case .all: refresh.start(status: status, origin: "home")
        case nil: status.reload()
        }
    }
}
