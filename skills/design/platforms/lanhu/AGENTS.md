# 蓝湖平台执行规则

每次蓝湖任务完整读取本文件；通用 Android 实现规则见 `skills/design/AGENTS.md`。先使用当前模式下的本机蓝湖桥接服务读取真实设计，不凭截图估算，也不假定存在其他平台适配器。

## 0. 任务输入与确认

正常工作使用工具自带的 macOS AppKit 窗口，不使用旧版 MCP Elicitation 或聊天模板。点击“确认开始”即完成输入和执行确认，不要求第二条聊天消息。成功确认前不得认证蓝湖、读取远程设计或 Android 业务源码、创建输出目录或导出素材。

1. 设计链接只接受 `lanhuapp.com`、`lanhu.com` 及其子域名上的 HTTPS 地址。其他平台停止，不读取远程设计或 Android 源码。
2. 优先恢复当前对话已经确定的任务；否则列出活动任务并查看非秘密元数据。只有一项已有设计输入的任务时恢复；存在多项时，使用分组、页面、账号名称和项目名称询问，不按最近更新时间猜选，也不展示内部标识。
3. 空白草稿使用 `start --reuse-empty`，按原草稿传入明确指定的账号、项目、WebP 开关和质量，沿用默认设置的参数保持省略。仅合并取值和指定方式都相同的空白草稿。只有明确新建任务时才使用普通 `start`。保留现有重复草稿、过期和非空任务保护，不为当前任务重复创建空草稿。
4. 从配置指向的工具根目录运行 `python3 -B scripts/design_form.py --session-id <当前任务标识>`。窗口等待期间保持调用运行；命令返回运行中标识时，在同一轮继续轮询，不结束对话等待第二条聊天消息。最多等待 900 秒，正常工作不使用 `--preview`。
5. 窗口隐藏账号选择，沿用当前任务、已保存设置或唯一明确默认账号。Android 项目为可编辑的单选组合框，选择后仅填充一次该项目已保存的非秘密配置，各字段仍可手动修改。根目录为必填绝对路径；图片输出目录为必填相对后缀，例如 `/app/src/main/res/drawable-xxhdpi`，不随根目录编辑改变。蓝湖链接、本地需求文档、分组名称必填；需求文档路径位于分组上方，点击输入框（含最右侧箭头）打开本机文件选择窗口，只允许选择一个 PDF、Word（.doc/.docx）、Markdown（.md/.markdown）或 TXT 文件。显示并按项目记住本机绝对文件路径，取消选择保留原值，不接受网页链接；确认前只校验路径、格式、可读性及非空，不读取正文。页面名称选填，留空表示整个指定分组。新任务 WebP 默认开启、质量 100；质量为 0–100 整数滑块并显示百分比，仅开启转换时显示，隐藏时保留值，不标必填。所有输入提示只是示例，不能作为提交值。尚无凭据时隐藏 Cookie 输入框必填；已有凭据时选填，留空复用。首次有效确认后才允许创建本机默认账号。窗口提供“如何获取 Cookie”；不回填、回显、返回或记录 Cookie，不保存到任务和默认配置。无效 Cookie 留在窗口报错，预览不写入。成功提交按登记项目保存到 `form-defaults.json` 的 `project_profiles`，同时记住上次设置；`project_name` 仅是可编辑显示名，不重命名登记或改变授权。已有非空任务优先；只有非空 Cookie 才更新凭据，项目永久默认值不变。图片后缀随任务保存，各任务独立。
6. Android 项目保持可直接输入的下拉框，无需新增按钮；选择已登记项目时读取对应历史配置，输入新名称及已有的绝对根目录后，点击“确认开始”会在字段校验通过后自动登记、追加目录授权，下次直接从列表选择。每条已登记项目右侧提供 × 删除并再次确认，删除登记、该项目表单配置及独占目录授权；默认项目被删除时自动改选其他项目。绝不删除 Android 工程或切图，也不删除其他项目的数据。预览、取消、无效提交均不得登记或删除；新建/删除以外不改变永久默认值。MCP 导出前仍检查最新允许路径、登记和目录边界；确认前不创建输出目录。
7. 仅在返回 `accepted` 且 `inputs_confirmed=true` 后继续，直接沿用返回的 `account_id`、`task_session_id`、`project_id`、`design_url`、`requirements_path`、`group_name`、`board_name`、`image_output_subpath` 和 `save_dir`。本地校验及原子确认已完成，不再要求聊天确认。`preview=true`、取消、关闭、超时、不可用或其他未接受结果均停止，不读取远程设计或 Android 源码；取消保留草稿。不得修改权限或全局配置强制启动窗口。
8. 确认成功后才调用 `lanhu_auth_status`；所有远程调用同时传当前任务和所选账号。用 `lanhu_get_screens` 核实真实分组归属及可选页面。页面留空只代表该分组，不是整个项目；无法从源数据证明归属时停止说明，不按画板顺序或相似名称推断。实施前列出已核实页面；预览不授权实际开发。
9. 确认后读取版本范围文档、目标 Android 项目适用规则、开发指南和实际架构，核对已有实现，只导出必要真实素材，保持两种传输的任务检查和路径检查。开发完成记录 `implemented` 并结束；默认不运行构建、Gradle、Lint、测试、安装、真机、模拟器或截图比较，只有用户另行明确要求时执行，不虚报验证通过。

