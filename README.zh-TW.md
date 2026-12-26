# LiveContainer + SideStore Auto-Refresh

<!-- README language selector -->
[English](README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [Русский](README.ru.md) · [עברית](README.he.md)
<!-- /README language selector -->


獨立的 LiveContainer + SideStore 建置版本，在統一介面中管理客體 App、簽署、安裝和裝置端重新簽署。

日常操作使用 **首頁 / 應用程式 / 來源 / 重新整理 / 設定**。首次安裝和配對需要電腦。支援的重新簽署方式使用 **Wi-Fi + 官方 LocalDevVPN**，不承諾只透過行動網路即可重新簽署。

這不是 [LiveContainer](https://github.com/LiveContainer/LiveContainer) 或 [SideStore](https://github.com/SideStore/SideStore) 的官方版本。

<a id="verification-status"></a>
## 下載

**[下載本儲存庫最新修補版](https://github.com/zhongtait/sidestore-auto-refresh/releases/latest)**

在發行頁面的 **Assets** 下下載 `LiveContainer-SideStore-v6.0.1.ipa`。安裝前，請核對該頁面或對應的 GitHub Actions 建置摘要中的 SHA-256。每個新版本都有獨立標籤，指向建置時使用的原始碼提交。

GitHub 的原始碼壓縮檔無法直接安裝。請查看版本說明，瞭解已知限制和實機測試範圍。

<a id="installation"></a>
## 安裝

需要受支援的 iPhone 或 iPad、電腦、用於簽署的 Apple Account、目前裝置的配對資料，以及 [iLoader 2.3.1 或更新版本](https://github.com/nab138/iloader/releases/latest)或相容的 IPA 安裝工具。

1. 下載上方 IPA。透過 USB 連接裝置，解鎖並信任電腦。Windows 使用者如有需要，請安裝 Apple 裝置驅動程式。
2. 在 iLoader 中選擇裝置，登入用於簽署的 Apple Account，然後選擇 **Installers → Import IPA**。選擇本專案的 IPA，不要使用安裝工具內建的原版 SideStore 或 LiveContainer 套件。
3. 保留必要的延伸功能，包括 **LiveProcess**。安裝完成前保持裝置連接並解鎖。
4. 如有提示，在 iOS **設定 → 一般 → VPN 與裝置管理**中信任開發者。開啟**隱私權與安全性 → 開發者模式**，重新啟動後確認。
5. 在 iLoader 中開啟 **Management → Manage Pairing File**，必要時重新掃描已安裝 App，然後對剛安裝的 App 選擇 **Place**。配對資料必須屬於這台裝置。

**配對檔案包含私密的裝置存取憑證。請勿將其放入問題回報、公開記錄或截圖。**

### 設定 LocalDevVPN

安裝 **Coxson Engineering LLC** 開發的官方 **[LocalDevVPN](https://apps.apple.com/us/app/localdevvpn/id6755608044)**。此方式不需要額外的 IKEv2/IPsec VPN。

1. 在 iOS **設定 → Wi-Fi → ⓘ** 中查看目前的 **IP 位址**和**子網路遮罩**。
2. 選擇**目前 Wi-Fi 同一子網路內兩個不同且未使用的 IPv4 位址**。不要使用手機、路由器、電腦或其他裝置的位址。請查看路由器的 DHCP 租約或用戶端清單；ping 沒有回應不能單獨證明位址未被使用。
3. 在 **LocalDevVPN → Settings → Network Configuration** 中填入 **Tunnel IP** 和 **Device IP**，兩者都使用 **`/32`**。
4. 開啟 **Allow Intermediate Addresses**，點選 **Done**，再點選 **Save & Apply**。
5. 連接 LocalDevVPN，在 **Session Details** 中確認位址已儲存。

範例僅適用於遮罩為 `255.255.255.0` 的 `192.168.1.x` 網路：如果位址未被使用，可以使用 `192.168.1.240/32` 和 `192.168.1.241/32`。請先核對自己的網路，不要直接照抄。

**切換到不同的 Wi-Fi 子網路後，請先更新兩個位址，再重新簽署。**

### 登入並重新簽署

一般手動登入使用外部 Mac Anisette 服務 `mac-ani.jkcoxson.com`，並在 Keychain 中保留其身分資訊。在登入的「進階診斷」中選擇「已設定的遠端伺服器」才會使用設定中選定的伺服器。請只使用你信任的服務，不要公開服務提供者的身分資料。

1. 連接 Wi-Fi 和 LocalDevVPN 後，開啟 **設定 → 帳號與簽署 → 使用 Apple ID 登入**。
2. 開啟 **重新整理 → 全部重新整理**，先手動重新簽署一次。
3. 在 **重新整理 → 歷史記錄** 中確認重新簽署已通過驗證。工作開始或交接不代表重新簽署成功。
4. 手動重新簽署成功後，在 **重新整理 → 排程** 中開啟 **排程重新整理**，選擇每六小時、每天或每週。
5. 在 iOS 中開啟背景 App 重新整理。如需重新簽署和到期提醒，請允許通知。

若只想重新簽署一個應用程式，開啟 **重新整理 → 選擇單一應用程式**，選取已啟用的側載應用程式，再點選 **重新整理**。點選 **取消選擇** 可恢復 **全部重新整理**。排程仍適用於所有符合條件的應用程式。

完成首次設定後，支援的重新簽署方式通常不需要保持電腦連接。**背景執行會盡力完成，但不保證準時：**實際執行時間由 iOS 決定。請在簽章到期前檢查最近一次已驗證的重新簽署結果，設定時間不是精確鬧鐘。

<a id="updating-without-losing-your-setup"></a>
## 安全更新

- 先備份重要的客體 App 資料，並閱讀[版本說明](https://github.com/zhongtait/sidestore-auto-refresh/releases/latest)。
- 使用**相同的簽署身分（Apple Account / Personal Team）和相符的識別碼**，覆蓋安裝到對應的現有 **LiveContainer** App。
- 保留必要的延伸功能，包括 **LiveProcess**。不要把刪除舊 App 當成一般更新步驟。
- 獨立 SideStore IPA 不能代替合併版 LiveContainer IPA。
- 不要為了嘗試修復問題而盲目重設帳號、App 或配對資料。

<a id="troubleshooting"></a>
## 疑難排解

修改資料前，請先檢查：

- 正確的 IPA 和建置版本、開發者信任、開發者模式及必要的延伸功能。
- 官方 LocalDevVPN 已連接，使用同一子網路內兩個未使用的 `/32` 位址，並已開啟 **Allow Intermediate Addresses**、執行 **Save & Apply**。
- 配對資料屬於目前裝置，且 **帳號與簽署** 已完成登入驗證。
- 錯誤所指的階段：網路/VPN、CoreDevice/RSD、配對、驗證、簽署或安裝。
- 自動重新簽署未執行時，先測試手動重新簽署，並檢查 iOS 背景 App 重新整理設定。

在 [Issues](https://github.com/NRG-Wardog/sidestore-auto-refresh/issues) 中提供建置版本、裝置型號與 iOS 版本、失敗操作及已移除私人資料的簡短錯誤。不要包含配對記錄、憑證、私密金鑰或未移除私人資料的裝置記錄。

### 遠端登入在第一步傳回 `-29004`

若診斷顯示 `phase=init`、`state=rejected`、`effective_ec=-29004`，Apple 已拒絕初始登入要求。HTTP 200 只表示收到了回應。若同時有 `generation_blob_input=absent` 和 `generation_blob_output=generated`，這次已產生新的 `adi.pb`。請先保留帳號、憑證、配對和現有快取。

使用「已設定的遠端伺服器」登入時，Client Info 來自 Anisette，登入 User-Agent 來自 SideSign 的 `grandSlam.userAgent`。診斷中的 `knownFamilyAgreement` 只表示類別相符。以下步驟可協助核對設定，無法確定 Apple 拒絕的原因。

1. 在 **設定 → 服務 → Anisette 伺服器** 關閉裝置端 Anisette 和離線模式，選擇你信任的伺服器。進入 **用戶端設定**，點選 **從所選伺服器取得**。核對 Client Info 和 User-Agent 後儲存。User-Agent 留空會保留原設定。
2. 先記下原本的登入 User-Agent。若兩者不同，可點選 **將已儲存的 User-Agent 用於登入** 並確認。此設定在不同伺服器間共用。舊版可在 **SideSign 設定** 中只修改 `grandSlam` 下的 `userAgent`，儲存後重新開啟核對。保留 `appleAuth` 和 `developerServices` 的原值。
3. 在 **帳號與簽署 → 使用 Apple ID 登入 → 進階診斷** 中只選 **已設定的遠端伺服器**，手動試一次。若仍失敗，請在 **SideSign 設定** 中還原記下的原值。請勿反覆提交或重設，也不要公開完整設定。

<a id="build-it-yourself"></a>
## 開發

本儲存庫維護合併 App 及其相依元件所需的建置指令碼、修補程式和測試。

建置使用[上游 v6.0.1 原版 IPA](https://github.com/NRG-Wardog/sidestore-auto-refresh/releases/download/v6.0.1/LiveContainer-SideStore-v6.0.1.ipa) 作為基礎（[上游版本說明](https://github.com/NRG-Wardog/sidestore-auto-refresh/releases/tag/v6.0.1)）。以下 SHA-256 僅供核對建置前的原版檔案。

`eaca3f28b32b4a14acc0b1bf16237348f528de18a6eed37552b80d65fb9f84d3`

- [文件](docs/README.md)
- [建置與測試指南](ci/README.md)
- [貢獻指南](CONTRIBUTING.md) · [安全](SECURITY.md)

各項檢查及其先決條件請見[貢獻指南](CONTRIBUTING.md)，並執行 `git diff --check`。完整驗證需要外部原始碼和原生工具鏈；原生 iOS 建置使用建置指南中說明的 macOS/Xcode 工作流程。

## 授權條款

除另有說明外，儲存庫原創內容採用 [MIT](LICENSE) 授權。上游元件保留各自的授權條款，請見[第三方聲明](THIRD_PARTY_NOTICES.md)。
