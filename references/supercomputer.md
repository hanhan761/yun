# yun 超算模块：HPC 批处理与 DFT 模板

本模块归纳已记录的天河/MatterGPT 实践，并整合公开团队的计算结果、方法和工作流，供 yun 处理授权的 HPC 登录、批处理计算与结果验收。它区分通用工作步骤和站点专用命令，不把某一集群的队列参数推广到其他站点。按研究负载选择的外部情景模板见[超算情景模板库](supercomputer-scenarios.md)。

“超算”“yunskills 超算”且未指定其他站点时，目标固定为天河 TH-M 登录节点 tianhe-ln5。先读 [天河连接操作手册](tianhe-connection.md)，再按任务读 [天河 DFT 路线](tianhe-dft.md) 和 [杨继昌新增 600 方法](tianhe-mattergpt-yang600.md)。其他集群必须由用户明确指定或项目记录确定，按该站点已核实的登录方式、调度器和资源政策操作。

## 经验归纳与适用范围

| 来源 | 可复用经验 | 使用边界 |
| --- | --- | --- |
| 沈玉涵的天河项目实践 | aTrust、SSH、主机身份、账号认证、调度器、计算结果分层验收；共享账号分开核算节点资源与作业名额 | 连接资料与秘密仍留在专用连接手册和本机私有凭据区 |
| 杨继昌的 DFT 模板与新增 600 方法 | 五阶段结构工作流；当前 MatterGPT 采用 yang600_spin2_mp2020_v1，并保存逐材料参数和磁矩 | 只作为本项目方法；不能作为所有项目或所有材料的通用 VASP 默认设置 |
| 天河真实作业与故障复盘 | 单样本实跑验证、哈希追溯、限额复盘、大结果文件回传与断线恢复 | 站点、账号、软件版本及资源随时间变化，每次仍要现场只读核验 |

老模板、旧图、旧任务状态和历史配额只作来源证据。当前目标的真实状态以当次固定身份登录、调度查询和作业目录为准。

## 从共享存储积累他人任务模板

截至 2026-10-31 的只读核查中，账号可以列读 /thfs1/data/sysbio/share 下的共享项目文件；/thfs1/home 中虽有组权限位看似可读的其他家目录，SFTP 实际返回 PermissionError。结论是可读公开共享副本，不代表能读其他用户的私有目录；权限位不能替代实际访问检查。

对明确标为共享的 `/thfs1/data/sysbio/share`，`storage_worker_project_index` 目前只用固定远端 `os.scandir` 列出已确认的 `Drug-The-Whole-Genome_fix_num_workers` 目录名（最多 100 项），不读取正文、不接收任意路径。其他大型项目逐个做有界盘点；服务超时就停止并记录。

其他已观察到的公共项目目录只能通过 `storage_shared_case_index:<key>` 的固定键盘点（alphafold、interpro、of3p2、pipeann、uhgg、unicore、zinc2506、foldseek、openfold、openfold3、omics），每次最多 100 个名称；不能传入任意路径。

PipeANN 案例的 `storage_pipeann_read` 只读固定 README、构建脚本、提交脚本和两个工具脚本，单文件 64 KiB、合计 180 KiB 上限；`storage_pipeann_output_summary` 只读取 6 个固定 Slurm 日志的尾部各 4 KiB，不能遍历全部日志或执行任何提交脚本。

OpenFold 共享案例用 `storage_openfold_read` 只读两个固定启动脚本，用 `storage_openfold_result_index` 只列共享副本和已观察到结果目录的一级元数据（每处最多 100 项）；不读 FASTA 序列、checkpoint 或结构文件正文。

确认该项目后，`storage_worker_project_read` 只读预先列明的小型 README、worker/重启/监控脚本，单文件最多 64 KiB、总量最多 180 KiB；会脱敏疑似凭据行，不读 LMDB、分子数据或任意日志。

任务结果线索先用 `storage_worker_outputs_index` 对共享副本中的 `slurm_out/`、`log/` 做名字清单（每个目录最多 100 项）；只有文件名明确且大小可控时才单独读取日志摘要。脚本中出现的取消/重提逻辑和磁盘遍历脚本都只作审查对象，不能直接运行。

当前固定的 `storage_worker_output_summary` 只读六组已知 `.out/.err` 文件的末尾各 4 KiB，不执行作业、不追踪当前状态；缺少日志、旧副本或日志截断时，不能据此宣称计算成功或定量性能提升。

