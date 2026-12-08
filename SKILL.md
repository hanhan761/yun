---
name: yun
description: 统一管理已授权主机与实验：yun 连接和计算、endnote 邮件提醒与有限恢复、Google Drive 云端归档。用户提到 yun/yunskills、实验提醒、云盘归档、归档交接/找回或不消耗梯子流量的上传时使用；云盘仅走已验证物理网卡直连，失败不回退代理。
---

通过 `$yun` 或旧称 yunskills 调用本统一技能。

## 统一入口

本技能同时包含 Yun 控制器、Endnote 客户端与巡检工具、Google Drive 归档工具，不依赖另装 endnote 技能。命令在本技能根目录运行：

| 能力 | 入口 | 按需阅读 |
| --- | --- | --- |
| 主机连接与任务 | `python scripts/yun.py machine ...` | 下文原有目标与平台分支 |
| 项目工作区 | `python scripts/yun.py workspace ...` | [工作区](references/workspace.md) |
| 实验邮件提醒 | `python scripts/yun.py notify ...` | [Endnote 流程](references/endnote/workflow.md) |
| 已批准任务的有限恢复 | `python scripts/yun.py recover ...` | [恢复契约](references/endnote/recovery.md) |
| 实验归档交接、跨 Agent 查找与取回 | `python scripts/yun.py drive archive ...` | [归档交接协议](references/archive-handoff.md) |
| Google Drive 文件、容量与归档 | `python scripts/yun.py drive ...` | [云盘与零梯子流量传输](references/google-drive.md) |

### 进度真实性

实验进度、完成汇报和归档清理前阅读 [进度可信判定](references/endnote/progress-integrity.md)。优先读取独立 assessment；未接入或证据过期必须明确未核验／未知，不能用心跳、退出零或自报 100% 代替完成证据。

### 实验到归档的闭环

1. 沿用项目已授权目标和真实任务；连接、只读巡检、通知、执行、归档是不同动作，不能相互扩大授权。
2. 用户要求提醒才接入 Endnote，复用私有配置中的收件人和既有任务。固定模块 group；真实执行才上报 started。
3. 实验结束分别核验退出码、科学结果与请求产物。需要归档时，先 `drive plan` 核对所选产物，普通 DNS 直连失败时用 `drive discover` 寻找 Google 前端，再 `drive probe` 核验该机器的物理直连线路。
4. 实验迁出以释放磁盘时用 `drive archive put` 生成本机/云端双份清单、稳定云端链接和可搜索目录；`archive find` 查找、`archive restore` 校验取回。单独 `drive upload` 只算复制，不删除源文件或云端已有对象；校验通过才称“归档完成”。计算成功而归档受阻时，分别报告，不伪造归档成功或重复启动实验。
5. 无可用直连线路就停止归档，保留本地产物。不能使用 0.01 倍率、普通代理、全局 TUN、付费中转或桌面端自动同步来冒充“零梯子流量”。远端归档仅在已选授权目标上验证、执行；不自动购买服务器或换目标。

交接或接手实验数据时，先读 [归档交接协议](references/archive-handoff.md)。定位以双端清单、归档编号和稳定文件夹 ID 为准，不依赖旧聊天；归档 Agent 必须交付用途/来源、文件清单与接手包，使用 Agent 先查询核对再校验取回。科学状态和文件传输状态分别记录。

Google Drive 桌面版安装或登录不证明上传不扣流量。严格传输仅使用本技能的 `drive` 入口；它把 DNS 与 HTTPS 连接绑定物理网卡，不修改系统代理、TUN 或全局路由，无代理回退。网络探测成功也不等于 Google 已授权或文件已上传。




# 云

Use the bundled control plane. Treat a `YUN-BUNDLE-V1` PEM as the portable source
of truth and the user-local registry/known-hosts files as reproducible cache.
Never reconstruct a private connection from conversation history.

## Target selection

Resolve user-provided machine aliases from the current project and the local registered targets. Never infer a network address or reuse an alias from a different user. A named target selects the machine, not extra write or deployment authority; if no unambiguous target exists, ask for the missing target.

## Execution location and Windows controller windows

- Establish where the task runs before launching compute. Use the user's explicit
  machine choice or an unambiguous project/active-task target; state that location.
  If neither establishes a location, ask which machine to use before starting.
  Do not silently run remote-intended workloads on the local computer.
- On Windows, unattended controller operations must not show PowerShell, CMD,
  SSH, Python, or other console windows. Prefer `node_repl` file APIs and spawn
  children with `windowsHide: true`, captured output, and no interactive terminal.
  When PowerShell is needed, use `-NoProfile -NonInteractive -WindowStyle Hidden`.
  Python children require `subprocess.CREATE_NO_WINDOW`; Start-Process requires
  `-WindowStyle Hidden`. Avoid direct shell-tool calls that flash outer windows.
