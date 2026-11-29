# 网站轻量发布和队列管理

用户说明发布范围后，直接利用当前项目已有的构建、激活和验收方式。优先使用静态、前端或其他已存在的轻量路径；后端、运行环境、数据库或跨服务变动使用对应完整路径。不要为每次发布要求用户重新解释、审批常规步骤或建立额外门禁。已有 AGENTS.md、目标身份、共享锁及受影响的数据和服务规则仍然适用。

## 项目配置

项目没有配置时，由执行任务的 agent 根据项目已有脚本和真实目标建立 .yun-publish.json；不要要求用户手工填写。仅需目标和至少一条项目拥有的发布命令，以下为格式示例，脚本名称需替换为该项目真实入口：

    {
      "version": 1,
      "project": "example-site",
      "target": "workstation",
      "paths": {
        "light": {"activate": ["python", "ops/publish_static.py"]},
        "heavy": {"activate": ["python", "ops/publish_application.py"]}
      }
    }

可选 prepare、verify、rollback、probe、readiness 均使用 argv 数组；readiness 的 75 表示暂时繁忙、允许等待。可选 queue_resource 用于标识实际共享的发布资源，默认整个目标共用一个队列；共享生产锁仍由项目激活脚本负责。可选 base_revision 与 patterns 用于基于已确认线上版本自动分流；未配置时不凭未提交文件猜测完整发布范围。用户或 agent 明确知道范围时使用 --path light 或 --path heavy；用户未指定时读取变更与项目约定并选出合适路径。没有足够事实识别具体命令时，只说明缺失的真实入口，不猜服务器或端口。

## 操作

    python <yun>/scripts/yun_website.py plan PROJECT
    python <yun>/scripts/yun_website.py deploy PROJECT --path light --confirm-target TARGET --background --notify
    python <yun>/scripts/yun_website.py status RELEASE_ID
    python <yun>/scripts/yun_website.py queue-status RELEASE_ID
    python <yun>/scripts/yun_website.py queue-cancel RELEASE_ID
    python <yun>/scripts/yun_website.py queue-mark-uncertain RELEASE_ID
    python <yun>/scripts/yun_website.py queue-resolve RELEASE_ID --outcome failed
    python <yun>/scripts/yun_website.py rollback PROJECT --path light --confirm-target TARGET

命令仅在用户请求对应发布或回滚时执行；目标按 yun 已登记身份探测。后台任务使用隐藏窗口。本机准备和构建可并行；准备完成后，发布和回滚在同一本机队列里按资源等待切换，先准备好的任务可先切换，默认最长等待 48 小时；服务端仍须遵循项目自己的锁。准备、排队、运行、完成、失败分别记录。只有 queued 可以取消；激活或验证出现不确定结果时阻止同资源后续切换。控制进程意外消失时可先用 queue-mark-uncertain 保留该阻塞；核实线上真实版本和旧进程状态后，再使用 queue-resolve 记录真实结果。连接断开、进程存活或单次 HTTP 200 均不代表发布完成。

--notify 在用户要求 endnote 提醒且已配置时启用；排队和开始分别上报 queued、started，真实验收后上报终态。事件重试沿用同一 event_id，凭据不写入记录。控制端进程关闭后不会自动恢复密钥或监控；应核实已有任务而不是重复启动。不能把接口接受事件称作邮件已送达。

控制机 FIFO 只协调同一本机数据库上的任务，不取代远端锁，也不保证跨控制机、断电或机器重启后自动恢复。线上状态和作业存活无法确定时如实报告，不自行重试切换。避免持续高频轮询，保留精确旧版本及受影响服务的验收记录。

## 已有项目

只读检查可运行 inspect fracture 或 inspect teaching。断裂网站优先沿用项目的静态发布、前一哈希资源、任务队列及共享锁；教学平台优先使用现有静态或后端路径，禁止在小服务器构建。历史本地副本与线上不一致时按当前项目事实核对，不因为存在配置文件就覆盖线上状态。读取项目规则后自主选择轻量路径，不要求用户额外批准常规步骤。
