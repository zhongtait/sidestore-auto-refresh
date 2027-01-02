// LC_SETTINGS_HUB_V4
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
    var hostBadge: String { copy("Host", "主应用", "主應用程式", "מארח", "Хост") }
    var remainingTitle: String { copy("Expires in", "剩余时间", "剩餘時間", "נותרו", "Осталось") }
    var nextExpiryTitle: String { ui("Next Expiry") }
    var refreshGroupTitle: String {
        copy("Refresh & Connection", "刷新与连接", "重新整理與連線", "רענון וחיבור", "Обновление и подключение")
    }
    var appsGroupTitle: String {
        copy("Apps & Data", "应用与数据", "應用程式與資料", "יישומים ונתונים", "Приложения и данные")
    }
    var appearanceGroupTitle: String {
        copy("Appearance & Interaction", "外观与交互", "外觀與互動", "מראה ואינטראקציה", "Оформление и управление")
    }
    var behaviorTitle: String {
        copy("App Behavior & Privacy", "应用行为与隐私", "應用程式行為與隱私", "התנהגות ופרטיות", "Поведение и приватность")
    }
    var portalSignInTitle: String {
        copy("The developer portal rejected this sign-in (401)", "开发者门户未接受当前登录（401）",
             "開發者入口網站未接受目前的登入（401）", "פורטל המפתחים דחה את ההתחברות הנוכחית (401)",
             "Портал разработчика отклонил авторизацию (401)")
    }
    var portalSignInHelp: String {
        copy("In Settings → Account and Signing, sign out and sign back in. Then load the portal certificates again.",
             "请到「设置 → 账户与签名」退出后重新登录，再加载门户证书。",
             "請到「設定 → 帳號與簽署」登出後重新登入，再載入開發者網站憑證。",
             "בהגדרות, תחת חשבון וחתימה, צאו מהחשבון והיכנסו שוב. לאחר מכן טענו שוב את תעודות החתימה מהפורטל.",
             "В разделе «Настройки → Аккаунт и подпись» выйдите из аккаунта и войдите снова. Затем повторно загрузите сертификаты с портала.")
    }
    var fullResetWarning: String {
        copy("This deletes the SideStore database, Apps folder and saved sign-in and signing data on this device. This cannot be undone.",
             "将删除本机的 SideStore 数据库、Apps 文件夹、登录信息和签名数据。此操作无法撤销。",
             "將刪除此裝置的 SideStore 資料庫、Apps 資料夾、登入資訊和簽署資料。此操作無法復原。",
             "מסד הנתונים של SideStore, תיקיית Apps ופרטי ההתחברות והחתימה במכשיר זה יימחקו. לא ניתן לבטל פעולה זו.",
             "База данных SideStore, папка Apps, данные входа и подписи на этом устройстве будут удалены. Это действие необратимо.")
    }
    // The retained catalog still points to the former Refresh Manager.
    // Only replace these exact setup messages. Leave other failures and
    // diagnostic copies on the original localization and reporting paths.
    func setupHelp(_ message: String) -> String? {
        switch message {
        case "No verified result yet. Check Refresh Manager for progress.\nError ID: SS-VERIFY-D046":
            return copy("No verified result yet. Open Home → History to check progress.",
                        "续签尚未验证。请到「首页 → 历史记录」查看进度。",
                        "續簽尚未驗證。請到「首頁 → 歷史記錄」查看進度。",
                        "עדיין אין תוצאה מאומתת. בדקו את ההתקדמות בהיסטוריית הרענון.",
                        "Подтверждения пока нет. Проверьте историю обновлений.")
                + "\n" + V3Localization.string("Error ID:", language: self) + " SS-VERIFY-D046"
        case "Check Refresh Manager, then try Test Refresh again.",
             "Check Refresh Manager before starting another Test Refresh.":
            return copy("Check Home → History before running Test Refresh again.",
                        "再次测试刷新前，请先查看「首页 → 历史记录」。",
                        "再次測試重新整理前，請先查看「首頁 → 歷史記錄」。",
                        "בדקו את היסטוריית הרענון לפני בדיקת רענון נוספת.",
                        "Перед повторной проверкой откройте историю обновлений.")
        case "Open Refresh Manager to inspect this run, then try Test Refresh again. Copy Diagnostics if the result remains unclear.",
             "Open Refresh Manager to reconcile the run, then run Test Refresh again. Copy Diagnostics if the result remains missing.":
            return copy("Check the last run in Home → History and resolve any pending result before testing again. Copy Diagnostics if still unclear.",
                        "先在「首页 → 历史记录」核对上次任务，处理待确认的结果后再测试。仍无法确认时，请复制诊断信息。",
                        "先在「首頁 → 歷史記錄」核對上次工作，處理待確認的結果後再測試。仍無法確認時，請複製診斷資訊。",
                        "בדקו את התוצאה הקודמת במסך הרענון לפני בדיקה נוספת. אם התוצאה עדיין לא ברורה, העתיקו את נתוני האבחון.",
                        "Проверьте прошлый запуск в разделе обновления. Уточните результат перед новой проверкой. Если он по-прежнему неясен, скопируйте диагностику.")
        default: return nil
        }
    }
    func homeDate(_ date: Date) -> String {
        let formatter = DateFormatter()
        formatter.locale = Locale(identifier: rawValue)
        formatter.calendar = .autoupdatingCurrent
        formatter.timeZone = .autoupdatingCurrent
        formatter.dateStyle = .medium
        formatter.timeStyle = .short
        formatter.doesRelativeDateFormatting = true
        return formatter.string(from: date)
    }
    func recentVerification(_ time: String) -> String {
        copy("Verified \(time)", "上次验证 \(time)", "上次驗證 \(time)", "אומת \(time)", "Проверено \(time)")
    }
    func scheduleDescription(_ frequency: String, deadline: Date?, compact: Bool = false) -> String {
        let key: String
        switch frequency {
        case "daily": key = "Daily"
        case "weekly": key = "Weekly"
        case "interval": key = "Every six hours"
        default: return ui("Unknown")
        }
        let summary = ui(key)
        guard let deadline, deadline > Date(), deadline < .distantFuture else { return summary }
        if compact { return summary + " · " + homeDate(deadline) }
        let time = LCAppValidity.dateText(deadline, language: self)
        return nextSchedule(summary, time: time)
    }
    private func nextSchedule(_ frequency: String, time: String) -> String {
        copy("\(frequency) · Next target \(time)", "\(frequency) · 下次计划 \(time)", "\(frequency) · 下次排程 \(time)",
             "\(frequency) · היעד הבא \(time)", "\(frequency) · Следующий запуск по плану \(time)")
    }
    var scheduleHint: String {
        copy("iOS can run one attempt within an hour either side of the scheduled time.",
             "计划时间前后各 1 小时内最多尝试一次。",
             "排程時間前後各 1 小時內最多嘗試一次。",
             "‏iOS קובעת מתי יבוצע ניסיון אחד, משעה לפני המועד ועד שעה אחריו.",
             "iOS выбирает время одной попытки в пределах часа до или после назначенного времени.")
    }
    var backgroundHint: String {
        copy("Keep Wi-Fi and the tunnel connected. iOS controls background activity.",
             "请保持 Wi-Fi 和隧道连接。后台运行时间由 iOS 决定。",
             "請保持 Wi-Fi 和通道連線。背景執行時間由 iOS 決定。",
             "השאירו את ה-Wi-Fi והמנהרה מחוברים. iOS קובעת מתי לפעול ברקע.",
             "Не отключайте Wi-Fi и туннель. Время запуска в фоне определяет iOS.")
    }
    var catchUpHint: String {
        copy("If the last verified refresh was at least 4 days ago, opening the app may trigger a catch-up.",
             "距上次验证成功满 4 天后，打开应用时可能会尝试补刷。",
             "距上次驗證成功滿 4 天後，開啟應用程式時可能會嘗試補做重新整理。",
             "אם עברו לפחות 4 ימים מהרענון המאומת האחרון, פתיחת היישום עשויה להפעיל רענון.",
             "Если с последнего подтверждённого обновления прошло 4 дня, при открытии приложения возможна новая попытка.")
    }
    var uncertainHelp: String {
        copy("Installation may have finished. Check the app and its expiry before confirming. No new install has started.",
             "上次安装可能已完成。请先核对应用和到期时间，再确认。尚未重新安装。",
             "上次安裝可能已完成。請先核對應用程式與到期時間，再確認。尚未重新安裝。",
             "ייתכן שההתקנה הסתיימה. בדקו את היישום ואת התוקף לפני האישור. לא החלה התקנה חדשה.",
             "Установка могла завершиться. Проверьте приложение и срок действия перед подтверждением. Новая установка не начата.")
    }
    func lastVerified(_ time: String) -> String {
        switch self {
        case .simplifiedChinese: return "上次续签验证成功 \(time)"
        case .traditionalChinese: return "上次續簽驗證成功 \(time)"
        default: return V3Localization.format("Last verified %@", time, language: self)
        }
    }
    func shortExpiry(_ date: String) -> String {
        switch self {
        case .simplifiedChinese, .traditionalChinese: return date + " 到期"
        default: return V3Localization.format("Expires %@", date, language: self)
        }
    }
    var verifiedProfileExpiry: String {
        copy("Verified profile expiry", "已验证的描述文件到期", "已驗證的描述檔到期",
             "תוקף הפרופיל המאומת", "Срок действия проверенного профиля")
    }
    func installedPackageProfileExpiry(_ date: String) -> String {
        copy("IPA profile expires %@", "安装包内描述文件到期 %@", "安裝包內描述檔到期 %@",
             "תוקף הפרופיל בחבילת ההתקנה %@", "Срок профиля в IPA %@").replacingOccurrences(of: "%@", with: date)
    }
    func skippedRefresh(_ count: Int) -> String {
        copy("Refresh verified for the apps attempted. Skipped \(count) running apps.",
             "已刷新并验证，其余 \(count) 个应用正在运行，已跳过。",
             "已重新整理並驗證，另有 \(count) 個應用程式正在執行，已略過。",
             "הרענון אומת עבור היישומים שטופלו. דולגו \(count) יישומים פעילים.",
             "Обновление обработанных приложений подтверждено. Пропущено запущенных приложений: \(count).")
    }
    func deadlineChecked(_ time: String) -> String {
        copy("Checked: \(time)", "检查时间：\(time)", "檢查時間：\(time)", "נבדק: \(time)", "Проверено: \(time)")
    }
    var scheduleDiagnosticsTitle: String {
        copy("Background scheduling", "后台调度诊断", "背景排程診斷", "תזמון ברקע", "Диагностика расписания")
    }
    var chooseRefreshApp: String {
        copy("Choose one app", "选择单个应用", "選擇單一應用程式", "בחירת יישום אחד", "Выбрать одно приложение")
    }
    var scheduleScope: String {
        copy("The schedule applies to all eligible apps.",
             "定时刷新适用于所有符合条件的应用。", "排程重新整理適用於所有符合條件的應用程式。",
             "התזמון חל על כל היישומים המתאימים.",
             "Расписание действует для всех подходящих приложений.")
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
            return V3Localization.date(date, date: .abbreviated, time: .shortened, language: self)
        }
        let received = time(callback), started = time(attempt)
        return copy("Last background callback: \(received)\nLast refresh started (including manual): \(started)",
                    "上次后台唤醒：\(received)\n上次开始刷新（含手动）：\(started)",
                    "上次背景喚醒：\(received)\n上次開始重新整理（含手動）：\(started)",
                    "קריאת הרקע האחרונה: \(received)\nתחילת הרענון האחרון (כולל ידני): \(started)",
                    "Последний фоновый вызов: \(received)\nПоследний запуск обновления (включая ручной): \(started)")
    }
    func missedWindowSummary(_ callback: String?) -> String? {
        switch callback {
        case "true":
            return copy("A background task arrived on time, but no scheduled refresh started.",
                        "iOS 已唤醒应用，但刷新未启动。",
                        "iOS 已喚醒應用程式，但未開始重新整理。",
                        "התקבלה משימת רקע בזמן, אך הרענון המתוזמן לא התחיל.",
                        "Фоновая задача поступила вовремя, но обновление по расписанию не началось.")
        case "false":
            return copy("No background task was recorded during the scheduled window.",
                        "计划时段内未检测到后台唤醒。",
                        "排程時段內未偵測到背景喚醒。",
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
    var pairingAction: String { copy("Pair device", "导入配对文件", "匯入配對檔案", "צימוד", "Создать пару") }
    var pairingHelp: String {
        copy("Import a valid pairing file for this device to refresh.",
             "导入此设备的有效配对文件后即可刷新。", "匯入此裝置的有效配對檔案後即可重新整理。",
             "כדי לרענן, יש לייבא קובץ צימוד תקין למכשיר זה.",
             "Для обновления импортируйте действительный файл пары для этого устройства.")
    }
    var hiddenSourcesHelp: String {
        copy("Turn on Show Sources in Settings → Appearance & Language.",
             "请在「设置 → 外观与语言」中打开「显示源」。", "請在「設定 → 外觀與語言」中開啟「顯示來源」。",
             "המקורות מוסתרים. יש להפעיל את ״הצגת מקורות״ בהגדרות תחת מראה ושפה.",
             "Источники скрыты. Включите «Показывать источники» в настройках оформления и языка.")
    }
    func signingSummary(_ state: V3HostSigningState) -> String {
        switch state {
        case .compatible:
            return copy("Host signing matches the local setup", "主应用签名与本机配置匹配", "主應用程式簽署與本機設定相符",
                        "חתימת המארח תואמת להגדרות המקומיות", "Подпись хоста соответствует локальным настройкам")
        case .unknown:
            return copy("Host signing not checked", "主应用签名待检查", "主應用程式簽署待檢查",
                        "חתימת המארח טרם נבדקה", "Подпись хоста не проверена")
        case .refreshRequired:
            return copy("Host signing needs a refresh", "主应用签名需要刷新", "主應用程式簽署需要重新整理",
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
        if V3ContainerPlacement.isSecondary {
            Section { V3SecondaryContainerNotice() }
        } else {
            Section {
                accountLink
            }

            Section {
                pairingLink
                NavigationLink {
                    V3ConnectionView().environmentObject(sideStoreStatus)
                } label: {
                    row(Text("Connection"), icon: "network", color: .blue)
                }
                NavigationLink {
                    V3RefreshDetailView(status: sideStoreStatus)
                } label: {
                    row(Text("Refresh, Schedule and History"), icon: "clock.arrow.circlepath", color: .indigo)
                }
                Button {
                    NSLog("[V3_SETUP] OPEN source=settings")
                    sideStoreStatus.setupPresented = true
                } label: {
                    row(Text("Setup Assistant"), icon: "checklist", color: .teal)
                }
            } header: {
                Text(verbatim: displayLanguage.refreshGroupTitle)
            }
        }

        Section {
            page(Text("Apps and Data"), icon: "externaldrive.fill", color: .blue) {
                if !V3ContainerPlacement.isSecondary { sideStoreRows(.apps) }
                dataManagement
            }
            page(Text(verbatim: displayLanguage.behaviorTitle), icon: "hand.raised.fill", color: .teal) {
                behavior
            }
        } header: {
            Text(verbatim: displayLanguage.appsGroupTitle)
        }

        Section {
            page(Text(verbatim: displayLanguage.interfaceTitle), icon: "paintbrush.fill",
                 color: .orange, value: displayLanguage.nativeName) {
                V3LanguageSettingsSection()
                appearance
            }
            NavigationLink {
                LCGuestReturnSettings()
            } label: {
                row(Text(verbatim: displayLanguage.ui("Guest Controls")), icon: "chevron.backward.circle", color: .blue)
            }
        } header: {
            Text(verbatim: displayLanguage.appearanceGroupTitle)
        }

        Section {
            if sharedModel.multiLCStatus != 2 {
                DisclosureGroup {
                    certificateControls
                    Text(verbatim: displayLanguage.ui("lc.settings.jitLessDesc")).font(.footnote).foregroundColor(.secondary)
                } label: {
                    row(Text(verbatim: displayLanguage.ui("lc.settings.jitLess")), icon: "key.fill", color: .orange)
                }
            }
            page(Text("Guest Runtime"), icon: "cpu", color: .indigo) {
                if !V3ContainerPlacement.isSecondary { sideStoreRows(.runtime) }
                runtime
            }
        } header: {
            Text(verbatim: "LiveContainer").textCase(nil)
        }

        Section {
            if !V3ContainerPlacement.isSecondary {
                page(Text("Services"), icon: "server.rack", color: .indigo) {
                    sideStoreRows(.services)
                }
                page(Text("Diagnostics"), icon: "waveform.path.ecg", color: .pink) {
                    sideStoreRows(.diagnostics)
                }
            }
            if sharedModel.developerMode {
                page(Text("Developer Settings"), icon: "hammer.fill", color: .secondary) {
                    developerSettings
                }
            }
        } header: {
            Text("Advanced")
        }

        Section {
            page(Text("About"), icon: "info.circle.fill", color: .gray) {
                about
            }
        } footer: {
            // LC_VERSION
        }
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
                .modifier(LCReadableContent())
                .navigationTitle("Account and Signing")
                .navigationBarTitleDisplayMode(.inline)
        } label: {
            HStack(spacing: 12) {
                if !settingsTypeSize.isAccessibilitySize {
                    Image(systemName: "person.crop.circle.fill")
                        .font(.title2)
                        .frame(width: 28)
                        .foregroundColor(.accentColor)
                        .accessibilityHidden(true)
                }
                VStack(alignment: .leading, spacing: 4) {
                    Text("Account and Signing").font(.body.weight(.semibold))
                    if summary.isSuccess {
                        signingStatus
                    } else {
                        Label {
                            V3LocalizedText(summary.title)
                        } icon: { Image(systemName: summary.icon).foregroundColor(summary.tint) }
                        .font(.subheadline.weight(.medium))
                    }
                }
                .lineLimit(nil)
                .fixedSize(horizontal: false, vertical: true)
            }
            .padding(.vertical, 2)
            .frame(maxWidth: .infinity, alignment: .leading)
            .foregroundColor(.primary)
            .accessibilityElement(children: .combine)
        }
    }

    @ViewBuilder var signingStatus: some View {
        let state = sideStoreStatus.installedHostSigningState
        if let warning = certificateWarning {
            Label {
                V3LocalizedText(warning)
            } icon: { Image(systemName: "exclamationmark.triangle.fill").foregroundColor(.red) }
            .font(.subheadline.weight(.medium))
        } else {
            let color: Color = state == .compatible ? .green : (state == .unknown ? .secondary : .orange)
            Label {
                Text(verbatim: displayLanguage.signingSummary(state))
            } icon: {
                Image(systemName: state == .compatible ? "checkmark.circle.fill" :
                      (state == .unknown ? "questionmark.circle" : "exclamationmark.triangle.fill"))
                    .foregroundColor(color)
            }
            .font(.subheadline)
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
                .modifier(LCReadableContent())
                .navigationTitle(title)
                .navigationBarTitleDisplayMode(.inline)
        } label: {
            row(title, icon: icon, color: color, value: value)
        }
    }

    func row(_ title: Text, icon: String, color: Color, value: String? = nil) -> some View {
        LCListRow(title: title, icon: icon, color: color, value: value, minimumHeight: 28)
    }

    // Keep these buttons in the Form that owns the alerts and file importer.
    @ViewBuilder var certificateControls: some View {
        // LC_CERTIFICATE_CONTROLS
    }

    @ViewBuilder var dataManagement: some View {
        // LC_DATA_MANAGEMENT
    }

    @ViewBuilder var behavior: some View {
        // LC_BEHAVIOR
    }

    @ViewBuilder var appearance: some View {
        Section {
            Toggle(isOn: $showSources) {
                row(Text(verbatim: displayLanguage.showSourcesTitle), icon: "books.vertical.fill", color: .indigo)
            }
            .accessibilityIdentifier("settings.showSources")
        }
        // LC_APPEARANCE
    }

    @ViewBuilder var runtime: some View {
        // LC_RUNTIME
    }

    @ViewBuilder var about: some View {
        // LC_ABOUT
    }

    @ViewBuilder var developerSettings: some View {
        Section {
            // LC_DEVELOPER_SETTINGS
        } footer: {
            Text("lc.settings.injectLCItselfDesc".loc)
        }
        Section {
            Button(role: .destructive) {
                Task { await nukeSideStore() }
            } label: {
                Text("Nuke SideStore")
            }
            .alert(Text("Nuke SideStore"), isPresented: $fullResetAlert.show) {
                Button(role: .destructive) {
                    fullResetAlert.close(result: true)
                } label: { Text("Nuke SideStore") }
                Button("lc.common.cancel".loc, role: .cancel) {
                    fullResetAlert.close(result: false)
                }
            } message: {
                Text(verbatim: displayLanguage.fullResetWarning)
            }
        } footer: {
            Text(verbatim: displayLanguage.fullResetWarning)
        }
    }
}
