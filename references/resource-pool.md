# 多机统一任务队列：Yun + HyperQueue

## PowerShell 快捷入口

![一次提交多份清单，队列自动匹配执行机](../assets/yun-quick-submit.png)

在项目目录运行 `yun submit a.json b.json`。可先用 `yun check a.json b.json` 离线验证格式、工作键和登记范围；它不检查远端环境、发布文件或历史工作键。示例 [queue-task.example.json](../assets/queue-task.example.json) 含占位摘要，不能原样提交。仅用于已经准备好的通用任务清单，不能代替项目生产者。


- `yun status` 只查双机，候选任务可能重叠。加 --json 供程序读取；queue fleet 查看双机明细，独立超算适配器不在此包内。退出码 2 表示检查或回执异常，3 表示需对账；均不可据此自动重投。
- 本机命令由已在 PATH 的用户 bin/yun.ps1 转发，不需要改 Profile。其他机器可直接用 Python 3 加技能 scripts/yun.py 的绝对路径代替 yun，或将 scripts/yun.ps1 放到自己的命令目录并按实际安装定位 Python 和技能。无需新服务。

## 实际使用率

yun status --detail 或 --json 查看 usage。采样来自原容量服务的可选 assets/yun-usage.conf 后置步骤，脚本放在池目录。每轮按主机 CPU 计数差、工作组 CPU 核秒和 GPU 采样汇总。窗口显示覆盖秒数，缺样不补零，GPU 占槽不等于运算。长窗口每分钟刷新，保留 24 小时原始记录与首次窗口快照。双机等优先级、等候同分钟的双候选任务交错选择；HQ 仍是唯一派发者。池目录创建 spread.disabled 退回单机原序。

## 微型补位

不改变提交命令。只为新建的单核、至多 1024 MiB CPU 槽在常规装箱之外补位。保留全部原选项，按实际 cgroup 上限扣账。capacity.micro_overhead_mib 是当前可用微型开销，charged_cpu_mib 含额外开销，lost_worker_mib 是失联作业所在执行器去重后的声明量（已包含在总量中）。

默认 512 MiB。授权隔离环境运行 tests/integration_yun_micro.py pool.json，至少 20 次，额外峰值两倍加 16、向上对齐 16，限 96–512 MiB。仅复验通过后在池私有目录 micro.json 写入 samples、extra_mib 和本机 signature(cfg)。机器重启、版本不匹配或内存压力时恢复默认。micro.disabled 禁用新策略，复核后才可重新启用；不重启运行中的 worker。

## 旧执行器剩余内存

仅维护时对已核准的单实例运行 scripts/yun_trim.py 作业/任务/实例，默认只读。--apply 仅对已停止接单、HQ 确认为 lost 且唯一 never-restart CPU 任务仍运行的旧槽回收超出原合同的空额。保留执行器开销、原锁、绑核、任务申请和退出核验。内核硬上限读回与进程身份均匹配才减记，capacity.reclaimed_mib 仅统计仍在现场的回收额。不要在补位后单独恢复旧上限。

## 失联对账

yun status 中 P1–P3 按共享队列计数，等待时间从首次连续观察就绪算起，不是提交时长。内存可用不等于可新增额度。

已配置共享池的执行机用用户级 yun-reconcile.timer 每分钟核对一次。脚本安装到 ~/.local/share/yun/reconcile/yun_reconcile.py，配置见 assets/yun-reconcile.*，读取 ~/.local/state/yun-hq/jaxfem-elastic-84。只写 ~/.local/state/yun-reconcile，最多保留 128 条结束记录。不操作 HQ、作业锁或原台账。

yun status --json 的 reconcile 按 job/task/instance 列出：lost_running 保持计算，uncertain 现场待核，review 交 Agent 核查，verification_passed / verified_by_contract 仅表示相应原合同证据通过。缺测不要推断空闲。重复 run 按本地批次和工作键查账；索引缺失时先查原回执，旧 dispatch 的 claim 不等于成功。并行 dispatch 返回不清时逐份核对，勿整批重发。

## 项目一键交接

只用于获准使用共享池、没有独立生产者的通用清单。Agent 在项目目录首次登记，用户不必编辑 JSON：

~~~powershell
yun check a.json b.json --save   # 仅登记，不联网、不覆盖
yun check                        # 重新预检当前文件
yun run                          # 确认后只交接一次
yun receipt --history            # 本机索引，不是接管证明
yun receipt --work-key project/case/release
yun status
~~~

- **首次登记**：最近的 .yun-pool.json 所在目录（没有则用当前目录）生成 .yun-run.json。只保存相对路径，不冻结文件内容；run 每次重读、验证并冻结本次输入。不得登记不受信任的配方。只提交一次用 yun submit a.json b.json，不需要登记。不要对同一批再执行 run。
- **入口隔离**：不扫描目录、不执行本机配方命令。已有项目台账、工作键生产者或原 Endnote 绑定时，沿用原项目提交和收集入口。可用 {"mode":"producer"} 标记，阻止误用快捷提交。直接操作底层队列不依赖此标记。
- **混合优先级**：Agent 在首次提交前选 priority_level 1/2/3，默认 P2。不能同时写旧 priority 权重。整批覆盖用 yun run --priority 1。接管不等于开工；接管待办按标记时间进入准入，HQ 调度时才使用权重，不能抢停运行任务。
- **回执**：最近的项目标记（.yun-run.json 或 .yun-pool.json）确定索引范围。~/.config/yun/last-batch 保留原指针与每项目最近 128 个批次的时间、工作键指纹、清单/任务序号和档位，不保存原始工作键或命令。索引从升级后的快捷交接开始。并发时优先用显式批次号；同键多批次时用 yun receipt --history --work-key 工作键 筛选，再逐一用 yun receipt 批次号 只读对账。上传前即记号，断线或未找到记录均不能据此重投。
- **排障**：status 分机显示 GPU 匹配、限机、执行器和依赖问题，另列协调机待准入及近期需对账批次。候选有重叠，不可相加。--json 查看原始遥测。老快照不能判断空闲。
- **退出码**：check 仅验证本地输入和登记，不核实远端环境、历史认领或实际发布文件。占位摘要返回 2、local_ready=false。3 表示需对账或进度字段不完整；失败不自动重发。

