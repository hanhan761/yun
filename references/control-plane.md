# 普通 SSH 控制平面

适用于普通 PEM 登记目标；天河密码路线、Cloudflare 与阿里云账号任务使用 SKILL.md 的独立入口，不要求补造 PEM 登记。

## 每轮首次连接

1. 解析技能绝对目录；命令中的 scripts 相对此目录。用户提供准确自描述 PEM 时执行 `python scripts/yunctl.py import-pem PATH`，不另行搜索私钥。
2. 未提供 PEM 时执行 `python scripts/yunctl.py init`、`targets`，按主入口别名与当前项目选择匹配目标。init 初始化控制端登记表，不是项目工作区初始化。
3. 已登记目标在本轮首次操作前运行 `python scripts/yunctl.py probe TARGET`；缺失目标进入接入分支，不改选其他机器。
4. 读所需操作分支。只有创建、替换或诊断登记表时另读 [registry.md](registry.md)。

CLI 在网络使用前验证 hostname、port、账号、精确 PEM、客户端指纹、独立 known-hosts 和固定主机指纹；禁用 ambient SSH agent 与用户 SSH config。不得绕过这些检查。

## 接入新机器

Linux 读 [onboarding.md](onboarding.md)；Windows 读 [windows.md](windows.md)。生成独立本地客户端密钥，只安装公钥，通过授权渠道核验并固定主机身份，再 register、probe、bundle-pem。严格非交互登录、bundle 校验和隔离 import 均通过后完成。

Windows 命令由登记的 remote platform 决定；为兼容旧目标，缺 platform 按 Linux 处理。Windows 登记必须 `--platform windows --role server`，不提供 tmux compute、sudo-authorize、RDP 或桌面控制。

## 依赖与控制器

普通控制只需 Python 3、本机 OpenSSH 客户端、可达的 Linux/Windows OpenSSH 服务和一份已验证自描述 PEM。Windows 目标另需远端 Windows PowerShell 5.1、本机 sftp。普通 Linux compute 另需远端 Bash、tmux、setsid。Tailscale、云 SDK、MCP 和用户 SSH config 不是普通控制的必需依赖。

注册表与 known-hosts 可由 PEM 导入重建；PEM 只嵌入公开连接元数据，RSA 私有部分仍兼容 OpenSSH。检查帮助用 `python scripts/yunctl.py --help`。本机后台进程沿用主入口的隐藏窗口约定，不能为了无窗口而关闭固定身份校验。
