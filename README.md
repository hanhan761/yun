# 云：计算 · 提醒 · 云盘

![Yun 一键提交，自动调度：一次提交两份清单，队列分配到两台执行机并返回回执](assets/yun-quick-submit.png)

一个统一 Codex Skill：Yun 管已授权主机与计算，Endnote 管真实状态与邮件提醒，Google Drive 管实验产物归档。

## PowerShell 快速上手

先将技能放在 ~/.codex/skills/yun，配置已授权的共享池，把 scripts/yun.ps1 复制到 PATH 中的用户命令目录（例如已加入 PATH 的 ~/bin），确保 python.exe 可用。也可用 Python 加技能 scripts/yun.py 的绝对路径替代 yun。

在项目目录执行，输入 `yun` 可随时查看帮助。适用于已经准备好的共享池清单：

~~~powershell
yun submit a.json b.json   # 也可只写一个文件
yun receipt                # 查本项目最近一次快捷提交
yun status                 # 看双机运行数和等待原因
~~~

只做本地检查用 `yun check a.json`。已接管不等于已完成；并发提交按各自批次号查询。项目已有台账或 Endnote 绑定时用项目原入口，不要双投。安装、清单示例及高级用法见[共享队列](references/resource-pool.md)。

**只需要 Google 云盘归档？** 使用 [Yun Drive 独立版](https://github.com/hanhan761/yun/tree/yun-drive)（[下载 ZIP](https://github.com/hanhan761/yun/archive/refs/heads/yun-drive.zip)）。解压后将含 SKILL.md 的文件夹改名为 `yun-drive`，放入 `~/.codex/skills/`。独立版不包含服务器管理、调度和账号配置；接收人用自己的 Google 账号授权，无需提供 SSH 密钥。共享数据请单独设置文件夹权限，不要分享 OAuth JSON、令牌或 rclone.conf。

| 功能 | 统一入口 |
| --- | --- |
| 主机、文件与任务 | `python scripts/yun.py machine --help` |
| 工作区 | `python scripts/yun.py workspace --help` |
| 实验邮件提醒 | `python scripts/yun.py notify --help` |
| 巡检和有限恢复 | `python scripts/yun.py recover --help` |
| 云盘上传、下载、列表与容量 | `python scripts/yun.py drive --help` |

**不消耗现有梯子套餐是云盘传输的硬约束，不是可用性承诺。** 工具只允许物理网卡直连；可用 `drive discover` 寻找仍可达的 Google 前端，找不到就停止，不回退代理；0.01 倍率也不算零流量。未完成真实授权与上传校验前，不称“云盘已接通”。详见[云盘说明](references/google-drive.md)。

## 安装统一技能

按 `package-files.json` 白名单将源码复制到 `~/.codex/skills/yun`，运行 `python scripts/check_package.py` 验证。不要复制整个仓库、私有配置或运行残留。

`compat/endnote/SKILL.md` 可替换旧 endnote 技能入口，使旧称呼转向统一 yun。原私有 Yun 登记表、Endnote 收件人和任务、Google OAuth 配置留在用户目录，不迁移到仓库。Google 传输另需官方 rclone 与用户私有授权；桌面版登录不自动提供 API 授权。

## 仓库合并

本仓库是统一入口。原 endnote 服务以保留 Git 历史的 subtree 合入 [components/endnote](components/endnote)，可继续按它自己的 AGENTS.md 和部署文档维护；本次整合不会部署生产服务，也不会删掉或归档原仓库。同步机制见[整合说明](docs/INTEGRATION.md)。

验证：

~~~text
python -m unittest discover -s tests -v
python -m unittest discover -s scripts -p test_*.py -v
python -m unittest discover -s components/endnote/tests -v
python scripts/yun.py drive doctor
~~~

## 原 Yun 主机与工作区能力


一个可移交给其他 Codex 智能体使用的 Linux / Windows SSH 控制 Skill：每台主机一个自描述 RSA-4096 PEM。换控制电脑时只携带 Skill 和 PEM，即可重建安全连接。支持两种系统的日常运维和文件传输、Linux 上的持久计算、站点专用 HPC 批处理，以及“初始化文件夹”：本机开发代码，远端存储数据并运行任务。

![Yun 示意图：本机开发，通过已验证连接使用远端存储与计算](assets/yun-workspace-hero.png)

本机负责代码、配置和文档；指定主机承接数据、环境与计算。Yun 负责固定目标身份和连接。

Windows 接入见 [references/windows.md](references/windows.md)。登记时加
`--platform windows --role server`，此后 `probe` 自动使用 PowerShell；
`exec` 运行原生程序，`exec-script` 执行本地 UTF-8 `.ps1`，`upload` / `download`
通过 SFTP 处理 `C:/...` 路径。原有 Linux PEM 可继续使用，无需重新生成。
Windows 的 `tmux` 后台计算和远程桌面操作尚不支持。

## 两件套已经闭环

| 携带物 | 作用 |
| --- | --- |
| `yun` Skill | 固定的导入、SSH/SCP、服务器运维和持久计算流程 |
| `yun_TARGET.pem` | RSA 私钥，以及一行经过验证的公开连接资料 |

不需要携带原电脑的注册表、`known_hosts`、`.pub`、SSH config、SSH agent、MCP 或云厂商 SDK。`import-pem` 会从 PEM 重建注册表和严格 host-key cache；服务器端必须已经安装对应公钥，控制端仍需 Python 3、OpenSSH 和到服务器的网络可达性。

## 换一台电脑

安装 Skill，把 PEM 放在安全位置，然后执行：

```bash
python scripts/yunctl.py import-pem /absolute/path/yun_workstation.pem
python scripts/yunctl.py probe workstation
```

导入会完成以下检查：

- 收紧 PEM 的本机文件权限；
- 从私钥推导公钥并核对内嵌 client fingerprint；
- 核对目标名称、主机、端口、用户和角色；
- 核对内嵌 ED25519 host key 及其 SHA256 fingerprint；
- 自动生成外部注册表和专用 `known_hosts` cache。

导入后即可按目标名操作：

```bash
python scripts/yunctl.py exec workstation --read-only -- hostname
python scripts/yunctl.py submit workstation ./job.sh --name experiment --confirm-target workstation
```

## 第一次接入新服务器

先生成该服务器唯一的身份：

```bash
python scripts/yunctl.py keygen my-server
```

它会生成 `yun_my-server.pem` 和仅用于首次安装的 `yun_my-server.pem.pub`。通过可信控制台把 `.pub` 安装进服务器账户的 `authorized_keys`，独立核对服务器 ED25519 host key，然后登记并探测：

```bash
python scripts/yunctl.py register my-server \
  --host 203.0.113.10 \
  --port 22 \
  --user deploy \
  --pem /absolute/path/yun_my-server.pem \
  --known-hosts /absolute/path/yun_my-server.known_hosts \
  --host-fingerprint SHA256:VERIFIED_FINGERPRINT \
  --role server \
  --description "authorized server"

python scripts/yunctl.py probe my-server
python scripts/yunctl.py bundle-pem my-server
```

`bundle-pem` 先在同目录创建受限临时候选，确认 OpenSSH 解析出的 client fingerprint 完全不变，再原子替换原 PEM。不会留下第二份持久私钥，也不会改变服务器上的公钥。此后只需要携带 Skill 和这个 PEM。

完整接入见 [references/onboarding.md](references/onboarding.md)，普通运维见 [references/servers.md](references/servers.md)，Linux tmux 持久计算闭环见 [references/compute.md](references/compute.md)，超算/HPC 基础模块见 [references/supercomputer.md](references/supercomputer.md)，外部计算结果与多场景模板见 [references/supercomputer-scenarios.md](references/supercomputer-scenarios.md)。

## 初始化文件夹

对 Agent 说“用 yun 初始化这里的文件夹”，或“把这里的存储和计算交给 yun”。
“这里”指当前项目目录。Agent 会先检查现有文件和项目约束；如果项目尚未指定
目标服务器或远端根目录，再询问缺少的值。不会借用另一个项目的路径。

目前需要一个已登记、同时具备 `server` 和 `compute` 角色的 **Linux** 目标。
`yunctl.py init` 只建立本机目标登记表；项目文件夹由 `yun_workspace.py init`
处理。下面的 CLI 命令在 **yun Skill 根目录**执行，将示例路径换成待处理项目
的绝对路径：

```powershell
python scripts/yun_workspace.py init "C:\path\to\project" --target linux-new --remote-root /data/my-project --dry-run
python scripts/yun_workspace.py init "C:\path\to\project" --target linux-new --remote-root /data/my-project --confirm-target linux-new
python scripts/yun_workspace.py sync "C:\path\to\project" --dry-run
python scripts/yun_workspace.py sync "C:\path\to\project" --confirm-target linux-new
```

| 文件夹状态 | 初始化后的处理 |
| --- | --- |
| 空目录 | 生成 `.yun-workspace.json`、`YUN_WORKSPACE.md`、`AGENTS.md` 和基础 `.gitignore`。 |
| 已有项目 | 补充缺失的配置和说明；保留原有 `AGENTS.md`、`.gitignore`、源码和数据。已有配置冲突时停止，交由 Agent 核对。 |

正常初始化会先探测目标，再准备远端 `data/`、`runs/`、`cache/`、`envs/` 和
`workspace/`。只想先建立本地配置，可加 `--local-only`，以后用同一条初始化命令
准备远端。初始化不会自动搬迁已有数据，也不会删除本机副本。

日常同步只发布有界源码：Git 项目采用已跟踪文件的当前内容，非 Git 项目扫描
目录；常见密钥、`.env`、数据和权重会被排除，单文件上限为 20 MiB，总量上限为
250 MiB。先用 `sync --dry-run` 核对文件清单。成功发布会返回不可变的远端
`workspace/releases/RELEASE_ID` 路径；计算任务应固定使用该版本，并将大结果写在
远端 `runs/`。已有数据的迁移和项目专用环境仍需按项目情况单独处理。

详细流程见 [references/workspace.md](references/workspace.md)。

## 安全边界

- 自描述头只包含公开连接事实；RSA 私钥正文不会进入 Skill、注册表、日志或 Git。
- 所有 SSH/SCP 调用使用 `-F none`，关闭环境 agent 和口令回退，只允许该 PEM。
- 每次网络操作都使用严格 host-key checking；禁止 `accept-new` 和关闭检查。
- 生产目标写操作仍需显式目标确认；“提交成功”仍不等于“计算完成”。
- PEM 为无人值守用途的无口令高权限凭据。任何拿到 PEM 且能访问目标网络的人都可能控制服务器，绝不能提交 GitHub、发送聊天或上传普通网盘。

```bash
python -m unittest discover -s tests -v
python -m py_compile scripts/yunctl.py
python -m py_compile scripts/yun_workspace.py
```

## PEM 与 Linux 接入原理图

下面的原理图以 Linux 目标为例，展开首次接入、PEM 携带、主机指纹固定，以及换控制电脑后的连接与任务流程。

![云 Skill 的完整连接原理图：一台服务器一个 PEM](assets/yun-skill-flow.png)
