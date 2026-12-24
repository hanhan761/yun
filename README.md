# Yun Drive · Google 云盘归档独立版

仅包含归档、检索、交接与校验恢复。无需服务器账号、SSH 密钥或完整版 Yun。安装不授予任何人的云盘权限。

## 安装

Windows 或 Linux，建议 Python 3.11+，安装 [rclone](https://rclone.org/downloads/) 并加入 PATH。将本分支下载解压，含 SKILL.md 的目录命名为 yun-drive，放到 ~/.codex/skills/ 下。也可以直接安装：

~~~sh
git clone --single-branch --branch yun-drive https://github.com/hanhan761/yun.git ~/.codex/skills/yun-drive
cd ~/.codex/skills/yun-drive
python scripts/yun.py drive archive --help
~~~

## 第一次使用

1. 在技能根目录运行下列离线预览，替换示例目录；核对文件，排除密钥、配置、日志与私有数据。

~~~sh
python scripts/yun.py drive plan --source ./results
python scripts/yun.py drive doctor
~~~

2. 按[连接与授权说明](references/google-drive.md)用实际物理接口执行 discover 和 probe。无直连时停止，不切换代理。
3. 使用自己的 Google 账号启用 Drive API、创建桌面 OAuth 客户端，在技能目录外保存 JSON。仅在本人允许浏览器登录使用现有网络代理时运行说明里的 authorize 示例，本人在浏览器确认。不要发送 JSON、验证码、令牌或 rclone.conf。若已使用完整版 Yun，两个版本默认共用 ~/.config/yun/drive/，请先核实目标账号。
4. 先用无敏感内容的小目录试上传，按[归档交接协议](references/archive-handoff.md)恢复到新目录，核验 SHA256，保留原件。

## 接收别人的归档

请所有者仅向接收人共享对应的文件夹，下载一般只需要查看者。handoff.json 包含项目路径与文件名，只通过私密渠道传递；导入清单不等于授权。默认 drive.file 可能看不到其他应用创建的文件。若网页可见而工具不可见，可在网页下载后核对清单；不要复制对方令牌或自动扩大权限。
