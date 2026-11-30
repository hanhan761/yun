# Google Drive：不使用现有梯子套餐的云端归档

## 先分清两个结果

- “绕过梯子”指本次归档的 DNS、HTTPS 文件传输没有经过本机付费代理或 TUN。
- 这不等于没有宽带流量、不占 Google 存储空间，也不承诺其他网络供应商免费。
- 零代理回退是程序保证的执行约束；线路能否连通 Google 是必须实测的外部条件。没有线路时只能报告 blocked，不能声称已经实现可用上传。
- 节点标注 0.01 倍率仍然会扣套餐。不要默认更换当前节点、关闭 TUN，或把“不使用系统 HTTP 代理”当作绕过 TUN 的证明。

## GitHub 方案与前端发现

参考 [gdirect v0.13.2](https://github.com/mizorewww/gdirect/tree/v0.13.2) 的 Google 前端选路思路，本技能独立实现有界发现，不复制其 GPL 源码、不调用第三方中转。普通 DNS 返回的 Google 地址不可达，不等于所有 Google 前端都不可达。

先执行 `drive discover --interface 接口名`：默认最多探测 256 个候选，可用 --limit 调整到 1–512；只探测已知 Google 服务地址族的 443 端口，所有探测仍绑定物理网卡。TCP 接通不算成功，还要在同一地址上按 **www.googleapis.com 与 oauth2.googleapis.com 原始域名**完成 TLS 证书验证和 HTTP 探测。这里不使用 SNI 身份替换或关闭证书检查。

通过验证的端点只保存在用户私有 ~/.config/yun/drive/endpoints.json，最多 24 小时，并绑定当前接口、源地址和 DNS 的摘要。换网络、缓存过期或校验失败时不沿用；上传前仍要重新探测。Google 地址族只是候选范围，不能替代 TLS/接口响应验证。端点可能被封或失效，不能承诺永久可用。

首次浏览器授权是独立阶段，可能仍需用户原有网络。**文件传输不走梯子，不等于连登录网页在内整机绝对零流量。** 用户要求连授权网页也不能扣量时，先验证授权网页的直连方式；没有就停在网络就绪状态，不静默回退。

## 实际工作方式

上传器启动一个仅监听 127.0.0.1、带随机凭据的临时 CONNECT 网关。所有 rclone HTTPS 请求通过这个网关，网关只接受 Google API、账户与文件域名的 443 端口：

- Windows 用 IP_UNICAST_IF / IPV6_UNICAST_IF 指定物理网卡；Linux 用 SO_BINDTODEVICE。无法设置就失败，不退化为只绑定源 IP。
- DNS 也通过同一物理网卡向该网卡的 DNS 服务器查询，不调用系统的代理/Fake-IP 解析回退。
- 拒绝回环、内网和 Fake-IP 目标；TLS 证书仍由探测器/rclone 正常验证。
- 清除子进程继承的代理与 RCLONE_* 覆盖，禁止私有配置中绕过网关的 global.* / override.* 传输选项。不开放任意 rclone 参数透传。
- 网关随本次操作退出，不改系统代理、路由、SSH 或桌面客户端设置。其字节统计是本次物理直连的线缆流量，不是梯子服务商账单。
- 这不是可对抗恶意二进制的系统沙箱。仅使用官方来源、已验证的 rclone；不要换成未知可执行文件。

当前支持 Windows 与 Linux；无法识别出唯一可用物理网卡时，明确指定 doctor 列出的接口。Linux 权限不足、只有本地 DNS stub 或容器虚拟网卡时会停止，不能为继续上传自动提升权限或修改系统网络。

## 依赖与首次授权

1. 安装官方 rclone；不要用不明“免流”客户端。可通过 PATH、--rclone，或用户私有 ~/.config/yun/drive/tools.json 的 rclone_executable 指向已校验的官方二进制；不虚报依赖就绪。
2. 仅在已验证可达 Google 的网络/授权目标上完成 rclone 的 Google Drive OAuth 授权。默认远端名 gdrive；最小用途使用 drive.file 范围，访问既有文件所需范围另按用户请求选择。
3. 配置保存在用户私有目录 ~/.config/yun/drive/rclone.conf；也可用 --config 指定另一个仓库外的既有私有配置。授权必须由用户在浏览器中完成，不能索取验证码或让用户把令牌贴到聊天中。
4. 不读取、提取或复制 Google Drive 桌面版、浏览器或连接器的令牌。没有 API 授权就是缺失条件，不以桌面版已登录代替。
5. 自带 `drive authorize` 使用用户提供的桌面 OAuth 客户端 JSON、随机 loopback 回调、state 与 PKCE。仅在用户已明确允许首次浏览器登录使用原有代理时传 `--allow-browser-proxy`；这个例外不扩展到令牌交换、刷新或文件传输。令牌交换仍走已验证物理直连；拒绝授权、超时或直连失败即停止。不会读取桌面端或连接器令牌。
6. JSON 和生成的 rclone.conf 均留在仓库外私有目录，配置只新建不覆盖。rclone 的 OAuth client_secret 选项使用原值而不是 obscure 编码；它和 token 都属于私有凭据，只留在受保护的用户配置中，不能输出或发布。Testing 状态可能导致刷新令牌约 7 天失效，需要长期使用时按 Google 官方规则处理发布状态，不能通过代理刷新来掩盖授权失效。配置信息不进入 Git 或技能包；端到端传输前仍须使用本技能再次验证线路。

参考：[rclone Drive](https://rclone.org/drive/)、[Google OAuth 桌面应用入门](https://developers.google.com/workspace/drive/api/quickstart/python)。

### 个人长期授权：优先 Personal mode

仅本人使用时，优先采用 Google 官方 [Personal mode 快速接入](https://support.google.com/cloud/answer/15544987?hl=en#quick-setup-for-personal-use-personal-mode)，入口为 https://console.cloud.google.com/auth/overview/personal 。它只允许创建者自己的 Google 账号授权，不需要品牌或权限验证，也不受 Testing 的 7 天测试令牌到期限制。无需为了个人云盘使用先搭建首页、隐私政策网站、购买域名或上传徽标。只有需要对其他账号提供应用时，才评估 External 发布路线及其真实要求。

1. 使用拥有目标云盘的 Google 账号创建 Personal 项目，客户端选择 Desktop app，下载 JSON，并确认该项目已启用 Google Drive API。Personal 是新应用创建时的一次性选择，已有 External/Internal 项目不能直接转换；保留原项目，不为迁移撤销授权或删除文件。
2. 用户提供本机 JSON 路径，由浏览器本人确认授权；仍只请求 drive.file。模式与应用类型是不同概念，JSON 的 installed 只能证明桌面类型，不能单独证明项目是 Personal。按 Google 控制台确认的模式记录，不把“令牌响应没给到期字段”当作永久有效的证明。
3. 已有可用配置时，先用 authorize 的 --config 指向另一个仓库外、尚不存在的私有候选配置。不覆盖原配置；验证同一 Google 账号、真实上传/下载与校验、强制过期副本触发的直连刷新，再保留原私有配置备份并原子切换默认连接。候选失败保留原连接，不自动回退到代理。
4. drive.file 的可见范围与应用关联。换 OAuth 项目后，旧应用创建的文件不保证自动对新应用可见；保留旧连接并分别报告。不能为消除可见性差异而擅自扩大为整个云盘权限。
5. Personal 不等于令牌永不失效；用户撤销授权等情形仍需处理。accessNotConfigured 优先核对新项目的 Drive API，client_user_mismatch 核对创建者账号；它们不是代理故障，不反复更换线路或重新创建凭据。

## 使用

在统一技能根目录：

~~~text
python scripts/yun.py drive doctor
python scripts/yun.py drive plan --source /approved/run/artifacts
python scripts/yun.py drive discover --interface WLAN
python scripts/yun.py drive probe --interface WLAN
python scripts/yun.py drive authorize --interface WLAN --client-json /private/desktop-client.json --allow-browser-proxy
python scripts/yun.py drive upload --interface WLAN --source /approved/run/artifacts --destination project/run-id --rclone /path/to/rclone
python scripts/yun.py drive list --interface WLAN --folder project --rclone /path/to/rclone
python scripts/yun.py drive quota --interface WLAN --rclone /path/to/rclone
python scripts/yun.py drive download --interface WLAN --folder project/run-id --destination /approved/downloads/run-id --rclone /path/to/rclone
~~~

接口名必须来自实际 doctor，不跨机器照抄 WLAN。--rclone 可省略并使用 PATH 中的官方安装；配置路径与远端名可用 --config 和 --remote 修改。探测不需要 OAuth，也不会上传文件。

### 产物与验收

- plan 完全离线，列出准确文件和排除项。密钥、OAuth/账号凭据、状态库、日志、.env、私有目录和链接默认排除；不要上传整个用户目录或 PEM。
- upload 按文件清单 copy，使用 immutable 防止覆盖差异对象，不调用 sync/delete，也不删除本机副本；随后单向 checksum check。
- download 也只复制，避免覆盖已有差异文件，之后独立校验。文件入口的挂载不等于所有云端文件已经下载。
- ready 只表示 DNS/TCP/TLS/HTTP 可达；authenticated / uploaded / verified 是不同阶段。程序只在复制与校验都成功时返回 verified。
- 超时、认证或配额错误、线路断开，都不切换代理；只重试有界次数。复制可能部分完成，重跑前检查原路径，不删除已完成内容。
- 没有用户选定的文件，不为了验收随便上传私人文件。离线与回环测试不能代替账号真实上传。

rclone 提供 Google Drive 的分块/可恢复传输；是否可以跨进程继续同一中断会话由后端实际行为决定，不保证无条件续传。[Google 上传机制](https://developers.google.com/workspace/drive/api/guides/manage-uploads)。

## 可检索、可找回的实验归档

实验数据为释放磁盘而迁出时，使用 drive archive，不要用孤立 upload 当作完整归档。每批有唯一编号、项目/实验说明、源机器和原路径、原文件名/大小/修改时间及 SHA256；云端路径采用 YunArchives/机器/项目/编号/data。每批自带 archive.json 和 README.txt，云端 _catalog 与本机私有目录各有清单副本。记录 Google 文件夹 ID 和私有访问链接，恢复依 ID 定位，文件夹改名或移动不会仅因路径变化失联。不创建公开分享权限。

~~~text
python scripts/yun.py drive archive put --interface WLAN --source /approved/finished-run --project 项目名 --experiment 实验批次 --machine local --tag 已结束
python scripts/yun.py drive archive find 项目名
python scripts/yun.py drive archive find 3090 fatigue.odb
python scripts/yun.py drive archive show 归档编号
python scripts/yun.py drive archive index
python scripts/yun.py drive archive restore 归档编号 --interface WLAN --destination /approved/new-restore-folder
python scripts/yun.py drive archive restore 归档编号 --interface WLAN --file case/result.odb --destination /approved/single-file-restore
python scripts/yun.py drive archive pull --interface WLAN
python scripts/yun.py drive archive pointer 归档编号 --destination /approved/original-project
~~~

- 源机器可用 local/本机、linux-new/3090、workstation/4090；机器字段记录来源，不授权跨机器下载中转。入口仍只传输当前已批准源，不能把元数据标签当作远端数据已经取回。
- 本机目录默认在 ~/.config/yun/drive/archives；index 生成离线可搜索 HTML。可用 --catalog 指定另一个仓库外的私有目录。用户说“找某个实验/文件”时，抽取项目、机器、实验标签或文件名调用 find；本机未查到时可 pull 云端清单再查，不能只凭聊天记忆或把一次空搜索当作数据丢失。
- 普通查询/index/pointer 离线，桌面目录只展示已同步批次；缺少批次先 pull，index --open 仅在用户主动查看时打开浏览器；put/restore/pull 沿用物理网卡网关，无代理回退。restore 只写新目录，按清单取回后独立 SHA256 校验；不会覆盖现有目录，也不执行清理。
- 归档校验成功后才发布完整清单。目录同步中断仍留本机待完成记录，不称归档闭环完成；pull 重建的是元数据目录，不等于重新验证全部数据。本机坏清单不应隐藏其他有效批次，冲突清单不覆盖。
- 真正清理前，必须复核本地文件仍对应该归档、所需输入/源码/版本与结果共同可恢复、无活跃任务占用，并做恢复抽检。先用 pointer 在原项目处留“云端归档-编号.txt”，包含原位置、云端链接和 yun 找回方式，再按用户对精确范围的授权处理原件。不能删除指路说明、云端清单或整父目录。当前 archive 命令没有删除功能。
- 硬链接或重复副本的容量不能相加；先明确规范副本与来源映射再选文件。清单和原路径可能含私有研究信息，仅留在用户私有目录和自己的云盘，不进公共 Git/技能包；OAuth、密钥、原始日志与运行数据库不随归档上传。

## 跨 Agent 接手

归档 Agent 与使用 Agent 不同时，按 [归档交接协议](archive-handoff.md) 执行。archive put 自动保存本机/云端 HANDOFF.txt 与 handoff.json；可用 archive handoff 单独导出，archive import 离线导入，再 restore 校验。--purpose、--run-id、--source-version、--result-state 记录可核验的用途与来源；科学状态默认 unknown，不因上传成功而改变。

## 与 Yun、Endnote 串联

- 数据已在用户选定远端：先用 Yun probe 验证目标，再在该机器只读检查实际物理出口。它可直连且用户已授权归档时，才把无凭据工具部署到批准目录并在该机使用其既有私有 OAuth 配置。不要把远端数据下载回本机再传上云。
- 数据在本机且本机不能直连：先保留产物并报告阻塞。只有用户已明确选择一个可直连的授权中转目标，并验证本机到中转、以及中转到 Google 两段都不经过付费梯子，才能按既有 Yun 文件传输流程中转。不能假定任意 3090/4090 都有这条线路。
- 上传成功后才能报告归档成功；可在用户要求的 Endnote 通知流程中报告真实阶段。公开邮件模板不支持任意正文，不把云盘公开分享链接、OAuth 或秘密写入通知。
- 计算成功和归档失败分开记录。无网络时不重复计算、不删除结果、不创建额外开始邮件。

## Google Drive 桌面版

桌面版仍可用来浏览和管理云盘，但普通自动同步不会经过本技能的传输保护。因此不能将“桌面版已安装”“缓存放 D 盘”或“选择直接连接”当作不扣梯子流量的保证。严格归档使用上述 drive 命令；不要自动勾选桌面、文档等目录上传。
