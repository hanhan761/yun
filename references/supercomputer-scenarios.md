# 超算情景模板库：外部方法、结果与可迁移技巧

本文件是 yun 超算模块的外部知识分册。它把公开团队的计算规模、方法和工作流转成“何时用、如何组织、验收什么”的模板。外部结果只作为方法证据和设计参照，不属于 MatterGPT 项目结果，也不会自动改变本项目冻结方法。

资料核对日期：2026-10-31。运行前仍需对照目标集群、软件版本、项目方法档案和论文正文核对参数。

## 选工作流：先按任务依赖选调度模板

| 任务形态 | 建议模板 | 适用条件 | 首要验收 |
| --- | --- | --- | --- |
| 大量彼此独立、资源相近的小任务 | Scheduler job array，限制同时运行数 | 作业资源和时长近似；站点确认 array 计入配额的方式 | task ID 与 manifest 一一对应；每项输出目录唯一；失败能单项重跑 |
| 阶段之间有真实数据依赖 | DAG / workflow manager | 后一步需要前一步的结构、电荷密度、检查点或模型 | 依赖使用已验收产物；完整记录输入、输出、版本和重试 |
| 很多长链作业、共享账号提交名额紧 | 单个有界 allocation + allocation 内 worker 池 | 站点支持嵌套 MPI step；绑核、隔离、恢复均已实测 | 每 worker 的 CPU/GPU 绑定不重叠；失败隔离；allocation 终态与每项结果一致 |
| 单个跨节点 MPI 程序 | 一个 batch allocation + 一个 MPI step | 求解器确实支持所申请的节点数 | rank 数、每节点布局、CPU/GPU affinity、MPI 通信和规模效率 |
| 长时间轨迹或训练 | 可恢复的分段运行 | 单次 walltime 短于总计算时间，程序支持状态完整保存 | 从检查点接续后的步数/epoch、随机状态、验证指标和累计预算连续 |

