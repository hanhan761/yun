---
name: yun
description: 管理已授权主机和科研计算。用于 yun/yunskills、共享队列提交与排障、Slurm、网站运维、Endnote 提醒与有限恢复、Google Drive 直连归档和找回。
---

# 云 · 计算、提醒与云盘

用户调用 $yun、/yun 或 yunskills 时，先看当前项目规则、工作区和检查点。只做已授权的事；入口本身不是提交或变更授权。使用本技能 scripts/yun.py 的绝对路径，保留项目工作目录。下文 yun 是同一入口的 PowerShell 短命令。

## 共享池：提交一次，凭回执核对

**先识别原生产者。** 已绑定项目台账、工作键、Endnote 或依赖同步 HQ 作业号时，沿用项目批量入口及 queue dispatch，不再走通用入口。不要把任意参数 JSON 当成通用清单。

通用同池清单从项目目录执行：

~~~powershell
yun submit a.json b.json   # 整批预检并交接；一份也可以
yun receipt                # 本项目最近批次；并行操作时显式传批次号
yun status                 # 双机负载、排队原因
~~~

- 只想预检用 yun check a.json；不探测远端。submit 调用 queue enqueue ... --confirm-target workstation，4090 是协调机，不指定执行机。自动记下批次号；accepted 表示持久接管，不表示开工或完成。回执不明用 yun receipt 批次号，只读对账，不能猜测重投。
- 一次交齐明确、就绪的独立任务。仅用 deps 表达真实前置；不等空位、上一任务、邮件或窗口，不另起调度器。需要隔离坏清单时用 queue ready a.json b.json --confirm-target workstation，不能重投已接收部分。
- 生成清单、配资源或排障时读 [资源池](references/resource-pool.md)。核实项目允许的所有 placements、发布摘要、输入、输出隔离、CPU/GPU、内存、许可证和配额。保留稳定 work_key、completion、检查点和验收条件。维护命令不能绕过队列。用户无需手选硬件。
- 诊断先分清依赖、机器限制、内存和忙碌执行器。双机候选数不可相加。详细数据用 queue fleet；用真实进程、独立进度、终态和产物分别核对开工与验收。失联不是停止，退出零不是科学验收。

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
