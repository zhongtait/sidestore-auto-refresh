enum LCProblemCardText {
    // Localize before taking the headline: some translations include the error
    // identifier in their catalog key. Keep the complete diagnostic for copying.
    static func summary(_ message: String, language: V3AppLanguage) -> String {
        let localized = V3Localization.prose(message, language: language)
        return localized.components(separatedBy: "\n").first ?? localized
    }
}

struct LCDiagnosticDisclosure: View {
    let details: String
    @State private var copied = false
    var body: some View {
        DisclosureGroup("Technical details") {
            VStack(alignment: .leading, spacing: 8) {
                Text(verbatim: details).font(.caption2).textSelection(.enabled)
                    .environment(\.layoutDirection, .leftToRight)
                Button(LocalizedStringKey(copied ? "Copied" : "Copy Diagnostics")) {
                    UIPasteboard.general.string = details
                    copied = true
                }
                .buttonStyle(.borderless)
            }
            .frame(maxWidth: .infinity, alignment: .leading)
        }
        .font(.caption).foregroundColor(.secondary)
        .onChange(of: details) { _ in copied = false }
    }
}

struct LCProblemCard<Actions: View>: View {
    let title: String
    var guidance: String? = nil
    var diagnostics: String? = nil
    var dismiss: (() -> Void)? = nil
    @ViewBuilder var actions: () -> Actions

    var body: some View {
        VStack(alignment: .leading, spacing: 8) {
            HStack(alignment: .firstTextBaseline, spacing: 8) {
                Image(systemName: "exclamationmark.triangle.fill")
                    .foregroundColor(.orange).accessibilityHidden(true)
                Text(verbatim: title).font(.subheadline.weight(.semibold))
                    .frame(maxWidth: .infinity, alignment: .leading)
                if let dismiss {
                    Button(action: dismiss) {
                        Image(systemName: "xmark.circle.fill").font(.title3)
                            .foregroundColor(.secondary).frame(minWidth: 36, minHeight: 36)
                    }
                    .accessibilityLabel(Text("Dismiss"))
                }
            }
            if let guidance, !guidance.isEmpty {
                Text(verbatim: guidance).font(.footnote).foregroundColor(.secondary)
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
        .background(RoundedRectangle(cornerRadius: 16, style: .continuous).fill(Color.orange.opacity(0.09)))
    }
}

struct LCSideStoreIssue: View {
    @Environment(\.locale) private var locale
    @ObservedObject var status: V3SideStoreStatusStore

    var body: some View {
        let language = V3AppLanguage.resolve(locale.identifier)
        let message = status.error ?? ""
        let issue = status.issue?.summary == message ? status.issue : nil
        LCProblemCard(title: LCProblemCardText.summary(message, language: language),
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
