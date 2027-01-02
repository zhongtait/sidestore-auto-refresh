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

    var lcDisplayExpiry: Date? { lcVerifiedProfileExpiry ?? expirationDate }
}

// Show a renewed host profile after SideStore rebuilds its cached expiry from
// the install-time bundle profile. The override is scoped to one completed,
// verified run and the exact profile creation date saved by SideStore.
enum LCHostProfileExpiry {
    static func resolving(_ apps: [V3SideStoreApp], manifest: [String: Any]?,
                          ledger: [String: Any], activeRunID: String?,
                          hostHandoffPending: Bool, uncertainMutationRunID: String?,
                          identityStable: Bool, recoveryHold: Bool) -> [V3SideStoreApp] {
        guard identityStable, !recoveryHold, !hostHandoffPending,
              uncertainMutationRunID?.isEmpty != false,
              let manifest, let runID = manifest["run_id"] as? String,
              V3HomeRefreshVerificationPolicy.isVerified(manifest: manifest, ledger: ledger,
                  activeRunID: activeRunID, hostHandoffPending: hostHandoffPending,
                  uncertainMutationRunID: uncertainMutationRunID),
              manifest["host_handoff"] as? Bool != true,
              let record = ledger[runID] as? [String: Any],
              let baseline = record["host_embedded_expiration"] as? Date,
              valid(baseline),
              let results = manifest["results"] as? [[String: Any]] else { return apps }
        let hosts = apps.indices.filter {
            apps[$0].bundleID == V3HostProfileRenewalProof.originalHostID
        }
        guard hosts.count == 1, apps[hosts[0]].isHost, apps[hosts[0]].isActive else { return apps }
        let matchingResults = results.filter {
            $0["bundle_id"] as? String == V3HostProfileRenewalProof.originalHostID &&
                $0["success"] as? Bool == true
        }
        guard matchingResults.count == 1, let entry = matchingResults.first,
              V3RefreshEvidencePolicy.profileEvidence(for: entry, in: manifest)?.isRenewed == true,
              let issued = entry["refreshed_date"] as? Date, valid(issued),
              let expiry = entry["expiration_date"] as? Date, valid(expiry), expiry > issued,
              let manifestDate = manifest["date"] as? Date, valid(manifestDate),
              issued <= manifestDate, expiry > manifestDate else { return apps }
        var resolved = apps
        let index = hosts[0]
        guard resolved[index].expirationDate == baseline,
              resolved[index].refreshedDate == issued else { return apps }
        resolved[index].lcVerifiedProfileExpiry = expiry
        return resolved
    }

    private static func valid(_ date: Date) -> Bool {
        date.timeIntervalSinceReferenceDate.isFinite && date > .distantPast && date < .distantFuture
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
        guard !stale, app.isActive, let date = app.lcDisplayExpiry,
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

    func title(_ language: V3AppLanguage, compact: Bool = false) -> String {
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
                let text: String
                if days > 0 {
                    text = "\(days) 天" + (hours > 0 ? " \(hours) \(hour)" : "")
                } else if hours > 0 {
                    text = "\(hours) \(hour)" + (rest > 0 ? " \(rest) \(minute)" : "")
                } else {
                    text = "\(rest) \(minute)"
                }
                return compact ? text.replacingOccurrences(of: " ", with: "") : text
            }
            let formatter = DateComponentsFormatter()
            var calendar = Calendar(identifier: .gregorian)
            calendar.locale = Locale(identifier: language.rawValue)
            calendar.timeZone = TimeZone(secondsFromGMT: 0)!
            formatter.calendar = calendar
            formatter.unitsStyle = compact ? .abbreviated : .short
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
    var embeddedExpiry: Date? = nil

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
                    if let embeddedExpiry {
                        Text(verbatim: language.verifiedProfileExpiry)
                            .font(.subheadline.weight(.medium)).modifier(LCDetailText())
                        Text(verbatim: language.shortExpiry(LCAppValidity.dateText(expiration, language: language)))
                            .font(.subheadline).modifier(LCDetailText())
                        if embeddedExpiry != expiration {
                            Text(verbatim: language.installedPackageProfileExpiry(
                                LCAppValidity.dateText(embeddedExpiry, language: language)))
                                .font(.footnote).modifier(LCDetailText())
                        }
                    } else {
                        Text(verbatim: language.shortExpiry(LCAppValidity.dateText(expiration, language: language)))
                            .font(.subheadline).modifier(LCDetailText())
                    }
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
                LazyVGrid(columns: typeSize.isAccessibilitySize
                    ? [GridItem(.flexible(), alignment: .top)]
                    : [GridItem(.adaptive(minimum: 340), spacing: 12, alignment: .top)], spacing: 12) {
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
    @Environment(\.colorSchemeContrast) private var contrast
    @Environment(\.colorScheme) private var scheme
    @State private var confirmAll = false
    @State private var showRefresh = false
    let app: V3SideStoreApp
    let validity: LCAppValidity
    let enabled: Bool
    let progress: String?

    private var language: V3AppLanguage { .resolve(locale.identifier) }

    private var cardColor: Color {
        switch validity {
        case .expired: return .red
        case .unknown, .inactive: return .secondary
        case .remaining: return validity.urgent ? .orange : .blue
        }
    }

    // White type needs a darker fill than the system accent on a colored card.
    private var actionColor: Color {
        if contrast == .increased { return scheme == .dark ? .white : .black }
        switch validity {
        case .unknown, .inactive: return Color(white: 0.38)
        case .expired: return Color(red: 0.78, green: 0.13, blue: 0.18)
        case .remaining:
            return validity.urgent ? Color(red: 0.69, green: 0.30, blue: 0.01) :
                Color(red: 0.04, green: 0.47, blue: 0.27)
        }
    }

    private var actionText: Color {
        contrast == .increased && scheme == .dark ? .black : .white
    }

    private var version: String {
        app.version.isEmpty || app.version.hasPrefix("v") ? app.version : "v" + app.version
    }

    private var expiration: Date? {
        guard validity != .unknown, validity != .inactive else { return nil }
        return app.lcDisplayExpiry
    }

    var body: some View {
        Group {
            if #available(iOS 16, *), !typeSize.isAccessibilitySize {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 8) {
                        details
                        countdown(compact: false).fixedSize()
                    }
                    HStack(spacing: 6) {
                        details
                        countdown(compact: true).fixedSize()
                    }
                    verticalCard
                }
            } else {
                verticalCard
            }
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .padding(.horizontal, 10).padding(.vertical, 13)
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
        VStack(alignment: .leading, spacing: 8) {
            details
            countdown(compact: false).frame(maxWidth: .infinity)
        }
    }

