struct LCRefreshActivity: DynamicProperty {
    @AppStorage("liveContainerAutoRefreshActiveRunID", store: V3SharedRefreshStore.defaults) var activeRun = ""
    @AppStorage("liveContainerAutoRefreshHealthState", store: V3SharedRefreshStore.defaults) var health = "UNKNOWN"
    @AppStorage("liveContainerAutoRefreshUncertainMutationRunID", store: V3SharedRefreshStore.defaults) var uncertainRun = ""

    var running: Bool { Self.running(activeRun, health) }
    var uncertain: Bool { !uncertainRun.isEmpty }
    var canSelectApp: Bool { !running && !uncertain }

    static func running(_ runID: String, _ health: String) -> Bool {
        !runID.isEmpty || health == "REFRESH_IN_PROGRESS"
    }
}

extension V3SideStoreStatusStore {
    var refreshPrerequisite: V3RefreshPrerequisite {
        V3RefreshPrerequisite.evaluate(statusConnected: connected, pairingStatus: pairing)
    }

    private var refreshAvailable: Bool {
        !loading && presentation == nil && !installAttempt.hasActiveAttempt &&
            unresolvedOperationRecovery == nil && unresolvedRefreshRecoveryRunID == nil &&
            !unresolvedRecoveryJournalUnreadable && unresolvedDirectRecovery == nil
    }

    var canRefreshAll: Bool { refreshAvailable && !refreshPrerequisite.blocksRefresh }
    var canRefreshSelectedApp: Bool { refreshAvailable && !refreshPrerequisite.blocksTargetedRefresh }
}

enum LCSelectedRefresh {
    // The wire command is "refreshApp"; only the profile policy calls it "refresh".
    static func profileOperation(_ command: String, reply: [String: Any]) -> String {
        guard command == "refreshApp" else { return command }
        // Legacy completions without evidence need a status check, not a service restart.
        if reply["state"] as? String == "completed", reply["verification"] == nil { return command }
        return "refresh"
    }

    static func outcome(_ reply: [String: Any], settled: Bool?, uncertain: Bool) -> V3RefreshRenewalOutcome {
        guard settled == true, !uncertain, reply["state"] as? String == "completed" else { return .unconfirmed }
        return V3DirectProfileVerificationPolicy.outcome(reply, operation: "refresh") ?? .unconfirmed
    }
}

// A single presenter survives filtering, detail navigation and tab changes.
// Only the scheduler and the existing operation sheet dispatch refresh work.
@MainActor
final class LCManualRefresh: ObservableObject {
    @Published private(set) var attempt = V3RefreshAllAttemptState()
    @Published private(set) var message = ""
    @Published private(set) var diagnostics = ""
    @Published private(set) var terminalFailure: V3OperationFailureDetails?
    @Published private(set) var skipped = 0
    private var monitor: Task<Void, Never>?
    private let defaults = V3SharedRefreshStore.defaults
    private var health: String { defaults.string(forKey: "liveContainerAutoRefreshHealthState") ?? "UNKNOWN" }
    private var activeRun: String { defaults.string(forKey: "liveContainerAutoRefreshActiveRunID") ?? "" }
    private var requestID: String { attempt.requestID }
    private var runID: String { attempt.runID }
    private var phase: String { attempt.phase.rawValue }
    var isTerminal: Bool { attempt.isTerminal }
    var isBusy: Bool { attempt.phase != .idle && !isTerminal }
    var canRetry: Bool {
        guard attempt.phase == .failed else { return false }
        // A missing start record is different from a started run without a verified result.
        guard let terminalFailure else { return runID.isEmpty }
        return [.allowed, .unknown].contains(terminalFailure.retryDisposition)
    }
    private var available: Bool {
        attempt.phase == .idle && !LCRefreshActivity.running(activeRun, health) &&
            defaults.string(forKey: "liveContainerAutoRefreshUncertainMutationRunID") == nil
    }

    func progressTitle(_ activity: LCRefreshActivity) -> String? {
        guard isBusy || activity.running else { return nil }
        if attempt.phase == .starting { return "Starting Refresh..." }
        let id = activity.activeRun.isEmpty ? runID : activity.activeRun
        let record = defaults.dictionary(forKey: "liveContainerAutoRefreshRunLedger")?[id] as? [String: Any]
        if attempt.phase == .verifying || record?["state"] as? String == "verifying" { return "Verifying..." }
        if record?["network_preflight"] as? String == "pending" { return "Checking..." }
        return "Refreshing..."
    }

