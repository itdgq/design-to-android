# 蓝湖数据适配器

本适配器为蓝湖设计转 Android 工具提供蓝湖数据读取与素材导出能力。

| 配置项 | 位置或标识 |
|---|---|
| MCP 服务名称 | `lanhu_design` |
| 设计链接域名 | `lanhuapp.com`、`lanhu.com` 及其子域名 |
| 各账号 Cookie | `~/.design-to-android/providers/lanhu/accounts/<account-id>/cookie` |
| 账号元数据 | `~/.design-to-android/providers/lanhu/accounts.json` |
| Android 项目登记 | `~/.design-to-android/projects/projects.json` |

## 配置窗口与确认

正常 `$design` 流程通过 `scripts/design_form.py` 打开工具自带的 macOS 原生窗口，等待结构化输入。提交后先本地校验，再原子确认任务，自动继续执行，不要求第二条聊天确认。

窗口保留可输入的 Android 项目下拉框：选择已登记项目可填充其历史配置；输入新的项目名称和已存在的根目录后，在首次有效确认时自动登记和授权。下拉列表每条记录右侧有 ×，二次确认后只删除该项目的登记、保存的表单配置和独占目录授权，不删除 Android 工程或图片。窗口独立填写图片输出后缀、可选页面名称；页面名称留空表示已核实的分组。确认前不访问远程设计、不检查 Android 源码、不导出切图。

旧版 MCP Elicitation 表单接口仅用于兼容；正常流程不依赖它，也不修改全局权限。主机限制导致窗口启动失败时，应说明并停止，不绕过限制。

## 路径安全

路径处理会解析符号链接，拒绝逃出项目根目录的输出路径，并返回相对项目根目录的 `save_dir`。确认阶段不创建输出目录；真正导出时再次检查 `LANHU_ALLOWED_PROJECT_ROOTS` 和路径归属。

导出文件名优先使用蓝湖原图层名。macOS 上中文图层名会转写为拼音和小写下划线（如「微信余额」→`wei_xin_yu_e.webp`），避免直接回退到 `lanhu_<图层标识>.webp`。仅无法转写出有效字符时仍使用稳定标识兜底；拼音不代表经过业务审核的英文资源名。不会自动重命名已导出的文件或修改既有 Android 引用。


## 任务与账号隔离

每次远程读取或导出都必须传入当前 `task_session_id` 和 `account_id`。任务选择账号后，全部远程调用保持一致。本机账号和项目列表工具可在任务确认前调用；默认账号只是单账号场景的便利选项。

账号独立于 Android 项目。导出还要求已登记的项目标识，以及与允许列表精确匹配的根目录。默认直接按有导出权限执行；仅蓝湖实际拒绝时提示缺少权限，不增加权限确认环节。

旧版 `~/.lanhu/cookie` 和 `LANHU_COOKIE_FILE` 仍作为 `legacy-default` 兼容读取。新凭据导入各账号独立目录；工具不返回任何凭据值。