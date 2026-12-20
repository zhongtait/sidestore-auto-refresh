// LC_SETTINGS_HUB_V1
// The packaged host keeps its original string catalog.
extension V3AppLanguage {
    private func copy(_ english: String, _ simplified: String, _ traditional: String,
                      _ hebrew: String, _ russian: String) -> String {
        switch self {
        case .english: return english
        case .simplifiedChinese: return simplified
        case .traditionalChinese: return traditional
        case .hebrew: return hebrew
        case .russian: return russian
        }
    }

    var allAppsTitle: String { copy("All", "全部", "全部", "הכול", "Все") }
    var appSearchPrompt: String {
        copy("Search by name or bundle ID", "搜索应用或包名", "搜尋應用程式或套件識別碼",
             "חיפוש לפי שם או מזהה חבילה", "Поиск по имени или ID пакета")
    }
    var noMatchingApps: String {
        copy("No matching apps", "未找到匹配的应用", "找不到符合的應用程式",
             "לא נמצאו יישומים מתאימים", "Приложения не найдены")
    }
    var hostBadge: String { copy("Host", "宿主", "宿主", "מארח", "Хост") }
    var remainingTitle: String { copy("Expires in", "剩余时间", "剩餘時間", "נותרו", "Осталось") }
    func shortExpiry(_ date: String) -> String {
        switch self {
        case .simplifiedChinese, .traditionalChinese: return date + "到期"
        default: return V3Localization.format("Expires %@", date, language: self)
        }
    }
    func skippedRefresh(_ count: Int) -> String {
        copy("Refresh verified for the apps attempted. Skipped \(count) running apps.",
             "已验证本次刷新的应用，跳过了 \(count) 个运行中的应用。",
             "已驗證本次重新整理的應用程式，略過了 \(count) 個執行中的應用程式。",
             "הרענון אומת עבור היישומים שטופלו. דולגו \(count) יישומים פעילים.",
             "Обновление обработанных приложений подтверждено. Пропущено запущенных приложений: \(count).")
    }
    func deadlineChecked(_ time: String) -> String {
        copy("Checked: \(time)", "检查时间：\(time)", "檢查時間：\(time)", "נבדק: \(time)", "Проверено: \(time)")
    }
    var scheduleDiagnosticsTitle: String {
        copy("Background scheduling", "后台调度诊断", "背景排程診斷", "תזמון ברקע", "Диагностика расписания")
    }
    var backgroundUnavailable: String {
        copy("Background App Refresh is currently unavailable. Check Settings and Low Power Mode.",
             "后台 App 刷新当前不可用。请检查系统设置中的「后台 App 刷新」和低电量模式。",
             "背景 App 重新整理目前無法使用。請檢查系統設定中的「背景 App 重新整理」和低耗電模式。",
             "רענון יישומים ברקע אינו זמין כרגע. יש לבדוק את ההגדרות ואת מצב חיסכון בסוללה.",
             "Фоновое обновление сейчас недоступно. Проверьте настройки и режим энергосбережения.")
    }
    func refreshTimes(callback: Date?, attempt: Date?) -> String {
        func time(_ date: Date?) -> String {
            guard let date else { return copy("Not recorded", "无记录", "無紀錄", "לא תועד", "Нет данных") }
            return V3Localization.date(date, date: .abbreviated, time: .standard, language: self)
        }
        let received = time(callback), started = time(attempt)
        return copy("Last background callback: \(received)\nLast refresh started (including manual): \(started)",
                    "最近后台回调：\(received)\n最近启动刷新（含手动）：\(started)",
                    "最近背景回呼：\(received)\n最近啟動重新整理（含手動）：\(started)",
                    "קריאת הרקע האחרונה: \(received)\nתחילת הרענון האחרון (כולל ידני): \(started)",
                    "Последний фоновый вызов: \(received)\nПоследний запуск обновления (включая ручной): \(started)")
    }
    func missedWindowSummary(_ callback: String?) -> String? {
        switch callback {
        case "true":
            return copy("A background task arrived on time, but no scheduled refresh started.",
                        "计划时段内收到了后台任务，但未启动本次定时刷新。",
                        "排程時段內收到了背景工作，但未啟動本次排程重新整理。",
                        "התקבלה משימת רקע בזמן, אך הרענון המתוזמן לא התחיל.",
                        "Фоновая задача поступила вовремя, но обновление по расписанию не началось.")
        case "false":
            return copy("No background task was recorded during the scheduled window.",
                        "计划时段内未记录到后台任务回调。",
                        "排程時段內未記錄到背景工作回呼。",
                        "לא נרשמה משימת רקע בחלון הזמן המתוכנן.",
                        "В запланированное время не зарегистрировано ни одной фоновой задачи.")
        default:
            return nil
        }
    }
    var hostRefreshScope: String {
        copy("Refreshing LiveContainer also refreshes other eligible sideloaded apps. Continue?",
             "刷新 LiveContainer 也会刷新其他符合条件的侧载应用。要继续吗？",
             "重新整理 LiveContainer 也會重新整理其他符合條件的側載應用程式。要繼續嗎？",
             "רענון LiveContainer ירענן גם את יתר היישומים המתאימים שהותקנו ידנית. להמשיך?",
             "Вместе с LiveContainer обновятся подписи других подходящих приложений из IPA. Продолжить?")
    }
    var pairingAction: String { copy("Pair device", "去配对", "前往配對", "צימוד", "Создать пару") }
    var pairingHelp: String {
        copy("Import a valid pairing file for this device to refresh.",
             "导入此设备的有效配对文件后即可刷新。", "匯入此裝置的有效配對檔案後即可重新整理。",
             "כדי לרענן, יש לייבא קובץ צימוד תקין למכשיר זה.",
             "Для обновления импортируйте действительный файл пары для этого устройства.")
    }
    var hiddenSourcesHelp: String {
        copy("Sources are hidden. Turn on Show Sources in Settings.",
             "源已隐藏。可在「设置」中打开「显示源」。", "來源已隱藏。可在「設定」中開啟「顯示來源」。",
             "המקורות מוסתרים. יש להפעיל את ״הצגת מקורות״ בהגדרות.",
             "Источники скрыты. Включите «Показывать источники» в настройках.")
    }
    func signingSummary(_ state: V3HostSigningState) -> String {
        switch state {
        case .compatible:
            return copy("Host signing matches the local setup", "宿主签名与本机配置匹配", "宿主簽署與本機設定相符",
                        "חתימת המארח תואמת להגדרות המקומיות", "Подпись хоста соответствует локальным настройкам")
        case .unknown:
            return copy("Host signing not checked", "宿主签名待检查", "宿主簽署待檢查",
                        "חתימת המארח טרם נבדקה", "Подпись хоста не проверена")
        case .refreshRequired:
            return copy("Host signing needs a refresh", "宿主签名需要刷新", "宿主簽署需要重新整理",
                        "נדרש רענון של חתימת המארח", "Подпись хоста нужно обновить")
        case .paidSignerUnverified:
            return copy("Different paid signer; not verified", "付费签名与当前配置不同，尚未核验",
                        "付費簽署與目前設定不同，尚未驗證", "חתימה בתשלום אחרת, טרם אומתה",
                        "Другая платная подпись, проверка не выполнена")
        }
    }
}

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
                V3RefreshDetailView().environmentObject(sideStoreStatus).environment(\.v3StatusStore, sideStoreStatus)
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
                    if summary.isSuccess {
                        Text("Signed in").font(.subheadline).foregroundColor(.secondary)
                        signingStatus
                    } else {
                        V3LocalizedLabel(summary.title, systemImage: summary.icon)
                            .font(.subheadline.weight(.medium)).foregroundColor(summary.tint)
                    }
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

    @ViewBuilder var signingStatus: some View {
        let state = sideStoreStatus.installedHostSigningState
        if let warning = certificateWarning {
            V3LocalizedLabel(warning, systemImage: "exclamationmark.triangle.fill")
                .font(.footnote.weight(.semibold)).foregroundColor(.red)
        } else {
            let color: Color = state == .compatible ? .green : (state == .unknown ? .secondary : .orange)
            Label {
                Text(verbatim: displayLanguage.signingSummary(state))
            } icon: {
                Image(systemName: state == .compatible ? "checkmark.circle.fill" :
                      (state == .unknown ? "questionmark.circle" : "exclamationmark.triangle.fill"))
            }
            .font(.footnote.weight(.medium)).foregroundColor(color)
        }
    }

    private var certificateWarning: String? {
        let status = sideStoreStatus
        if status.jitlessReadiness == .activeCertificateRevoked { return "Active certificate revoked" }
        if status.jitlessReadiness == .activeCertificateExpired ||
            status.certificateExpiration.map({ $0 <= Date() }) == true { return "Active certificate expired" }
        if !status.activeCertificatePresent { return "No active certificate" }
        return nil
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
