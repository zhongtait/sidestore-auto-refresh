// The packaged IPA retains its existing catalog. Only pass app-owned catalog
// keys here. Dynamic service messages must still go through V3Localization.prose.
extension V3AppLanguage {
    func ui(_ key: String) -> String {
        guard self == .simplifiedChinese || self == .traditionalChinese else {
            return V3Localization.string(key, language: self)
        }
        let hans = self == .simplifiedChinese
        switch key {
        case "Home": return hans ? "首页" : "首頁"
        case "lc.appList.hiddenApps": return hans ? "隐藏的应用" : "隱藏的應用程式"
        case "lc.appList.hideAppTip":
            return hans ? "在客体应用的设置里先开启「锁定App」，再开启「隐藏App」。" : "在客體應用程式的設定中先開啟「鎖定 App」，再開啟「隱藏應用程式」。"
        case "Acknowledge this uncertain attempt?":
            return hans ? "已核对这次安装的结果吗？" : "已核對這次安裝的結果嗎？"
        case "Some details are unavailable in the selected language.":
            return hans ? "请查看详情，核对操作结果。" : "請檢視詳細資訊，核對操作結果。"
        case "Next Expiry": return "最早到期"
        case "Not Connected": return hans ? "未连接 SideStore" : "尚未連線至 SideStore"
        case "Not available": return hans ? "暂无到期信息" : "暫無到期資訊"
        case "No sideloaded apps": return hans ? "暂无侧载应用" : "尚無側載應用程式"
        case "Last result": return hans ? "最近一次记录" : "最近一筆記錄"
        case "Last verified refresh: none": return hans ? "暂无验证成功的记录" : "尚無驗證成功的記錄"
        case "Scheduled refresh disabled": return hans ? "未开启定时刷新" : "未開啟排程重新整理"
        case "Automatic refresh needs checking": return hans ? "自动刷新已暂停，请检查上次结果" : "自動重新整理已暫停，請檢查上次結果"
        case "Host Refresh Awaiting Relaunch", "Awaiting host relaunch":
            return hans ? "请重新打开 LiveContainer 验证结果" : "請重新開啟 LiveContainer 驗證結果"
        case "Host refresh unverified": return hans ? "未能验证 LiveContainer 的续签结果" : "無法驗證 LiveContainer 的續簽結果"
        case "Host Refresh Failed": return hans ? "LiveContainer 刷新失败" : "LiveContainer 重新整理失敗"
        case "Host verified; app batch unconfirmed":
            return hans ? "LiveContainer 已续签，其他应用仍待确认" : "LiveContainer 已續簽，其他應用程式仍待確認"
        case "Host baseline unavailable":
            return hans ? "缺少上次到期时间，无法验证" : "缺少上次到期時間，無法驗證"
        case "Profile renewal verified", "Refresh verified": return hans ? "续签已验证" : "續簽已驗證"
        case "Profile-only renewal verified": return hans ? "仅描述文件已续期" : "僅描述檔已續期"
        case "Installed host profile expiration advanced":
            return hans ? "LiveContainer 描述文件已续期" : "LiveContainer 描述檔已續期"
        case "Installed; expiration unchanged": return hans ? "已安装，到期时间未延长" : "已安裝，到期時間未延長"
        case "Renewal not confirmed": return hans ? "续签结果待确认" : "續簽結果待確認"
        case "Completed": return hans ? "任务已结束" : "工作已結束"
        case "Refresh Deadline Missed": return hans ? "计划时段内未确认续签" : "排程時段內未確認續簽"
        case "Refresh already running": return hans ? "已有刷新任务在运行" : "已有重新整理工作在執行"
        case "User acknowledged uncertainty":
            return hans ? "已手动核对，续签仍未验证" : "已手動核對，續簽仍未驗證"
        case "Launch or resume": return hans ? "打开应用时" : "開啟應用程式時"
        case "Selected app refresh": return hans ? "单个应用刷新" : "單一應用程式重新整理"
        case "Background processing": return hans ? "后台任务" : "背景工作"
        case "Deadline watchdog": return hans ? "计划检查" : "排程檢查"
        case "Technical details": return hans ? "查看详情" : "檢視詳細資訊"
        case "Clear Selection": return hans ? "取消选择" : "取消選擇"
        case "Target time (local)": return hans ? "计划时间（本地）" : "排程時間（當地）"
        case "Enable optional deadline alarm": return hans ? "开启计划提醒" : "開啟排程提醒"
        case "A weekly schedule can be too late for free-account signing. Prefer daily refresh.":
            return hans ? "免费账户建议每天刷新，每周一次可能来不及续签。" : "免費帳號建議每天重新整理，每週一次可能來不及續簽。"
        case "Swipe right to reveal Delete, or use Select to delete several entries. Deleting history does not change refresh status or scheduled tasks.":
            return hans ? "右滑删除单条，点「选择」可批量删除。删除记录不影响签名或计划。" : "向右滑動可刪除一筆，點「選取」可刪除多筆。刪除記錄不影響簽署或排程。"
        case "Warnings require permission. A deadline warning asks you to check an unconfirmed refresh; it cannot diagnose a task that never ran.":
            return hans ? "请允许通知。收到提醒后，打开历史记录核对续签结果。" : "請允許通知。收到提醒後，開啟歷史記錄核對續簽結果。"
        case "Default Launch Screen": return hans ? "启动时打开" : "啟動時開啟"
        case "Start Collapsed": return hans ? "默认收起" : "預設收合"
        case "Guest Controls": return hans ? "返回按钮" : "返回按鈕"
        case "lc.settings.jitLess": return "免 JIT 模式"
        case "lc.settings.jitLessDesc": return hans ? "导入证书后，可在不启用 JIT 的情况下运行客体应用。" : "匯入憑證後，可在不啟用 JIT 的情況下執行客體應用程式。"
        case "lc.settings.jitlessDiagnose": return hans ? "免 JIT 模式诊断" : "免 JIT 模式診斷"
        case "lc.settings.dynamicColors.desc": return hans ? "应用横幅颜色跟随图标变化。" : "應用程式橫幅顏色會隨圖示變化。"
        case "lc.settings.FrameIcon": return hans ? "为快捷方式图标添加边框" : "為捷徑圖示加上邊框"
        case "lc.settings.FrameIconDesc": return hans ? "边框使用 LiveContainer 图标。" : "邊框使用 LiveContainer 圖示。"
        case "lc.settings.multiLC": return hans ? "管理多个 LiveContainer" : "管理多個 LiveContainer"
        case "lc.settings.multiLCDesc": return hans ? "多个 LiveContainer 可共用共享应用及其大部分数据和设置。" : "多個 LiveContainer 可共用共享應用程式及其大部分資料與設定。"
        case "lc.settings.multitaskDesc": return hans ? "先将应用转为共享应用，即可同时运行多个应用。" : "先將應用程式轉為共享應用程式，即可同時執行多個應用程式。"
        case "lc.settings.jitEnabler": return hans ? "JIT 启用工具" : "JIT 啟動器"
        case "lc.settings.JitDesc": return hans ? "部分 JIT 工具需要本地网络权限。" : "部分 JIT 工具需要區域網路權限。"
        case "lc.settings.silentSwitchApp": return hans ? "切换应用时不询问" : "切換應用程式時不詢問"
        case "lc.settings.silentSwitchAppDesc": return hans ? "直接切换会丢失未保存的数据。" : "直接切換會遺失未儲存的資料。"
        case "lc.settings.silentOpenWebPage": return hans ? "在当前应用中打开链接" : "在目前的應用程式中開啟連結"
        case "lc.settings.silentOpenWebPageDesc": return hans ? "开启后不再询问打开方式。" : "開啟後不再詢問開啟方式。"
        case "lc.settings.strictHidingDesc":
            return hans ? "开启后，在「应用」页连点三次「客体应用」标题并通过验证，才能查看隐藏应用。" : "開啟後，在「應用程式」頁連點三下「客體應用程式」標題並通過驗證，才能查看隱藏的應用程式。"
        case "lc.settings.dontSign": return hans ? "不为新应用签名" : "不為新應用程式簽署"
        case "lc.settings.dontSignDesc": return hans ? "开启期间安装的应用会保持未签名状态。" : "開啟期間安裝的應用程式會維持未簽署狀態。"
        default: return V3Localization.string(key, language: self)
        }
    }
}