当用户要求吸收同一超算上的其他团队/课题组任务时，先用天河密码入口的 `storage_roots` 只读动作核实 `/thfs1` 是否可见及其一级目录；随后可用 `storage_common_index` 只盘点 `/thfs1/data`、`/thfs1/data/sysbio`、`/thfs1/data/sysbio/share`、`/thfs1/data/tools`、`/thfs1/script`、`/thfs1/test`、`/thfs1/test1`、`/thfs1/testd` 的一级元数据（每目录最多 200 项）。若寻找同一项目组其他人的任务，用 `account_groups` 核实当前账号组 ID，再用 `storage_group_roots` 找出 `/thfs1/home` 中组权限位显示可读/遍历的非本人目录；权限位不等于当前账号实际可读，`storage_group_index` 会逐一尝试列名并把拒绝单独记为 `PermissionError`，只索引实际可读目录内一级子目录和典型计算文件元数据（每个家目录最多 300 项），不打开文件、不递归。以上动作均不读正文。后续只进入确认属于共享/课题组共享的具体任务目录，并按最小范围检查；无权限时记录为未验证，不扫描全盘或绕过访问控制。

在获准共享目录中，优先提取 README/作业脚本/输入文件与可公开复用的结果摘要，形成带来源路径、任务领域、软件及版本、结构/模型、关键参数、资源布局、收敛/质量判据、结果摘要和已知局限的模板卡。只整理方法和去标识化的可复用经验；保留源文件不变，不把姓名、账号、样本敏感信息、原始大体量数据或凭据复制到 yun 技能。区分“从脚本/输入确认”“从日志确认”“从结果确认”；调度成功不代表科学结果可靠。若无可确认的共享目录，不能把公开论文模板冒充成已读取的超算实任务。

## HPC 通用工作流

### 1. 先核对目标和连接链路

天河入口见上方连接手册。将以下状态分别记录，不能把其中一步当成下一步的证明：

aTrust/门户可用 → 内部端点可达 → SSH banner → 固定主机身份通过 → SSH 认证 → 远端主机与账号正确 → 调度器可用

若某层失败，只报告该层的观测。网络超时不是密码错误；banner 可达不是主机身份通过；认证成功不是调度权限或 VASP 可用。pin 变化、认证拒绝或认证结果未知时停止，不换客户端、不猜密码、不盲目重试。密码和令牌不进入 argv、环境变量、作业脚本、日志或分享包。

### 2. 登录节点只做准备和调度

只在登录节点做轻量准备、模块查询、文件检查、作业提交和状态读取。VASP、MPI 或其他生产计算通过站点调度器分配的计算节点运行。首先确认：

- 远端 hostname、账号、工作目录与项目目标一致；
- 队列、分区/QoS、CPU/GPU、内存、时限、磁盘和项目配额；
- 需要的软件模块、版本、MPI 实现、二进制架构和动态库；
- 输入文件、赝势、许可证与结果空间可读写。

天河项目已验证 yhbatch 提交、yhrun 在计算节点启动、yhqueue/站点支持的 squeue 查看实时队列；实时记录清退后用站点账务查询核对终态。历史项目实测过分区 thcp3、每节点 16 个 MPI ranks、OMP_NUM_THREADS=1、模块 vasp/6.3.2。这些是来源明确的 Tianhe 示例，不代表当前可用资源或其他集群配置。早期 cp1/36-rank 脚本已过时；每次实际任务都要检查模块和队列。

### 3. 共享资源同时看“算力”和“名额”

提交前分别核验节点/CPU/GPU/内存/核时额度和运行加排队的作业数限制，并考虑账号、父项目组、QoS 的共享使用。仅查询个人队列不一定能看到父组全部占用；看不到就标为未知，不能视为有空额。

历史错误：将每个样本的每个阶段拆成独立 yhbatch 作业，并用依赖通道限制运行节点，仍会快速消耗“运行 + 等待”作业名额，曾触发 AssocGrpSubmitJobsLimit。不能靠持续试提交来探测限制，也不能把“节点上限”解释成“作业名额”。

大量同构样本优先评估“一个有界 allocation + allocation 内固定大小 worker + 每个 worker 按验收结果串联阶段”的方案。只有在站点支持并经小规模实测后才采用；先确认多个 MPI step 的绑核与隔离、资源计数、失败隔离、断线后继续运行和检查点恢复。天河曾提出以 yhrun 为每个 worker 独占节点和核心的启动形态，但后续 12-rank 嵌套冒烟发现各 rank 的 allowed affinity 指向同一组 12 核，被严格验收拒绝；因此该并发模式仍须重新验证，不能因为 allocation 已成功就假设绑核正确。作业数组、内部 MPI step 的共享限额计数方式也要现场确认。未验证前不要一次铺满队列，也不要静默退回样本数 × 阶段数个作业。