### 两种配方，任选一种

已有清单时 --save 生成如下结构，清单必须在项目内：

~~~json
{"mode":"pool","manifests":["a.json","b.json"]}
~~~

批量同型算例也可共用 defaults。以下故意使用占位摘要；改为实际核验过的环境、输入、摘要、输出隔离和验收条件后才能提交。每行显式保留真实工作键；任务字段整体覆盖同名默认值，args 逐项追加到各候选机 argv，绝不拼 shell。

~~~json
{
  "mode":"pool", "name":"scan",
  "defaults":{
    "cpus":4, "mem_mib":8192, "gpus":0,
    "completion":{"kind":"verification","path":"result.json","field":"verified","equals":true},
    "placements":[{"target":"workstation","cwd":"/srv/example","argv":["/usr/bin/python3","/srv/example/run.py"],"output_root":"/srv/runs","release_manifest":"/srv/example/release.json","release_sha256":"0000000000000000000000000000000000000000000000000000000000000000"}]
  },
  "tasks":[
    {"id":"a","work_key":"scan/a/v1","priority_level":1,"args":["--case","a"]},
    {"id":"b","work_key":"scan/b/v1","priority_level":3,"args":["--case","b"]}
  ]
}
~~~

## 整批交接：不依赖提交智能体存活

在原项目目录调用技能的绝对路径，保留 .yun-pool.json 与项目范围。当前常驻接收端为 workstation，仍由原 HQ 适配器分配执行机。通用清单的默认用法（在技能目录调用时按实际项目指定池）：

~~~bash
python scripts/yun.py queue enqueue a.json b.json --confirm-target workstation
python scripts/yun.py queue receipt BATCH_ID
~~~

- 每个文件是一个独立 DAG。把同一 DAG 的真实依赖写进 deps；不要把跨文件前置关系当成独立项。需要输入生成、首例核验或许可证的分支只在满足约束后进入相应阶段，其他就绪分支先交付。使用稳定 work_key、completion、真实 CPU/RAM/GPU 需求和所有已核验 placements。工作键不能含用于绕过去重的 agent 标识或时间戳。
- 客户端在一次上传前检查格式、重复工作键与项目目标。预检失败未接收，纠正错误或拆出合格项立即上交。返回的最后一个 JSON 对象含 batch 和按输入顺序从 0 开始的 jobs。stderr 预告的摘要不等于确认。收到 accepted 即可离开，不要保持窗口或轮询资源；若需要保留作业号，用 receipt 对账。无回执时按预告 ID 查账，不能据此断定未提交。
- 4090 将清单和状态原子落盘，由 yun-handoff.path 在 pending 目录变更时唤醒原适配器，yun-handoff.timer 约 10 秒兜底，不等待求解。HQ 不在线时保留 pending；恢复后仅推进还未尝试的项。提交中的中断或拒绝记 reconcile_before_retry，检查原 yun-submissions、work-claims 和 HQ 现场，不自动重投。失败不阻断后续独立项。相同整批再次接收复用原 batch，不新建科学执行。
- submitted 和 hq_job_id 是 HQ 已收件，不是正在执行、收敛或科学验收。receipt 为交接凭据，运行看 queue inspect / fleet 与项目 Endnote，完成核对实际产物。需要同步得到原始 HQ 回执的已有项目保留 queue dispatch，不同时使用两个入口。不在已签名或冻结的发布中硬改受试流程。
- 维护：协调端私有 server_dir/yun-handoff 下 config.json 固定 server_dir、hq、hq_sha256、adapters（已批准适配器摘要到绝对路径）；脚本和配置私有部署。assets/yun-handoff.service、.path 与 .timer 是本池配置模板。pending 只存标记，batches/批次ID/ 下保存 payload.json 和 status.json，状态原子更新。核对 timer enabled/active、服务 Result 与任务状态；出现摘要不符先检查发布身份，不能删除 claim 或启用未登记适配器。

## 独立输入故障隔离

同一批包含多个独立 DAG，若各项来自不同生成器、可能有无效输入，用 python scripts/yun.py queue ready a.json b.json --confirm-target workstation。只给已经授权的明确文件；不要遍历历史目录、草稿或派生结果当作新工作。逐个 DAG 预检，坏输入或工作键冲突的图单独隔离，其他合格图一次持久交接。整批必须一并接受或拒绝时仍使用 enqueue。原生产者绑定项目台账时优先使用原入口的批量模式，不重复投递。

首行 preflight.input_indices 按最终 jobs 顺序列出原输入的零基序号，not_sent 是未发送项。预检不是回执。返回 3 仅在看到 accepted 或同批已存在的有效回执时表示部分交接成功，未收到回执按预告批次 ID 查账，不能盲重发。全无合格项返回 2。提交仍走原适配器，保留真实 deps、预算、主机授权与完成判据。大结果保留原件；完成标记 JSON 不超过 4 MiB，使用独立小收据绑定文件摘要和实际验收字段，绝不以进程结束代替结果通过。

## 选择与边界

用于已授权 Linux 工作站的独立脚本、有限元求解、多初值和后处理批次。
采用成熟调度器，Yun 只负责身份、发布、任务契约与结果追溯，不另写一套抢占/队列算法。

