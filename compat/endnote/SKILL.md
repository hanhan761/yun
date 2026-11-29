---
name: endnote
description: endnote 兼容入口；邮件提醒、实验巡检和有限恢复已统一到 yun 技能。用户调用旧的 endnote 入口时使用。
---

# endnote 兼容入口

统一技能是 [yun](../yun/SKILL.md)。先读取该入口，再按需读取其
[Endnote 流程](../yun/references/endnote/workflow.md)或
[有限恢复](../yun/references/endnote/recovery.md)。

通知入口为统一技能中的 scripts/yun.py notify，原私有配置与任务 ID 保持不变。
不因迁移创建邮件任务、发送测试邮件、重启计算或上传文件。
如果未安装 yun，明确报告缺失，不假装已经加载。旧客户端文件可以保留作兼容，
但新工作流以 yun 为准。