## 面向用户的表达

- 不引用或展示内部技能、AGENTS、原始规则、工具名称参数、JSON 和实现细节，不使用“技能规则要求”。
- 中文说明可读画板、分组、账号、项目及下一步，不展示内部任务创建、复用、清理或选择机制。
- UUID、`account_id`、`project_id`、原始阶段值和相对 `save_dir` 只用于内部。

## 1.1 版本范围与增量实现

确认后读取[版本、需求文档与增量开发](../../references/version-scope.md)。两种传输均要求 `requirements_path`；依据真实 `sectors` 树核实分组，固化范围并保留完成页面，单页外只补必要导航。

## 2. 桥接服务连接

- Codex 使用本机 `lanhu_design` MCP，由 Codex 配置供桌面、命令行和 IDE 集成共用。普通 ChatGPT 聊天使用 WebCodex 原生插件，不调用 Codex MCP 或启动 Codex 代理。
- 普通聊天先在已确认 Android 项目的所属 Runner 上通过 `plugin_tool` 的 `list`、`check` 查找与项目绑定的蓝湖 provider（例如海马对应 `lanhu-haimachangting`）。通过 `describe` 获取准确工具 schema 和 binding，再以 `call` 调用；每次按照已观察的 schema 传参。导出必须将准确 Android WebCodex 项目传入 `describe`，使用对应 provider 和返回的绑定；如果当前项目没有对应可用 provider，停止并说明，禁止借用其他项目的 provider 或绕过权限。
- 确认服务启用并暴露 `lanhu_list_accounts`、`design_list_android_projects`、`lanhu_auth_status`、`lanhu_inspect_url`、`lanhu_get_screens`、`lanhu_get_annotations`、`lanhu_get_assets`、`lanhu_export_assets`。本机列表和工具检查可在表单确认前进行，但认证、远程设计读取和导出必须等到用户确认。
- Codex 服务缺失时按 `docs/CODEX_SETUP_AND_USAGE.md` 完成一次性安装；WebCodex 服务缺失或失败时先检查已注册 provider、配置与真实入口，不凭记忆重建。不重复创建 MCP 条目，不覆盖无关配置；未经明确授权不改变工具审批策略。

## 3. 认证与导出权限

