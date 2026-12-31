enum LCProblemCardText {
    // Localize before taking the headline: some translations include the error
    // identifier in their catalog key. Keep the complete diagnostic for copying.
    static func summary(_ message: String, language: V3AppLanguage) -> String {
        if message == V3RefreshUncertaintyAcknowledgmentPolicy.blockedMessage { return language.uncertainHelp }
        if language == .simplifiedChinese || language == .traditionalChinese {
            let hans = language == .simplifiedChinese
            switch message.components(separatedBy: "\n").first {
            case "Your device check was acknowledged. No installation was repeated and renewal was not marked verified. Start a separate manual refresh only if needed. Automatic refresh remains paused until a new manual refresh is verified.":
                return hans ? "已记录核对结果，未重复安装。续签仍未验证，手动刷新验证成功后才会恢复自动刷新。"
                    : "已記錄核對結果，未重複安裝。續簽仍未驗證，手動重新整理驗證成功後才會恢復自動重新整理。"
            case "The attempt or operation ownership changed. Nothing was cleared. Reload status before continuing.":
                return hans ? "任务已变化，未清除记录。请重新加载状态。" : "工作已變更，未清除記錄。請重新載入狀態。"
            case V3RefreshRenewalOutcome.installedUnchanged.message:
                return hans ? "已安装，但部分应用的到期时间未延长。导入的描述文件可能需要签发方续期。"
                    : "已安裝，但部分應用程式的到期時間未延長。匯入的描述檔可能需要簽發者續期。"
            case V3RefreshRenewalOutcome.acknowledgedUnverified.message, V3RefreshRenewalOutcome.verificationFailed.message:
                return hans ? "已安装，但无法验证续签。请核对到期时间，系统不会自动重试。"
                    : "已安裝，但無法驗證續簽。請核對到期時間，系統不會自動重試。"
            case V3RefreshRenewalOutcome.mutationUnconfirmed.message, V3RefreshRenewalOutcome.unconfirmed.message:
                return hans ? "无法确认安装结果。请先检查设备，系统不会自动重试。"
                    : "無法確認安裝結果。請先檢查裝置，系統不會自動重試。"
            default: break
            }
        }
        let localized = V3Localization.prose(message, language: language)
        let headline = localized.components(separatedBy: "\n").first ?? localized
        let unavailable = "Some details are unavailable in the selected language."
        return headline == V3Localization.string(unavailable, language: language) ? language.ui(unavailable) : headline
    }

    // Only the scheduler's bounded, fixed prefix carries a skipped count in history.
    static func skippedCount(_ values: [String: String]) -> Int {
        guard let result = values["result"], ["verified", "renewed", "profileOnlyRenewed", "hostProfileAdvanced"].contains(result),
              let detail = values["detail"] else { return 0 }
        let prefix = "Profile renewal was verified for the attempted targets; "
        for line in detail.split(separator: "\n") where line.hasPrefix(prefix) {
            if let count = Int(line.dropFirst(prefix.count).prefix(while: { $0.isNumber })), count > 0 {
                return count
            }
        }
        return 0
    }

    static func lastSkippedCount(result: String, date: Date?, entry: [String: String]?) -> Int {
        guard let date, let entry, entry["result"] == result,
              entry["date"] == ISO8601DateFormatter().string(from: date) else { return 0 }
        return skippedCount(entry)
    }

    static func historySummary(_ values: [String: String], language: V3AppLanguage) -> String? {
        if let window = language.missedWindowSummary(values["in_window_callback"]) { return window }
        guard let detail = values["detail"], !detail.isEmpty else { return nil }
        let skipped = skippedCount(values)
        if skipped > 0 { return language.skippedRefresh(skipped) }
        switch values["result"] {
        case "verified", "renewed", "profileOnlyRenewed", "hostProfileAdvanced",
             "coalesced", "user_acknowledged_uncertainty": return nil
        default:
            let text = summary(detail, language: language)
            return text == language.ui("Some details are unavailable in the selected language.") ? nil : text
        }
    }

    static func historyDetails(_ values: [String: String]) -> String? {
        let callback = values["post_check_callback"].map { "post_check_callback=" + $0 }
        let details = [values["detail"], values["technical"], callback].compactMap { $0 }
            .filter { !$0.isEmpty }.joined(separator: "\n")
        return details.isEmpty ? nil : details
    }
}

