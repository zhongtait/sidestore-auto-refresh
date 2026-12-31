// Presentation only. Neither an unclassified signing error nor a missing
// HTTP status tells us that the portal rejected this account's session.
private enum LCCertificatePresentation {
    static func portalNeedsSignIn(_ failure: CombinedFailure) -> Bool {
        guard failure.operation == "command", failure.stage == .signing, failure.sourceStep == .fetchCertificate,
              failure.safeCause == .developerPortalRejectedRequest,
              failure.signingContext["http_status"] == "401" else { return false }
        // The bridge annotates the normalized command after correlating it.
        return failure.requestContext?.split(separator: " ").first == "request_operation=certPortalList"
    }
}

private extension V3CertificatesView {
    var certificateLanguage: V3AppLanguage { .resolve(dateLocale.identifier) }

    @ViewBuilder var certificateProblem: some View {
        if let failure = diagnosticFailure {
            let reviewAccount = LCCertificatePresentation.portalNeedsSignIn(failure)
            VStack(alignment: .leading, spacing: 8) {
                Label {
                    Text(verbatim: reviewAccount ? certificateLanguage.portalSignInTitle :
                        LCProblemCardText.summary(failure.safeMessage, language: certificateLanguage))
                        .font(.headline)
                } icon: {
                    Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.orange)
                }
                Text(verbatim: reviewAccount ? certificateLanguage.portalSignInHelp :
                    V3Localization.prose(failure.recovery, language: certificateLanguage))
                    .font(.subheadline)
                Text(verbatim: V3Localization.string("Error ID:", language: certificateLanguage) + " " + failure.diagnosticCode)
                    .font(.footnote).foregroundColor(.secondary).textSelection(.enabled)
            }
            .fixedSize(horizontal: false, vertical: true)
            LCDiagnosticDisclosure(details: V3DiagnosticCopy.details(
                visibleMessage: message, technical: failure.technicalDetails))
        } else {
            V3LocalizedText(message).font(.subheadline).textSelection(.enabled)
        }
    }

    func certificateRow(_ cert: V3CertificateRow, onDevice: Bool) -> some View {
        VStack(alignment: .leading, spacing: 8) {
            let name = cert.name.trimmingCharacters(in: .whitespacesAndNewlines)
            Text(verbatim: name.isEmpty ? cert.serial : name).font(.headline).textSelection(.enabled)
            if onDevice && cert.active {
                Label("Active", systemImage: "checkmark.circle.fill")
                    .font(.subheadline.weight(.medium)).foregroundColor(.primary)
            }
            if let date = cert.expiry, date > .distantPast, date < .distantFuture {
                TimelineView(.everyMinute) { tick in
                    let expired = date <= max(tick.date, Date())
                    Label {
                        VStack(alignment: .leading, spacing: 2) {
                            if expired { Text("Expired").font(.subheadline.weight(.medium)) }
                            Text(verbatim: certificateLanguage.shortExpiry(LCAppValidity.dateText(date, language: certificateLanguage)))
                                .font(.subheadline)
                        }
                    } icon: {
                        Image(systemName: expired ? "exclamationmark.triangle.fill" : "calendar")
                            .foregroundColor(expired ? .red : .secondary)
                    }
                }
            } else {
                Label {
                    Text(verbatim: certificateLanguage.ui("Not available"))
                } icon: { Image(systemName: "calendar") }
                    .font(.subheadline).foregroundColor(.secondary)
            }
            if !name.isEmpty && name != cert.serial {
                Text(verbatim: cert.serial).font(.footnote.monospaced()).foregroundColor(.secondary)
                    .environment(\.layoutDirection, .leftToRight).textSelection(.enabled)
            }
            if #available(iOS 16, *) {
                ViewThatFits(in: .horizontal) {
                    HStack(spacing: 16) { certificateActions(cert, onDevice: onDevice) }
                    VStack(alignment: .leading, spacing: 4) { certificateActions(cert, onDevice: onDevice) }
                }
            } else {
                VStack(alignment: .leading, spacing: 4) { certificateActions(cert, onDevice: onDevice) }
            }
        }
        .lineLimit(nil)
        .fixedSize(horizontal: false, vertical: true)
        .padding(.vertical, 4)
        .buttonStyle(.borderless)
    }

    @ViewBuilder func certificateActions(_ cert: V3CertificateRow, onDevice: Bool) -> some View {
        if onDevice && !cert.active {
            Button { setActive(serial: cert.serial) } label: {
                Text(LocalizedStringKey(busy == cert.serial ? "Working..." : "Set Active"))
                    .frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
            }
            .disabled(!busy.isEmpty)
        }
        Button(role: .destructive) {
            confirm = (onDevice ? "delete" : "revoke", cert.serial)
        } label: {
            Text(LocalizedStringKey(onDevice ? "Delete" : "Revoke"))
                .frame(minWidth: 44, minHeight: 44).contentShape(Rectangle())
        }
        .disabled(!busy.isEmpty)
    }
}
