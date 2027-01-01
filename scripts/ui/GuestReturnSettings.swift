// Compiled in LCSettingsView.swift. Defaults are shared with both guest presenters.
private struct LCGuestReturnSettings: View {
    @Environment(\.locale) private var locale
    @Environment(\.accessibilityReduceTransparency) private var reduceTransparency
    // LC_RETURN_BINDINGS
    @AppStorage("LCGuestReturnMode", store: UserDefaults.lcShared()) private var mode = 0
    @AppStorage("LCGuestReturnDelay", store: UserDefaults.lcShared()) private var delay = 3
    @AppStorage("LCGuestReturnStyle", store: UserDefaults.lcShared()) private var style = 0
    @AppStorage("LCGuestReturnOpacity", store: UserDefaults.lcShared()) private var opacity = 0.75
    @AppStorage("LCGuestReturnFreePosition", store: UserDefaults.lcShared()) private var freePosition = false
    @AppStorage("LCGuestReturnForgetPosition", store: UserDefaults.lcShared()) private var forgetPosition = false
    @AppStorage("LCGuestReturnNoHaptics", store: UserDefaults.lcShared()) private var noHaptics = false
    @State private var previewTab = false
    @State private var confirmReset = false

    // LC_RETURN_COLOR_BINDING
    private var language: V3AppLanguage { .resolve(locale.identifier) }
    private func t(_ english: String, _ simplified: String, _ traditional: String,
                   _ hebrew: String, _ russian: String) -> String {
        switch language {
        case .english: return english
        case .simplifiedChinese: return simplified
        case .traditionalChinese: return traditional
        case .hebrew: return hebrew
        case .russian: return russian
        }
    }
    private var resetTitle: String {
        t("Restore Defaults", "恢复默认设置", "回復預設設定", "שחזור ברירות מחדל", "Восстановить настройки")
    }
    private var back: String { t("Back", "返回", "返回", "חזרה", "Назад") }
    private var preview: some View {
        let text = style == 2 ? "LC" : back
        let ink = returnCustomColors ? returnColorBinding($returnTintRGB).wrappedValue : Color.white
        let dark = Color(white: 0.12)
        let base = returnCustomColors && !previewTab ? returnColorBinding($returnBackgroundRGB).wrappedValue : dark
        let iconOnly = previewTab || style == 1
        return ZStack(alignment: .trailing) {
            LinearGradient(colors: [Color(red: 0.16, green: 0.26, blue: 0.38), .black],
                           startPoint: .topLeading, endPoint: .bottomTrailing)
            if !hideReturnControl {
                Button { previewTab.toggle() } label: {
                    HStack(spacing: 5) {
                        Image(systemName: "chevron.backward").font(.system(size: previewTab ? 10 : 14, weight: .semibold))
                        if !iconOnly { Text(verbatim: text).font(.system(size: 14, weight: .semibold)) }
                    }
                    .foregroundColor(ink.opacity(previewTab ? 0.8 : 1))
                    .frame(minWidth: previewTab ? 14 : iconOnly ? 32 : 68, minHeight: 32)
                    .background(base.opacity(previewTab ? opacity * 0.65 : opacity))
                    .background {
                        if reduceTransparency { dark }
                        else { Capsule().fill(.ultraThinMaterial) }
                    }
                    .clipShape(Capsule())
                    .overlay(Capsule().stroke(Color.white.opacity(0.28), lineWidth: 0.5))
                    .frame(minWidth: 44, minHeight: 44, alignment: .trailing)
                    .contentShape(Rectangle())
                }
                .buttonStyle(.plain)
                .padding(.trailing, previewTab ? 0 : 10)
                .accessibilityLabel(Text(verbatim: t("Preview", "预览", "預覽", "תצוגה מקדימה", "Предпросмотр")))
            }
        }
        .frame(height: 116)
        .listRowInsets(EdgeInsets())
    }

    private var display: some View {
        Section {
            Toggle("Show Return Button", isOn: Binding(get: { !hideReturnControl }, set: { hideReturnControl = !$0 }))
            if !hideReturnControl {
                Picker(selection: $mode) {
                    Text(verbatim: t("Smart", "智能隐藏", "智慧隱藏", "חכם", "Автоматически")).tag(0)
                    Text(verbatim: t("Always visible", "始终显示", "永遠顯示", "הצגה קבועה", "Всегда видна")).tag(1)
                    Text(verbatim: t("Collapse to edge", "自动收起", "自動收合", "כיווץ לקצה", "Свернуть к краю")).tag(2)
                    Text(verbatim: t("Fully hide", "完全隐藏", "完全隱藏", "הסתרה מלאה", "Скрыть полностью")).tag(3)
                } label: { Text(verbatim: t("Display mode", "显示模式", "顯示模式", "מצב תצוגה", "Режим показа")) }
                if mode != 1 {
                    Picker(selection: $delay) {
                        ForEach([3, 5, 10], id: \.self) { n in
                            Text(verbatim: String(n) + t(" s", " 秒", " 秒", " שנ׳", " с")).tag(n)
                        }
                    } label: { Text(verbatim: t("Portrait delay", "竖屏等待时间", "直向等待時間", "השהיה לאורך", "Задержка по вертикали")) }
                    Toggle(isOn: $returnStartsCollapsed) { Text(verbatim: language.ui("Start Collapsed")) }
                }
            }
        } header: {
            Text(verbatim: t("Display", "显示", "顯示", "תצוגה", "Отображение"))
        } footer: {
            if !hideReturnControl && mode != 1 {
                Text(verbatim: mode == 0 ? t("Collapses in portrait. Hides after 1.5 s in landscape.",
                    "竖屏收起到边缘，横屏 1.5 秒后完全隐藏。", "直向收合至邊緣，橫向 1.5 秒後完全隱藏。",
                    "לאורך הכפתור מתכווץ. לרוחב הוא מוסתר לאחר 1.5 שניות.", "По вертикали сворачивается, по горизонтали скрывается через 1,5 с.") :
                    t("Landscape delay is 1.5 s.", "横屏等待时间为 1.5 秒。", "橫向等待時間為 1.5 秒。", "לרוחב ההשהיה היא 1.5 שניות.", "По горизонтали задержка 1,5 с."))
            }
        }
    }

