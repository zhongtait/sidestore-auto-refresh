// Navigation is transient. All refresh attempts still belong to the shared presenter.
struct LCRefreshRoute {
    enum Page: Hashable { case schedule, history }
    let id = UUID()
    var page: Page = .schedule
    var app: V3SideStoreApp? = nil

    static func choices(in apps: [V3SideStoreApp]) -> [V3SideStoreApp] {
        apps.filter { $0.isActive && !$0.isHost && !$0.identifier.isEmpty }
    }

    // The service may replace its snapshot between opening the page and tapping.
    // Never turn a vanished selection into a batch request.
    func selectedApp(in apps: [V3SideStoreApp]) -> V3SideStoreApp? {
        guard let app, !app.isHost, !app.identifier.isEmpty,
              let current = apps.first(where: { $0.identifier == app.identifier }),
              !current.isHost, current.bundleID == app.bundleID else { return nil }
        return current
    }
}

private struct LCRefreshAppMenu: View {
    @Environment(\.locale) private var locale
    @ObservedObject var status: V3SideStoreStatusStore
    @Binding var selection: V3SideStoreApp?

    var body: some View {
        if status.isStale {
            Button("Reload Status") { status.reload() }.disabled(status.loading)
        } else {
            let apps = LCRefreshRoute.choices(in: status.installedApps)
            if !apps.isEmpty {
                Menu {
                    ForEach(apps) { app in
                        Button { selection = app } label: {
                            Text(verbatim: app.lcDisplayName)
                            if app.lcDisplayName != app.bundleID { Text(verbatim: app.bundleID) }
                        }
                    }
                } label: {
                    Label {
                        Text(verbatim: V3AppLanguage.resolve(locale.identifier).chooseRefreshApp)
                    } icon: { Image(systemName: "app.badge") }
                }
                .disabled(status.loading)
                .accessibilityIdentifier("LC_REFRESH_CHOOSE_APP")
            }
        }
    }
}

// A generic completion or a handoff is never proof of renewal.
private enum LCRefreshResultStyle {
    case verified, failure, attention, event

    init(_ result: String?, skipped: Int = 0) {
        switch result {
        case "verified", "renewed", "profileOnlyRenewed", "hostProfileAdvanced":
            self = skipped > 0 ? .attention : .verified
        case "failed", "failure", "host_refresh_failed", "guest_signature_invalid",
             "configuration_failed", "expired", "bgprocessing_submit_failed", "bgapprefresh_submit_failed":
            self = .failure
        case "acknowledgedUnverified", "verificationFailed", "unconfirmed", "mutationUnconfirmed",
             "installedUnchanged", "missed_window", "host_baseline_unavailable", "host_unverified",
             "host_verified_batch_unconfirmed", "host_handoff_awaiting_relaunch", "interrupted",
             "registration_limited": self = .attention
        default: self = .event
        }
    }

    var icon: String {
        switch self {
        case .verified: return "checkmark.seal.fill"
        case .failure: return "xmark.circle.fill"
        case .attention: return "exclamationmark.triangle.fill"
        case .event: return "clock.fill"
        }
    }

    var color: Color {
        switch self {
        case .verified: return .green
        case .failure: return .red
        case .attention: return .orange
        case .event: return .secondary
        }
    }
}

private struct LCRefreshResultIcon: View {
    let result: String?
    var skipped = 0
    var body: some View {
        let style = LCRefreshResultStyle(result, skipped: skipped)
        Image(systemName: style.icon)
            .font(.title3)
            .foregroundColor(style.color)
            .accessibilityHidden(true)
    }
}

private extension LCEmbeddedSideStoreRefreshView {
    @ViewBuilder func historyActions<Content: View>(@ViewBuilder content: () -> Content) -> some View {
        Group {
            if #available(iOS 16, *), !typeSize.isAccessibilitySize {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 16, content: content)
                    VStack(alignment: .leading, spacing: 4, content: content)
                }
            } else {
                VStack(alignment: .leading, spacing: 4, content: content)
            }
        }
        .buttonStyle(.borderless)
        .fixedSize(horizontal: false, vertical: true)
    }

    @ViewBuilder var pagePicker: some View {
        let picker = Picker("Refresh, Schedule and History", selection: $route.page) {
            Text("Schedule").tag(LCRefreshRoute.Page.schedule)
            Text("History").tag(LCRefreshRoute.Page.history)
        }
        .labelsHidden()
        .accessibilityIdentifier("LC_REFRESH_PAGES")
        if typeSize >= .xxLarge {
            picker.pickerStyle(.menu).frame(minHeight: 44)
        } else {
            picker.pickerStyle(.segmented)
                .listRowInsets(EdgeInsets())
                .listRowBackground(Color.clear)
        }
    }

    @ViewBuilder var lastResult: some View {
        if !activity.running && !sharedStoreUnavailable && route.app == nil,
           let result = defaults.string(forKey: "liveContainerAutoRefreshLastResult") {
            // Clearing history never clears the separate last-result snapshot.
            let date = defaults.object(forKey: "liveContainerAutoRefreshLastDate") as? Date
            let skipped = LCProblemCardText.lastSkippedCount(result: result, date: date, entry: history.first?.values)
            HStack(spacing: 12) {
                LCRefreshResultIcon(result: result, skipped: skipped)
                VStack(alignment: .leading, spacing: 3) {
                    Text(verbatim: language.ui("Last result")).font(.caption).modifier(LCDetailText())
                    Text(verbatim: skipped > 0 ? language.skippedRefresh(skipped) :
                        language.ui(LiveContainerRefreshHistoryPresentation.resultKey(result))).font(.headline)
                    if let date {
                        let time = V3Localization.date(date, date: .abbreviated, time: .shortened, language: language)
                        Text(verbatim: result == "missed_window" ? language.deadlineChecked(time) : time)
                            .font(.subheadline).modifier(LCDetailText())
                    }
                }
                .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.vertical, 4)
            .accessibilityElement(children: .combine)
        }
    }

    @ViewBuilder var refreshAction: some View {
        if let status = v3Status {
            V3RefreshAllButton(origin: "refreshManager", route: route)
                .environmentObject(status)
                .environmentObject(status.manualRefresh)
            if route.app == nil && activity.canSelectApp {
                LCRefreshAppMenu(status: status, selection: $route.app)
            }
        } else if route.app == nil {
            // Programmatic links can be evaluated outside the unified environment.
            Button(action: notifyManualRefresh) {
                Label(LocalizedStringKey(activity.running ? "Refresh In Progress" : "Refresh All"),
                      systemImage: "arrow.clockwise")
            }
            .disabled(manualRefreshBlocked)
        } else {
            Text("Not Connected").foregroundColor(.secondary)
        }
        if route.app != nil {
            Button { route.app = nil } label: {
                Text(verbatim: language.ui("Clear Selection"))
            }
        }
    }

    var language: V3AppLanguage { .resolve(dateLocale.identifier) }

    // LC_SCHEDULE_SECTIONS
}