### 4. 小样本冒烟后再扩展

先选有代表性的样本验证完整链路：输入上传和哈希 → 资源分配 → 求解器运行 → 调度终态 → 科学收敛 → 结果解析 → 回传哈希。覆盖不同元素/磁性/体系规模和计划使用的修复分支。单样本跑通只证明该样本和配置，不证明全量提交名额、worker 并发或全部科学标签可靠。

确认每个阶段使用前一阶段实际验收的结构、电荷密度和参数；不能把预览输入或同名文件存在当成阶段完成。任何补算都先核对现有 JobID、WorkDir、输入输出哈希与状态，避免重复计算和覆盖历史失败证据。

### 5. 终态、科学状态和结果分开验收

作业回执至少记录：任务 ID、样本 ID、阶段、提交时间、WorkDir、输入清单及 SHA256、求解器/模块版本、申请资源、调度状态、退出码、输出清单及 SHA256。终态检查应核对精确 JobID 与 WorkDir；实时查询找不到时，按站点账务记录查同一 ID 的 State/ExitCode/WorkDir。证据不足则记为 UNKNOWN，不猜失败原因。

分开记录：

1. 调度状态（PENDING/RUNNING/COMPLETED/FAILED 等）；
2. 作业脚本退出码；
3. 求解器的电子/离子收敛和正常结束标志；
4. 结果文件解析及结构/物种身份；
5. 业务科学指标、参考体系和最终样本状态。

JobID、调度 COMPLETED 或脚本退出 0 单独都不能证明科学结果成功。失败、超时、未收敛和未纳入样本保留原状态，不填零、不从原始分母静默删除。

### 6. 大文件与断线处理

- 提交前记录输入哈希；输出回传后再次计算本机 SHA256，与远端 sha256sum 对比。
- 已验证的天河项目用远端哈希避免为大文件再经 SFTP 重读一次；传输仍需完整性核对。静态 CHGCAR 曾约 63 MB，旧 50 MiB 回传阈值会跳过它；回传阈值应按实际文件和磁盘空间设置，不得静默跳过。
- Windows 生成的文本脚本/输入若传到 Linux 前遇到解析错误，核对 CRLF、UTF-8 BOM 和目标程序实际要求；项目曾将文件改为 UTF-8 无 BOM、LF 后解决一项读取失败。验收后保留实际上传字节的哈希，不对已提交输入作静默规范化。
- 控制端断线不代表队列作业停止；作业提交也不代表本机阶段控制器继续工作。恢复后先查 state、receipt、账务和远端目录，确认是否已有真实结果，再决定是否续接。
- 对已成功的阶段按样本和输入/输出哈希复用；不覆盖失败目录。清理和取消属于独立写操作，须有明确授权和精确目标。

## 计算模板一：MatterGPT DFT 方法卡

适用项目：MatterGPT 补充实验；方法 ID：yang600_spin2_mp2020_v1。完整逐样本档案以项目 experiments/dft/当前计算方法.md、default_method.json 和方法档案为准。不得用本卡覆盖材料的实际输入记录。

| 阶段 | 当前方法要点 | 放行条件 |
| --- | --- | --- |
| relax1 | ISPIN=1；按该阶段原始设置，关闭 U | 电子和离子阶段验收；仅复用本样本有哈希、收敛与参数记录的结果 |
| relax2 | ISPIN=1；U 按材料原记录保留 | 使用 relax1 的已验收结构；实际对称性/晶胞变换及 INCAR 留档 |
| relax3 | ISPIN=2；U 按材料原记录保留 | 电子/离子状态、最终结构和残余力单独记录；不能把能量停止准则说成力收敛 |
| static | ISPIN=2、LDAU=False、ENCUT=520 eV、NSW=0、NELM=500、ISMEAR=0、ISYM=0、PREC=Accurate；SIGMA=0.05；输出 CHGCAR | MPStaticSet 基于最终 relax3 结构生成实际网格；电子收敛且正常结束 |
| bands | ISPIN=2、LDAU=False、ENCUT=520 eV、NSW=0、NELM=500、ICHARG=11、ISTART=0；SIGMA=0.01；JARVIS kpath line_density=20 | 对应 static 的 CHGCAR 哈希一致；按两个自旋通道联合求 VBM/CBM |

补充规则：