struct LCDiagnosticText: View {
    let details: String
    @State private var copied = false

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            Button {
                UIPasteboard.general.string = details
                copied = true
            } label: {
                Label(LocalizedStringKey(copied ? "Copied" : "Copy Diagnostics"),
                      systemImage: copied ? "checkmark" : "doc.on.doc")
                    .frame(minHeight: 44)
            }
            .buttonStyle(.borderless)
            Text(verbatim: details).font(.footnote.monospaced()).textSelection(.enabled)
                .foregroundColor(.primary)
                .environment(\.layoutDirection, .leftToRight)
                .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, alignment: .leading)
        .onChange(of: details) { _ in copied = false }
    }
}

struct LCDiagnosticDisclosure: View {
    @Environment(\.locale) private var locale
    let details: String
    var errorID: String? = nil

    var body: some View {
        DisclosureGroup {
            if let errorID {
                Text(verbatim: V3Localization.string("Error ID:", language: .resolve(locale.identifier)) + " " + errorID)
                    .font(.footnote).modifier(LCDetailText()).textSelection(.enabled)
            }
            LCDiagnosticText(details: details)
        } label: {
            Text(verbatim: V3AppLanguage.resolve(locale.identifier).ui("Technical details"))
                .font(.body).foregroundColor(.primary).frame(minHeight: 44)
        }
    }
}

// Apply only to the root of dismissible sheets. The same destinations also
// appear as pushed pages, where the navigation bar already has a Back button.
private struct LCSheetClose: ViewModifier {
    @Environment(\.dismiss) private var dismiss

    func body(content: Content) -> some View {
        content.toolbar {
            ToolbarItem(placement: .cancellationAction) {
                Button("Close") { dismiss() }
            }
        }
    }
}

struct LCProblemCard<Actions: View>: View {
    let title: String
    var failed = false
    var guidance: String? = nil
    var diagnostics: String? = nil
    var dismiss: (() -> Void)? = nil
    @ViewBuilder var actions: () -> Actions

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: failed ? "xmark.circle.fill" : "exclamationmark.triangle.fill")
                    .foregroundColor(failed ? .red : .orange).accessibilityHidden(true)
                Text(verbatim: title).font(.headline)
                    .frame(maxWidth: .infinity, alignment: .leading)
                if let dismiss {
                    Button(action: dismiss) {
                        Image(systemName: "xmark.circle.fill").font(.title3)
                            .foregroundColor(.secondary).frame(minWidth: 44, minHeight: 44)
                            .contentShape(Rectangle())
                    }
                    .accessibilityLabel(Text("Dismiss"))
                }
            }
            if let guidance, !guidance.isEmpty, guidance != title {
                Text(verbatim: guidance).font(.subheadline).foregroundColor(.primary)
            }
            actions()
            if let diagnostics, !diagnostics.isEmpty {
                LCDiagnosticDisclosure(details: diagnostics)
            }
        }
        .lineLimit(nil)
        .fixedSize(horizontal: false, vertical: true)
        .font(.subheadline.weight(.medium))
        .buttonStyle(.borderless)
        .padding(12)
        .background(RoundedRectangle(cornerRadius: 16, style: .continuous)
            .fill(Color(uiColor: .secondarySystemGroupedBackground)))
    }
}

struct LCSideStoreIssue: View {
    @Environment(\.locale) private var locale
    @ObservedObject var status: V3SideStoreStatusStore

    var body: some View {
        let language = V3AppLanguage.resolve(locale.identifier)
        let message = status.error ?? ""
        let issue = status.issue?.summary == message ? status.issue : nil
        LCProblemCard(title: LCProblemCardText.summary(message, language: language), failed: true,
            guidance: issue.map { V3Localization.prose($0.whatToDo, language: language) },
            diagnostics: V3DiagnosticCopy.details(visibleMessage: message,
                technical: issue?.technicalDetails ?? message), dismiss: status.clearIssue) {
            if let action = issue?.primaryAction, action != .dismiss {
                Button(LocalizedStringKey(action.title)) {
                    if status.performPrimaryIssueAction() { status.clearIssue() }
                }
                .buttonStyle(.borderedProminent)
            }
        }
        .padding(.horizontal, 12)
    }
}