| 方案 | 适用范围 | 本技能选择 |
| --- | --- | --- |
| [HyperQueue](https://github.com/It4innovations/hyperqueue) | 任意命令、CPU/GPU/内存资源、多任务与 HPC allocation 内调度 | 两台既有工作站的默认候选 |
| [SkyPilot](https://github.com/skypilot-org/skypilot) | 既有 SSH 节点池及多云基础设施统一管理 | 需要云扩展、整套基础设施生命周期时再评估 |
| [Ray](https://docs.ray.io/en/latest/ray-core/scheduling/resources.html) | Python 分布式任务图和 actor | 已有应用依赖 Ray 时沿用，不为运行普通 Bash 求解器强行重写 |
| 站点 Slurm/PBS | 超算节点配额、排队和分配 | 保留站点调度权；HQ worker 只能在获准 allocation 内运行 |

这是根据两台异构工作站与现有脚本做的适配判断，不是性能排名。
SkyPilot 当前已有 [SSH Node Pools](https://docs.skypilot.ai/en/stable/reservations/existing-machines.html)，不能沿用旧版本资料声称接入既有机器必须安装 Kubernetes。

## 架构

客户端（可为 Windows）→ Yun 验证 SSH / 上传小任务清单 → Linux 协调节点 → HQ 统一队列 → 多台 worker。
结果和大文件留在实际执行节点。Endnote 消费状态和科学验收记录，不再让 Windows 成为工作站队列的必需心跳中继。

协调节点选常在线、磁盘与端口核验通过的已授权 Linux 主机。3090/4090 是资源池成员，
不是两条互相看不到的项目队列。每个物理 GPU 默认一个排他槽位；为 GPU 保留配套 CPU 与内存，CPU 任务使用另行核定的 CPU 分区，
不能因为 GPU 被占用就阻塞整机，也不能让 CPU 作业先占满 GPU 所需的配套资源。

**适配器存在或隔离测试通过，不能替代具体项目的生产接入验收。**
上线前检查两台真实机器的环境、互通、私有访问文件、已有任务占用与服务归属。不要自动重启或搬迁在算的实验。

## 默认提交职责

每次计算提交由 agent 自动准备资源配置，用户只需说明任务和优先级；不把填写资源参数或选择 3090/4090 再交回用户。

1. 在用户授权范围内核对所有候选节点及本池预约，剔除环境、输入、磁盘或内存/显存不满足的节点；同时计入未纳管的现有作业，避免重复分配。
2. 依据同类任务实测耗时、CPU 扩展性和内存/显存峰值选择 CPU 数、GPU 槽位与并发，预留系统余量。缺少实测时从保守配置和首个实际任务采样开始，不照抄示例数值、不因卡快就强制搬迁检查点。
3. 为 CPU 与 GPU 任务分别填入资源请求；需要时配置容器硬限制。按项目主线优先级排队，利用满足条件的剩余资源推进其他任务；不靠缩小科学规模、改变停止指标或附加短时截断提高表面吞吐。
4. 通过唯一协调入口提交，核对实际 worker、CPU/GPU 绑定、启动状态与真实步数推进，记录资源配置和调度身份。运行后用新实测更新后续任务 profile，已运行任务的配置变更须维护其检查点和科学一致性。
5. 资源不足自动等待，暂不可达节点从本次候选中排除并按授权恢复流程处理；不能把失联等同终止、释放仍占用的预约或另起重复任务。池未配置/上线时，先按实际已有后端完成可用的资源管理，并明确所处状态。

这项默认职责不增加未授权机器、计费或抢占权限；站点配额和其他人的作业保持优先约束。

## 固定后端与安装

服务单元是模板，需匹配受管节点的服务名、目录和登记配置。这里的 workstation、linux-new 分别为 4090 和 3090 的示例别名，不能代替真实主机登记。

适配器针对 HyperQueue **0.27.0**；提交/查询前核对版本，升级需重跑测试。

官方 Linux x64 制品：
- URL：https://github.com/It4innovations/hyperqueue/releases/download/v0.27.0/hq-v0.27.0-linux-x64.tar.gz
- SHA-256：919af81ff78ed4bc39ada22c9f647edd8047783ee45a677818e08c102c22a092

将制品下载到远端工具目录，核验 SHA-256 后仅提取普通文件 hq，再赋予执行权限。
不下载到项目本地数值目录，不把二进制纳入 skill 包。其他架构从官方 release 核验对应制品，不能套用 x64 摘要。
不运行 curl | sh，不关闭 SSH 身份或 HQ 身份认证。

[服务器部署](https://it4innovations.github.io/hyperqueue/stable/deployment/server/)：
固定 HQ_SERVER_DIR，启用 journal，将服务放在现有受管 Linux 服务或已登记的持久任务中；
设置 --on-server-lost=finish-running 的 worker。journal 恢复不保证最后几秒无丢失，
也不能保证任意应用“恰好执行一次”。重连/重试可能从头计算，科学检查点恢复由应用负责。

[无共享文件系统部署](https://it4innovations.github.io/hyperqueue/stable/deployment/cloud/)：
使用 server generate-access 分离 client/worker 访问文件；worker 侧将相应访问文件以 access.json 放入私有 server-dir。
文件含认证密钥，权限限定当前用户，不输出正文、不进入 GitHub。
访问文件只解决连接，不会同步输入和结果；两节点须提前分别发布相同源码/配置并校验环境。
--host 是公告的连接地址，不应误当作防火墙或监听地址隔离。经核验的私有网络和端口访问控制仍需落实。
由 Yun probe / upload / submit 接入每台登记机器，不使用绕过 Yun 身份规则的 hq worker deploy-ssh。

## 资源准入

任务清单 v1 每项必须有：
- 稳定 id、CPU 线程数、mem_mib、gpus（0 或 1）、GPU 任务的 min_vram_mib。
- priority（越大越优先；队列优先级不抢占已经运行的任务）、可选 deps 与 crash_limit。
- placements：已准备就绪的候选 target，各自的绝对 cwd、argv 数组、输出根目录与固定发布清单。
- release_manifest 和其原始字节 release_sha256。发布清单 schema_version=1，files 为相对文件名 → SHA-256 的非空映射。
  执行前逐文件验证，不允许 ../、绝对路径或符号链接逃逸发布根目录。

只将已经通过设备/驱动、Python/容器、输入完整性和相应物理核验的机器放入 placements。
不把 GPU 作业默默改成 CPU，不改变算法、网格、收敛指标或实验规模。

workers 的容量只登记**归属于本池且实际可用的余量**，保留 OS、桌面和其他人的计算。
旧控制器或容器不会自动被 HQ 发现；不能将满机容量重复承诺给新队列。
存在旧 GPU 任务时，先登记 CPU-only worker 并保留足够内存，待旧任务自然结束再 drain / 配置 GPU worker；
同一台机器多个 worker 的 CPU 与 RAM 预算必须互不重叠。不要假定 HQ worker 的容量可以任意在线热改。

用统一入口生成 worker 参数：
~~~bash
python3 scripts/yun_queue.py worker-args linux-new \
  --cpus '[[20,21,22,23]]' --mem-mib 16384
python3 scripts/yun_queue.py worker-args workstation \
  --cpus '[[4,5,6,7]]' --mem-mib 32768 --gpus 0 --vram-mib 24576
~~~

以上 CPU 编号和容量仅为参数示例，上线必须按实际闲置资源重填。
该命令只输出 argv JSON，不启动服务；用核验过的 HQ 二进制和私有 server-dir 启动所需 worker。
v1 每个 worker 最多暴露一个 GPU；多卡/异构卡组要扩展建模并单独测试。

资源语义：
- --detect-resources=none 关闭自动暴露整机资源，显式声明 CPU、mem、GPU 和 host 标签。
- 本适配器统一以 MiB 给显式 mem 标量赋值，不混用 HQ 自动检测内存的单位约定。
- GPU 显存要求是准入元数据，配合整卡排他；不能凭 GPU 利用率瞬时低就自动开启多进程共享。
- [HQ 资源是逻辑预约](https://it4innovations.github.io/hyperqueue/stable/jobs/resources/)，不提供 RAM/VRAM 硬隔离。
  原生 runner 通过 sched_setaffinity 绑定 CPU、限制常用 BLAS/OMP 线程，并让 CPU 任务 CUDA_VISIBLE_DEVICES=""。
  需要内存硬限额时，使用已核验的 cgroup/systemd 或容器 profile。
- 若 argv 启动 Docker，宿主进程亲和性和 CUDA 环境不会自动传给 Docker daemon 创建的容器。
  发布内的容器启动器必须读取 HQ_CPUS / GPU 分配并显式设置 --cpuset-cpus、--memory、GPU 设备与容器环境。
  禁止宣称原生 runner 已隔离容器。
- 资源变体只保证匹配可用配置，不保证每次都选“全局最快”的 4090。吞吐优化依据同任务的实测耗时和峰值，
  并保留主线优先级、内存余量和公平性；低利用率不等于可以安全加并发。


## GPU 配套资源保护与平滑迁移

对已核验并完成迁移的池，agent 为新任务自动填入 `worker_class`：GPU 任务为 `gpu`，CPU 任务为 `cpu`；与 `gpus` 不一致时拒绝提交。worker 通过 `worker-args --worker-class gpu` 或 `--worker-class cpu` 生成参数，CPU/RAM 仍按实测和机器余量登记，不增加并发总预算。

- 受保护 GPU worker 仅暴露 `yun/host/gpu/<target hash>` 主机资源标签，**不暴露旧的无类别主机标签**。因此新旧 CPU 任务均不能消耗其预留 CPU/RAM；这不是只加一个可被旧任务忽略的装饰标签。
- CPU worker 暴露 `yun/host/cpu/<target hash>`，并保留旧主机标签以排空既有 CPU 队列；它不暴露 GPU，因此不能承接 GPU 任务。
- 未填 `worker_class` 的任务及未指定 `--worker-class` 的 worker 完全保留旧语义。类别资源不匹配时任务等待，不能静默降级到未保护 worker；只有检查实际 worker 已支持对应标签后才能为生产任务启用。
- 运行中的旧任务不终止、不热迁移。等所属 worker 自然空闲后，核对其无正在准备/运行的任务，再切换服务参数；新旧服务不得同时登记同一组 CPU/RAM/GPU。若旧 GPU 队列尚有未启动任务，必须先明确其迁移/排空办法，避免升级后让旧 GPU 请求永久等待。
- 这层保护不自动生成科学待办。实验尚未收敛、已排队、需要诊断必须分别登记；不得用无限重复失败计算来制造 GPU 满载。

例如（资源编号仅示例）：
~~~bash
python3 scripts/yun_queue.py worker-args linux-new --cpus '[[0,1,2,3]]' --mem-mib 16384 --gpus 0 --vram-mib 24576 --worker-class gpu
python3 scripts/yun_queue.py worker-args linux-new --cpus '[[20,21,22,23]]' --mem-mib 16384 --worker-class cpu
~~~

`tests/integration_yun_queue_reservation.py` 在专用隔离 HQ server 上验证：旧 CPU 请求和新 CPU 请求只能在 CPU worker 上排队/执行，GPU worker 空闲也不会吸入 CPU backlog，且 GPU 任务仍可立即开工。该测试不使用 CUDA，也不能替代实际设备和科学任务验收。

## 跨机启动路径与生产补位

无共享文件系统时，HQ 的默认 cwd/stdout/stderr 会继承提交位置，不能沿用协调节点 HOME 路径。适配器固定引导 cwd 为各 Linux worker 均存在的 /tmp，启动日志使用 /tmp 下含清单摘要及 HQ 作业/任务编号的路径；真正计算的 cwd、输出和分支日志仍使用已核验 placement 与独立尝试目录。要验证真实跨机启动，单主机模拟 worker 的测试不足以覆盖这个问题。

项目可用 .yun-pool.json 登记 pool 名、用户私有 client_config 和 allowed_targets。自动提交时读取该登记，传给 queue dispatch/inspect，按真实服务、任务与资源状态验收。协调器和 worker 在 Linux 常驻，任务结束由 HQ 自动填入下一个可运行任务；已有作业持有生产 GPU 锁时只等待交接，不抢占。无进展、待办因环境/求解错误阻塞和队列已清空分别上报，不能用占用显存或循环空跑伪造有效计算。

## 单入口命令

本地编译（无网络、不会提交）：
~~~bash
python scripts/yunctl.py queue compile tasks.json --output tasks.toml
~~~

assets/queue-task.example.json 是脱敏模板，路径与全零摘要须替换为实际已固定发布。
未准备的路径/摘要不会得到成功执行。

生产客户端使用用户私有的 pool.json，字段严格为：
~~~json
{
  "coordinator": "workstation",
  "adapter": "/srv/yun/tools/yun_queue.py",
  "adapter_sha256": "替换为已发布适配器的64位SHA256",
  "hq": "/srv/yun/tools/hq/0.27.0/hq",
  "server_dir": "/home/researcher/.local/state/yun/hq",
  "spool": "/home/researcher/.local/state/yun/hq/manifests"
}
~~~
以上为结构示例，不包含账号凭据。spool 须在已授权协调节点提前建立且只允许当前用户读写；
发布 scripts/yun_queue.py 后固定它的摘要。pool 文件留在用户私有配置目录，不能装入公开技能包。

客户端单次提交与查询：
~~~bash
python scripts/yunctl.py queue dispatch tasks.json --pool pool.json --confirm-target workstation
python scripts/yunctl.py queue inspect --pool pool.json
~~~

dispatch 复用 Yun 登记与指纹核验，先 probe，再上传清单，验证远端适配器摘要后提交。
Windows 使用项目已验证的隐藏 Yun 包装器调用相同 queue 参数，保持 windowsHide / CREATE_NO_WINDOW，
不得为此改全局 SSH。inspect 显式查询 job list --all，避免已完成作业被默认活动任务过滤而“消失”。

也可在 Linux 协调节点使用：
~~~bash
python3 scripts/yun_queue.py submit tasks.json --hq /srv/yun/tools/hq/0.27.0/hq --server-dir /private/hq
python3 scripts/yun_queue.py status --hq /srv/yun/tools/hq/0.27.0/hq --server-dir /private/hq
~~~

提交摘要在协调节点唯一 server-dir 的 yun-submissions 中先原子占位。
同清单二次提交被拒绝；若网络或进程中断造成 submission_started / submission_uncertain，
先按带摘要的 HQ 作业名和输出目录核验是否已经创建。不得自动删占位重提。
该机制依赖唯一协调提交目录，不是跨任意服务的全局恰好一次保障。

应用从 YUN_QUEUE_OUTPUT_DIR 获得独立的 job/task/instance 尝试目录；argv 不经 shell 拼接。
runner 记录实际 target、HQ 身份、发布摘要、时间和退出码；应用 stdout/stderr 留在该尝试目录。
同主机同任务输出根目录有非阻塞锁；跨主机重复执行仍需应用自己的共享 claim/事务或幂等检查点协议。
HQ 原生临时启动日志可能重试覆盖，不以其取代尝试目录日志。

当前适配器不附加短时运行上限，不以“跑了一段时间”代替科学收敛。
若项目确实要求壁钟预算，先显式扩展契约及 HQ time_limit 映射并验证；未知字段直接报错，不能悄悄忽略。
非零应用退出不会由此适配器盲目无限重试。worker 丢失和服务器 journal 恢复的行为按 HQ 原生机制单独测试。

跨主机无共享 claim 且 worker 使用 finish-running 时，显式设置任务 crash_limit="never-restart"，防止原进程仍运行时自动另起重复实例；这不会修复网络断连本身。先核对原执行身份与检查点，再人工授权的控制流程续接。crash_limit也接受正整数或unlimited，缺省保持HQ原默认，不能把0当作禁止重启。

## Endnote 与迁移验收

在 Linux 常驻采集服务合并三类独立事实：
1. 队列：等待/运行/结束、目标、HQ job/task/instance、资源预约、排队原因。
2. 执行：真实 PID/启动代次、退出码、步数与最近推进、日志/检查点时间。
3. 科学：论文停止条件、约束可行性、形态核验、预算退出/不可行停滞。

心跳正常不代表求解在推进，进程 exit 0 不代表论文复现成功。
此处提供字段和接入规范，适配器不创建邮件任务，也不修改现有 Endnote。
需要实际接入时先读 endnote 技能，使用已有任务/服务，避免第二个互相覆盖的采集器。

上线顺序：固定发布与输入 → 清点遗留负载 → 两机私网/认证与服务检查 → 先小任务验收 →
新任务进统一队列 → 旧任务自然结束后逐步归入 → 校验 Endnote 真实推进。
完成迁移后每个物理资源只由一个调度入口承诺，避免“项目队列 + HQ + 人工启动”三方重复占用。

## 复验

本地 Python 3.11+：
~~~bash
python -B -m unittest discover -s tests -p test_yun_queue.py
python -B -m unittest discover -s tests -p test_yunctl.py
python scripts/check_package.py
~~~

Linux 的真实 HQ 后端隔离测试（四个明确空闲逻辑 CPU，示例编号须先核验）：
~~~bash
python3 tests/integration_yun_queue.py --hq /srv/yun/tools/hq/0.27.0/hq \
  --scratch /srv/yun/tool-tests --cpus 50,51,102,103
~~~
测试启停仅属于自己的 HQ server / workers，模拟两节点和 GPU 资源标记，不运行 CUDA：
验证 GPU 预约占用时 CPU 并行、另一候选 worker 接收 GPU 任务、依赖顺序及重复提交拦截。
它不能代替真实 3090/4090 双机连接、显存占用或科学应用验收。

## 原始依据

- [HQ 任务文件与资源变体](https://it4innovations.github.io/hyperqueue/stable/jobs/jobfile/)
- [HQ 资源声明](https://it4innovations.github.io/hyperqueue/stable/jobs/resources/)
- [HQ worker 与断线策略](https://it4innovations.github.io/hyperqueue/stable/deployment/worker/)
- [HQ 任务失败与实例编号](https://it4innovations.github.io/hyperqueue/stable/jobs/failure/)
- [HQ server journal](https://it4innovations.github.io/hyperqueue/stable/deployment/server/)
- [HQ 无共享文件系统接入](https://it4innovations.github.io/hyperqueue/stable/deployment/cloud/)

## 共享入口与跨 agent 协调

受管池在协调节点的固定 server-dir 下登记 yun-policy.json。所有 agent 通过同一私有 pool 配置提交；项目已有 .yun-pool.json 时 queue dispatch/inspect 自动解析该配置，不让每个项目复制一份旧 adapter 摘要。资源池内只使用 queue enqueue 或原有 queue dispatch，不用普通 submit、手工 Docker/后台脚本另起计算；本机 ~/.config/yun/managed-pools.json 登记的目标由 submit 直接拒绝。非计算维护才可显式使用 --maintenance-reason。

每个正式任务提供 work_key，例如 project/case/release-checkpoint。它标识一项科学执行，与 agent、批次名、优先级无关。相同 work_key 的不同清单、不同目标子集只放行一次；网络中断保留 submission_uncertain 和原 claim，先核对真实 HQ 作业，禁止删 claim 盲重提。确有新配置、检查点、分支或修复版时使用新的真实执行身份。无该字段的受管任务在提交前拒绝并说明原因。

协调节点自动补入 worker_class，并逐 placement 对照核定 CPU、RAM、显存容量。CPU/GPU 分区不改变科学计算规模；超出某候选节点的请求直接报告容量问题，由提交者准备合适的真实 placement。迁移期间允许已登记的未来 worker 类别排队，巡检明确显示当前缺少匹配 worker；不把无法运行的请求称为运行。

共享协调锁位于 yun-submissions/.admission.lock；CPU、GPU、不同项目和不同 agent 共用。资源调度仍由 HQ 完成。提交时的去重不能证明未纳管的历史进程已结束，迁移与恢复仍须核验真实进程。

scripts/yun_pool_watch.py 对全部活动 HQ 作业巡检，而非只数某项目清单：记录实际 worker、CPU/GPU 请求、匹配 worker、排队与执行身份。由已授权 Linux 服务每60秒运行并原子写出池状态；不依赖 Windows，查询失效上报 observation_unavailable。它不自动重复失败科学任务。对登记的旧 worker，只在两次运行状态核验均无已分配任务、没有可匹配旧待办且 GPU 无 CUDA 进程时激活已准备的同资源类别配置；人为停止的服务不自动启动，活跃 worker 不停止。

有至少两项输入齐备、资源可匹配的独立 GPU 待办时，应能由两机自动承接。正在准备/长评估、CPU-only 待办、无匹配容量、科学失败需诊断以及待办清空分开记录。一个实验结束但未收敛，不自动产生下一项已获科学核验的任务；项目执行器和台账必须给出后续配置及来源，不能靠无限重复相同失败来填卡。

回归：python -B -m unittest discover -s tests -p 'test_yun_queue*.py'；Linux 同版 Python 执行新增 admission 的真实多进程竞争测试及 test_yun_pool_watch.py。发布时保留旧适配器、私有池配置、worker 配置和原队列日志，不重启协调器、不终止在算任务。

资源池 worker 是共享基础设施，不绑定某个项目批次的截止；由 scripts/yun_pool_worker.py 持有原物理设备互斥锁，设备观察不明或仍有外部 CUDA 进程时等待。项目的截止、种子和科学预算保留在各任务契约与执行器中。共享服务支持长期常驻，不因某批实验结束而拒绝以后其他 agent 的新任务。迁移旧服务时仅在真实空闲后替换入口，不能借基础设施升级延长正在执行的科学任务窗口。监控发布器每轮读取最新实验登记，按每案例最后一项登记核对真实作业/版本；禁止缓存启动时清单造成新任务被旧编号覆盖。

## 科学完成契约与持续执行

共享池新任务必须声明 completion，例如 {"kind":"scientific","path":"campaign/summary.json","field":"converged","equals":true}。path 是相对于 YUN_QUEUE_OUTPUT_DIR 的 JSON 产物，禁止绝对路径、父目录与符号链接越界；field 支持点分隔嵌套字段。核验任务使用 kind=verification 及真实 passed/status 字段。程序退出0后，runner核验真实产物，未满足则保存 application_exit_code=0、scientific_state=incomplete、completion_error 并返回65；不把退出0当作物理正确或收敛。历史已提交任务按原契约执行。

持续实验的运行单元应覆盖其已授权完成条件：一轮候选/随机起点耗尽时，若原总窗口与评估量尚有余量且存在已核验接续规则，固定应用程序继续未尝试分支并保留累计计数。程序错误、无效物理状态、正式优化失败不能盲目重复。资源队列负责分配已提交的持久任务及后续任务，不自行选择新物理参数或伪造可行结果。验收必须覆盖“一轮结束后接续”这一状态变化，不能只用某次双GPU瞬时满载证明长期补位完成。

持续执行的验收须覆盖真实跨轮接续，记录有限元PID/启动代次、轮次和原累计开销。不能只在启动时采一次GPU占用率。Endnote API不接受已结束任务的后续事件；新批次需绑定同group的新监控，保留旧失败，按原授权配置通知。

### 设备故障与待办保护

原生GPU runner在启动placement之前同时检查NVML与CUDA驱动初始化。设备不可用时将execution.json写为blocked_device，并记录device_error、device_observed_at；持有原预约等待恢复，不启动应用、不把后续待办连续消耗成启动失败。恢复后先更新device_state=ready和等待时长，再执行原固定命令。CPU任务不执行该设备检查。该状态是设备阻塞，不是科学运行、收敛或可无限重跑的证据；取消仍由原HQ任务控制。

驱动更新须安排在GPU计算排空后的维护窗口，核验内核模块、NVML和CUDA运行库匹配并完成真实设备/物理检查后重新准入。只有诊断成立、基础设施已修复且原生产者确认退出的任务才进入新修复发布；原进程仍在运行时保留其身份和设备互斥，不因HQ worker失联另起重复实例。原截止、累计开销、检查点和科学判据保持。

### 同轮并发验收（2026-12-24）

- 以原池、授权 placement 和共享定时器为准。规划器在分配锁内复查 HQ，把运行占用从 worker 容量中扣除，优先用现有余量；同优先级先匹配选择较少的请求。每项只取本机匹配的一种 CPU 变体，逐项扣减独立核及主存和开销。扩的是可用 worker，不是重提任务；两台机器同时看见同一个请求时仍由唯一 HQ 分配，多余 worker 30 秒空闲退出。
- fleet 的 gpu_waiting 是全池等待数（包含依赖）；ready_gpu_waiting 仅计已满足依赖项，local_ready_gpu 是本机 GPU worker 可匹配的就绪等待数，不能跨机相加。snapshot_age 与 age 分别对应池快照和弹性检查。own 是 Slurm 账号全部已请求 GPU，包含排队和共享账号上的其他作业，不代表本项目正在用的卡。未知依赖不触发扩容。仅在原授权的可移植阶段和额度内交给 Slurm。
- Linux 隔离回归 tests/integration_yun_pool_parallel.py 以已有 pool.json 为参数，复用原分配锁及剩余资源，使用独立临时 HQ 实例，须有四个空闲核和相应 RAM；验证四个双 placement 短探针同时运行、绑核不重叠及下游等待。它不代表科研吞吐率或全机满载。

同步兼容入口（需维持客户端到各项获得 HQ 回执；异步整批交接优先用 enqueue）：`python scripts/yun.py queue dispatch a.json b.json --confirm-target workstation`。先检查所有清单和重复工作键，预检失败不开始提交；有跨清单前置关系时不要并发提交，放到同一图并声明 deps。预检后每个清单单独保留 HQ 作业、原任务 ID 与回执，按返回顺序输出 JSON 行。部分失败时保留其余成功项，按摘要复核 reconcile_before_retry，不整批重放。SSH 并发窗口只限制传输，不限制计算。已有专用生产者、台账或 Endnote 绑定时仍由原生产者登记与消费回执，不绕行。

### 跨智能体常驻模式（2026-12-24）

- 入口以项目登记为先；未指定池且当前目录及祖先没有 .yun-pool.json 时，dispatch 可从 ~/.config/yun/managed-pools.json 解析所有候选节点共同登记的唯一池。未登记、混池均不猜测。每个任务需有稳定 work_key、completion、资源需求和已准备好的 placements。身份不包含 agent 名。单一候选按约束执行；多个候选由 HQ 选择。不需要各项目先占机器或等待 Endnote 回执。
- 双工作站现用持久化用户单元 yun-pool-capacity.timer 和同名 service（模板在 assets），每 6 秒以 --shared-pool 检查共享队列。以准入后的 CPU 类别、主机标签和容量匹配，不要求项目名称前缀；非共享模式仍遵守专用配置。GPU 排他分配由原 HQ GPU worker 执行。原 yun-jaxfem-capacity.timer 已退役，勿重复启动。历史目录名仅用于沿用同一 allocation.lock、服务配置与监控接口。旧项目专用例程沿用各自的范围。
- 查看 queue fleet 的 source=hq_live、expansion_blocked（本机无法继续扩容的 job/task 和缺少的线程数、MiB，最多 32 条，不等同于全池阻塞）、scope=shared_pool、age、snapshot_age、pool_running 和 local_ready_gpu；assigned 仅兼容原 JAX-FEM 视图。用 systemctl --user is-enabled/is-active 分别检查 timer 的开机启用与当前状态。服务异常先核查现场，不重投未知回执。Slurm 不属于此 HQ 自动扩容域，不从工作站盲目迁移任务。

### 资源利用核对与预防静默降容

queue fleet 的 workstation.intake 显示 HQ 接手前的待处理批次数、最老标记秒数和最近更新的 32 批中需核对的批次与条目；它不代表全部历史。发现 recent_review 用 queue receipt 核对，勿重投。

queue fleet 的 cpu_busy_percent 是 Linux 主机约 1 秒实测，不能把 free_cores（可新增 worker 的逻辑核）当作整机空闲率。queue_pressure 分 CPU/GPU：no_waiting_tasks 无待办；other_placements_only 有任务但没给本机执行路径；dependencies_pending 前置未完成；no_matching_worker_capacity 已列本机但在线 worker 不满足容量；matching_workers_busy 当前合格 worker 有分配；matching_backlog 有匹配空 worker，若持续出现则查调度、应用准备或锁。过时或遗漏证据不当作空闲。service_faults 含失败或正在反复重启的服务名，可能包括已结束的临时单元，先核实范围与时间，不一键重启。

- 发现可用设备缺候选时，回到生产者核实机器授权、程序与输入、挂载、环境及资源需求。已验证能跨机的任务不能因旧 worker 布局继续强制单机；未适配的求解器不自动改成 GPU 版，已提交的任务不重复投放。
- 核对 CPU 资源既看逻辑编号，也看 /sys/devices/system/cpu/cpu*/topology/thread_siblings_list 和物理核租约。固定 worker 的资源应在上线前与弹性分配锁共同核对，保留现有作业。服务重启计数持续增加时查真实冲突，不能把定时器 active 当作容量正常。

### 2026-12-24 双机弹性 CPU 与按阶段用卡
- 两机由同一 yun-pool-capacity.timer 依就绪任务按需建立 CPU worker，空闲 30 秒退出；没有本机就绪任务时 CPU worker 为 0 可以是正常状态。只在已登记物理核和内存池内扩容，不能为凑利用率降低任务要求、绕开原项目限制或复制已有工作键。以各自登记的资源和当前可用内存为准。
- 对新任务默认检查两端，核对输入、环境、输出隔离和发布证明后给出全部可用 placements。旧单机 HQ 合同不会被自动改写。若有明确指定、母数据仅在单机、许可证或资源超限，保留限制并说明原因。旧固定槽位已纳入弹性池，勿与新池重复启动。
- queue fleet 的 capacity 显示预算与预留，worker_memory 为 cgroup 当前及生命周期峰值，slot_peaks_mib 按 CPU 线程数:内存 MiB 记录最近更新的 128 种槽位峰值，不代表单任务峰值。调度器只拿本轮分配后的剩余预算补足到历史峰值的 110%，最多增加申请的 1/8，按实际 memory.max 扣账，不增大 HQ 广告容量。利用率偏低看 utilization_checks；单次 GPU 为零不是故障，查阶段、进程和独立进度。
- 生产者把 CPU 准备、实际 CUDA 计算、CPU 交付分为同一图的不同任务，保留工作键、产物校验与真正的数据依赖。不可分阶段的已有合同保持不变。OOM 必须核对内核和作业终态，保留原失败；新批按同阶段证据提高申请或优化实现，不以缩小申请换并发。

- 共享池新建 CPU 执行器前，对比原方案与按内存、每核内存、线程数排序的候选组合。仅当能多接任务、不减少已分配线程和高优先级名额时换组；新增比较保留原方案的 P1，已让位的等待项在同机下一轮同优先级优先。live-queue.json 的 yielded 与 latest.json 的 deferred 可查让位；仅记录当前队列，不重投。池目录放置 throughput.disabled 可退回原方案。调度提案不是 HQ 派发或吞吐实测。

- 3090（linux-new）作为 CPU 主力：新建多核槽优先选择剩余物理核最多的同一插槽，无法满足时允许跨插槽。候选任务数相同时，额外比较只在不增加预约总量、不让出已选单机项、保护原 P1 和已让位项且可使用更多核时替换。只影响扩容提案，不改 HQ 合同；池目录 compute-first.disabled 可关闭。4090 保持服务预留和原装箱策略。

- 3090 的临时弹性超额预约默认关闭。只对本次明确授权的两笔失联续算启用：主机本地 cpu-burst.json 绑定本次开机、两条原台账、进程启动时间、执行目录和内核限额。移走该文件即可停止新增超额预约，不停在算任务。旧合同仍按原值计费；整机累计最多多预约 12288 MiB，不是物理内存扩容。以 MemAvailable 减系统/GPU 预留、其他 CPU 槽可增长量和额外 2048 MiB 为另一上限。内存 PSI 10/60 秒非零、证据过期或旧槽增长越界即退回正常准入；已放行的任务不抢占。若多任务同时异常增长仍可能 OOM。yun status --detail 分列已用及剩余弹性空间。

### 3090：受控补位

仅 linux-new 池目录的 balance.enabled 启用。先连续旁路比较 30 分钟，再接管新增 CPU 槽；内核新增 OOM kill 回退，移除开关恢复原策略。4090 不变。
- 避开同用户外部会话的窄绑核，扣除未绑核会话的实测 CPU 用量。为 P1 或等待至少 30 分钟的 8 GiB 以上任务保留下次单槽释放的机会。
- 内存 PSI some/full 的 avg10 均为 0、avg60 最大值在 (0, 0.10]，且连续 3 个采样间隔（约 6 秒一个）稳定时，30 秒内最多借额补一个不超过 4 GiB 的请求，另计执行器开销。压力升高停止借额。沿用两份指定租约、累计 12 GiB 上限、旧任务硬上限与系统/GPU 预留。
- balance-state.json 的 2h / 24h 统计只比较提案，不是实际启动或吞吐。结合 HQ 回执、Yun 实际核时和同类验收量评估，不能把外部负载或新提交的 GPU 工作计作调度收益。

### 生产者分流和旁路观察

- `scripts/yun_route.py` 是原生产者调用的库，不是第二个提交器。只比较同工作键、同发布、已授权且验证通过的候选，按等待、传输、计算时间之和选择；相同则优先 HQ。站点快照最多 60 秒，Slurm 必须核对账户、存储、节点和完整墙时预算。没有合格报价返回 hold。
- 新任务的预约试点：生产者先按同一求解器、网格协议、线程及资源合同筛选已核验的峰值，再调用 `yun_sizing.pilot_mib`。传入所有候选平台，任一缺失用空列表，不能删掉该平台。每个平台至少五个独立样本，取最坏峰值留 25% 余量，向上取整到 256 MiB，单次最多减 25%。首例验证前不扩散；已有回执不改价。
- 独立适配验证：`yun_route.qualify_one` 仅用于获准的单节点资格任务。生产者独占认领，发出前持久保留完整墙时；回执不明先查账。核对站点、目录、作业号及终态后，用 `reconcile_one` 结算实际节点秒，失败及超时也计费。调度完成不等于全场比对通过，更不等于可迁移生产作业。

- 在项目锁内执行 handoff；每次选择前重新查询，claim 原子复核并占用跨后端工作键和预算，dispatch 走原入口。已认领、已尝试或回执不明一律对账，不自动跨站重发。固定网格验证不能授权重新划网，资格复核不计入生产完成量。
- 旁路只累计有效采样间隔，断档不折算为观察时间，恢复时重算压力稳定次数。只有内核证据能明确归因到隔离 GPU 组的 OOM 才不触发 CPU 策略回退；未知或共享风险仍保守处理。

### 等待时间与内存核算
- 采样中断不会把等待清零。只保留相同工作身份、资源声明和优先级的已观测等待时间；断档时间不计入，过期快照不能派发。
- `yun status --detail` 的借额核算只在采样、租约和压力条件通过时显示。合同余量是池上限加已授权额度减已计费；物理余量另扣系统/GPU、非借出执行器增长与漂移缓冲。二者取小，负值表示不能新增借额，不等于内核无空闲内存。
- 不能从原生台账的退出记录推断 Windows 虚拟机空闲。还须核实来宾登录、外部求解、后台进程和原生任务需求；探针不确定时保留虚拟机。

### CPU 忙碌率验收

- 使用独立的 yun-cpu-meter.timer 和同名 service，每 6 秒对生产 CPU 执行器 cgroup 计数。排除 GPU、隔离测量、网站和 VM。仅在已配置的 38/8 核池启用；修改核数须重新定标。30 分钟窗口覆盖至少 95%，缺测秒不加分。整机 CPU 单列。
- HQ 批查每组最多 48 个作业；不完整或过时不扩容。3090 已经被部分占用的工作机即使理论上能接单，也可能一直不启动。连续等待 180 秒后仅在有安全余量时尝试一个额外执行器，间隔至少 180 秒；partial.disabled 停用探测。绝不重提工作键。
- 仅同主机、同启动及同代码签名下，1/2/4 核隔离校准每档至少 20 次，最大附加开销按原保守公式取整，才可启用不超过 2 GiB 的多核微型执行器。压力不稳保持原开销。
- 独占 CPU 节点按分配的整节点核数计算。yun_exclusive.exclusive_wave 只给原生产者提供新任务分组，不提交；efficiency 只接收 Slurm 父分配行，不带步骤。按实际 TotalCPU / CPUTimeRAW 汇总，未知不算通过。生产波次核时效率达到 70% 且全场核验通过后才能逐级扩容。
