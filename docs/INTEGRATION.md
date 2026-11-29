# 仓库与技能整合

- 统一仓库：hanhan761/yun，统一技能名 yun。
- components/endnote 来自 hanhan761/endnote 的已发布 main，通过 git subtree add 合入，未 squash，保留来源历史。
- 原 endnote 工作区的未提交业务/部署改动不被自动发布；统一技能所需的当前便携客户端与恢复脚本按明确文件复制。
- 本机已有功能按显式白名单审阅；公开版保留可移植适配器，不把本机特定站点的源码覆盖与私有状态自动发布。仅整合所需的通知、归档与通用辅助文件纳入本次更改。
- 旧仓库继续保留；旧 endnote 调用可以通过 compat/endnote 入口迁移。不强制修改既有下游 clone、PEM 或任务状态。

## 后续同步

在干净分支、通过测试并审阅差异后：

~~~text
git subtree pull --prefix=components/endnote https://github.com/hanhan761/endnote.git main
~~~

不要用同一个 subtree 命令覆盖当前 endnote 工作区的未提交改动。需要将服务更改推回原仓库时，单独审阅 subtree split/push 的提交范围；普通技能维护不自动双向同步或部署。

## 发布边界

技能安装包只包含 package-files.json 中的文件，不包含 components/endnote 服务、.git、用户 OAuth、Yun 目标、PEM、邮箱、数据库或日志。服务源码留在仓库中独立测试和维护。复制安装后按哈希比对；不删除技能目录内未知归属的旧文件。

## 本机兼容性

若已实测 Windows 系统 OpenSSH 在隐藏进程下异常，而指定的替代客户端正常，可在用户私有 ~/.config/yun/runtime.json 登记 openssh_dir。统一入口只给本次进程补充 PATH 与必要 Windows 环境，并隐藏子进程；不改全局 PATH、SSH 配置、主机指纹或密钥。没有这条私有设置就沿用原工具。禁止仅凭出现代理/VPN 或控制台闪烁就替换客户端。