Slurm job array 的运行并发可通过数组上限控制，但 array task 仍按普通作业计入 MaxJobs / MaxSubmitJobs 等限制；一次 array 提交不等于只占一个作业名额。站点策略优先于通用 Slurm 说明。[Slurm Job Arrays](https://slurm.schedmd.com/job_array.html)

allocation 内并行 step 必须实际检查 CPU mask。Slurm 文档说明 task binding 受站点插件、step allocation 和继承 affinity 影响；测试时启用 verbose binding，并检查每个 rank 的 allowed CPU，而不是只看申请了多少核。[Slurm srun / CPU binding](https://slurm.schedmd.com/srun.html)

对有依赖的材料工作流，可参考 atomate2/jobflow 的 Maker/Flow 组织方式或 AiiDA 的 provenance 图；采用其数据依赖和过程记录思想即可，项目不必因此安装完整框架。[atomate2 VASP workflows](https://materialsproject.github.io/atomate2/user/codes/vasp.html)；[AiiDA 1.0 workflow provenance](https://www.nature.com/articles/s41597-020-00638-4)

## 外部计算规模与方法结果

| 公开结果 | 公开方法/规模 | 可迁移的经验 | 不能推出什么 |
| --- | --- | --- | --- |
| Materials Project 2013 工作报告超过 33,000 种化合物的结构、电子和能量数据，累计使用超过 1,500 万 CPU 小时 | 统一的 VASP 计算、标准输入、自动化执行与分析 | 高通量计算的核心是固定方法、任务编排、数据追溯和结果复核一起设计 | 这不是天河节点小时估算，也不是某一个材料方法的精度证明 |
| Kingsbury 等 2022 研究讨论约 33,900 条 r2SCAN 计算，并提出与 PBE(+U) 结合构造相图的引用态混合方案 | 按同一组成的参考基态相对能量构建 functional 间对应；不是直接拼接不同泛函的 formation energies | 当低成本高覆盖数据和高成本低覆盖数据并用时，先设计相图混合规则，再决定补算优先级 | 不得把此方案与项目的 MP2020 参考库无核对混用；不同校正版本需要自己的参考态和验证 |
| AFLOW 官网的检索快照列出约 3,929,948 个材料化合物和约 817,429,184 个计算属性；其 AFLOW 标准论文描述了自动监控硬件资源与求解器运行错误的高通量流程 | 统一输入/参数标准、异常分类与自动恢复 | 记录标准方法与失败原因；只自动修复已知类别，未知故障保留失败并隔离 | 官网计数是动态快照，属性条目数不等于独立作业数或独立材料数；不是本项目计算结果 |
| atomate2 文档列出弛豫、静态、带隙/能带、HSE、介电、弹性和声子等工作流，并支持通过前序目录传递 CHGCAR 等产物 | 以可组合的 Job/Flow 表达科学依赖 | 同类任务可以复用成熟 workflow 结构，而每步输入仍由所选方法决定 | atomate2 默认值与 Materials Project 计算不完全一致：其当前 VASP 文档指出默认 PBEsol 与 PBE_54 设置会使总能不能直接和 MP 数据比较，除非改成匹配设置 |
| AiiDA 论文将计算、工作流、输入输出和执行环境记录为 provenance 图 | 面向高通量与故障恢复的可查询来源链 | 每个科学结论都应能反查样本、原始输入、工具版本、前后任务和输出 | provenance 软件本身不保证参数正确、收敛或物理结论成立 |

来源：[Materials Project 2013](https://pubs.aip.org/aip/apm/article/1/1/011002/119685/Commentary-The-Materials-Project-A-materials)；[AFLOW 官网数据快照](https://www.aflow.org/)；[AFLOW 高通量计算标准](https://doi.org/10.1016/j.commatsci.2015.07.019)；[Kingsbury et al., 2022](https://www.nature.com/articles/s41524-022-00881-w)；[atomate2 VASP workflows](https://materialsproject.github.io/atomate2/user/codes/vasp.html)；[AiiDA 1.0](https://www.nature.com/articles/s41597-020-00638-4)。

## 模板 A：高通量晶体稳定性筛选

**适合：** 同一研究问题下的大量候选材料，需要结构、能量、形成能和相稳定性。

**流程：** 固定样本清单与方法版本 → 检查元素、结构和授权赝势 → 按方法完成结构弛豫 → 独立验收后做最终自洽静态计算 → 依据一致的竞争相库和校正规则构相图 → 保留失败、超时和未纳入记录。

**并行：** 若样本彼此独立、输入形态相似，使用有并发上限的 array；若样本包含多阶段链，使用 DAG 或经过验证的 allocation worker。每个任务按 sample_id 写入隔离目录。批次总量、最大同时运行数、提交名额和核时预算分别记录。

**结果清单：** 初始/最终结构哈希、实际 INCAR/KPOINTS/POTCAR 身份、软件与赝势版本、阶段收敛状态、总能、原子数、修正版本、形成能、原始有符号凸包距离、报告凸包距离、资源耗时和失败状态。

**关键检查：** 只要参考相库、泛函、U、赝势或能量校正规则变化，就生成新方法 ID；不要只按元素式拼接异来源总能。跨理论级别混合时参考 Kingsbury 等的方案，须保证 reference states 覆盖与混合条件满足，再独立验证。

**项目边界：** MatterGPT 当前按 [supercomputer.md](supercomputer.md) 的方法卡执行，不将 atomate2 默认或 MP 新版参数替换为当前项目方法。

## 模板 B：参数收敛与方法验证

**适合：** 新体系、新元素/赝势、新分区硬件，或要把较粗计算升级为论文级标签。

**流程：**

1. 选能覆盖困难情况的代表样本：最大原胞/超胞、金属或小带隙、含重元素、强磁性、不同结构类别。
2. 锁定结构、泛函、自旋、U、赝势、展宽和求解器版本。先扫 ENCUT，再独立扫 KPOINTS 密度；不要一次同时改多个参数。
3. 直接监控目标属性的差异，例如相对能、力、晶格参数、带隙或声子频率；最后在至少一组更严参数下检查结论是否稳定。
4. 将算力成本与精度一起记录，选择满足预设误差目标的较低成本设置；对金属单独覆盖展宽和 k 点耦合。
5. 把得到的方法锁成版本化 profile，再用于样本批次。

**记录表字段：** sample_id、method_id、变量名/取值、其余固定设置、目标结果、相对高精度参照的差值、walltime、核心/GPU小时、收敛状态、保留理由。

VASP 官方说明建议通过提高 ENCUT 并监控目标性质评估截断能；总能误差和能量差误差并不相同。K 点数依材料和金属性变化，金属通常需要更密网格，网格和展宽互相影响，没有可直接套所有晶体的固定网格。[ENCUT 收敛](https://vasp.at/wiki/Energy_cutoff_and_FFT_meshes)；[K 点数与展宽](https://vasp.at/wiki/Number_of_k_points_and_method_for_smearing)；[KPOINTS](https://vasp.at/wiki/KPOINTS)。

## 模板 C：能带、DOS 与带隙

**适合：** 晶体电子结构、带边、直接/间接带隙、态密度。

**半局域 DFT 流程：** 常规布里渊区网格 SCF 收敛并留存 CHGCAR → 按用途分别生成稠密均匀网格 NSCF（DOS/全局带边核查）和高对称路径 NSCF（画能带）→ 用 SCF 的费米能和同一自旋/磁性设置解析带边。

**结果分别标记：** “均匀网格估计的带隙”与“路径上观察到的带隙”。高对称路径便于展示，但不是整个布里渊区完整搜索；如果要确认间接带隙或极值位置，应做均匀网格或更精确的带边搜索。金属/带交叠不强行报正带隙。

**VASP 关键点：** line-mode KPOINTS 不适合自洽电荷密度生成；先用常规网格收敛，再固定电荷密度做非自洽路径计算。杂化泛函路径计算必须另按 hybrid 工作流处理，不能直接套半局域的 ICHARG=11 流程。[VASP DFT band structures](https://vasp.at/wiki/Band-structure_calculation_using_DFT)；[VASP KPOINTS](https://vasp.at/wiki/index.php/KPOINTS)。

MatterGPT 项目当前版本还要求 ISPIN=2 并联合两个自旋通道求 VBM/CBM，细节见 supercomputer.md 方法卡；不得把旧非自旋带序算法混进来。

## 模板 D：磁性材料与 DFT+U

**适合：** 过渡金属、局域 d/f 电子、候选磁性材料、磁序比较。

**流程：** 在科学依据支持的前提下定义初始磁序候选（如 FM、若干 AFM 排列或不同自旋初值）→ 对每一初值保持相同泛函、U、赝势、结构规则和收敛标准 → 收敛后按一致能量口径排序 → 报告实际测试的磁态与最终局域矩。

**需要留存：** 每原子 MAGMOM 初值和最终磁矩、晶体对称性变化、ISPIN/非共线设置、SOC 设置、U/J 类型与逐位点映射、U 来源、赝势版本、比较能量和未收敛状态。

**边界：** VASP 的 MAGMOM 在从头计算时既是初始局域磁矩，也可能降低对称性；磁性重启时它仍影响对称性处理。单一初值收敛不证明找到基态。MP 的 U 经特定化学体系校准，依赖赝势，并提醒为相稳定性拟合的 U 用于能带等其他性质要谨慎；不能将其当作元素的通用 U 表。[VASP MAGMOM](https://vasp.at/wiki/index.php/MAGMOM)；[MP Hubbard U values](https://docs.materialsproject.org/methodology/materials-methodology/calculation-details/gga%2Bu-calculations/hubbard-u-values)。

## 模板 E：声子与动力学稳定性

**适合：** 晶格动力学、相稳定性、声子谱与热力学后处理。

**流程：** 高精度结构弛豫并检查残余力 → 选有限位移或 DFPT → 构造超胞并生成位移任务 → 计算精确力 → 组装力常数/动力学矩阵 → 计算所需 q 路径和 DOS → 逐项改变超胞尺寸、ENCUT、k 网格检查频率收敛。

**资源策略：** 原子位移任务之间可独立并行，适合限制并发的 array；集中后处理与最终结果合并为依赖任务。估算资源时按对称性约简后的位移数 × 每个位移 SCF 成本测量，而不是按原子个数粗略报总核时。

**结果验收：** 超胞大小、位移幅度、力收敛、每个位移目录和输出哈希；虚频和软模需确认是否为真实不稳定、数值精度不足或有限尺寸效应。仅 Γ 点频率不等于声子色散。

VASP 说明有限位移精度需要准确的力、建议 PREC=Accurate；完整色散要求足够大的超胞，声子频率需对超胞大小收敛。其硅示例通过 primitive cell 12×12×12、2×2×2 超胞 6×6×6、4×4×4 超胞 3×3×3 保持相近采样分辨率；这只是硅示例，不是通用设置。[VASP finite-difference phonons](https://vasp.at/wiki/Phonons_from_finite_differences)；[VASP phonon dispersion and DOS](https://vasp.at/wiki/Computing_the_phonon_dispersion_and_DOS)。

## 模板 F：HSE06 等高成本精细电子结构

**适合：** 半局域结果无法满足目标精度、需核验带隙或特定电子态的少量候选。

**流程：** 用经过收敛检查的半局域计算获得结构和初始 WAVECAR → 先对少数样本预算冒烟 → 按当前 VASP 版本的 hybrid band workflow 组织常规 k 网格与路径计算 → 核验费米能、带边和网格/路径收敛 → 只对筛选后的候选扩展。

**资源与风险：** exact exchange 增加每个 k 点的计算和内存；高对称路径取样越细越贵。保持 PBE/HSE 标签和能量分开，未经校准不将 HSE 能量混入 PBE(+U) 凸包。

VASP hybrid band 说明需要处理规则网格上的轨道，并给出 KPOINTS_OPT 或零权重路径等方案；不同方案内存、成本和收敛判断不同。Hybrid 不要套用半局域固定电荷密度的 ICHARG=11 模板。功能标签与工作流随 VASP 版本变化，先查站点实际二进制对应文档。[VASP hybrid band structures](https://vasp.at/wiki/Band-structure_calculation_using_hybrid_functionals)。

## 模板 G：GPU 多卡/多节点机器学习训练

**适合：** 神经网络势、深度学习训练或大型推理，且数据/模型确认支持 GPU 分布式。

**流程：** 记录单 GPU 基线吞吐与显存 → 单节点多 GPU，检查每个 rank 只访问其分配设备 → 再扩展到多节点，确认站点 launcher、网络、NCCL/通信版本和共享文件系统 → 评估 weak/strong scaling 后选节点数。

**检查点必须包含：** 模型权重、优化器和学习率调度器状态、epoch/global step、随机数状态、数据 sampler/shuffle 位置、配置和数据版本、验证指标、代码提交 ID。保存策略要匹配写盘速度和故障损失窗口；每个 rank 全量同时写同一个 checkpoint 会造成竞争，采用框架支持的 rank-0 或分片保存方案，并在恢复冒烟中验证。PyTorch DDP 官方示例展示了 rank-0 保存模型状态、barrier 同步和按 rank 映射 device 的流程；真实训练还要检查 optimizer/epoch 等完整续跑状态。[PyTorch DDP checkpoint 示例](https://docs.pytorch.org/tutorials/intermediate/ddp_tutorial.html)。

**结果验收：** scheduler 申请 GPU 与实际可见 GPU 对齐、rank/device 映射、训练退出码、模型/优化器 checkpoint 可读、训练步数连续、独立验证集指标、吞吐和利用率。不要把“拿到多张卡”当作“加速有效”。

## 模板 H：长时间分子动力学或蒙特卡洛轨迹

**适合：** 总运行时间超过单次 walltime、或需要多组独立初态/随机种子的轨迹任务。

**流程：** 固定体系、力场/势函数、单位、时间步长、温压控制器和随机种子规则 → 短平衡/吞吐 pilot → 设置明确 checkpoint/restart 频率 → 在 batch 截止前写完整检查点 → 下一个作业从检查点恢复 → 核对 step/time、热力学量连续性、轨迹文件分段和累计预算。

**并行：** 同一体系一条长轨迹通常依赖状态顺序，不要将时间片当独立 array；不同初态/随机种子的重复轨迹才可独立 array。壁钟不足时以可恢复区段切分，不能从同一旧点重复累计采样。

LAMMPS 官方说明可用同一脚本多个 run 或 binary restart 接续，但某些随机积分器（示例为 Langevin）无法保证续跑与不中断运行逐步完全相同。因此要区分“统计过程可续跑”和“逐帧完全重现”，并保留随机数及 restart 语义。[LAMMPS restart a simulation](https://docs.lammps.org/Howto_restart.html)；[LAMMPS restart command](https://docs.lammps.org/restart.html)。

## 天河共享目录中的实任务案例

以下案例来自 2026-10-31 对 /thfs1/data/sysbio/share 的只读抽样：查看了共享副本中的说明、脚本、固定日志尾部和受限结果目录索引。脚本只能证明配置意图；日志只能证明日志记录了什么；目录索引只能证明某时点有哪些文件。它们不是当前作业状态，也不等于经独立复算的科学结论。没有读取其他用户私有家目录、序列、模型权重或大体量结构文件，也没有运行共享脚本。

### 案例 I：DrugCLIP 分子库分块编码与虚拟筛选

**适合：** 分子库嵌入、靶点-配体检索以及数据量超过单卡内存的批量推理。

**共享文件体现的方法：**

- README 描述在 ChemDIV 1,648,137 分子库上做分块嵌入；多个分子嵌入分块通过 mol_embs 列表传给检索程序，zscore_embs 可用小型代表集估计标准化参数，batch_size 控制推理内存。检索时，嵌入分块必须与源 LMDB 的分子顺序严格对应，输出分子 ID、SMILES 和分数。
- 项目以 DUD-E、LIT-PCBA 的 valid_BEDROC 等指标评估筛选。共享训练配置示例为 4 GPU、训练 batch 48、验证 batch 64/128、200 epochs、learning rate 1e-3、warmup 0.06、patience 20、fp16、保留最近 5 个 checkpoint；推理脚本示例使用 128/256/512 batch 和 0/1 worker。它们是源项目配置，不是天河上经对照实验得到的普适最优值。
- 多 worker 脚本将 SLURM_PROCID 映射到输入分片，并以 SLURM_LOCALID 选择本地设备；每 rank 运行一个 worker。一个源配置写 24 节点、94 tasks、每节点 4 tasks，即节点布局隐含 96 个 task slot，与 ntasks 不一致。其它批次也出现类似差值，不能原样照搬。

**历史日志能确认的内容：**

- 一个日志到达 7,811/7,811 后，另有取消记录；目录复用和日志归属不清，不能据此确认完整数据集已成功产出。
- 一组 HDF5 日志记录 filter returned failure during read；原因没有证据定论。其它 worker 日志有部分进度后被取消，部分 done-list 缺失。没有可接受的吞吐对照或最终完整库验收记录。

**可迁移模板：** 先生成不可变 manifest，写清 shard、分子 ID 顺序、输入哈希和输出名；每个 worker 只处理一个确定分片；线程数、进程数和设备映射显式记录；每片写独立临时 HDF5，flush、重开校验 shape/dtype/样本数和哈希后再原子标记完成；恢复时按 manifest 和哈希跳过已验收分片；全库检索前核对嵌入与 LMDB 的 ID 顺序。小代表集先测内存和速度，checkpoint 与完成标记用 job ID/attempt 隔离。

**不要迁移的做法：** 不能把示例中的节点、tasks 或 batch 值当成站点最佳设置；不能运行共享目录中带自动取消/重提的 monitor；不能凭进度到 100% 就省略文件完整性、ID 对齐和全量覆盖检查。

**来源：** /thfs1/data/sysbio/share/Drug-The-Whole-Genome_fix_num_workers 的 README、worker/重启/推理脚本及 2025 年历史日志；通过固定范围只读入口抽样。

### 案例 J：PipeANN 大规模 SSD 向量索引

**适合：** 大规模向量近邻检索，索引主要放在 SSD，并需测量索引构建成本和查询延迟。

**共享文件体现的方法：** HDF5 向量转二进制矩阵，按磁盘索引加小型内存索引组织搜索；构建流程从约 1% 随机样本建内存入口索引，再生成 DiskANN/Vamana 磁盘图。README 的配置按数据集区分 R/L/B/M/T 等构建参数：100M 级样例包含 R=96、L=128、B=3.3、M=256GB、T=112；SIFT1B 示例为 R=128、L=200、B=33、M=500GB、T=112，SPACE1B 示例的 B=43。此处保留源文件数值，参数含义/单位须按对应仓库版本确认，不能直接当成天河资源申请或最佳值。

**历史构建结果：**

- 日志记录了 9,999,318 个 768 维 float 向量；原向量约 30.7 GB（十进制）。日志报告图构建约 10,650 s、索引写盘 528 s、索引字节数 40,957,210,624、总索引时间 13,846 s（约 3 h 50 min）。日志未提供足够的硬件/核数上下文，因此该数字仅是一次历史观测，不可外推为标准吞吐。
- 另一条日志显示 1M 向量构建总时长 5,511 s，但输入文件名含 100M，规模标签有冲突。一次 1M 查询日志出现 segmentation fault，根因未确认。
- 若干查询脚本只传一个 query 或空 ground truth；这种输出不能作为 Recall 或扩展性结论。

**可迁移模板：** 建立有序数据 manifest，固定向量 ID、维度、dtype、文件排序规则和 ground-truth 版本；转换后核对 header、总字节数及 ID 对齐，再原子发布索引。记录索引构建参数、SSD/内存占用、节点/线程、预处理时间、图构建时间和写盘时间。查询使用固定多查询集和精确 ground truth，预热后多轮测 QPS、平均与 P99 延迟、Recall@K、平均 I/O；同一索引与查询集下再比较线程数或 beamwidth。崩溃先隔离索引、构建版本和输入，不从单条日志推断根因。

**来源：** /thfs1/data/sysbio/share/PipeANN 的 README、转换/构建/提交脚本及 2025 年 Slurm 日志样本 slurm-3600439.out、slurm-3574445.out、slurm-3586583.out 等；通过固定范围只读入口抽样。

### 案例 K：OpenFold 蛋白结构推理

**适合：** 单条或小批蛋白序列的模板检索、MSA 预处理和 GPU 结构预测。

**共享脚本体现的方法：** 两个启动脚本均固定 model_1_ptm 与 reduced_dbs，并设 max_template_date=2023-10-31、model_device=cuda:0、18 个 CPU 线程及已准备的数据库/checkpoint。GPU 版显式申请 1 张 GPU 和每 GPU 18 个 CPU，并设置 CUDA 设备；另一个版本虽指定 cuda:0，却未显式申请 GPU。迁移时必须核实队列是否真的分配了 GPU、CUDA 可见设备映射和运行环境，不能把后者当作可运行模板。checkpoint、数据库版本和模板日期也要作为方法元数据。

**结果索引能确认的内容：** 共享结果副本存在 MSA 的 mgnify、hhsearch、uniref90 输出文件；同一受限结果目录的 predictions 子目录在索引时为空。由此只能说观察到 MSA 文件、未观察到该目录下预测文件；不能推断调度失败、模型无预测，或目标结构质量如何。

**可迁移模板：** 每条序列使用唯一 run ID 和独立输出目录；记录序列输入哈希、数据库快照/模板日期、模型 checkpoint、软件环境、GPU 型号与显存、CPU 线程、walltime；先校验 MSA 输出非空和格式，再运行预测；从 ranking/confidence 指标与结构文件记录模型选择及 pLDDT/排名等质量信息；结构文件和小型指标文件都校验后才标为完成。若只有 MSA、没有预测产物，标记为预处理完成/预测未验证，避免把阶段混成一个成功状态。

**来源：** /thfs1/data/sysbio/share/openfold 的启动脚本与共享结果目录元数据；通过固定范围只读入口抽样，未读取 FASTA、checkpoint 或结构正文。


### 案例 L：InterPro / Foldseek 数据库准备与下游放行

**适合：** 蛋白序列注释或结构检索之前，需在共享文件系统准备 Pfam、PDB 等大型数据库。

**共享日志确认的结果：**

- InterPro 的两个 2025-05-20 下载日志分别记录 Pfam-A.hmm.gz（341,949,642 bytes）和 Pfam-A.hmm.dat.gz（644,533 bytes）下载到 100%，日志记录 HTTP 200。它们只证明下载程序报告传输完成；没有校验和、解压检查或后续索引验收记录。
- Foldseek 的 2025-06-18 pdb.log 记录 PDB100 压缩包下载为 0 bytes，随后出现超时和代理 503，下载中止。日志提及 aria2 可续传，但没有证据显示续传后完成。

**可迁移模板：** 把数据库下载、解压/格式检查、索引生成、正式分析拆成显式依赖阶段。按版本和日期记录上游地址、预期大小、校验和与工具版本；下载到临时文件，检查退出码、文件大小、gzip/tar 可读性和发布方校验和，通过后再原子改名并写完成标记。代理/网络失败时只重试数据准备阶段，采用有界续传；部分文件绝不作为可用数据库交给下游作业。下游开始前检查所有数据库清单和索引文件齐全。

**证据边界：** 这是共享目录中的真实数据准备日志，不是 InterProScan 注释结果、Foldseek 检索结果或调度作业成功证明。没有读取数据库正文。

**来源：** /thfs1/data/sysbio/share/InterPro/loglog1、loglog2 和 /thfs1/data/sysbio/share/foldseek/pdb.log；通过 storage_bioinfo_output_summary 读取各固定日志尾部，单个最多 8 KiB。


## 方法导入登记卡

新增外部模板时，先补齐这张卡，再进入 yun 主模块的稳定模板索引：

| 字段 | 内容 |
| --- | --- |
| 名称与适用情景 |  |
| 原始来源（论文/官方文档/代码） |  |
| 研究任务与体系类型 |  |
| 计算方法、软件/版本、输入集 |  |
| 计算资源、队列和可扩展边界 |  |
| 作者公开结果与指标 |  |
| 可迁移技巧 |  |
| 对本项目方法有何差异 |  |
| 本机/目标站点是否实测 |  |
| 未验证的前提和停止条件 |  |
| 来源日期及下次复核项 |  |

只要方法、参考库、U、赝势、泛函、软件版本或分析逻辑不同，就保留独立 method_id 和结果标签。外部论文与数据库结果不能改写成本项目实测；借用其方法后，先做目标站点冒烟和科学复核，再登记为本地已验证模板。
