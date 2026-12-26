![Yun：本地开发，远程计算，归档结果](assets/yun-overview.png)

# Yun · 科研计算与实验归档

Yun 是一个 Codex 技能，也能在 PowerShell 里使用。一次提交多份任务，由共享队列分配计算节点。实验开始后，你可以查进度、订阅邮件提醒，把核验过的结果归档到 Google Drive。

[安装 Yun](#安装-yun) · [提交任务](#提交任务) · [查看进度](#查看进度) · [操作手册](#操作手册) · [仅需云盘](https://github.com/hanhan761/yun/tree/yun-drive)

## 先试着问 Codex

安装后，在项目目录里用 `$yun` 说明目标。例如：

> 用 $yun 查查为什么任务在排队，GPU 却空闲。只检查，不提交。

> 用 $yun 把已准备好的独立算例一次提交，保留原来的验收条件，给我批次号。

> 用 $yun 核对这次实验的结果，把通过验收的产物归档，并生成下一位同事能用的交接清单。

## 安装 Yun

[下载统一版 ZIP](https://github.com/hanhan761/yun/archive/refs/heads/main.zip) 并解压，或克隆本仓库。需要 Python 3；连接远程主机还需要 OpenSSH。**安装技能不会自动连接服务器、部署服务或开通账号。**

在仓库根目录打开 Codex，发送：

> 请按 package-files.json 的白名单安装 Yun 到 ~/.codex/skills/yun。先运行 scripts/check_package.py 检查源文件，安装后再核验。保留已有私有配置，不复制运行记录。如果是 Windows，请帮我配置 yun 短命令。

<details>
<summary>手动安装与 PowerShell 配置</summary>

1. 在仓库根目录执行 `python scripts/check_package.py`。确认 `status` 为 `valid`，按 [发布清单](package-files.json) 保留相对路径复制文件，目标为 `~/.codex/skills/yun/`。不要整仓覆盖已有安装。详见[打包与核验](references/packaging.md)。
2. 在安装目录运行 `python scripts/yun.py --help`。Windows 用户可将 [yun.ps1](scripts/yun.ps1) 复制到已在 `PATH` 中的用户命令目录，确保 `python.exe` 可用，然后在项目目录运行 `yun --help`。
3. 不使用短命令也可以：在项目目录用 Python 调用安装目录中的 `scripts/yun.py`，后接相同参数。例如：

~~~powershell
$yun = "$HOME/.codex/skills/yun"
python "$yun/scripts/yun.py" status
~~~

</details>

**按需接入：** 首次连接看 [Linux](references/onboarding.md) 或 [Windows](references/windows.md)；已有自描述 PEM、需要换电脑看[导入与核验](references/control-plane.md)。批量调度还要[登记共享资源池](references/resource-pool.md)。

**只需要云盘？** [Yun Drive 独立版](https://github.com/hanhan761/yun/tree/yun-drive) · [下载 ZIP](https://github.com/hanhan761/yun/archive/refs/heads/yun-drive.zip)。解压后把含 `SKILL.md` 的目录命名为 `yun-drive`，放进 `~/.codex/skills/`。用自己的 Google 账号授权，无需 SSH 密钥。

## 提交任务

已登记项目直接运行 **`yun run`**。首次由 Agent 用 `yun check a.json b.json --save` 登记已准备的清单，只写项目配置，不提交、不覆盖。已有台账或 Endnote 绑定仍走原入口。[配方与模板](references/resource-pool.md#项目一键交接)。

若只提交一次，不必登记。已有共享池和[任务清单](assets/queue-task.example.json)时，在**项目目录**运行：

~~~powershell
yun check a.json b.json
yun submit a.json b.json
yun receipt
yun status
~~~

**优先级由 Agent 决定。** P1 紧急（关键阻塞或临近截止），P2 常规（默认），P3 不着急（探索或补位）。同等资源先安排 P1；等不到合适资源时允许其他任务补位，不抢停。Endnote 看板展开「Yun 调度优先级」可看数量和子任务状态。

整批紧急时用 `yun submit a.json b.json --priority 1` 代替上面的提交命令。混合批次把任务中的旧 `priority`（HQ 原始权重）换成 `"priority_level": 1`、`2` 或 `3`，不要同时写。命令行优先。

| 命令 | 能确认什么 |
| --- | --- |
| `check` | 检查格式、工作键和登记范围，占位摘要返回 2。不联网、不提交。 |
| `submit` | 一次交接一份或多份清单，返回批次号。真实依赖写入 `deps`。 |
| `receipt` | 本地历史用 `yun receipt --history`，按工作键用 `yun receipt --work-key 键`。并行提交优先用 `yun receipt 批次号`。 |
| `status` | 查两台工作站的负载、运行数和等待原因。同一任务可能两边都能跑，候选数不要相加。 |

示例 JSON 中的路径和发布摘要是占位值。请替换为已验证的环境、输入和验收条件。已有项目台账或 Endnote 绑定时，沿用项目原入口，**不要再投一遍**。

**重复执行与失联**：同一项目保留本地索引时，再次执行相同配方的 `yun run` 只查原批次。回执不明用 `yun receipt --work-key 工作键`。看到“计算中·调度失联”不要重投；`yun status` 查看跟踪结果。

## 查看进度

**接管 ≠ 开工 ≠ 验收。** 排队时先看回执，再看执行情况，最后核对产物。

- **拿到批次号**：`accepted` 表示协调端已接管；`submitted` 表示 HyperQueue 已收件。断线时先查回执，不要盲目重投。
- **任务在排队**：用 `yun status` 判断是否在等前置、内存或执行器。GPU 空闲时，先看有无已就绪的 GPU 任务。需要完整信息用 `yun queue fleet`。
- **任务已退出**：检查退出码、日志、目标产物和科学指标。[Endnote](references/endnote/workflow.md) 可按需发送提醒；看板状态不能替代[独立验收](references/endnote/progress-integrity.md)。

## 操作手册

| 我想做什么 | 从这里开始 |
| --- | --- |
| 本机写代码，远程存数据、跑计算 | [初始化项目与同步源码](references/workspace.md) |
| 选择计算方式 | [共享队列](references/resource-pool.md) · [Linux 持久任务](references/compute.md) · [超算作业](references/supercomputer.md) |
| 查询异常或恢复任务 | [实验提醒](references/endnote/workflow.md) · [有限恢复](references/endnote/recovery.md) |
| 保存结果，换人或换设备接手 | [Google Drive](references/google-drive.md) · [归档、查找与取回](references/archive-handoff.md) |
| 管理已授权主机 | [连接与传输](references/control-plane.md) · [服务器巡检](references/servers.md) · [网站发布](references/website-publishing.md) |

Google Drive 归档需要 rclone 和单独的 Google 授权。仅使用已验证的物理网卡直连；直连不可用时停止，不回退到代理。共享文件夹权限与账号授权分开处理。

**凭据留在本机。** 不要把 PEM 私钥、OAuth 文件、令牌或 `rclone.conf` 提交到仓库、粘贴到聊天或随归档分享。首次接入要独立核对主机指纹。

<details>
<summary>维护与测试</summary>

[技能入口](SKILL.md) · [发布范围](references/packaging.md) · [Endnote 服务](components/endnote) · [仓库整合说明](docs/INTEGRATION.md) · [旧版入口兼容](compat/endnote/SKILL.md)

在仓库根目录运行（Endnote 服务测试需先安装其依赖）：

~~~bash
python -m unittest discover -s tests
python -m unittest discover \
  -s scripts -p "test_*.py"
python -m unittest discover \
  -s components/endnote/tests
~~~

</details>
