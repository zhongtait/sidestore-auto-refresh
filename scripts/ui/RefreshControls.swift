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

extension V3RefreshAllTargetRow {
    // Local display names stay out of the ledger and copied diagnostics.
    func displayName(in apps: [V3SideStoreApp]) -> String {
        if !name.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty { return name }
        guard !bundleID.isEmpty else { return "" }
        let matches = apps.filter { $0.bundleID == bundleID }
        guard matches.count == 1 else { return "" }
        return matches[0].name.trimmingCharacters(in: .whitespacesAndNewlines)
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
    @Published private(set) var steps: V3OperationSteps?
    @Published private(set) var connectionProblem: V3ConnectionProblem?
    @Published private(set) var cancellationRequested = false
    private(set) var origin = "home"
    private var monitor: Task<Void, Never>?
    private let defaults = V3SharedRefreshStore.defaults
    private var health: String { defaults.string(forKey: "liveContainerAutoRefreshHealthState") ?? "UNKNOWN" }
    private var activeRun: String { defaults.string(forKey: "liveContainerAutoRefreshActiveRunID") ?? "" }
    private var requestID: String { attempt.requestID }
    private var runID: String { attempt.runID }
    private var phase: String { attempt.phase.rawValue }
    var isTerminal: Bool { attempt.isTerminal }
    var isBusy: Bool { attempt.phase != .idle && !isTerminal }
    // .completed requires verified evidence for this request. Keep partial
    // results visible even when all attempted apps were renewed.
    var showsVerifiedSuccess: Bool {
        attempt.phase == .completed && skipped == 0 && attempt.counts?.isFullyVerified != false
    }

    // The result occupies the action's space. A pending device check still
    // needs the review button even when a previous attempt has failed.
    func showsBatchAction(running: Bool, uncertain: Bool, blocked: Bool) -> Bool {
        isBusy || running || (!blocked && (uncertain || !isTerminal))
    }

    // The sheet keeps its own result after the button returns to idle.
    struct VerifiedDetails: Identifiable {
        let id: String
        let targets: [V3RefreshAllTargetRow]
        let diagnostics: String
    }

    func verifiedDetails() -> VerifiedDetails? {
        guard showsVerifiedSuccess else { return nil }
        return VerifiedDetails(id: requestID, targets: attempt.targets,
            diagnostics: V3DiagnosticCopy.details(visibleMessage: message, technical: diagnostics))
    }

    var canRetry: Bool {
        guard attempt.phase == .failed else { return false }
        // A missing start record is different from a started run without a verified result.
        guard let terminalFailure else { return runID.isEmpty }
        return [.allowed, .unknown].contains(terminalFailure.retryDisposition) ||
            (terminalFailure.retryDisposition == .prerequisite && connectionProblem?.canTryAgain == true)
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

    private func dismissVerifiedSuccessLater() {
        guard showsVerifiedSuccess else { return }
        #if os(iOS)
        if UIAccessibility.isVoiceOverRunning {
            let result = attempt.counts.map { V3RefreshResultText.spokenCounts($0, language: .selected) }
                ?? V3AppLanguage.selected.ui("Refresh verified")
            UIAccessibility.post(notification: .announcement, argument: result)
        }
        #endif
        let request = requestID, run = runID
        Task { [weak self] in
            try? await Task.sleep(nanoseconds: 3_000_000_000)
            guard !Task.isCancelled, let self, self.requestID == request, self.runID == run,
                  self.showsVerifiedSuccess else { return }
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
    @State private var verifiedDetails: LCManualRefresh.VerifiedDetails?
    @State private var showDiagnosticsPreview = false
    @State private var showRefreshReconciliation = false
    @State private var waitingForVPN = false
    @State private var resumedWithVPN = false
    var installedCount: Int? = nil
    var origin = "home"
    var route: LCRefreshRoute? = nil

    private var language: V3AppLanguage { .resolve(locale.identifier) }
    private var busy: Bool { refresh.isBusy || activity.running }
    private var progress: String? { refresh.progressTitle(activity) }
    private var showsBatchAction: Bool {
        refresh.showsBatchAction(running: activity.running, uncertain: activity.uncertain,
                                 blocked: status.refreshPrerequisite.blocksRefresh)
    }
    private var canStart: Bool {
        route?.app == nil && !busy && (!refresh.isTerminal || activity.uncertain) && status.canRefreshAll
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            if let route, let selection = route.app {
                selectedAction(route, selection: selection)
            } else if let installedCount {
                if !showsBatchAction || typeSize.isAccessibilitySize || language == .russian {
                    LCAppSectionTitle(title: "Sideloaded", count: installedCount)
                    if showsBatchAction { compactButton }
                } else {
                    HStack {
                        LCAppSectionTitle(title: "Sideloaded", count: installedCount)
                        Spacer(minLength: 6)
                        compactButton
                    }
                }
            } else if showsBatchAction {
                Button(action: start) {
                    buttonLabel.font(.headline)
                        .frame(maxWidth: .infinity, minHeight: 32)
                }
                .buttonStyle(.borderedProminent)
                .controlSize(.large)
                .disabled(!canStart)
            }
            if let steps = refresh.steps, refresh.isBusy, !refresh.attempt.monitorExpired {
                V3OperationStepList(steps: steps, state: "working",
                    note: steps.current == .network && V3VPNApp.isInstalled
                        ? "If LocalDevVPN is off, it opens by itself. Come back here when it is connected." : "")
            }
            if refresh.attempt.monitorExpired && !refresh.attempt.isTerminal {
                V3LocalizedText("The monitoring window ended before a confirmed result. The refresh may still be running; nothing is confirmed.")
                    .font(.footnote).foregroundColor(.orange)
                Button { refresh.checkAgain() } label: { Text("Check Again").frame(minHeight: 44) }
                Button { refresh.acknowledge() } label: { Text("Stop Waiting").frame(minHeight: 44) }
            }
            if refresh.isBusy {
                Button(role: .destructive) { refresh.requestCancellation() } label: {
                    Text(LocalizedStringKey(refresh.cancellationRequested ? "Cancellation Requested" : "Cancel Refresh"))
                        .frame(maxWidth: .infinity, minHeight: 44)
                }
                .font(.subheadline).disabled(refresh.cancellationRequested)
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
        .sheet(item: $verifiedDetails) { details in
            NavigationView {
                List {
                    ForEach(details.targets) { row in targetRow(row) }
                    LCDiagnosticDisclosure(details: details.diagnostics)
                }
                .navigationTitle("Refresh Diagnostics")
                .navigationBarTitleDisplayMode(.inline)
                .toolbar {
                    ToolbarItem(placement: .navigationBarLeading) {
                        if #available(iOS 16.0, *) {
                            ShareLink(item: details.diagnostics) { Text("Export") }
                        }
                    }
                    ToolbarItem(placement: .confirmationAction) {
                        Button("Done") { verifiedDetails = nil }
                    }
                }
            }
            .navigationViewStyle(.stack)
            .modifier(V3PageDirection())
        }
        .sheet(isPresented: $showDiagnosticsPreview) {
            V3DiagnosticPreviewSheet(title: "Refresh Diagnostics",
                text: V3DiagnosticCopy.details(visibleMessage: refresh.message, technical: refresh.diagnostics))
        }
        .goesOnWithVPN(after: refresh.attempt.phase == .failed && refresh.canRetry && !resumedWithVPN
            ? refresh.connectionProblem : nil, waiting: $waitingForVPN) {
            let previous = refresh.attempt.requestID
            retry()
            guard refresh.attempt.requestID != previous, refresh.isBusy else { return false }
            resumedWithVPN = true
            return true
        }
        .onChange(of: refresh.attempt.phase) { phase in
            if phase == .idle { resumedWithVPN = false }
        }
        .onChange(of: activity.health) { _ in
            status.reload(manual: false)
            if refresh.isBusy { refresh.inspectSchedulerState() }
        }
        .onChange(of: activity.activeRun) { run in
            if refresh.isBusy { refresh.inspectSchedulerState() }
            if run.isEmpty { status.reload(manual: false) }
        }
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
        } else if !refresh.isTerminal {
            Button {
                guard !status.isStale else { status.reload(); return }
                guard let target = route.selectedApp(in: status.installedApps),
                      target.isActive else { return }
                refresh.startSelected(target.identifier, status: status)
            } label: {
                Label("Refresh", systemImage: "arrow.clockwise")
                    .font(.headline).frame(maxWidth: .infinity, minHeight: 32)
            }
            .accessibilityLabel(Text(verbatim: V3Localization.format("Refresh %@", app.name, language: language)))
            .buttonStyle(.borderedProminent)
            .controlSize(.large)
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
        if refresh.showsVerifiedSuccess && !activity.uncertain {
            Button {
                verifiedDetails = refresh.verifiedDetails()
            } label: {
                HStack(spacing: 8) {
                    Image(systemName: "checkmark.circle.fill").foregroundColor(.green)
                    let count = refresh.attempt.counts.map { " \($0.verified)/\($0.expected)" } ?? ""
                    Text(verbatim: language.ui("Refresh verified") + count)
                        .font(.headline.monospacedDigit()).foregroundColor(.primary)
                        .multilineTextAlignment(.center).fixedSize(horizontal: false, vertical: true)
                    Image(systemName: "info.circle").foregroundColor(.accentColor)
                }
                .padding(.horizontal, 12).padding(.vertical, 6)
                .frame(maxWidth: .infinity, minHeight: 50)
                .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Color.green.opacity(0.12)))
                .contentShape(Rectangle())
            }
            .buttonStyle(.plain)
            .accessibilityIdentifier("LC_REFRESH_VERIFIED_DETAILS")
            .accessibilityLabel(Text(verbatim: refresh.attempt.counts.map {
                V3RefreshResultText.spokenCounts($0, language: language)
            } ?? language.ui("Refresh verified")))
            .accessibilityHint(Text("Preview Diagnostics"))
        } else if refresh.isTerminal && !refresh.showsVerifiedSuccess {
            LCProblemCard(title: refresh.skipped > 0 ? language.skippedRefresh(refresh.skipped) :
                    LCProblemCardText.summary(refresh.message, language: language),
                guidance: refresh.connectionProblem == nil ? refresh.terminalFailure.map {
                    V3Localization.prose($0.recommendedAction, language: language)
                } : nil,
                diagnostics: V3DiagnosticCopy.details(visibleMessage: refresh.message, technical: refresh.diagnostics),
                dismiss: { resumedWithVPN = false; refresh.acknowledge() }) {
                if let counts = refresh.attempt.counts {
                    Text(verbatim: V3RefreshResultText.counts(counts, language: language))
                        .font(.caption.weight(.medium))
                        .foregroundColor(counts.isFullyVerified ? .green : .orange)
                        .accessibilityLabel(Text(verbatim: V3RefreshResultText.spokenCounts(counts, language: language)))
                }
                ForEach(refresh.attempt.targets) { row in targetRow(row) }
                if let problem = refresh.connectionProblem {
                    V3ConnectionHelp(problem: problem, next: waitingForVPN ? .goesOnByItself
                        : refresh.canRetry ? .tryAgain : .startAgain)
                }
                if refresh.attempt.phase == .failed { recoveryActions }
                Button("Preview Diagnostics") { showDiagnosticsPreview = true }.font(.caption)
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
        if refresh.terminalFailure?.requiresReconciliation == true,
           status.unresolvedRefreshRecoveryRunID != nil {
            Button("Reconcile After Checking Device") { showRefreshReconciliation = true }
                .confirmationDialog("Reconcile the previous refresh?", isPresented: $showRefreshReconciliation,
                                    titleVisibility: .visible) {
                    Button("I checked; clear the refresh hold", role: .destructive) {
                        status.reconcileLostRefreshAfterDeviceCheck()
                    }
                    Button("Keep waiting", role: .cancel) {}
                } message: {
                    Text("Only continue after confirming SideStore is no longer refreshing apps on the device.")
                }
        } else if activity.uncertain {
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

    // LC_TARGET_ROWS
    // LC_FAILURE_RECOVERY
}