    func startSelected(_ identifier: String, status: V3SideStoreStatusStore) {
        // Re-resolve against the current snapshot. A missing or changed selection
        // must never fall through to Refresh All.
        guard available, status.canRefreshSelectedApp, !identifier.isEmpty,
              let app = status.installedApps.first(where: { $0.identifier == identifier }),
              app.isActive, !app.isHost else { return }
        status.perform("refreshApp", target: identifier, title: "Refresh " + app.name)
    }

    func start(status: V3SideStoreStatusStore, origin: String) {
        guard available, status.canRefreshAll else { return }
        // LC_BEGIN_REQUEST
    }

    private func verified(skipping count: Int) {
        skipped = count
        guard count == 0 else { return }
        let expected = requestID
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            guard let self, self.requestID == expected, self.attempt.phase == .completed else { return }
            self.acknowledge()
        }
    }

    // LC_CORRELATED_MONITOR
}

struct V3RefreshAllButton: View {
    @Environment(\.locale) private var locale
    @Environment(\.dynamicTypeSize) private var typeSize
    @EnvironmentObject private var status: V3SideStoreStatusStore
    @EnvironmentObject private var refresh: LCManualRefresh
    var activity = LCRefreshActivity()
    @State private var uncertaintyTicket: V3RefreshUncertaintyTicket?
    @State private var showUncertaintyAcknowledgment = false
    @State private var uncertaintyNotice = ""
    var installedCount: Int? = nil
    var origin = "home"
    var route: LCRefreshRoute? = nil