    private var details: some View {
        NavigationLink(destination: V3SideStoreAppDetail(identifier: app.identifier)) {
            HStack(spacing: 8) {
                if !typeSize.isAccessibilitySize {
                    V3InstalledAppIcon(identifier: app.identifier, version: app.version, size: 44)
                }
                VStack(alignment: .leading, spacing: 3) {
                    Text(verbatim: app.lcDisplayName).font(.headline)
                    if app.isHost || !version.isEmpty {
                        HStack(spacing: 5) {
                            if app.isHost {
                                Text(verbatim: language.hostBadge).font(.caption.weight(.semibold))
                                    .padding(.horizontal, 5).padding(.vertical, 2)
                                    .background(RoundedRectangle(cornerRadius: 5).fill(Color.accentColor.opacity(0.12)))
                            }
                            if !version.isEmpty { Text(verbatim: version).font(.footnote).modifier(LCDetailText()) }
                        }
                    }
                    if let expiration {
                        if app.lcVerifiedProfileExpiry != nil {
                            Text(verbatim: language.verifiedProfileExpiry).font(.caption).modifier(LCDetailText())
                        }
                        Text(verbatim: V3Localization.date(expiration, date: .numeric, time: .shortened, language: language))
                            .font(.footnote).modifier(LCDetailText())
                            .accessibilityLabel(Text(verbatim: language.shortExpiry(LCAppValidity.dateText(expiration, language: language))))
                    }
                }
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
            }
            .frame(maxWidth: .infinity, minHeight: 44, alignment: .leading)
            .contentShape(Rectangle())
            .accessibilityElement(children: .combine)
        }
        .buttonStyle(.plain)
        .contextMenu { V3AppActions(app: app, openRefresh: { showRefresh = true }) }
    }

    @ViewBuilder private func countdown(compact: Bool) -> some View {
        let busy = app.isActive ? progress : nil
        let fullValue = busy.map { V3Localization.string($0, language: language) } ?? validity.title(language)
        let value = compact && busy == nil ? validity.title(language, compact: true) : fullValue
        let actionable = enabled && app.isActive && busy == nil
        let label = VStack(spacing: 4) {
            if case .remaining = validity, busy == nil {
                Text(verbatim: language.remainingTitle).font(.caption).modifier(LCDetailText())
            }
            HStack(spacing: 4) {
                if busy != nil {
                    ProgressView().controlSize(.small)
                } else if actionable {
                    Image(systemName: "arrow.clockwise").font(.caption.bold()).accessibilityHidden(true)
                }
                Text(verbatim: value).font((compact ? Font.footnote : Font.subheadline).weight(.semibold).monospacedDigit())
                    .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
            }
            .padding(.horizontal, compact ? 6 : 10).padding(.vertical, 6)
            .frame(minWidth: compact ? 70 : 80, minHeight: 34)
            .foregroundColor(actionable ? actionText : .primary)
            .background(RoundedRectangle(cornerRadius: 17, style: .continuous)
                .fill(actionable ? actionColor : cardColor.opacity(0.16)))
        }
        .frame(minWidth: 44, minHeight: 44)
        .contentShape(Rectangle())
        if actionable {
            Button { requestRefresh(confirmed: false) } label: { label }
                .buttonStyle(.plain)
                .accessibilityLabel(Text(verbatim: app.isHost ? language.ui("Refresh All") :
                    V3Localization.format("Refresh %@", app.lcDisplayName, language: language)))
                .accessibilityValue(Text(verbatim: fullValue))
        } else {
            label.accessibilityElement(children: .combine)
                .accessibilityLabel(Text(verbatim: fullValue))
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