- Preserve all registry, PEM, account, and pinned-host verification. Never bypass
  identity checks to hide windows. Windows system OpenSSH was observed to exit 255
  under console-free spawn on this controller; the project's `yun_hidden.py`
  selects the installed Git OpenSSH binaries with the same validated connection
  arguments and captures/forwards output. Do not modify global yun execution code
  or add window watchdogs. Do not terminate unrelated terminals.

## 天河超算入口

当用户选择天河/aTrust + yhbatch 路线时，读取 [天河连接手册](references/tianhe-connection.md) 和 [超算作业流程](references/tianhe-dft.md)。目标、地址、账号和主机指纹必须来自用户本机经确认的 profile；公开 Skill 不包含任何人的实际连接资料或密码。

Windows 可在用户明确授权后使用 CurrentUser DPAPI 私有密文；每次连接依次验证 profile、主机 pin 和当前凭据。密文缺失、身份变化或认证拒绝时停止，不回退旧密码。网络/代理或监控问题按 [接入诊断](references/tianhe-access-recovery.md) 分层处理，不关闭校验或改变其他网络设置。

## Start every run

Cloudflare or Alibaba Cloud account, domain, DNS, ICP, or OPC-only tasks follow
the matching provider branch without selecting or probing an unrelated SSH target. For the Tianhe
password route above, follow its reference instead of
the ordinary PEM init/targets/onboarding sequence below. Do not treat its absence
from the PEM registry as a missing connection or overwrite other targets.

1. Resolve this skill directory. If the user supplied an exact self-describing
   PEM path, run `python scripts/yunctl.py import-pem PATH`; never search for it.
2. Otherwise run `python scripts/yunctl.py init`, then `targets`, and match the
   requested target using the aliases above.
3. If the target remains absent, take the onboarding branch. Otherwise run
   `python scripts/yunctl.py probe TARGET` before its first operation this turn.
4. Read the selected branch reference before acting. Read
   [references/registry.md](references/registry.md) as well only when creating,
   replacing, or diagnosing the local target registry.

For a Windows target, read [references/windows.md](references/windows.md) before
onboarding or operation. Select commands from the registered remote `platform`,
not the controller's OS. Missing `platform` means Linux for legacy compatibility.
Windows registration uses `--platform windows --role server`; the PEM carries
that platform on import. Windows has no tmux compute or sudo-authorize support.

Never invent or scan for a host. Never bypass an unknown host with
`StrictHostKeyChecking=no` or `accept-new`. Stop when the target, account, or
server fingerprint cannot be verified through an authorized channel.

## Onboarding branch

For Linux read [references/onboarding.md](references/onboarding.md); for Windows
read [references/windows.md](references/windows.md). Then generate a
unique client key locally, install only its `.pub` half, verify and pin the
server's host key out of band, run `register`, accept with `probe`, and finish
with `bundle-pem TARGET`. Only the resulting PEM needs to travel with this Skill.

Complete onboarding only after strict non-interactive login, registered `probe`,
bundle validation, and an isolated `import-pem` all pass. An unbundled generated
PEM is only a key; a validated self-describing PEM is the portable connection.

## Compute branch

### 天河超算 / DFT

Use the selected Tianhe references for aTrust, site scheduling, bounded source releases and result verification. The password-session helper only offers read-only preflight/queue actions; use a separately authorized, verified site-specific submission controller for writes. The registered PEM adapter supports a checksum-gated site submission. A project node budget is not the scheduler's universal quota; verify active allocations and pending-job limits each time. Do not run scientific compute on the login node.

For Linux only, read [references/compute.md](references/compute.md), then use `yunctl.py` for the
submit → status/logs → fetch or cancel → cleanup lifecycle.

Complete a job only after observing a terminal state and exit code, reviewing a
redacted log summary, and fetching or verifying every requested result. A job
ID proves submission, not completion.

## 初始化文件夹

Treat “用 yun 初始化文件夹”, “用 yun 初始化这里”, and requests to put this
folder's storage and compute on yun as this feature. “这里” means the current
working directory in the user's project, not this Skill's directory. First
inspect that directory, its `AGENTS.md`, and any `.yun-workspace.json`; reuse
an unambiguous target and remote root recorded for this project. Do not copy
either value from a different project.