    private var language: V3AppLanguage { .resolve(locale.identifier) }
    private var busy: Bool { refresh.isBusy || activity.running }
    private var progress: String? { refresh.progressTitle(activity) }
    private var canStart: Bool {
        route?.app == nil && !busy && (!refresh.isTerminal || activity.uncertain) && status.canRefreshAll
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let route, let selection = route.app {
                selectedAction(route, selection: selection)
            } else if let installedCount {
                if typeSize.isAccessibilitySize || language == .russian {
                    LCAppSectionTitle(title: "Sideloaded", count: installedCount)
                    compactButton
                } else {
                    HStack {
                        LCAppSectionTitle(title: "Sideloaded", count: installedCount)
                        Spacer(minLength: 6)
                        compactButton
                    }
                }
            } else {
                Button(action: start) {
                    buttonLabel.font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 30)
                }
                .buttonStyle(.borderedProminent)
                .disabled(!canStart)
            }
            if activity.health == "HOST_REFRESH_AWAITING_RELAUNCH" && !refresh.isTerminal {
                Label {
                    Text(verbatim: language.ui("Host Refresh Awaiting Relaunch"))
                } icon: { Image(systemName: "arrow.clockwise.circle") }
                    .font(.footnote).foregroundColor(.orange)
            } else if !busy {
                if route?.app != nil && refresh.isTerminal {
                    Text("Refresh All").font(.caption).foregroundColor(.secondary)
                }
                feedback
            }
        }
        .buttonStyle(.borderless)
        // LC_UNCERTAINTY_DIALOG
        .onChange(of: busy) { running in
            if running { uncertaintyNotice = "" }
        }
    }

    @ViewBuilder private func selectedAction(_ route: LCRefreshRoute, selection: V3SideStoreApp) -> some View {
        let current = route.selectedApp(in: status.installedApps)
        let app = current ?? selection
        HStack(spacing: 12) {
            if current != nil && !typeSize.isAccessibilitySize {
                V3InstalledAppIcon(identifier: app.identifier, version: app.version, size: 44)
            }
            VStack(alignment: .leading, spacing: 3) {
                Text("Selected App").font(.caption).foregroundColor(.secondary)
                Text(verbatim: app.name).font(.headline)
                Group {
                    if status.isStale {
                        Text(verbatim: language.ui("Not available"))
                    } else if current == nil {
                        Text("This app is not in SideStore's library.")
                    } else if !app.isActive {
                        Text("Inactive")
                    } else if let date = LCAppValidity.expiration(of: app, stale: status.isStale) {
                        LCAppExpiryInfo(expiration: date, language: language)
                    } else {
                        Text(verbatim: language.ui("Not available"))
                    }
                }
                .font(.footnote).foregroundColor(.secondary)
            }
            .fixedSize(horizontal: false, vertical: true)
        }
        .accessibilityElement(children: .combine)
        if status.isStale && !busy {
            Button("Reload Status") { status.reload() }.disabled(status.loading)
        } else if activity.uncertain || busy {
            // The acknowledgment dialog only checks the pending run. It never dispatches.
            if busy { Text("Refresh All").font(.caption).foregroundColor(.secondary) }
            Button(action: start) { buttonLabel }
                .disabled(busy || !status.canRefreshAll)
        } else {
            Button {
                guard !status.isStale else { status.reload(); return }
                guard let target = route.selectedApp(in: status.installedApps),
                      target.isActive else { return }
                refresh.startSelected(target.identifier, status: status)
            } label: {
                Label("Refresh", systemImage: "arrow.clockwise")
                    .font(.headline).frame(maxWidth: .infinity, minHeight: 30)
            }
            .accessibilityLabel(Text(verbatim: V3Localization.format("Refresh %@", app.name, language: language)))
            .buttonStyle(.borderedProminent)
            .disabled(current?.isActive != true || !status.canRefreshSelectedApp ||
                      !activity.canSelectApp || refresh.attempt.phase != .idle)
        }
    }

    @ViewBuilder private var compactButton: some View {
        let label = buttonLabel.font(.subheadline.weight(.semibold))
            .foregroundColor(canStart || busy ? .accentColor : .secondary)
            .padding(.horizontal, 12).padding(.vertical, 6)
            .background(Capsule().fill(Color.accentColor.opacity(0.11)))
            .frame(minHeight: 44).contentShape(Rectangle())
        if busy {
            label
        } else {
            Button(action: start) { label }
                .buttonStyle(.plain)
                .disabled(!canStart)
        }
    }

    private var buttonLabel: some View {
        HStack(spacing: 6) {
            if busy { ProgressView().controlSize(.small) }
            else { Image(systemName: activity.uncertain ? "exclamationmark.circle" : "arrow.clockwise") }
            Text(verbatim: language.ui(progress ?? (activity.uncertain ? "Renewal not confirmed" : "Refresh All")))
                .multilineTextAlignment(.center)
                .fixedSize(horizontal: false, vertical: true)
        }
    }

    @ViewBuilder private var feedback: some View {
        if !uncertaintyNotice.isEmpty {
            Text(verbatim: LCProblemCardText.summary(uncertaintyNotice, language: language)).font(.footnote).foregroundColor(.orange)
        }
        if refresh.attempt.phase == .completed && refresh.skipped == 0 {
            Label {
                Text(verbatim: language.ui("Refresh verified"))
            } icon: { Image(systemName: "checkmark.circle.fill") }
                .font(.subheadline.weight(.semibold)).foregroundColor(.green)
                .frame(maxWidth: .infinity)
        } else if refresh.isTerminal {
            LCProblemCard(title: refresh.skipped > 0 ? language.skippedRefresh(refresh.skipped) :
                    LCProblemCardText.summary(refresh.message, language: language),
                guidance: refresh.terminalFailure.map { V3Localization.prose($0.recommendedAction, language: language) },
                diagnostics: V3DiagnosticCopy.details(visibleMessage: refresh.message, technical: refresh.diagnostics),
                dismiss: refresh.acknowledge) {
                if refresh.attempt.phase == .failed { recoveryActions }
            }
        } else if status.refreshPrerequisite.blocksRefresh {
            LCProblemCard(title: V3Localization.prose(status.pairing, language: language),
                          guidance: language.pairingHelp,
                          diagnostics: V3DiagnosticCopy.details(visibleMessage: status.pairing,
                              technical: "operation=refresh\nstate=not_started\nstage=pairing\n" + status.pairing)) {
                Button { status.pairingPresented = true } label: {
                    Text(verbatim: language.pairingAction)
                }
                .buttonStyle(.borderedProminent)
            }
        } else if activity.uncertain {
            Text(verbatim: language.uncertainHelp)
                .font(.footnote).foregroundColor(.orange)
        }
    }

    @ViewBuilder private var recoveryActions: some View {
        if activity.uncertain {
            Button("Reload Status") { status.reload() }.disabled(status.loading)
        } else if let failure = refresh.terminalFailure {
            if let destination = failure.recoveryDestination, let title = failure.recoveryActionTitle {
                Button(LocalizedStringKey(title)) { openFailureRecovery(destination) }
            }
            if route?.app == nil && refresh.canRetry {
                Button(LocalizedStringKey(failure.retryDisposition == .unknown ?
                    "Retry (retryability unknown)" : "Retry"), action: retry)
                    .disabled(!status.canRefreshAll)
            }
        } else if route?.app == nil && refresh.canRetry {
            Button("Start Again", action: retry).disabled(!status.canRefreshAll)
        } else {
            Button("Reload Status") { status.reload() }.disabled(status.loading)
        }
    }

    private func retry() {
        guard route?.app == nil, refresh.canRetry, !busy, !activity.uncertain, status.canRefreshAll else { return }
        refresh.acknowledge()
        start()
    }

    private func start() {
        guard canStart || (activity.uncertain && !busy && status.canRefreshAll) else { return }
        // LC_UNCERTAINTY_CHECK
        guard route?.app == nil else { return }
        refresh.start(status: status, origin: origin)
    }

    // LC_FAILURE_RECOVERY
}
