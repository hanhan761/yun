---
name: yun
description: 管理已授权主机和科研计算。用于 yun/yunskills、一键交接、优先级、进度条、跨 Agent 排障、Slurm、网站运维、Endnote 提醒与有限恢复、Google Drive 直连归档和找回。
---

# 云 · 计算、提醒与云盘

涉及计算调度、任务进度或用户调用 $yun、/yun、yunskills 时，先看当前项目规则、工作区和检查点。只做已授权的事；入口本身不是提交或变更授权。使用本技能 scripts/yun.py 的绝对路径，保留项目工作目录。下文 yun 是同一入口的 PowerShell 短命令。

## 共享池：一次交接，凭回执核对

**先识别原生产者。** 已有项目台账、工作键生产者、Endnote 绑定或依赖同步 HQ 作业号时，沿用原项目批量入口及 queue dispatch，不走通用入口，不双投。不要把任意参数 JSON 当作通用清单。

**通用项目由 Agent 准备。** 在项目目录核实规则、授权、输入、发布摘要、所有可用 placements、资源与许可证、输出隔离、稳定 work_key、completion、检查点。只在首次登记明确清单时用 yun check a.json b.json --save（本地写配方，不提交、不覆盖）；已有 .yun-run.json 先审阅，yun check 只做本地检查。已授权后执行其一：

~~~powershell
yun run                    # 已登记配方
yun submit a.json b.json   # 或一次性清单，不和 run 重复用
~~~

Agent 首次提交前定级：用户指定优先；P1 关键阻塞或硬截止，P2 常规默认，P3 可延后。整批 --priority 1；混批写 priority_level 1/2/3，不能混写旧 priority。仅真实前置用 deps；独立任务一次交齐，不等机器、邮件或前一算例。4090 接管、HQ 选机补位，不手抢、不另开调度器、不为调级重投。隔离无效清单用 queue ready，已接收部分绝不重发。

- **交接**：保存批次号。yun receipt 批次号 只读对账；并发接手用 yun receipt --history 或 yun receipt --work-key 工作键，勿盲信最近指针。索引不等于接管，accepted 不等于开工，退出零不等于科学验收。回执不明先对账，不自动重发。
- **排障**：yun status 先区分待准入、依赖、限机、容量、执行器，双机候选不相加。详细诊断用 queue fleet。失联不等于停止。生成清单、资源排障及项目模板见[资源池](references/resource-pool.md)。
- **能量化就配 Endnote 进度条。** 原绑定持续带数值 yun_priority、已确认的 hq_job_id（必要时 hq_task_id）。从准备起明确单位、分母、独立证据，接手核对优先级与实际进度。只有自报就标未核验，无分母只报阶段和完成量；不按心跳或耗时估算，不另建任务或邮件，进度不替代验收。见[进度接入](references/endnote/workflow.md)。

- **失联保护**：HQ 报失败但现场在算，保留原锁、预留与验收条件，不停、不重投。用 yun status --json 查 reconcile；review 或证据矛盾交 Agent 查原台账。重复 run 命中本地同批索引只读查账；旧 dispatch 的认领不等于 HQ 确认。

微型补位由共享池自动处理，不为抢槽缩小任务声明。yun status --json 查看实际额度和失联执行器占用。

排障用 yun status --detail。对比 5 分钟、30 分钟、2 小时、24 小时实际覆盖和同类任务吞吐，不把占槽时间当 GPU 运算。新任务按实测峰值和线程扩展性申请；不改排队和在算合同。

## 按任务加载

共享队列之外，先查 [目标、授权及分支索引](references/operations.md) 对应章节，再读所需专题。不要为一项任务巡检无关机器。

| 任务 | 入口与参考 |
|---|---|
| 主机、接入、工作区 | machine / workspace；[连接](references/control-plane.md)、[工作区](references/workspace.md)。普通 SSH 用已验证 self-describing PEM、import-pem 和 probe，绝不跳过身份校验 |
| 超算 | [超算作业](references/supercomputer.md) 按站点规则，不套用共享池 |
| 部署、DNS | [服务器](references/servers.md)；Cloudflare official MCP connection 优先。生产变更须核对目标、持久路径和回滚 |
| 跟踪与恢复 | notify / recover；[提醒](references/endnote/workflow.md)、[有限恢复](references/endnote/recovery.md)。仅按请求开提醒；汇报、验收和归档清理前读[进度可信判定](references/endnote/progress-integrity.md)，独立核对实际进度与请求的产物 |
| 归档与取回 | drive；[归档交接](references/archive-handoff.md)、[直连](references/google-drive.md)。仅已验证物理网卡直连，不回退代理 |
| 维护或分享 | [发布清单](references/packaging.md)，不打包私有状态 |

不读取或展示口令、令牌和私钥正文。明确目标限制优先，不用其他主机兜底。后台 PowerShell 若继承的 PATHEXT 缺少 .EXE，先运行脚本 scripts/Initialize-NativeCommands.ps1；yun.ps1 已自动处理。Windows 无人值守通过 node_repl 隐藏启动（windowsHide: true；Python 用 CREATE_NO_WINDOW）。保护目标的 --confirm-target 是核对，不扩大授权。
