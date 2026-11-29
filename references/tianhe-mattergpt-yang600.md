# MatterGPT默认科学方法：杨继昌新增600版

仅适用于沈玉涵的MatterGPT补充实验。用户2026-10-20要求后续采用杨继昌新增600个材料的方法，默认方法ID为`yang600_spin2_mp2020_v1`；不把它推广为所有项目的VASP默认值。

## 恢复入口

项目根`C:/Users/13081/Desktop/Mattergpt数据补充`。先读`experiments/dft/当前计算方法.md`和`experiments/dft/default_method.json`，再读其指向的机器档案。该档案来自已验证的师兄600材料/3000阶段记录，保留逐材料磁矩和参数差异；旧`yang_original_source_v1`仍供历史审计，不能当最新科学入口。

## 执行时影响决策的规则

- 该600版是继承relax1/2/3（ISPIN 1→1→2）并重算static/bands（2→2），不是五阶段全部从头自旋重算。仅复用本样本经过哈希/收敛/参数核验的弛豫结果；没有这些结果的新结构仍需完成对应阶段。
- static/bands均ISPIN=2、LDAU=False、ENCUT520、NELM500、NSW0；SIGMA分别0.05/0.01。bands ICHARG11、ISTART0，不能沿用旧bands ISTART1。
- EDIFF在relax3/static/bands为5e-5×本阶段原子数；正EDIFFG是能量停止，不是力阈值。磁矩向量按实际位点保留；LMAXMIX、SYMPREC、ALGO/POTIM变化不能抹平。NCORE按站点核数明确适配并记录，不机械照抄师兄6或旧核数。
- static采用MPStaticSet自动网格；bands采用JARVIS kpath(line_density20)。包未提供逐材料实际KPOINTS/INCAR原文件，规则相同不等于文件或软件版本已完全复现。对照样本先核验，再扩展。
- Ef和Ehull均取实际relax3条目，经MP2020且只修正一次，对齐同一845997条竞争相库。固定gzip SHA256为`c722f72c7d0cd398fc382870f0b731425b54bd4492b089ca36e3119e49f469b5`，来源URL和提交在项目机器档案；解压是LMDB。未核验本地库正文前不能宣称参考已对齐。旧144651条库不静默替代。
- 同时存有符号hull和报告Ehull=max(0,signed)，单位eV/atom；不得丢掉负原值。带隙联合自旋通道、用配套static费米能判定，不平均通道带隙、不沿用非自旋N/2索引或奇数电子自动排除。
- 保留relax3残余力、每阶段终态与失败。师兄600个中301个fmax>0.05 eV/Å，不能把参数对齐称为力收敛、磁基态或物理真实性验证。

方法沉淀不授权补算、取消或改写已有作业。按用户后续计算授权先做同结构对照冒烟；仍用天河固定身份/DPAPI及单allocation多worker串联。旧结果和图按旧方法版本保留，未真实复算不重贴新版标签。