    private var appearance: some View {
        Section {
            Picker(selection: $style) {
                Text(verbatim: t("Classic", "经典返回", "經典返回", "קלאסי", "Классическая")).tag(0)
                Text(verbatim: t("Arrow only", "仅箭头", "僅箭頭", "חץ בלבד", "Только стрелка")).tag(1)
                Text(verbatim: "LC").tag(2)
            } label: { Text(verbatim: t("Button style", "按钮样式", "按鈕樣式", "סגנון", "Стиль кнопки")) }
            VStack(alignment: .leading, spacing: 4) {
                let title = t("Opacity", "不透明度", "不透明度", "אטימות", "Непрозрачность")
                let percent = opacity.formatted(.percent.precision(.fractionLength(0)).locale(locale))
                LCValueRow(Text(verbatim: title)) { Text(verbatim: percent).monospacedDigit() }
                    .accessibilityHidden(true)
                Slider(value: $opacity, in: 0.35...1, step: 0.05) { Text(verbatim: title) }
                    .labelsHidden()
                    .accessibilityLabel(Text(verbatim: title))
                    .accessibilityValue(Text(verbatim: percent))
            }
            Toggle("Use Custom Colors", isOn: $returnCustomColors)
            if returnCustomColors {
                ColorPicker("Icon Color", selection: returnColorBinding($returnTintRGB), supportsOpacity: false)
                ColorPicker("Button Background", selection: returnColorBinding($returnBackgroundRGB), supportsOpacity: false)
            }
        } header: { Text(verbatim: t("Appearance", "外观", "外觀", "מראה", "Оформление")) }
    }

    private var interaction: some View {
        Section {
            Toggle(isOn: Binding(get: { !freePosition }, set: { freePosition = !$0 })) {
                Text(verbatim: t("Snap to edge", "自动吸附边缘", "自動吸附邊緣", "הצמדה לקצה", "Привязка к краю"))
            }
            Toggle(isOn: Binding(get: { !noHaptics }, set: { noHaptics = !$0 })) {
                Text(verbatim: t("Haptics", "触感反馈", "觸覺回饋", "משוב מישושי", "Тактильный отклик"))
            }
            Toggle(isOn: Binding(get: { !forgetPosition }, set: { forgetPosition = !$0 })) {
                Text(verbatim: t("Remember position", "记住按钮位置", "記住按鈕位置", "זכירת מיקום", "Запомнить положение"))
            }
        } header: {
            Text(verbatim: t("Interaction", "交互", "互動", "אינטראקציה", "Управление"))
        } footer: {
            Text(verbatim: t("Drag to move. Tap the tab or swipe inward at the same height to reveal. Tap Back to return.",
                "拖动可调整位置。轻点边缘箭头，或从按钮所在高度向内滑动即可展开。再点「返回」回到主应用。",
                "拖曳可調整位置。點一下邊緣箭頭，或從按鈕所在高度向內滑動即可展開。再點「返回」回到主程式。",
                "גררו להזזה. הקישו על הלשונית או החליקו פנימה באותו גובה להצגה. הקישו לחזרה.",
                "Перетащите кнопку. Нажмите на вкладку или проведите от края на той же высоте. Нажмите «Назад»."))
        }
    }

    private func reset() {
        mode = 0
        style = 0
        delay = 3
        opacity = 0.75
        hideReturnControl = false
        returnStartsCollapsed = false
        returnCustomColors = false
        returnTintRGB = 0x007AFF
        returnBackgroundRGB = 0xF2F2F7
        freePosition = false
        forgetPosition = false
        noHaptics = false
        previewTab = false
        for base in ["LCReturnControlPosition", "LCDirectReturnControlPosition"] {
            for suffix in ["", "Portrait", "Landscape"] {
                UserDefaults.lcShared().removeObject(forKey: base + suffix)
            }
        }
        UserDefaults.lcShared().removeObject(forKey: "LCGuestReturnHintSeen")
    }

    var body: some View {
        Form {
            if !hideReturnControl {
                Section { preview } footer: {
                    Text(verbatim: t("Tap the preview to switch between the button and the edge tab.",
                        "轻点预览按钮可切换展开和收起效果。", "點一下預覽按鈕可切換展開與收合效果。",
                        "הקישו על התצוגה המקדימה כדי לעבור בין המצבים.", "Нажмите кнопку в примере, чтобы свернуть или развернуть её."))
                }
            }
            display
            if !hideReturnControl {
                appearance
                interaction
            }
            Section {
                Button(role: .destructive) { confirmReset = true } label: { Text(verbatim: resetTitle) }
                    .confirmationDialog(Text(verbatim: resetTitle), isPresented: $confirmReset) {
                        Button(role: .destructive, action: reset) { Text(verbatim: resetTitle) }
                    }
            }
        }
        .onChange(of: mode) { if $0 == 1 { returnStartsCollapsed = false } }
        .onChange(of: style) { _ in previewTab = false }
        .modifier(LCReadableContent())
        .navigationTitle(Text(verbatim: language.ui("Guest Controls")))
        .navigationBarTitleDisplayMode(.inline)
    }
}
