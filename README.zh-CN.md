# LiveContainer + SideStore Auto-Refresh

<!-- README language selector -->
[English](README.md) · [简体中文](README.zh-CN.md) · [繁體中文](README.zh-TW.md) · [Русский](README.ru.md) · [עברית](README.he.md)
<!-- /README language selector -->

**[新版界面操作指南](docs/USER_GUIDE.zh-CN.md)** · [隐藏功能和手势](docs/USER_GUIDE.zh-CN.md#隐藏功能和手势) · [全部错误码](docs/ERROR_CODES.zh-CN.md) · [离线查询](docs/ERROR_CODES.zh-CN.html) · [常见错误速查](docs/USER_GUIDE.zh-CN.md#常见错误速查)

独立的 LiveContainer + SideStore 构建，在统一界面中管理客体应用、签名、安装和设备端续签。

日常操作使用 **首页 / 应用 / 源 / 刷新 / 设置**。首次安装和配对需要电脑。受支持的续签方式使用 **Wi-Fi + 官方 LocalDevVPN**，不承诺仅使用蜂窝网络即可续签。

这不是 [LiveContainer](https://github.com/LiveContainer/LiveContainer) 或 [SideStore](https://github.com/SideStore/SideStore) 的官方发行版。

<a id="verification-status"></a>
## 下载

**[下载本仓库最新补丁版](https://github.com/zhongtait/sidestore-auto-refresh/releases/latest)**

在发行页的 **Assets** 下下载 `LiveContainer-SideStore-v6.0.1.ipa`。安装前，请核对该发行页或对应 GitHub Actions 构建摘要中的 SHA-256。每个新版本都有指向构建所用提交的独立标签。

GitHub 的源码压缩包不能直接安装。请查看发行说明，了解已知限制和真机测试范围。

<a id="installation"></a>
## 安装

需要受支持的 iPhone 或 iPad、电脑、用于签名的 Apple Account、当前设备的配对数据，以及 [iLoader 2.3.1 或更新版本](https://github.com/nab138/iloader/releases/latest)或兼容的 IPA 安装工具。

1. 下载上方 IPA。通过 USB 连接设备，解锁并信任电脑。Windows 用户如有需要，请安装 Apple 设备驱动。
2. 在 iLoader 中选择设备，登录用于签名的 Apple Account，然后选择 **Installers → Import IPA**。选择本项目的 IPA，不要使用安装工具自带的原版 SideStore 或 LiveContainer 包。
3. 保留必需的扩展，包括 **LiveProcess**。安装完成前保持设备连接并解锁。
4. 如有提示，在 iOS **设置 → 通用 → VPN 与设备管理**中信任开发者。开启**隐私与安全性 → 开发者模式**，重启后确认。
5. 在 iLoader 中打开 **Management → Manage Pairing File**，必要时重新扫描已安装应用，然后对刚安装的应用选择 **Place**。配对数据必须属于这台设备。

**配对文件包含私密的设备访问凭据。不要将其放入问题报告、公开日志或截图。**

<a id="localdevvpn"></a>
### 配置 LocalDevVPN

安装 **Coxson Engineering LLC** 开发的官方 **[LocalDevVPN](https://apps.apple.com/us/app/localdevvpn/id6755608044)**。此方式不需要额外的 IKEv2/IPsec VPN。

1. 在 iOS **设置 → Wi-Fi → ⓘ** 中查看当前 **IP 地址**和**子网掩码**。
2. 选择**当前 Wi-Fi 同一子网内两个不同且未使用的 IPv4 地址**。不要使用手机、路由器、电脑或其他设备的地址。请查看路由器的 DHCP 租约或客户端列表；ping 无响应不能单独证明地址空闲。
3. 在 **LocalDevVPN → Settings → Network Configuration** 中填写 **Tunnel IP** 和 **Device IP**，两者都使用 **`/32`**。
4. 开启 **Allow Intermediate Addresses**，点击 **Done**，再点击 **Save & Apply**。
5. 连接 LocalDevVPN，在 **Session Details** 中确认地址已保存。

示例仅适用于掩码为 `255.255.255.0` 的 `192.168.1.x` 网络：如果地址空闲，可以使用 `192.168.1.240/32` 和 `192.168.1.241/32`。请先核对自己的网络，不要直接照抄。

**切换到不同的 Wi-Fi 子网后，请先更新两个地址，再续签。**

<a id="router-loopback"></a>
### 路由器回环与 Loon（实验性）

在 iOS 26.4 及以上版本，如果路由器已配置同网段双地址回环，保持 Loon 连接，并开启 **设置 → 连接 → 使用本地 VPN**。路由器同时给其他应用提供的跨网段回环可以保留。

当同一条纯 IPv4 隧道在当前私有 Wi-Fi 子网内只有两个相邻的 `/32` 目标时，刷新会临时优先使用较大的地址，保留已保存的设备地址设置。识别到这对路由时，刷新不会拉起 LocalDevVPN。地址不明确时沿用内置 SideStore 的选址逻辑。

如果「全部刷新」失败，复制的诊断中 `router_loopback_pair=detected` 表示主应用发现了这对路由，`router_loopback_hint=registered` 表示内置服务已读回临时地址。实际连接仍取决于设备探测、配对和 CoreDevice 心跳。

### 登录并续签

常规手动登录使用外部 Mac Anisette 服务 `mac-ani.jkcoxson.com`，并在 Keychain 中保留其身份信息。在登录的「高级诊断」中选择「已配置的远程服务器」才会使用设置中选定的服务器。请只使用你信任的服务，不要公开服务提供方的身份数据。

1. 连接 Wi-Fi 并按上文选定的方式建立隧道，打开 **设置 → 账户与签名 → 使用 Apple ID 登录**。
2. 打开 **刷新 → 全部刷新**，先手动续签一次。
3. 在 **刷新 → 历史记录** 中确认续签已通过验证。任务开始或交接不代表续签成功。
4. 手动续签成功后，在 **刷新 → 计划** 中开启 **定时刷新**，选择每六小时、每天或每周。
5. 在 iOS 中开启后台 App 刷新。如需续签和到期提醒，请允许通知。

只续签一个应用时，打开 **刷新 → 选择单个应用**，选中已激活的侧载应用，再点 **刷新**。点 **取消选择** 可恢复 **全部刷新**。定时刷新始终适用于所有符合条件的应用。

完成首次设置后，受支持的续签方式通常无需保持电脑连接。**后台执行尽力而为，不保证准时运行：**实际运行时间由 iOS 决定。请在签名到期前检查最近一次已验证的续签结果，设定时间不是精确闹钟。

<a id="updating-without-losing-your-setup"></a>
## 安全升级

- 先备份重要的客体应用数据，并阅读[发行说明](https://github.com/zhongtait/sidestore-auto-refresh/releases/latest)。
- 使用**相同的签名身份（Apple Account / Personal Team）和匹配的标识符**，覆盖安装到对应的现有 **LiveContainer** 应用。
- 保留必需扩展，包括 **LiveProcess**。不要把卸载旧应用作为常规升级步骤。
- 独立 SideStore IPA 不能代替合并版 LiveContainer IPA。
- 不要为了尝试修复问题而盲目重置账户、应用或配对数据。

<a id="troubleshooting"></a>
## 故障排查

遇到 `SS-` 开头的错误，可查[错误码中文对照表](docs/ERROR_CODES.zh-CN.md)，或将[离线查询页](docs/ERROR_CODES.zh-CN.html)保存到本机，在浏览器中粘贴完整编号。登录报错还可展开「技术详细信息」查看 `server_code`。详见[看懂报错](docs/USER_GUIDE.zh-CN.md#看懂报错)。

修改数据前，请先检查：

- 准确的 IPA 和构建版本、开发者信任、开发者模式及必需扩展。
- 官方 LocalDevVPN 已连接，使用同一子网内两个空闲的 `/32` 地址，并已开启 **Allow Intermediate Addresses**、执行 **Save & Apply**。
- 配对数据属于当前设备，且 **账户与签名** 已完成登录认证。
- 报错所指的阶段：网络/VPN、CoreDevice/RSD、配对、认证、签名或安装。
- 自动续签未运行时，先测试手动续签，并检查 iOS 后台 App 刷新设置。

在 [Issues](https://github.com/NRG-Wardog/sidestore-auto-refresh/issues) 中提供构建版本、设备型号与 iOS 版本、失败操作及已脱敏的简短错误。不要包含配对记录、凭据、私钥或未脱敏的设备日志。

### 远程登录在第一步返回 `-29004`

如果诊断显示 `phase=init`、`state=rejected`、`effective_ec=-29004`，Apple 已拒绝初始登录请求。HTTP 200 仅表示收到了响应。若同时有 `generation_blob_input=absent` 和 `generation_blob_output=generated`，这次已经生成了新的 `adi.pb`。先保留账户、证书、配对和现有缓存。

在「已配置的远程服务器」登录中，Client Info 来自 Anisette，登录 User-Agent 来自 SideSign 的 `grandSlam.userAgent`。诊断中的 `knownFamilyAgreement` 只表示类别相符。可按以下步骤核对这两个设置，无法据此确定 Apple 拒绝的具体原因。

1. 在 **设置 → 服务 → Anisette 服务器** 关闭设备端 Anisette 和离线模式，选择你信任的服务器。进入 **客户端配置**，点 **从所选服务器获取**。核对 Client Info 和 User-Agent 后保存。User-Agent 留空会保留原设置。
2. 先记下原登录 User-Agent。两者不同时，可点 **将已保存的 User-Agent 用于登录** 并确认。此设置在不同服务器间共用。旧版可在 **SideSign 配置** 中仅修改 `grandSlam` 下的 `userAgent`，保存后重新打开核对。保留 `appleAuth` 和 `developerServices` 的原值。
3. 在 **账户与签名 → 使用 Apple ID 登录 → 高级诊断** 中只选 **已配置的远程服务器**，手动试一次。若仍失败，请在 **SideSign 配置** 中恢复记录的原值。不要反复提交或重置，也不要公开完整配置。

<a id="build-it-yourself"></a>
## 开发

本仓库维护合并应用及其依赖所需的构建脚本、补丁和测试。

构建以[上游 v6.0.1 原版 IPA](https://github.com/NRG-Wardog/sidestore-auto-refresh/releases/download/v6.0.1/LiveContainer-SideStore-v6.0.1.ipa) 为基础（[上游发行说明](https://github.com/NRG-Wardog/sidestore-auto-refresh/releases/tag/v6.0.1)）。以下 SHA-256 仅用于校验构建前的原版文件。

`eaca3f28b32b4a14acc0b1bf16237348f528de18a6eed37552b80d65fb9f84d3`

- [文档](docs/README.md)
- [构建与测试指南](ci/README.md)
- [贡献指南](CONTRIBUTING.md) · [安全](SECURITY.md)

具体检查及其前提条件见[贡献指南](CONTRIBUTING.md)，并运行 `git diff --check`。完整验证需要外部源码检出和原生工具链；原生 iOS 构建使用构建指南中说明的 macOS/Xcode 工作流程。

## 许可证

除另有说明外，仓库原创内容采用 [MIT](LICENSE) 许可证。上游组件保留各自的许可证，参见[第三方声明](THIRD_PARTY_NOTICES.md)。
