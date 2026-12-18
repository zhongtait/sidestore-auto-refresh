// LC_SETTINGS_HUB_V1
// The packaged host keeps its original string catalog.
private extension V3AppLanguage {
    var interfaceTitle: String {
        switch self {
        case .english: return "Appearance & Language"
        case .simplifiedChinese: return "外观与语言"
        case .traditionalChinese: return "外觀與語言"
        case .hebrew: return "מראה ושפה"
        case .russian: return "Оформление и язык"
        }
    }

    var showSourcesTitle: String {
        switch self {
        case .english: return "Show Sources"
        case .simplifiedChinese: return "显示源"
        case .traditionalChinese: return "顯示來源"
        case .hebrew: return "הצגת מקורות"
        case .russian: return "Показывать источники"
        }
    }
}

private extension LCSettingsView {
    var displayLanguage: V3AppLanguage { .resolve(selectedDisplayLocale.identifier) }

    @ViewBuilder var settingsHub: some View {
        Section {
            accountLink
            pairingLink
            NavigationLink {
                V3RefreshDetailView().environmentObject(sideStoreStatus)
            } label: {
                row(Text("Refresh, Schedule and History"), icon: "clock.arrow.circlepath", color: .blue)
            }
            Button {
                NSLog("[V3_SETUP] OPEN source=settings")
                sideStoreStatus.setupPresented = true
            } label: {
                row(Text("Setup Assistant"), icon: "checklist", color: .teal)
            }
        }

        Section {
            page(Text("Apps and Data"), icon: "externaldrive.fill", color: .blue) {
                sideStoreRows(.apps)
                dataManagement
            }
            page(Text(verbatim: displayLanguage.interfaceTitle), icon: "paintbrush.fill",
                 color: .orange, value: displayLanguage.nativeName) {
                V3LanguageSettingsSection()
                appearance
            }
            Toggle(isOn: $showSources) {
                row(Text(verbatim: displayLanguage.showSourcesTitle), icon: "books.vertical.fill", color: .indigo)
            }
            .accessibilityIdentifier("settings.showSources")
        }

        Section {
            if sharedModel.multiLCStatus != 2 {
                DisclosureGroup {
                    certificateControls
                    Text("lc.settings.jitLessDesc").font(.footnote).foregroundColor(.secondary)
                } label: {
                    row(Text("lc.settings.jitLess"), icon: "key.fill", color: .orange)
                }
            }
            page(Text("Guest Runtime"), icon: "cpu", color: .indigo) {
                sideStoreRows(.runtime)
                runtime
            }
        } header: {
            Text(verbatim: "LiveContainer").textCase(nil)
        }

        Section {
            page(Text("Services"), icon: "server.rack", color: .indigo) {
                sideStoreRows(.services)
            }
            page(Text("Diagnostics"), icon: "waveform.path.ecg", color: .pink) {
                sideStoreRows(.diagnostics)
            }
            page(Text("About"), icon: "info.circle.fill", color: .gray) {
                about
            }
        } header: {
            Text("Advanced")
        } footer: {
            // LC_VERSION
        }
        developerSettings
    }

    var accountStatus: V3StatusPresentation {
        let status = sideStoreStatus
        if !status.connected || status.loading {
            return .connectionState(connected: status.connected, loading: status.loading)
        }
        if status.isStale { return .init(severity: .unknown, title: "Unknown") }
        if status.pendingCertificateRecoveryState.requiresAttention {
            return .init(severity: .warning, title: "Pending Certificate Recovery")
        }
        if status.provisioningIncomplete {
            return .init(severity: .warning, title: "Provisioning needs attention")
        }
        if status.needsSignIn {
            return .init(severity: .warning, title: "Not signed in")
        }
        return .init(severity: .completed, title: "Signed in")
    }

    var accountLink: some View {
        let summary = accountStatus
        return NavigationLink {
            Form { sideStoreRows(.account) }
                .navigationTitle("Account and Signing")
                .navigationBarTitleDisplayMode(.inline)
        } label: {
            HStack(spacing: 14) {
                Image(systemName: "person.crop.circle.fill")
                    .font(.system(size: 44))
                    .foregroundColor(.accentColor)
                    .accessibilityHidden(true)
                VStack(alignment: .leading, spacing: 5) {
                    Text("Account and Signing").font(.title3.weight(.semibold))
                    V3LocalizedLabel(summary.title, systemImage: summary.icon)
                        .font(.subheadline.weight(.medium)).foregroundColor(summary.tint)
                }
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.vertical, 10)
        }
        .listRowBackground(LinearGradient(colors: [.accentColor.opacity(0.12), .teal.opacity(0.04), .clear],
            startPoint: .topLeading, endPoint: .bottomTrailing)
            .background(Color(uiColor: .secondarySystemGroupedBackground)))
    }

    var pairingLink: some View {
        let current = !sideStoreStatus.isStale
        let pairing = sideStoreStatus.pairing
        let state = V3PairingPresentationPolicy.state(statusConnected: current, pairingStatus: pairing)
        let detail = V3PairingPresentationPolicy.displayText(statusConnected: current, pairingStatus: pairing)
        return NavigationLink {
            V3PairingView().environmentObject(sideStoreStatus)
        } label: {
            row(state == .unsatisfied ? Text("Import Pairing File") : Text("Pairing"),
                icon: "link", color: state == .unsatisfied ? .orange : .teal,
                value: V3Localization.prose(detail, language: displayLanguage))
        }
    }

    func sideStoreRows(_ page: V3AccountSettings.Page) -> some View {
        V3AccountSettings(betaUpdateState: betaUpdateState, idleTimeoutState: idleTimeoutState, page: page)
    }

    func page<Content: View>(_ title: Text, icon: String, color: Color, value: String? = nil,
                             @ViewBuilder content: () -> Content) -> some View {
        NavigationLink {
            Form(content: content)
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
        } label: {
            row(title, icon: icon, color: color, value: value)
        }
    }

    func row(_ title: Text, icon: String, color: Color, value: String? = nil) -> some View {
        HStack(spacing: 12) {
            Image(systemName: icon)
                .font(.system(size: 16, weight: .semibold))
                .frame(width: 32, height: 32)
                .foregroundColor(color)
                .background(RoundedRectangle(cornerRadius: 9, style: .continuous).fill(color.opacity(0.13)))
                .accessibilityHidden(true)
            VStack(alignment: .leading, spacing: 3) {
                title.foregroundColor(.primary)
                if let value {
                    Text(verbatim: value).font(.footnote).foregroundColor(.secondary)
                }
            }
            .lineLimit(nil)
            .fixedSize(horizontal: false, vertical: true)
        }
        .frame(maxWidth: .infinity, minHeight: 36, alignment: .leading)
        .contentShape(Rectangle())
    }

    // Keep these buttons in the Form that owns the alerts and file importer.
    @ViewBuilder var certificateControls: some View {
        // LC_CERTIFICATE_CONTROLS
    }

    @ViewBuilder var dataManagement: some View {
        // LC_DATA_MANAGEMENT
    }

    @ViewBuilder var appearance: some View {
        // LC_APPEARANCE
    }

    @ViewBuilder var runtime: some View {
        // LC_RUNTIME
    }

    @ViewBuilder var about: some View {
        // LC_ABOUT
    }

    @ViewBuilder var developerSettings: some View {
        // LC_DEVELOPER_SETTINGS
    }
}