- relax3/static/bands 的记录方法为 EDIFF=5×10⁻⁵×N_atoms eV；正 EDIFFG 是能量变化准则，不是力阈值。实际磁矩向量、LMAXMIX、SYMPREC、ALGO、POTIM 等按材料和阶段保留。
- NCORE 属于并行布局适配：历史 16 MPI ranks/节点方案将部分明确设为 8 的参数调整为 4；没有显式设置的阶段不擅自补写 4。重用前验证 ranks 与核绑定。
- 形成能和凸包距离用该材料已验收的 relax3 能量/结构与同一 MP2020 参考库，修正只应用一次；固定 845,997 条库正文的哈希及 LMDB 细节见项目方法档案。保存原始有符号 hull 与报告值。带隙使用配套 static 的费米能并联合两个自旋通道，不平均通道带隙。
- 不把 bands 非自洽能量用于热力学；不把静态总能直接称为形成能；不把机器学习预测写成 DFT。
- 新结构无可信前序结果时从适用的五阶段方案生成真实输入，逐阶段验收；不可把 600 份材料的磁矩、KPOINTS 或输入直接套给新样本。

## 计算模板二：天河单阶段 VASP 冒烟脚本

这是 2026-10-11 在天河实跑通过的 1 节点静态样例脚本骨架，意图是核对模块、运行器和单阶段输入。提交前替换作业名/时限，并重新确认队列、节点核数、VASP 绝对路径、授权赝势和项目预算。它**不是**全量 DFT launcher，也不授权提交。

```bash
#!/bin/bash
#SBATCH --partition=thcp3
#SBATCH --nodes=1
#SBATCH --ntasks-per-node=16
#SBATCH --time=00:10:00
#SBATCH --job-name=vasp-smoke
#SBATCH --output=vasp.out
#SBATCH --error=vasp.err
set -euo pipefail
trap 'rc=$?; printf "%s\n" "$rc" > job_exit_code' EXIT

export OMP_NUM_THREADS=1
MODULE_ROOT="${HOME}/.privatemodules"
test -d "$MODULE_ROOT"
module use "$MODULE_ROOT"
module load vasp/6.3.2

VASP_BIN=/ABSOLUTE/PATH/TO/VERIFIED/vasp_std
test -x "$VASP_BIN"
test "${SLURM_NTASKS}" = 16
for f in POSCAR POTCAR KPOINTS INCAR; do test -s "$f"; done

date -u '+started_utc=%FT%TZ'
hostname
sha256sum POSCAR POTCAR KPOINTS INCAR "$VASP_BIN"
module list
yhrun -n "$SLURM_NTASKS" "$VASP_BIN"
date -u '+finished_utc=%FT%TZ'
```

站点确认后由授权操作者提交，例如 yhbatch run.sh；记录回执中的 JobID，再用该站点实时队列和账务查询检查状态。这个例子中的 thcp3、16 ranks、模块名和指令只适用于对应天河环境，其他超算不得直接复制。脚本结束还需检查 OUTCAR/XML 的正常结束、收敛和输入/输出哈希。

## 经验来源索引

- 共享存储中的其他团队任务：使用[天河连接手册](tianhe-connection.md)所列 `account_groups`、`storage_roots`、`storage_common_index`、`storage_shared_case_index`、`storage_worker_project_index`、`storage_worker_project_read`、`storage_worker_outputs_index`、`storage_worker_output_summary`、`storage_pipeann_read`、`storage_pipeann_output_summary`、`storage_bioinfo_output_summary`、`storage_openfold_read`、`storage_openfold_result_index`、`storage_group_roots` 与 `storage_group_index` 只读入口确认挂载和实际可读的共享目录；确认具体共享任务目录后逐类沉淀实际脚本、输入、资源和结果证据。
- [外部方法、公开计算结果与情景模板](supercomputer-scenarios.md)：高通量、收敛审计、能带、磁性与 DFT+U、声子、HSE、GPU 训练和长轨迹续算；另含 DrugCLIP、PipeANN、OpenFold 的天河共享任务脚本、历史日志与结果目录证据，以及 InterPro/Foldseek 数据库准备日志。
- DFT接入检查记录.md：接入和能力状态按时间更新，先读最新检查点。
- DFT工作流审查.md、experiments/dft/计算流程_杨继昌框架_v1.md：旧框架来源、五阶段历史方案及明确适配项。
- experiments/dft/串联计算案例与天河方案_20261012.md：串联 worker 设计来源、已知验证门槛及 MPI 绑核检查。
- experiments/dft/完整五阶段冒烟验收_20261011.md、运行验证_20261011.md：实际脚本、运行链路和逐阶段验收证据。
- 超算算力核查_20261011.md：当时的只读资源快照；历史额度和空闲节点数不作为当前值。
- experiments/dft/当前计算方法.md：当前 MatterGPT 方法及方法档案入口。
- 本机 DPAPI 密文、凭据来源原文、微信数据库、POTCAR 正文和其他用户任务私料不复制进此模块。
