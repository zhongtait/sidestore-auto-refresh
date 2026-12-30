# LiveContainer + SideStore 错误码中文对照表

[返回操作指南](USER_GUIDE.zh-CN.md) · [离线查询页](ERROR_CODES.zh-CN.html) · [常见处理步骤](USER_GUIDE.zh-CN.md#常见错误速查)

**先看完整编号。** 本表覆盖合并版 v6.0.2 所用的 127 个固定编号和 264 个组合字段。可在本页搜索编号或关键字。要直接翻译整串组合码，请将离线查询页保存到本机，用浏览器打开，粘贴编号即可。GitHub 预览只显示 HTML 源码。

| 看到的格式 | 去哪里查 |
| --- | --- |
| 末尾是 D 加三位数字 | [D001 至 D107](#本地提示) 按末尾数字排序，整行是一条完整提示。 |
| 含 NATIVE、GUEST 或 UNKNOWN | [界面和启动提示](#界面和启动提示) 有些编号只能定位出错页面。 |
| 以 SS 开头，中间有 C 加两位数字 | [组合码读法](#组合码读法) 先看阶段和 C，再查出现的其他字段。 |
| 技术详情中的英文或数字 | [诊断附表](#诊断附表) 包含服务端、刷新、证书、描述文件和连接等信息。 |

**操作结果未确认时，先核对设备。** 检查应用是否已安装、到期时间和「首页 → 历史记录」。登录问题先看「设置 → 账户与签名」。避免连续提交、清空数据或撤销证书。求助时提供编号、操作步骤和版本即可，请勿公开完整日志、账号、验证码、配对文件或密钥。

## 组合码读法

`SS-阶段-Cxx[-Sxx][-Fxx][-Txx][-Lxx][-Vxx][-Pxx][-Axx]`

方括号表示可省略。程序根据实际拿到的信息逐段拼接，缺少某段时不能推断它的值。这些字段有适用条件，任意拼接出来的字符串未必会出现。下表逐项列出程序能生成的字段。

[阶段](#阶段) · [C 结果](#c-结果) · [S 步骤](#s-步骤) · [F 原因](#f-原因) · [T 底层错误](#t-底层错误) · [L 启动](#l-启动) · [V 安装验证](#v-安装验证) · [P 开发者会话](#p-开发者会话) · [A 登录](#a-登录)

| 完整示例 | 中文解读 |
| --- | --- |
| `SS-AUTH-C11-S03-T01-A00` | 登录失败。在向 Apple 验证身份时，SideSign 收到了服务器报错，具体登录原因未知。展开「技术详细信息」查看 `server_code`。不能据此认定密码错误。 |
| `SS-HEART-C11-S36` | 刷新前检查设备连接时，心跳检测失败。检查 Wi-Fi 和隧道连接。 |
| `SS-SIGN-C01` | 签名功能当前不可用。导入证书时遇到此码，先核对当前账户和选用的证书。 |
| `SS-AUTH-C11` | 账户认证失败。提交验证码后出现时，可能是验证结果未确认，先重新加载登录状态。 |
| `SS-PROV-C11` | 设备配置失败。核对团队和证书，再按页面提示重试设备配置。 |
| `SS-CMD-C11` | 操作失败。无法判断是否已生效时，先重新加载状态再决定是否重试。 |

同一份诊断可能同时有 `visible_error_id`（页面提示）、`diagnostic_code`（本次错误）和 `underlying_diagnostic_code`（底层错误）。可以分别查阅。部分登录提示会用组合码替换本地编号。

## 本地提示

### D001 至 D107

以下是界面和服务登记的完整本地编号。部分提示只在旧记录或特定流程中出现，例如新版刷新页已将 D098 改为直接显示核对指引。

| 编号 | 中文提示 | 建议操作 |
| --- | --- | --- |
| `SS-CAT-D001` | 应用不在 SideStore 应用库中 | 重新加载「已侧载」，确认安装来源 |
| `SS-CMD-D002` | 无法解除上次操作的恢复限制 | 重新连接后按恢复提示核对 |
| `SS-VERIFY-D003` | 无法解除刷新暂停状态 | 重新连接后核对刷新结果 |
| `SS-CMD-D004` | 已有其他操作在运行 | 等它结束或确认取消成功 |
| `SS-READY-D005` | SideStore 仍在加载 | 等当前请求结束 |
| `SS-IPA-D006` | 选中的文件为空或过大，无法传给服务 | 检查 IPA 大小和下载是否完整 |
| `SS-IPA-D007` | 无法访问共享文件夹 | 检查连接并重新连接 SideStore |
| `SS-IPA-D008` | 临时文件区已满或不可用 | 完成待处理的导入，检查可用空间 |
| `SS-CMD-D009` | 其他操作尚未结束，不能安装新应用 | 等待结束或确认取消成功 |
| `SS-CMD-D010` | 上次安装仍在确认 | 等待结果，勿重复安装 |
| `SS-IPA-D011` | 无法打开 IPA 文件选择器 | 重新点「使用 SideStore 安装」 |
| `SS-CMD-D012` | 无法打开安装页面，本次请求已清除 | 重新进入安装页面 |
| `SS-CMD-D013` | 没有可取消的安装会话 | 停留在当前页，重新加载操作状态 |
| `SS-CMD-D014` | 未确认设备操作已停止，已保留 IPA 和会话 | 检查设备或重试取消 |
| `SS-CMD-D015` | 仍无法确认安装已停止，未开始新安装 | 重新连接后重试取消 |
| `SS-CMD-D016` | 无法打开应用 | 确认应用仍在设备上 |
| `SS-CAT-D017` | 无法加载源目录 | 检查网络和源地址，再刷新源 |
| `SS-SAVE-D018` | 设置是否保存成功尚未确认 | 重新打开设置核对实际值 |
| `SS-CMD-D019` | 操作可能还在运行，临时 IPA 已保留 | 重新连接并确认结果后再清理 |
| `SS-CMD-D020` | 保存的操作标识无效 | 先在设备上核对实际状态 |
| `SS-CMD-D021` | 无法确认当前操作的结果 | 重新加载状态并检查设备 |
| `SS-CMD-D022` | 无法解除上次操作的恢复限制 | 继续等待，再核对设备 |
| `SS-CMD-D023` | 上次操作结果仍未知 | 核对设备后按恢复提示处理 |
| `SS-CMD-D024` | 已按设备核对结果结束操作，仍无法确认原操作的结果 | 核对设备上的应用及有效期，避免重复安装 |
| `SS-MULTI-D001` | 当前为分身，不能在此管理侧载应用 | 打开最先安装的 LiveContainer 进行安装、刷新或管理 |
| `SS-AUTH-D024` | 需要先登录 | 在「账户与签名」登录后再操作 |
| `SS-SOURCE-D025` | 安装前需要添加应用源 | 在「源」中核对并添加该来源 |
| `SS-CMD-D026` | 无法确认操作是否停止 | 检查操作状态再继续 |
| `SS-CMD-D027` | 尚未收到操作停止的确认 | 等待确认，避免重复提交 |
| `SS-XPC-D028` | 与服务通信时未确认停止，操作可能还在运行 | 重新连接并查看任务 |
| `SS-CMD-D029` | 上次操作是否停止未知，已保留临时 IPA | 先确认设备状态 |
| `SS-SAVE-D030` | 签名信息的保存结果仍未验证 | 查看账户和证书的存储诊断 |
| `SS-SAVE-D031` | 无法验证已保存的账户状态 | 重新加载账户状态并查看存储诊断 |
| `SS-AUTH-D032` | 已登录，但验证或设备配置的回复未确认 | 先取消未确认的会话 |
| `SS-AUTH-D033` | 无法重试设备配置，账户状态也未确认 | 到「账户与签名」重新加载状态 |
| `SS-AUTH-D034` | 账户状态数据未通过校验 | 重新加载状态 |
| `SS-AUTH-D035` | 无法确认当前账户 | 重新加载后核对账户 |
| `SS-AUTH-D036` | 账户状态已确认，但本次登录是否结束未知 | 先取消未确认的会话 |
| `SS-AUTH-D037` | 无法确认本次登录结果 | 先取消未确认的会话 |
| `SS-AUTH-D038` | 无法确认账户状态 | 重新加载状态再决定是否登录 |
| `SS-AUTH-D039` | 登录请求失败，原因未知 | 查看登录诊断和服务器返回码 |
| `SS-AUTH-D040` | 登录超时 | 确认旧会话已结束，再发起登录 |
| `SS-AUTH-D041` | 验证会话已过期 | 重新登录并获取新验证码 |
| `SS-SAVE-D042` | 账户或证书的本地保存结果未验证，设置已暂停 | 查看存储诊断，先解决保存问题，勿反复登录 |
| `SS-PAIR-D043` | 无法确认配对文件状态 | 在设置中重新检查配对 |
| `SS-VERIFY-D044` | 测试刷新未完成，原因未知 | 查看历史记录和操作日志 |
| `SS-CMD-D045` | 已有刷新任务，测试刷新未启动 | 等当前刷新结束 |
| `SS-VERIFY-D046` | 暂无已验证的结果 | 在「刷新」查看进度 |
| `SS-CMD-D047` | 刷新未启动 | 检查其他任务、连接和配对 |
| `SS-VERIFY-D048` | 刷新失败，未取得可显示的具体原因 | 查看历史记录和操作日志 |
| `SS-VERIFY-D049` | 服务报告刷新完成，但本次结果未验证 | 核对设备上的应用和到期时间 |
| `SS-CMD-D050` | 无法确认应用已移除或删除操作已停止 | 核对设备上是否仍有此应用 |
| `SS-CMD-D051` | 设备操作是否停止尚未确认 | 等待并重新加载操作状态 |
| `SS-VERIFY-D052` | 主应用描述文件已刷新，需重新打开才能确认 | 重新打开 LiveContainer 核对 |
| `SS-VERIFY-D053` | 无法读取之前的主应用描述文件，后台续签未能验证 | 查看刷新历史和到期时间 |
| `SS-VERIFY-D054` | 刷新后主应用描述文件的有效期尚未延长 | 重新打开 LiveContainer 查看历史 |
| `SS-CMD-D055` | iOS 未能注册全部后台刷新任务，自动刷新不可用 | 先手动全部刷新，检查后台权限 |
| `SS-CMD-D056` | iOS 未接受下一次后台刷新请求 | 检查系统后台 App 刷新，必要时手动刷新 |
| `SS-VERIFY-D057` | 交接记录或旧数据不完整，主应用续签无法验证 | 查看历史和到期时间 |
| `SS-VERIFY-D058` | 替换后主应用描述文件的有效期未延长，未记为成功 | 核对设备后手动重试 |
| `SS-SAVE-D059` | 无法打开共享刷新存储，本次启动无法读取计划状态 | 可手动全部刷新，稍后重新打开应用 |
| `SS-AUTH-D060` | 退出后返回的账户信息不足，无法确认已退出 | 重新加载「账户与签名」 |
| `SS-NET-D061` | 无法连接 SideJIT 服务器 | 检查地址和网络 |
| `SS-VERIFY-D062` | 无法检查已安装的主应用签名 | 重新加载状态 |
| `SS-VERIFY-D063` | 主应用签名已过期或与当前配置不符 | 完成账户和证书设置后测试刷新 |
| `SS-CMD-D064` | 操作失败，没有更具体的错误 | 查看操作日志 |
| `SS-CMD-D065` | 另一项 SideStore 操作仍在运行，本次未启动 | 等前一项结束 |
| `SS-CMD-D066` | 未确认操作是否启动，可能仍在运行 | 先核对设备，勿重复操作 |
| `SS-CMD-D067` | 操作未能启动，应用处理流程未执行 | 检查服务状态后重试 |
| `SS-CMD-D068` | 操作会话已不可用，设备端结果未知 | 直接核对设备 |
| `SS-AUTH-D069` | 登录超时，当前没有已登录的账户 | 重新发起登录 |
| `SS-AUTH-D070` | 本次登录流程未完成，已通过认证但设备配置未完成 | 检查账户并继续设备配置 |
| `SS-AUTH-D071` | 本次登录流程未完成，服务显示已有账户登录 | 核对当前账户 |
| `SS-AUTH-D072` | 登录流程超时，认证已通过但设备配置未完成 | 查看是否可重试设备配置 |
| `SS-AUTH-D073` | 登录流程超时，服务显示已有账户登录 | 核对当前账户 |
| `SS-AUTH-D074` | 本次登录结果未确认，已通过认证但配置未完成 | 重新加载状态再继续配置 |
| `SS-AUTH-D075` | 本次登录结果未确认，服务显示已有账户登录 | 核对当前账户，勿重复提交 |
| `SS-AUTH-D076` | 验证会话过期，已通过认证但设备配置未完成 | 重新加载状态并继续配置 |
| `SS-AUTH-D077` | 验证会话过期，服务显示已有账户登录 | 核对账户，勿再使用旧验证码 |
| `SS-AUTH-D078` | 另一个登录会话正在进行，当前请求与它不匹配 | 等待结束再重新加载 |
| `SS-AUTH-D079` | 活动登录会话已失效，账户和配置状态未知 | 重新加载状态 |
| `SS-AUTH-D080` | 保存的设备配置会话已不可用 | 到「账户与签名」重新登录后继续 |
| `SS-AUTH-D081` | 登录会话已失效，账户状态未知 | 重新加载状态后再登录 |
| `SS-AUTH-D082` | 无法预留接收回复的空间，配置重试未启动 | 等当前请求结束再重试 |
| `SS-AUTH-D083` | Apple 登录成功，但设备配置超时 | 检查账户后继续设备配置 |
| `SS-CMD-D084` | 确认取消之前安装已失败 | 查看本次安装的具体错误 |
| `SS-CMD-D085` | 上次安装是否停止尚未确认，未启动新安装 | 重试取消并检查设备 |
| `SS-SAVE-D086` | 无法读取恢复记录 | 先检查设备，再按顶部恢复提示处理 |
| `SS-CMD-D087` | 上次请求结果未解决 | 查看顶部恢复提示，勿重复提交 |
| `SS-CMD-D088` | 上次操作未完成核对 | 通过顶部提示继续查询或核对设备后确认 |
| `SS-AUTH-D089` | 验证无法继续 | 更换验证方式或取消登录 |
| `SS-SAVE-D090` | Apple 已创建证书，但本机签名副本未通过验证 | 重新加载证书列表，勿重复创建 |
| `SS-SAVE-D091` | 证书创建已结束，本机签名副本尚未确认 | 重新加载证书列表再决定是否创建 |
| `SS-AUTH-D092` | 服务显示已登录，但登录请求是否停止未知 | 先重试取消并核对账户 |
| `SS-AUTH-D093` | 登录请求是否停止未知 | 先重试取消 |
| `SS-AUTH-D094` | 登录凭据已清除，但账户或团队仍显示启用 | 重新加载账户与团队状态 |
| `SS-AUTH-D095` | 仍显示已登录，退出未确认 | 重新加载账户状态 |
| `SS-NET-D096` | Wi-Fi 不可用 | 连接 Wi-Fi 后再操作 |
| `SS-SIGN-D097` | 无法验证免 JIT 证书状态 | 在「设置 → 免 JIT 模式」检查证书 |
| `SS-VERIFY-D098` | 上次刷新结果不确定，自动重试已暂停 | 核对安装和到期时间，再按提示确认 |
| `SS-PROV-D099` | 保存的配置会话已失效 | 进入「账户与签名」重新认证 |
| `SS-PROV-D100` | 另一次登录或配置仍在进行 | 等它结束，重新加载状态再试 |
| `SS-PROV-D101` | 已登录，保存的配置会话不可用 | 使用同一 Apple ID 重新登录完成配置 |
| `SS-PROV-D102` | 已有登录或配置任务，本次请求未开始 | 等当前任务结束再重新加载 |
| `SS-PROV-D103` | 已登录但缺少可用的配置会话 | 到「账户与签名」重新登录后继续 |
| `SS-PROV-D104` | 重试配置的结果未确认，上次确认时仍为已登录 | 重新加载状态后再试 |
| `SS-PROV-D105` | 本次 SideStore 会话尚未验证设备配置 | 完成设置以验证 |
| `SS-PROV-D106` | 设备配置未完成 | 继续设置，或稍后回到设置助理 |
| `SS-PROV-D107` | 已登录但配置未完成，上次登录尝试仍未确认 | 可在新会话中重试设备配置 |

### 界面和启动提示

NATIVE 通常只指出报错位置，具体原因请看编号上方的原始信息。UNKNOWN 表示没有可用的细分编号。

| 编号 | 中文含义 |
| --- | --- |
| `SS-NATIVE-APP-LIST` | 应用列表操作出错。检查所选应用和文件。 |
| `SS-NATIVE-BANNER` | 应用卡片操作出错。查看卡片的原始提示。 |
| `SS-NATIVE-APP-SETTINGS` | 单个应用的设置操作出错。重新打开该应用的设置核对。 |
| `SS-NATIVE-CONTAINER` | 数据容器操作出错。确认所选容器并保留原有数据。 |
| `SS-NATIVE-STORAGE` | 存储管理出错。检查可用空间和文件访问权限。 |
| `SS-NATIVE-DATA` | 数据管理操作出错。核对数据和备份状态。 |
| `SS-NATIVE-SETTINGS` | 设置页操作出错。根据原提示核对相应设置。 |
| `SS-NATIVE-SIGNING` | 签名诊断出错。核对证书状态和原始提示。 |
| `SS-NATIVE-SOURCE` | 应用源操作出错。检查源地址和连接。 |
| `SS-NATIVE-TWEAKS` | 插件管理出错。核对插件文件和兼容性。 |
| `SS-NATIVE-TWEAK-LOAD` | 插件加载失败。查看提示中提到的插件。 |
| `SS-NATIVE-DOWNLOAD` | 网页下载出错。检查链接、网络和空间。 |
| `SS-NATIVE-ROOT` | 主界面处理请求时出错。检查触发提示的操作。 |
| `SS-GUEST-EXIT` | 客体应用尚未完成启动就退出了（LiveContainerReturn 410）。检查该应用的兼容性和启动设置。 |
| `SS-GUEST-UNKNOWN` | 客体应用启动失败，未识别具体原因。查看启动提示和日志。 |
| `SS-REFRESH-UNKNOWN` | 刷新提示中缺少具体错误分类。查看刷新历史和到期时间。 |
| `SS-OPERATION-UNKNOWN` | 操作提示中缺少具体错误分类。核对操作结果。 |
| `SS-UI-UNKNOWN` | 界面提示中缺少具体错误分类。查看同一页面的完整提示。 |

## 阶段

组合码以 SS 开头，紧接着的单词说明问题出现在哪里。

| 字段 | 中文含义 | 诊断名称 |
| --- | --- | --- |
| `AUTH` | 账户登录与身份认证 | `authentication` |
| `BOOK` | 创建用于访问数据的文件书签 | `bookmarkCreation` |
| `CAT` | 读取应用目录 | `catalog` |
| `CMD` | 执行操作请求 | `command` |
| `CORE` | 通过 CoreDevice 连接设备 | `coreDevice` |
| `DISC` | 查找内嵌的 LiveProcess 扩展 | `extensionDiscovery` |
| `ENDPOINT` | 选择连接设备的地址和端口 | `endpointSelection` |
| `HEART` | 检查设备连接是否仍然有效（心跳） | `heartbeat` |
| `HOST` | 访问主应用的数据容器 | `hostContainer` |
| `INSTALL` | 在设备上安装应用 | `installation` |
| `IPA` | 准备待安装的 IPA 文件 | `filePreparation` |
| `LAUNCH` | 启动内嵌的 SideStore 进程 | `extensionLaunch` |
| `LOCK` | 连接设备的 lockdownd 服务 | `lockdownConnection` |
| `NET` | 网络通信 | `network` |
| `PAIR` | 读取或验证配对文件、检查设备信任 | `pairing` |
| `PROV` | 登录后的设备配置 | `provisioning` |
| `READY` | 等待 SideStore 服务就绪 | `serviceReadiness` |
| `REPLY` | 将服务回复转换成可传输的数据 | `replyEncoding` |
| `RSD` | 通过 RSD 查找设备服务 | `rsdDiscovery` |
| `SAVE` | 保存操作结果 | `persistence` |
| `SERVICE` | 连接指定的 RSD 设备服务 | `rsdService` |
| `SIGN` | 为应用签名 | `signing` |
| `SOURCE` | 添加、更新或移除应用源 | `source` |
| `STORE` | 准备 SideStore 数据存储 | `storagePreparation` |
| `TUNNEL` | 建立 CoreDevice 隧道 | `cdTunnel` |
| `UDID` | 读取设备唯一标识 | `uniqueDeviceID` |
| `VERIFY` | 核实刷新和安装结果 | `refreshVerification` |
| `XPC` | 主应用与内嵌服务通信 | `xpcConnection` |

## C 结果

C 表示操作结果。同一个 C 编号可出现在多个阶段。

| 字段 | 中文含义 | 诊断名称 |
| --- | --- | --- |
| `C01` | 当前不可用 | `unavailable` |
| `C02` | 配置无效 | `invalidConfiguration` |
| `C03` | 没有相应权限 | `permissionDenied` |
| `C04` | 等待超时，先检查操作是否已生效 | `timedOut` |
| `C05` | 请求已取消，仍可能需要核对结果 | `cancelled` |
| `C06` | 操作或连接中断 | `interrupted` |
| `C07` | 尚未就绪 | `notReady` |
| `C08` | 正忙，等现有任务结束 | `busy` |
| `C09` | 收到的回复无效 | `invalidResponse` |
| `C10` | 当前版本或环境不支持 | `unsupported` |
| `C11` | 操作失败，继续查后面的原因 | `failed` |
| `C12` | 没有收到所需结果 | `missingResult` |
| `C13` | 结果已过时，重新加载状态 | `staleResult` |
| `C14` | 引用标记无效，安装时请重新选择 IPA | `invalidToken` |
| `C15` | 找不到文件 | `missingFile` |
| `C16` | 文件内容为空 | `emptyFile` |
| `C17` | 安装包无效 | `invalidPackage` |
| `C18` | 无法访问或读取文件 | `fileAccess` |
| `C19` | 准备临时文件失败 | `stagingFailed` |

## S 步骤

S 说明当时正在做什么。仅有步骤名无法确定失败原因。

| 字段 | 中文含义 | 诊断名称 |
| --- | --- | --- |
| `S01` | 验证账户身份 | `authenticate` |
| `S02` | 获取 Anisette 认证数据 | `anisetteFetch` |
| `S03` | 向 Apple 验证身份 | `appleAuthentication` |
| `S04` | 查询账户 | `accountLookup` |
| `S05` | 将登录凭据保存到本机 | `credentialCommit` |
| `S06` | 获取开发者团队列表 | `fetchTeams` |
| `S07` | 保存账户 | `saveAccount` |
| `S08` | 获取证书 | `fetchCertificate` |
| `S09` | 启用证书 | `activateCertificate` |
| `S10` | 注册设备 | `registerDevice` |
| `S11` | 启用账户 | `activateAccount` |
| `S12` | 设备配置，具体步骤未知 | `provisioningUnknown` |
| `S13` | 为签名准备描述文件 | `provisioningProfileFetch` |
| `S14` | 验证签名证书 | `certificateValidation` |
| `S15` | 在本机为代码签名 | `localCodeSigning` |
| `S16` | 查询 App ID | `appIDLookup` |
| `S17` | 注册 App ID | `appIDRegistration` |
| `S18` | 更新 App ID 的功能权限 | `appIDCapabilitiesUpdate` |
| `S19` | 查询 App Group（应用组） | `appGroupLookup` |
| `S20` | 注册应用组 | `appGroupRegistration` |
| `S21` | 为应用分配应用组 | `appGroupAssignment` |
| `S22` | 从开发者服务获取描述文件 | `provisioningProfileRetrieval` |
| `S23` | 创建描述文件 | `provisioningProfileCreation` |
| `S24` | 更新描述文件 | `provisioningProfileUpdate` |
| `S25` | 下载应用源 | `sourceDownload` |
| `S26` | 解析应用源清单 | `manifestParsing` |
| `S27` | 校验应用源 | `sourceValidation` |
| `S28` | 获取已知应用源的安全列表 | `knownSourcePolicyFetch` |
| `S29` | 解析应用源安全列表 | `knownSourcePolicyParsing` |
| `S30` | 读取应用目录 | `catalogRead` |
| `S31` | 选择签名证书 | `certificateSelection` |
| `S32` | 处理刷新所需的缓存信息 | `refreshMetadataCache` |
| `S33` | 安装描述文件 | `provisioningProfileInstallation` |
| `S34` | 更新刷新记录 | `refreshRecordUpdate` |
| `S35` | 刷新目标应用 | `refreshApplication` |
| `S36` | 刷新前检查设备和连接是否就绪 | `refreshReadiness` |
| `S37` | 刷新前的预检 | `refreshPreflight` |

## F 原因

F 是已经识别出的具体原因。F59 至 F79 涉及恢复记录或存储，先保留数据和诊断信息，不要直接删除记录、重置或卸载。

| 字段 | 中文含义 | 诊断名称 |
| --- | --- | --- |
| `F01` | 网络连接中断 | `networkConnectionLost` |
| `F02` | 网络请求超时 | `networkTimedOut` |
| `F03` | 没有可用网络 | `networkUnavailable` |
| `F04` | 配置的 Anisette 服务器暂不可用 | `anisetteServerUnavailable` |
| `F05` | Anisette 服务器返回失败响应 | `anisetteServerRejected` |
| `F06` | 同步 Anisette 数据超时 | `anisetteRequestTimedOut` |
| `F07` | Anisette 请求过于频繁，请稍后再试 | `anisetteRateLimited` |
| `F08` | 无法读取 Anisette 服务器返回的数据 | `anisetteInvalidResponse` |
| `F09` | Anisette 同步失败，具体原因未知 | `anisetteUnknownFailure` |
| `F10` | 签名时与开发者服务的连接中断 | `signingNetworkConnectionLost` |
| `F11` | 签名时等待开发者服务响应超时 | `signingNetworkTimedOut` |
| `F12` | 签名时无法连接开发者服务 | `signingNetworkUnavailable` |
| `F13` | Apple 开发者服务拒绝了请求，结合 S 段查看具体步骤 | `developerPortalRejectedRequest` |
| `F14` | 所选团队的 App ID 已达上限，无法再注册 | `appIDLimitReached` |
| `F15` | 签名时开发者服务返回了无效数据 | `developerPortalInvalidResponse` |
| `F16` | 缺少此应用所需的描述文件 | `provisioningProfileUnavailable` |
| `F17` | 选中的签名证书不可用 | `certificateUnavailable` |
| `F18` | 已保存的签名状态未经验证，暂不能更改 Apple 证书 | `signingStorageUnverified` |
| `F19` | 刷新前没有可用的 Wi-Fi | `wifiUnavailable` |
| `F20` | 刷新前 LocalDevVPN 不可用，检查是否已开启并连接 | `localDevVPNUnavailable` |
| `F21` | 应用签名失败，具体原因未知 | `unknownSigningCause` |
| `F22` | 下载应用源时网络请求失败 | `sourceNetworkFailure` |
| `F23` | 应用源清单无法解析 | `sourceInvalidManifest` |
| `F24` | 未确认应用源已保存，先重新加载源列表 | `sourcePersistenceUnverified` |
| `F25` | 应用源网址无效 | `sourceInvalidURL` |
| `F26` | 出于安全原因已阻止该应用源 | `sourceBlocked` |
| `F27` | 应用源标识发生变化，已停止更新 | `sourceChangedID` |
| `F28` | 已保存相同标识的应用源 | `sourceDuplicate` |
| `F29` | 当前版本不支持这种应用源格式 | `sourceUnsupported` |
| `F30` | 应用源提供的信息未通过校验 | `sourceValidationFailed` |
| `F31` | 无法确认应用源已移除 | `sourceRemoveFailed` |
| `F32` | 其他请求占用服务，移除源未启动 | `sourceRemoveBusy` |
| `F33` | 其他请求占用服务，添加源未确认 | `sourceAddBusy` |
| `F34` | 另一项 SideStore 操作仍在运行 | `operationInProgress` |
| `F35` | 暂时无法接收另一项会更改数据的请求，请等待 | `responseCapacityUnavailable` |
| `F36` | 无法打开主应用与 SideStore 共用的刷新存储 | `sharedStoreUnavailable` |
| `F37` | 无法通过安全通道传给内嵌服务，回复未送往 Apple | `secretHandoffUnavailable` |
| `F38` | 刷新请求所属的计划任务已失效，本次未启动 | `staleRefreshAttempt` |
| `F39` | 无法联网更新应用源安全列表 | `knownSourcePolicyNetworkFailure` |
| `F40` | 无法读取应用源安全列表 | `knownSourcePolicyInvalidResponse` |
| `F41` | 无法读取此源已保存的目录 | `catalogUnavailable` |
| `F42` | 此源已不在应用源列表中 | `catalogSourceUnavailable` |
| `F43` | 无法将回复编码成可传输的数据 | `responseEncodingFailed` |
| `F44` | 回复数据过大，无法传输 | `responseTooLarge` |
| `F45` | 本设备尚需配对文件 | `pairingRequired` |
| `F46` | 无法读取或验证配对文件，请核对是否属于本机 | `invalidPairingFile` |
| `F47` | 无法读取或准备所选配对文件 | `pairingFilePreparationFailed` |
| `F48` | 登录未启动，认证请求未发送给 Apple | `authAttemptNotDispatched` |
| `F49` | 未启动配置重试，本次请求未改变已保存的认证会话 | `authProvisioningRetryNotDispatched` |
| `F50` | 登录会话已不可用 | `authSessionUnavailable` |
| `F51` | 暂时无法预留接收回复的空间，登录未启动 | `authResponseCapacityUnavailable` |
| `F52` | Apple 认证成功，但登录凭据未能保存到本机 | `credentialCommitFailed` |
| `F53` | Apple 认证成功，本机是否已保存凭据尚未确认 | `credentialCommitOutcomeUnknown` |
| `F54` | 已通过认证，账户和团队是否已启用并保存尚未确认 | `accountActivationFailed` |
| `F55` | 已通过认证，设备配置时无法保存账户或证书 | `provisioningStorageFailed` |
| `F56` | 无法确认钥匙串中登录信息已移除，退出已停止，部分更改已回滚 | `keychainSignOutFailed` |
| `F57` | 无法确认退出结果，先重新加载账户状态 | `keychainSignOutOutcomeUnknown` |
| `F58` | 设备操作可能已完成，应用状态是否保存未知 | `operationPersistenceFailed` |
| `F59` | 恢复记录格式有误，数据更改已暂停 | `recoveryMalformedRecord` |
| `F60` | 恢复记录与当前版本不兼容，数据更改已暂停 | `recoveryIncompatibleRecord` |
| `F61` | 无法访问共享恢复存储，尚不能判断记录是否损坏 | `recoveryStorageUnavailable` |
| `F62` | 恢复存储被占用或无法加锁，稍后再试 | `recoveryLockUnavailable` |
| `F63` | 无法读取恢复文件，内容状态未知 | `recoveryReadFailure` |
| `F64` | 无法确认恢复记录已删除 | `recoveryDeleteFailure` |
| `F65` | 找不到本次请求的恢复记录 | `directRecoveryRecordMissing` |
| `F66` | 恢复记录已属于另一项请求，请重新加载 | `directRecoveryTargetMismatch` |
| `F67` | 未指定唯一有效的恢复确认方式 | `directRecoveryModeInvalid` |
| `F68` | 恢复记录当前所处阶段不接受此次确认 | `directRecoveryPhaseNotEligible` |
| `F69` | 无法验证私有数据的存放位置，服务已停止启动 | `databaseLayoutBlocked` |
| `F70` | 检测到相互冲突的数据存放位置，服务已停止启动 | `databaseLayoutConflict` |
| `F71` | 无法访问所需的应用组共享存储 | `databaseAppGroupUnavailable` |
| `F72` | 无法打开或准备已保存的数据库 | `databasePersistenceFailed` |
| `F73` | 数据库启动失败，服务尚未就绪 | `databaseStartupFailed` |
| `F74` | 无法读取已安装的主应用包 | `databaseHostBundleUnavailable` |
| `F75` | 无法读取主应用的描述文件 | `databaseHostProfileUnavailable` |
| `F76` | 当前版本无法识别已有数据库的结构 | `databaseModelUnrecognized` |
| `F77` | 找不到支持此数据库的升级路径 | `databaseMigrationPathUnavailable` |
| `F78` | 数据库迁移失败，需检查已有数据 | `databaseMigrationFailed` |
| `F79` | 启动过程中无法保存数据库更改 | `databaseSaveFailed` |
| `F80` | 认证所需的 Anisette 数据不可用 | `anisetteDataUnavailable` |

## T 底层错误

T 对应技术详情中的 typed_error。T01 没有指明具体是哪一个服务端错误。

| 字段 | 中文含义 | 诊断名称 |
| --- | --- | --- |
| `T01` | SideSign 收到服务器报错，查看 server_code | `sideSignServerReportedError` |
| `T02` | SideSign 收到异常响应 | `sideSignBadResponse` |
| `T03` | SideSign 判定响应数据无效 | `sideSignInvalidResponse` |
| `T04` | SideSign 找不到请求所需的键（具体对象请看诊断） | `sideSignMissingKey` |
| `T05` | SideSign 调用 Apple 开发者服务出错 | `sideSignDeveloperPortalError` |
| `T06` | 写入系统钥匙串失败 | `keychainWrite` |
| `T07` | 钥匙串数据验证失败 | `keychainValidationFailed` |
| `T08` | 钥匙串操作结果未知 | `keychainOutcomeUnknown` |
| `T09` | 迁移旧数据时发生冲突 | `legacyMigrationConflict` |
| `T10` | 保存数据失败 | `persistenceFailure` |
| `T11` | 无法确认数据是否已保存 | `persistenceOutcomeUnknown` |
| `T12` | 通信传输失败 | `transportFailure` |
| `T13` | 获取或处理 Anisette 认证数据失败 | `anisetteFailure` |
| `T14` | AnisetteKit 参数无效 | `anisetteKitInvalidArgument` |
| `T15` | AnisetteKit 加载组件失败 | `anisetteKitLoaderFailed` |
| `T16` | AnisetteKit 找不到所需的程序符号 | `anisetteKitSymbolMissing` |
| `T17` | AnisetteKit 读取数据失败 | `anisetteKitReadFailure` |
| `T18` | AnisetteKit 收到无效响应 | `anisetteKitInvalidResponse` |
| `T19` | AnisetteKit 处理设备认证数据（ADI）出错 | `anisetteKitADIError` |
| `T20` | 找不到 AnisetteKit 需要的库文件 | `anisetteKitLibrariesNotFound` |
| `T21` | AnisetteKit 的 HTTP 请求出错 | `anisetteKitHTTPError` |
| `T22` | 解析数据时类型不符 | `decodingTypeMismatch` |
| `T23` | 解析数据时缺少所需的值 | `decodingValueNotFound` |
| `T24` | 解析数据时缺少所需的字段 | `decodingKeyNotFound` |
| `T25` | 无法解析，数据损坏或格式有误 | `decodingDataCorrupted` |
| `T26` | 找不到压缩包文件 | `archiveFileNotFound` |
| `T27` | 压缩包损坏 | `archiveCorrupt` |
| `T28` | 无法读取压缩包 | `archiveReadFailed` |
| `T29` | 无法写入压缩包 | `archiveWriteFailed` |
| `T30` | 压缩包中找不到应用 | `archiveMissingApp` |
| `T31` | 账户操作失败，具体原因未知 | `unknownAccountFailure` |
| `T32` | Anisette 身份状态无效 | `anisetteIdentityStateInvalid` |
| `T33` | 获取 Anisette 服务器列表时 HTTP 请求出错 | `anisetteAcquisitionServerListHTTP` |
| `T34` | 获取 Anisette 组件信息时 HTTP 请求出错 | `anisetteAcquisitionMetadataHTTP` |
| `T35` | 获取 Anisette 组件压缩包时 HTTP 请求出错 | `anisetteAcquisitionArchiveHTTP` |
| `T36` | Anisette 组件校验值不匹配，请停止使用该下载文件 | `anisetteAcquisitionChecksumMismatch` |
| `T37` | 缺少 Anisette 组件信息 | `anisetteAcquisitionMissingMetadata` |
| `T38` | 获取的 Anisette 组件数据无效 | `anisetteAcquisitionInvalidPayload` |
| `T39` | Anisette 组件解压失败 | `anisetteAcquisitionExtractionFailed` |
| `T40` | 获取的 Anisette 组件缺少所需的库文件 | `anisetteAcquisitionMissingLibraries` |
| `T41` | Anisette 服务提供方尚未就绪 | `anisetteAcquisitionProviderNotReady` |
| `T42` | Anisette 组件下载失败 | `anisetteAcquisitionDownloadFailed` |
| `T43` | 远程服务身份记录无效 | `remoteIdentityInvalidRecord` |
| `T44` | 无法验证保存在受保护存储中的远程服务身份 | `remoteIdentityStorageUnverified` |
| `T45` | 请求期间账户或远程服务身份发生变化 | `remoteIdentityStateChanged` |
| `T46` | 需要手动登录一次以确认远程服务身份 | `remoteIdentityManualSignInRequired` |
| `T47` | 需要确认后才能使用远程 Anisette 身份 | `anisetteRemoteConsentRequired` |
| `T48` | 所选远程 Anisette 提供方无效 | `anisetteRemoteInvalidProvider` |
| `T49` | 远程 Anisette 客户端资料不匹配 | `anisetteRemoteProfileMismatch` |
| `T50` | 远程 Anisette 状态无效 | `anisetteRemoteInvalidState` |
| `T51` | 操作期间远程 Anisette 状态已变化 | `anisetteRemoteStateChanged` |
| `T52` | 远程 Anisette 返回的响应无效 | `anisetteRemoteInvalidResponse` |
| `T53` | 无法重新同步远程 Anisette 身份 | `anisetteRemoteResyncUnavailable` |
| `T54` | 远程 Anisette 请求返回 HTTP 错误 | `anisetteRemoteHTTPStatus` |
| `T55` | 需要重新配置远程 Anisette 身份 | `anisetteRemoteReprovisionRequired` |

## L 启动

L 定位主应用、扩展和内嵌服务之间的启动问题。若反复出现 L01 至 L07，请检查安装时是否保留 LiveProcess 等必需扩展。

| 字段 | 中文含义 | 诊断名称 |
| --- | --- | --- |
| `L01` | 无法访问主应用包 | `hostBundleUnavailable` |
| `L02` | 缺少扩展目录 | `missingPluginDirectory` |
| `L03` | 找不到 LiveProcess 扩展包 | `liveProcessBundleMissing` |
| `L04` | 无法读取 LiveProcess 扩展包 | `liveProcessBundleUnreadable` |
| `L05` | 缺少应用包标识 | `bundleIdentifierMissing` |
| `L06` | 缺少可执行文件的配置信息 | `executableMetadataMissing` |
| `L07` | 找不到可执行文件 | `executableFileMissing` |
| `L08` | 创建扩展实例时出错 | `extensionFactory` |
| `L09` | 创建扩展时没有返回实例 | `extensionFactoryNil` |
| `L10` | 无法创建进程通信监听器 | `listenerCreation` |
| `L11` | 启动请求未返回标识 | `requestCallbackNoIdentifier` |
| `L12` | 启动请求被取消 | `requestCancellation` |
| `L13` | 启动请求被中断 | `requestInterruption` |
| `L14` | 启动请求返回错误 | `requestCallbackError` |
| `L15` | 无法取得进程编号 | `processIdentifierUnavailable` |
| `L16` | 调用 XPC 远程对象失败 | `xpcRemoteObjectError` |
| `L17` | XPC 连接失效 | `xpcInvalidation` |
| `L18` | XPC 连接对端未通过检查 | `xpcPeerRejected` |
| `L19` | 服务就绪检查失败 | `readinessProbe` |
| `L20` | 服务启动超时 | `startupTimeout` |
| `L21` | 启动过程中的连接已停止 | `connectionStopped` |
| `L22` | 启动出错，具体步骤未知 | `unknown` |

## V 安装验证

仅在存在应用安装验证证据且系统编号匹配时附加。一次最多出现其中一个。

| 编号 | 中文含义 |
| --- | --- |
| `V01` | iOS 拒绝了被禁用的描述文件（0xE8008024）。核对描述文件的签发状态。此码不能证明账户被封，重新配对通常无效。 |
| `V02` | iOS 判定签名身份已失效（0xE8008018）。请使用有效签名身份重新签名。 |

## P 开发者会话

只有同时出现 S06、T01 和 server_code=1100 才会标记 P01。

| 编号 | 中文含义 |
| --- | --- |
| `P01` | 获取团队列表时，Apple 开发者服务拒绝了当前会话。到「账户与签名」核对账户和团队，按提示重新认证。 |

## A 登录

登录与设备配置流程可以在末尾附上 A。A00 只表示缺少更细的登录分类，其他字段仍然有效。

| 字段 | 中文含义 | 诊断名称 |
| --- | --- | --- |
| `A00` | 未能进一步分类，查看其他字段和 server_code | `unknown` |
| `A01` | 账号或密码未通过验证，核对输入内容 | `invalidCredentials` |
| `A02` | 需要 App 专用密码，仅在明确提示时使用 | `appSpecificPasswordRequired` |
| `A03` | 验证码无效，请输入最新验证码 | `invalidCode` |
| `A04` | 请求过于频繁，请稍后再试 | `rateLimited` |
| `A05` | 认证服务暂不可用 | `serviceUnavailable` |
| `A06` | Anisette 认证数据获取或处理失败 | `anisetteFailure` / `anisette` |
| `A07` | 网络连接失败 | `networkFailure` / `network` |
| `A08` | Apple 账户需要处理，请在 Apple 官方页面完成提示的操作 | `accountRepairRequired` |
| `A09` | Apple 认证成功，但凭据未能保存到本机 | `credentialStorage` |
| `A10` | Apple 认证成功，无法确认凭据是否已保存在本机 | `credentialStorageUncertain` |
| `A11` | 账户身份不匹配，核对是否为之前使用的 Apple ID | `accountIdentityMismatch` |
| `A12` | Anisette 身份状态异常，保留数据并查看诊断 | `anisetteIdentityStateInvalid` |
| `A13` | 远程服务身份记录无效，保留记录并查看诊断 | `remoteIdentityInvalidRecord` |
| `A14` | 无法验证已保存的远程服务身份，先查看存储诊断 | `remoteIdentityStorageUnverified` |
| `A15` | 请求期间账号或远程服务身份发生变化，先核对当前账户 | `remoteIdentityStateChanged` |
| `A16` | 需要手动登录一次以确认远程服务身份 | `remoteIdentityManualSignInRequired` |
| `A17` | 登录在验证密码之前就被拒绝 | `signInRefusedBeforePassword` |
| `A18` | 服务器拒绝了此次登录使用的 Anisette 身份 | `anisetteIdentityRefused` |
| `A19` | 此次登录使用的 Anisette 身份未被接受 | `anisetteIdentityNotAccepted` |

## 诊断附表

打开报错卡片的「查看详情」或「技术详细信息」。下面是随错误码一起出现的独立字段，查找时可以直接搜索等号右侧的值。网络服务或系统返回的任意整数不属于 SS 编号表，本表只解释当前版本明确识别的情形。

[服务器返回值](#开发者服务返回值) · [刷新失败](#刷新失败分类) · [描述文件](#刷新前置条件) · [设备认证数字错误](#设备认证数字错误) · [设备配置](#设备配置中的操作错误) · [开发者账户](#开发者账户和配置错误) · [刷新日志](#刷新状态和日志)

### 服务器和系统编号

| 字段 | 说明 |
| --- | --- |
| `server_code=-29004` | 在 S03、T01 的 Apple 登录流程中，服务器拒绝了认证请求。使用自选远程服务时，参照[远程登录排查](../README.zh-CN.md#troubleshooting)。 |
| `server_code=1100` | 在 S06、T01 获取团队列表时，表示开发者会话被拒，见 P01。其他操作不要套用这个结论。 |
| `server_code=unknown` | 未获得明确的服务器数字编号。 |
| `http_status` | HTTP 响应状态。2xx 仍可能有业务错误，4xx 请检查请求和权限，429 请等待，5xx 可稍后再试。unavailable 表示没有可用状态。 |
| `underlying_code` | 结合 underlying_domain 查看原系统错误。LiveContainerReturn 的 410 对应 SS-GUEST-EXIT。安装验证中的 0xE8008024 和 0xE8008018 分别见 V01、V02。 |
| `retryable` | yes 表示可以重试，no 表示先处理问题，unknown 表示未确定。结果未知时先核对设备。 |

### 开发者服务返回值

对应 provider_code。部分底层记录以短横线表示未取得返回值。

| 编号 | 中文含义 |
| --- | --- |
| `ENTITY_ERROR` | 请求中的对象有误 |
| `ENTITY_ERROR.INVALID` | 对象无效 |
| `ENTITY_ERROR.ATTRIBUTE.INVALID` | 属性值无效 |
| `ENTITY_ERROR.ATTRIBUTE.REQUIRED` | 缺少必填属性 |
| `ENTITY_ERROR.ATTRIBUTE.UNKNOWN` | 服务不识别该属性 |
| `ENTITY_ERROR.RELATIONSHIP.INVALID` | 对象之间的关联无效 |
| `ENTITY_ERROR.RELATIONSHIP.INVALID_NOT_ALLOWED` | 不允许建立此关联 |
| `ENTITY_ERROR.ATTRIBUTE.INVALID.DUPLICATE` | 属性值已被使用 |
| `FORBIDDEN_ERROR` | 服务拒绝访问，检查团队权限 |
| `NOT_FOUND` | 找不到请求的资源 |
| `PARAMETER_ERROR.INVALID` | 请求参数无效 |
| `PARAMETER_ERROR.REQUIRED` | 缺少必填参数 |
| `RATE_LIMIT_EXCEEDED` | 超过请求频率限制，请稍后再试 |
| `SERVICE_UNAVAILABLE` | 服务暂不可用 |
| `UNEXPECTED_ERROR` | 服务发生意外错误 |
| `UNKNOWN_ERROR` | 服务未给出明确原因 |
| `unavailable` | 未获得开发者服务的错误分类 |

### 刷新失败分类

对应 refresh_failure_kind。

| 编号 | 中文含义 |
| --- | --- |
| `invalidParameters` | 刷新参数不满足要求，继续查 local_precondition |
| `invalidOperationContext` | 操作所需的状态无效 |
| `notAuthenticated` | 尚未通过身份认证 |
| `unknownResult` | 无法确认刷新结果 |
| `missingAppBundle` | 缺少应用包 |
| `missingProvisioningProfile` | 缺少描述文件 |
| `certificateExpired` | 签名证书已过期 |
| `certificateRevoked` | 签名证书已被撤销 |
| `customCertificateExpired` | 自定义证书已过期 |
| `customCertificateRevoked` | 自定义证书已被撤销 |
| `certificateChanged` | 签名证书已变化 |
| `invalidApp` | 应用无效 |
| `invalidPairingFile` | 配对文件无效 |
| `pairingNotComplete` | 设备配对尚未完成 |
| `noDevice` | 未找到可用设备 |
| `noConnection` | 没有可用连接 |
| `noVPN` | 没有可用的本地 VPN 连接 |
| `invalidVPN` | 本地 VPN 连接未通过检查 |
| `certificateVerificationUnavailable` | 暂时无法验证证书，不能据此认定证书已撤销 |
| `notReachable` | 无法连接目标 |
| `minimuxerNotStarted` | 设备通信组件 minimuxer 未启动 |
| `timedOut` | 刷新操作超时 |
| `unknownOperation` | 操作错误未分类 |
| `otherOperation` | 其他操作错误 |

### 刷新连接检查

对应 refresh_readiness_reason。检查 Wi-Fi 和隧道，自动任务不会主动打开 VPN。

| 编号 | 中文含义 |
| --- | --- |
| `vpnUnavailable` | 本地 VPN 不可用 |
| `peerProbeFailed` | 对端连接测试失败 |
| `peerAddressUnavailable` | 无法取得设备端地址 |

### 刷新前置条件

对应 local_precondition。以 preservation 开头的这些提示表示为保留已安装的应用而停止本次续签，请保留原应用和数据。

| 编号 | 中文含义 |
| --- | --- |
| `missingTargetAppBundle` | 缺少目标应用包 |
| `missingRefreshProfiles` | 没有可安装的刷新描述文件 |
| `missingInstalledRecord` | 缺少已安装应用的记录 |
| `missingMainProfile` | 无法选出主应用的描述文件 |
| `missingVerifiedCertificate` | 缺少已经验证的签名证书 |
| `mainProfileIdentityMismatch` | 主描述文件未授权该应用标识 |
| `mainProfileExpired` | 主描述文件已过期 |
| `mainProfileCertificateMismatch` | 主描述文件不包含已验证的签名证书 |
| `extensionOutsideParent` | 扩展标识不属于主应用 |
| `extensionProfileIdentityMismatch` | 扩展描述文件未授权该扩展 |
| `extensionProfileExpired` | 扩展描述文件已过期 |
| `extensionProfileCertificateMismatch` | 扩展描述文件不包含已验证的签名证书 |
| `extensionTeamMismatch` | 扩展与主应用的描述文件属于不同团队 |
| `legacyProofUnavailable` | 旧安装信息不足，无法验证续签条件，应用未替换。不能据此认定签名无效 |
| `legacyHostProofUnavailable` | 无法核实旧版主应用的身份 |
| `missingExtensionProfile` | 缺少必需的扩展描述文件 |
| `unexpectedProfileKeys` | 所选描述文件包含未预期的应用标识 |
| `inconsistentProfileUUID` | 同一描述文件编号对应不同内容 |
| `unexpectedProfileUUID` | 选中了未预期的描述文件编号 |
| `preservationIdentityUnavailable` | 无法将原有应用身份与签名证书对应起来 |
| `preservationMalformedProfile` | 描述文件的授权数据不完整或不受支持 |
| `preservationEvidenceUnavailable` | 无法安全读取或匹配描述文件，继续查 apple_profile_origin |
| `preservationAuthorityConflict` | 描述文件的授权条件不明确或冲突，继续查 preservation_conflict |
| `preservationUUIDConflict` | 同一编号的描述文件内容冲突 |
| `preservationAuthorizationChanged` | 新描述文件将改变现有授权或证书 |
| `preservationExpiredCertificate` | 原签名证书已失效，仅更新描述文件无法延长证书有效期 |
| `preservationNotExtended` | 新描述文件未延长实际有效期 |
| `preservationSnapshotChanged` | 检查期间设备上的描述文件列表发生变化 |
| `preservationPortalIdentityUnavailable` | 无法在保持现有标识不变的情况下匹配开发者账户中的应用 |
| `unknownTeamType` | 无法识别团队类型 |
| `unresolvedAppGroupPlaceholder` | 应用组权限中仍有未替换的占位符 |
| `missingProgressWeight` | 描述文件准备步骤缺少进度配置 |
| `invalidProgressReuse` | 描述文件准备步骤的进度复用配置无效 |
| `missingPipelineStepMapping` | 无法确定描述文件操作所属的刷新步骤 |

### 描述文件来源检查

对应 apple_profile_origin。无法确认来源时，不能仅凭此字段判定文件伪造。

| 编号 | 中文含义 |
| --- | --- |
| `requestUnavailable` | 无法发起来源查询 |
| `recordNotFound` | 未找到对应记录 |
| `ambiguousRecord` | 不能唯一确定对应记录 |
| `responseMismatch` | 返回信息与请求不匹配 |
| `invalidResponse` | 返回数据无效 |
| `responseTooLarge` | 返回数据过大 |
| `operationCancelled` | 查询已取消 |
| `operationExpired` | 查询已超时或失效 |
| `ownershipChanged` | 查询期间任务归属发生变化 |

### 描述文件授权冲突

对应 preservation_conflict。请核对账户、团队、证书和原安装包，避免直接覆盖现有安装。

| 编号 | 中文含义 |
| --- | --- |
| `multipleIdentities` | 匹配到多个身份 |
| `alternateIdentity` | 发现不同的身份 |
| `teamMismatch` | 团队不一致 |
| `prefixMismatch` | 标识前缀不一致 |
| `signerMissing` | 缺少签名者信息 |
| `entitlementsDiffer` | 应用权限不一致 |
| `certificatesDiffer` | 证书不一致 |
| `devicesDiffer` | 授权设备不一致 |
| `platformsDiffer` | 授权平台不一致 |
| `embeddedDERDiffer` | 内嵌 DER 授权数据不一致 |
| `displayMetadataDiffer` | 显示信息不一致 |
| `otherAuthorityDiffer` | 其他授权条件不一致 |
| `embeddedDERUnsupportedSigner` | 不支持该内嵌 DER 数据的签名者 |
| `embeddedDERSignerTimeInvalid` | 内嵌 DER 数据的签名者时间校验失败 |
| `embeddedDERVerificationFailed` | 内嵌 DER 数据验证失败 |
| `embeddedDERUnsupportedRepresentation` | 不支持该内嵌 DER 数据格式 |
| `embeddedDERBindingMismatch` | 内嵌 DER 数据与对应内容不匹配 |

### 设备认证数字错误

仅适用于 AnisetteKit 的 ADI 认证组件。查看 native_code、native_subcode 和相应的 probe 字段。只有明确属于 ADI 的编号才能按下表解释。不同组件可能使用相同的数字。例外是 AnisetteServersManager 的 -1 表示服务器回复无效，对应 F08。该服务的 408 表示超时，429 表示限流，5xx 表示服务不可用。

| 编号 | 中文含义 |
| --- | --- |
| `-1` | AnisetteKit 传入参数无效。若错误来源为 AnisetteServersManager，则表示服务器回复无效，对应 F08 |
| `-2` | 加载器无法载入依赖库，也可能是组件初始化失败，请结合 native_phase |
| `-3` | 缺少必需的 ADI 程序符号 |
| `-4` | 无法读取生成的文件 |
| `-5` | 无法解析返回的 JSON 数据 |
| `-6` | 仅在 native_phase=nativeStorage 时表示准备一次性认证数据的临时存储失败。此时 native_subcode 为系统文件操作错误号，不能套用此表 |
| `-45001` | ADI 参数无效 |
| `-45002` | ADI 解密参数无效 |
| `-45003` | ADI 信任密钥无效 |
| `-45006` | 两项认证数据 PTM 与 TK 不匹配 |
| `-45018` | 输入数据头无效 |
| `-45019` | 未知的 ADI 功能 |
| `-45020` | 输入数据内容无效 |
| `-45025` | 无法识别 ADI 会话 |
| `-45026` | ADI 会话为空 |
| `-45031` | 数据头无效 |
| `-45032` | 数据长度不足 |
| `-45033` | 数据主体无效 |
| `-45034` | 无法识别调用标记 |
| `-45036` | ADI 时间异常，检查设备的日期和时间 |
| `-45046` | 缺少硬件标识 |
| `-45054` | ADI 文件系统错误 |
| `-45061` | 本机尚未完成 ADI 配置 |
| `-45062` | 本机未完成 ADI 配置，无法清除该配置 |
| `-45063` | 已有 ADI 会话等待处理 |
| `-45066` | ADI 会话已完成 |
| `-45075` | 加载库文件失败 |

### 设备认证步骤

对应 native_phase 或 probe_native_phase，标明认证组件在哪一步出错。unknown 表示无法确定步骤。

| 编号 | 中文含义 |
| --- | --- |
| `nativeOTP` | 生成一次性认证数据 |
| `provisionStart` | 开始配置设备认证 |
| `provisionEnd` | 完成设备认证配置 |
| `setupLibraries` | 准备认证库 |
| `setupLoadLibrary` | 加载所需的认证库 |
| `setupProvisioningPath` | 设置认证数据目录 |
| `setupAndroidID` | 设置认证组件所需的设备标识 |
| `readProvisioningData` | 读取已有认证配置 |
| `nativeStorage` | 访问本地认证存储 |
| `setupConstructors` | 执行库的初始化程序 |
| `setupVM` | 初始化认证运行环境 |
| `setupVMPreviouslyFailed` | 之前初始化运行环境失败，需要重新启动 |

### 设备认证恢复状态

对应 anisette_recovery。这些记录描述了恢复进度或停止原因，请保留现有账户和配置。

| 编号 | 中文含义 |
| --- | --- |
| `notAttempted` | 未尝试恢复 |
| `noLegacyCandidate` | 没有可用的旧记录 |
| `legacyReadFailed` | 无法读取旧记录 |
| `ambiguousLegacyIdentity` | 不能唯一确定旧身份 |
| `invalidLegacyPair` | 旧身份与认证数据组合无效 |
| `legacyBlobMismatch` | 旧认证数据不匹配 |
| `probeRejected` | 验证请求未通过 |
| `invalidNativeProof` | 组件返回的验证依据无效 |
| `restoreFailed` | 恢复未成功 |
| `stateChanged` | 操作期间状态发生变化 |
| `temporaryStorageUnavailable` | 临时存储不可用 |
| `currentProbeRejected` | 当前身份的验证请求未通过 |
| `automaticRecoveryDisabled` | 自动恢复已关闭 |

### 设备认证初始化错误

对应 native_init_reason。具体初始化环节见 native_init_kind。

| 编号 | 中文含义 |
| --- | --- |
| `engine_error` | 运行引擎报错 |
| `unsupported_interrupt` | 运行环境不支持本次中断 |
| `unexpected_return` | 初始化程序意外返回 |
| `entry_read` | 无法读取初始化入口 |
| `invalid_vm` | 运行环境无效 |
| `previously_failed` | 初始化之前已失败 |

### 设备配置中的操作错误

对应 provisioning_cause 中的 case。多个操作与[刷新失败分类](#刷新失败分类)共用名称，同名条目可在上方查询。

| 编号 | 中文含义 |
| --- | --- |
| `noInstalledApps` | 找不到已安装的应用 |
| `noSources` | 没有可用的应用源 |
| `unableToConnectSideJIT` | 无法连接 SideJIT 服务 |
| `unableToRespondSideJITDevice` | SideJIT 设备请求未能正常响应 |
| `cacheClearError` | 清除缓存失败 |
| `forbidden` | 不允许执行此操作 |
| `missingAppGroup` | 缺少所需的应用组 |
| `missingInfoPlist` | 缺少应用的 Info.plist 配置文件 |
| `missingUpdate` | 找不到所需的更新 |
| `openAppFailed` | 打开应用失败 |
| `pledgeInactive` | 赞助资格未生效 |
| `SideJITIssue` | SideJIT 服务出错 |
| `unknownUDID` | 无法确定设备标识 |
| `appNotFound` | 找不到目标应用 |
| `maximumAppIDLimitReached` | App ID 数量已到上限 |
| `sourceNotAdded` | 尚未添加所需的应用源 |
| `serverNotFound` | 找不到服务器 |
| `connectionFailed` | 建立连接失败 |
| `provisioningError` | 设备配置出错 |
| `unknown` | 未识别具体原因或步骤 |

### 设备通信错误

对应 provisioning_cause 中 type 为 minimuxer 的 case。设备、网络和 VPN 的通用错误见[刷新失败分类](#刷新失败分类)。

| 编号 | 中文含义 |
| --- | --- |
| `invalidPairing` | 配对信息无效 |
| `notStarted` | 设备通信组件尚未启动 |
| `pairingNotLoaded` | 未加载配对信息 |
| `connectionModeNotConfigured` | 未配置连接方式 |
| `createCoreDevice` | 创建 CoreDevice 连接失败 |
| `createLockdown` | 创建 lockdownd 连接失败 |
| `getLockdownValue` | 未能从 lockdownd 读取设备信息 |
| `connect` | 无法连接设备 |
| `noService` | 找不到需要的设备服务 |
| `other` | 其他未细分的错误 |

### 开发者账户和配置错误

对应 provisioning_cause 中 type 为 portal 的 case。遇到证书或 App ID 配额问题，先核对团队和已用额度，不要盲目吊销证书。

| 编号 | 中文含义 |
| --- | --- |
| `incorrectCredentials` | 登录信息有误 |
| `noTeams` | 没有可用的开发者团队 |
| `appSpecificPasswordRequired` | 此操作需要 App 专用密码 |
| `invalidDeviceID` | 设备标识无效 |
| `deviceAlreadyRegistered` | 设备已经注册 |
| `invalidCertificateRequest` | 证书申请无效 |
| `certificateDoesNotExist` | 找不到指定的证书 |
| `invalidAppIDName` | App ID 名称无效 |
| `invalidBundleIdentifier` | 应用包标识无效 |
| `bundleIdentifierUnavailable` | 应用包标识不可用 |
| `appIDDoesNotExist` | 找不到指定的 App ID |
| `invalidAppGroup` | 应用组无效 |
| `appGroupDoesNotExist` | 找不到指定的应用组 |
| `invalidProvisioningProfileIdentifier` | 描述文件标识无效 |
| `provisioningProfileDoesNotExist` | 找不到指定的描述文件 |
| `requiresTwoFactorAuthentication` | 需要完成双重认证 |
| `userCancelled` | 用户取消了请求 |
| `incorrectVerificationCode` | 验证码错误 |
| `authenticationHandshakeFailed` | 验证身份时未能建立认证会话 |
| `invalidAnisetteData` | Anisette 认证数据无效 |
| `tooManyCertificates` | 证书数量已达上限 |
| `tooManyAttempts` | 尝试次数过多，请等待后再试 |
| `accountRepairRequired` | Apple 账户需要处理，按 Apple 官方提示操作 |
| `invalid2FAResponse` | 双重认证回复无效 |

### 配置回复和系统错误

对应 provisioning_cause 中其他 case。若只指出了错误来源，请继续查看下一层原因和原始编号。

| 编号 | 中文含义 |
| --- | --- |
| `badServerResponse` | 服务器回复异常 |
| `invalidResponseFormat` | 回复格式无效 |
| `missingKey` | 缺少所需的键 |
| `underlyingError` | 有底层错误，继续查看下一条原因 |
| `typeMismatch` | 数据类型不匹配 |
| `valueNotFound` | 缺少所需的值 |
| `keyNotFound` | 找不到所需的字段 |
| `dataCorrupted` | 数据损坏或格式错误 |
| `transport` | 网络传输失败 |
| `cocoa` | Apple 应用框架返回错误 |
| `posix` | 系统接口返回 POSIX 错误 |
| `osStatus` | 系统服务返回 OSStatus 错误 |
| `minimuxerService` | 设备通信服务传回了底层错误 |
| `altWrapped` | 上层服务转交的错误，查看底层原因 |
| `cancelled` | 请求已取消 |
| `unverifiedIdentifier` | 尚未验证标识 |

### 刷新状态和日志

这些是状态或日志标记，部分仅表示进度。最终结果请以「首页 → 历史记录」中对应任务为准。

| 编号 | 中文含义 |
| --- | --- |
| `SHARED_STORE_UNAVAILABLE` | 共享存储不可用，检查计划和刷新状态 |
| `REFRESH_DEADLINE_MISSED` | 计划时段内未确认续签，检查后台唤醒和有效期 |
| `REFRESH_IN_PROGRESS` | 刷新正在进行 |
| `REFRESH_SUCCEEDED` | 刷新任务报告成功，具体目标和续签情况见历史记录 |
| `REFRESH_FAILED` | 刷新失败，查看本次诊断编号 |
| `REFRESH_INTERRUPTED` | 刷新中断，先核对设备 |
| `REFRESH_UNCONFIRMED` | 刷新结果未确认，先核对安装和到期时间 |
| `HOST_REFRESH_AWAITING_RELAUNCH` | 等待重新打开主应用确认续签 |
| `HOST_REFRESH_UNVERIFIED` | 主应用刷新未能验证 |
| `HOST_REFRESH_FAILED` | 主应用刷新失败 |
| `GUEST_SIGNATURE_INVALID` | 客体应用签名检查未通过，检查文件和签名 |
| `WIFI_UNAVAILABLE` | Wi-Fi 不可用 |
| `VPN_UNAVAILABLE` | VPN 不可用 |
| `RUN_COALESCED` | 已有任务运行，本次请求合并处理，没有另起一次刷新 |
| `VPN_UNAVAILABLE_BACKGROUND` | 后台没有可用的隧道，自动任务不会打开 LocalDevVPN |
| `LOCALDEVVPN_ACTIVATION_FAILED` | 无法启动 LocalDevVPN 或等待返回超时，检查应用和前台状态 |
| `LOCALDEVVPN_VERIFY_FAIL` | 返回后未检测到隧道接口或等待已过期，检查连接再手动刷新 |
| `WIFI_PREFLIGHT_FAIL` | 刷新前检查未找到 Wi-Fi 连接 |
| `VERIFICATION_FAILED` | 刷新结果无法核实，可能缺少目标清单、没有结果或任务编号不匹配 |
| `MISSED_BACKGROUND_REFRESH` | 错过后台刷新，检查系统权限和实际到期时间 |
| `DEADLINE_WARNING_FAIL` | 无法安排刷新期限提醒，检查通知权限 |
| `NOTIFICATION_FAIL` | 刷新通知请求失败，直接到历史记录核对结果 |
| `NOTIFICATION_PERMISSION_FAIL` | 请求通知权限时出错，查看系统通知设置 |
| `NOTIFICATION_SKIPPED` | 未获得通知权限，已跳过通知 |
| `HEARTBEAT_READINESS_RETRY` | 设备心跳检查未通过，正在重试连接检查 |
| `HOST_REFRESH_VERIFIED` | 已确认主应用描述文件的到期时间延长 |

## 核对范围

依据本仓库打包所用 LiveContainer 版本 `3a56f3bef31f9bd5db2a30e6a5be289fa328cb34` 的 SideStoreSupport、LiveContainerSwiftUI、MultitaskSupport、TweakLoader 和本仓库界面补丁核对。中文是对错误含义的解释，屏幕原文可能因语言和操作不同而变化。未知字段请保留原码和版本，避免按相近编号推断。

[返回操作指南](USER_GUIDE.zh-CN.md) · [回到组合码读法](#组合码读法)