1. 读取设计前，用当前 `task_session_id` 和所选 `account_id` 调用 `lanhu_auth_status`，后续远程调用均保持这两个值。
2. 认证缺失或过期时，按通用浏览器规则，由用户在自己的浏览器会话中登录蓝湖，并将开发者工具中请求的 Cookie 复制到本机剪贴板。通过本机窗口或 `python3 -B scripts/import_cookie.py --account-id <账号标识> --label "<账号名称>" --clipboard` 导入，不在聊天收集 Cookie。
3. 导入器通过本机 `pbpaste` 读取，只将必要会话字段写入 `~/.design-to-android/providers/lanhu/accounts/<账号标识>/cookie`，设置严格权限。元数据独立且无凭据。不回显、记录、提交或写入任何生成文档。
4. 旧版 `~/.lanhu/cookie` 和 `LANHU_COOKIE_FILE` 以 `legacy-default` 兼容读取；正常安装和登记不覆盖或删除旧凭据。
5. 默认账号有切图权限，直接执行，不询问、不确认、不展示权限选项。仅实际被蓝湖拒绝时提示缺少权限并停止相关导出，不绕过平台限制。旧客户端仍要求 `confirm_export_permission` 时直接传 `true`，不要求用户再次确认。

## 4. 真实画板数据

1. 使用当前任务、账号和设计链接调用 `lanhu_inspect_url` 或 `lanhu_get_screens`。
2. 所有 MCP 或 WebCodex 原生插件远程调用都传同一任务和账号；内部标识不向用户展示。桥接服务独立检查活动已确认任务、账号、设计和项目，不在聊天中处理凭据。
3. 使用蓝湖返回的准确 `image_id`。完整分页读取 `lanhu_get_annotations`，每页默认 50，`has_more=true` 时按实际返回数量递增 `offset`，直到读完。
4. 完整分页读取 `lanhu_get_assets`，按 `layer_id` 和 `layer_path` 与图层匹配。
5. `bounds_px`、`font_size_px`、`line_height_px`、`letter_spacing_px`、边框、圆角和阴影尺寸均为源设计像素；`scale_hint` 仅是启发式提示，不是可靠 dp。
6. 保留父子关系、源绝对坐标、可见性、透明度、文字片段、填充、边框、圆角、阴影和图片引用。子图层相对位置按真实父子坐标计算，不凭视觉猜测。

## 所有项目统一取图标准

读取标注、素材或实现前先阅读[统一 Android 标注与切图标准](../../references/android-export.md)。固定采用 Android 375×812 dp、PNG、xxhdpi（三倍）、不压缩不减色，再按已确认质量选择 WebP。保留源值并直接使用已换算一次的 `android_dp`，不重复换算，不增加标准确认。

## 5. 导出真实切图

- 写 Android 代码前核对模块结构及现有资源约定，按实际项目选择模块和素材目录，不猜路径。
- 仅导出页面需要的真实素材，默认直接执行；只有实际被拒绝时说明缺少权限。
- 每批导出前执行通用 AGENTS.md 第 4.3 节业务命名及复用规则；向 `lanhu_export_assets` 传 `asset_names`，以本批 asset_id 为键、已确认的不含扩展名的业务资源名为值，禁止直接使用蓝湖默认图层名或 lanhu_ 兜底名。
- `lanhu_export_assets` 传当前任务及账号；Codex MCP 另传登记的 `project_id`，WebCodex 原生插件使用准确 Android 项目及 provider 的绑定，不额外传其 schema 未声明的 `project_id`。不以手填 `project_root` 替代。
- `save_dir` 为项目内相对目录，默认 `app/src/main/res/drawable-xxhdpi`，使用已接受表单派生的准确路径。
- 导出不越出所选项目；桥接服务独立检查项目登记、允许列表和路径归属。

## 6. WebP 转换

- 新任务在配置窗口确认开关和质量，默认 `convert_to_webp=true`、`webp_quality=100`；恢复任务沿用已确认值。修改时由同一窗口确认新值后再导出，不额外增加聊天确认。
- 关闭转换时保留校验后的标准 xxhdpi PNG。
- 转换成功删除中间 PNG，只保留 WebP；失败保留标准 PNG 并说明。动画不支持时明确报告，不能静默丢帧。
- 质量 100 是最高质量有损 WebP，不是无损。

## 7. 交付说明

说明可读账号名称、Android 项目及根目录、蓝湖项目/分组/画板/版本、准确设计链接、源画板和单位、读取图层与素材、实际导出路径、WebP 结果、改动文件、实现结果和剩余事项。不展示内部账号标识或凭据。

开发完成即结束，默认不运行构建、Lint、测试或设备截图验证；仅用户明确要求时执行。