Read [references/workspace.md](references/workspace.md). Use
`scripts/yun_workspace.py` for initial setup and bounded source releases. An
empty folder gets minimal project guidance; an existing project keeps its
files and instructions. Inspect existing project rules before reconciling
their storage and compute paths. The workspace helper currently requires one
registered Linux target with both `server` and `compute` roles. Do not infer a
missing target or remote root; ask only for a value that the request and this
project cannot establish. Initialization does not authorize migration or
deletion of existing local data.

## Server branch

Read [references/servers.md](references/servers.md), then use `probe`, declared
`exec` intent, and bounded `upload`/`download` operations.

For source synchronization, static publication, application/image deployment,
database migration, or any mutation on a resource-constrained production host,
also read [references/fragile-production-deployments.md](references/fragile-production-deployments.md).
Apply its release safety gate before the first production mutation. On a
protected, resource-constrained, or previously deployment-stalled production
target, refuse an ordinary release path that builds runtime artifacts on-host,
including a project-owned script that does so. Do not partially run that path.
Return the rejected step and the repository-specific off-host-build,
immutable-artifact, no-build activation path. An exceptional on-host build is
not implicitly authorized by a deployment request; consider it only under the
reference's separate exception procedure.

For availability, recovery, or outage questions, follow the layered health
check in `references/servers.md`. Report host reachability, application origin,
ingress connector or reverse proxy, and public endpoint separately. Never infer
that a server is down from a public HTTP error alone, or that a public service
has recovered from SSH reachability alone.

Complete a mutation only after verifying the requested outcome. For deployment
or configuration work, preserve and identify a tested rollback path.

## Alibaba Cloud branch

For Alibaba Cloud domain/DNS/ICP work and OPC package workflows, read
[references/aliyun.md](references/aliyun.md). Use the official authorized
service and the exact requested account and domain. Prefer the configured
Alibaba Domain MCP; the bundled read-only helper is the current-session fallback.
Preserve existing servers, DNS records, and workloads. Purchasing a new cloud
resource is a separate financial action, never implied by DNS setup.

## Cloudflare branch

Read [references/cloudflare.md](references/cloudflare.md). Prefer the authorized
Cloudflare official MCP connection for the requested account operations, and
consult the installed official Cloudflare plugin skill relevant to the product.
Keep the existing token adapter and dashboard workflow as fallbacks; an OAuth
connection does not require an API token in chat.

Plan DNS changes for the user-authorized outcome, inspect the exact current
record and authority, and retain a rollback path. Independently verify public
DNS and HTTPS after an apply. Do not ask again when the user has already
authorized the intended outcome and the target is unambiguous.

## Authority and safety

- Treat invocation as authority only for the requested target and outcome.
- Perform read-only inspection on a registered target. Require an explicit user
  request before writes, restarts, deployment, cancellation, billable compute,
  firewall/DNS changes, or public cutover.
- Pass `--confirm-target TARGET` for protected-target writes, uploads, job
  submission, cancellation, and cleanup. This verifies target selection; it
  does not replace user authority.
- Never open, print, copy into the Skill, or return private-key bodies,
  passphrases, populated `.env` files, API keys, cloud tokens, or secret-manager
  values. Let only `yunctl.py bundle-pem` stream a key locally into a restricted,
  validated candidate for atomic in-place replacement. Let only the bundled
  Cloudflare adapter accept an API token through a hidden prompt and decrypt it
  locally in-process; it must never emit the value. OAuth credentials are managed
  by Codex and Cloudflare; do not inspect, extract, or copy them.
- Never put secrets in command arguments, submitted scripts, logs, target
  metadata, or summaries.
- Preserve unrelated workloads. Inspect identity, disk, ports, active jobs, and
  service ownership before a mutation.
- Prefer reversible operations. Refuse recursive deletion, destructive Git,
  disk formatting, account lockout, or key rotation without exact authority and
  verified path/target boundaries.

## Control-plane entry point

Run from the skill directory:

```text
python scripts/yunctl.py --help
```

The CLI accepts only imported or registered targets, verifies hostname, port,
user, exact PEM, client fingerprint, dedicated known-hosts cache, and pinned
host-key fingerprint before network use. It disables SSH config and ambient
agents on every command. The PEM embeds public connection metadata, never a
second credential; its RSA private body remains directly OpenSSH-compatible.

Ordinary server control requires only Python 3, the system OpenSSH client, a
reachable Linux or Windows OpenSSH server, and one bundled PEM. Windows also
needs Windows PowerShell 5.1 on the target and `sftp` on the controller. Remote
Windows command-line operations do not provide RDP or interactive desktop control.
Registry and known-hosts cache are
generated on import. Tailscale, cloud SDKs, MCP, and user SSH config are not
required by the Skill. The optional compute branch also requires remote Bash,
tmux, and setsid.
