# 蓝湖设计转 Android：安装与使用手册

> 文档版本：3.4
> 适用范围：macOS + Codex 桌面端 / Codex 命令行 / Codex 集成开发环境扩展
> 唯一入口：$design
> 当前支持平台：仅蓝湖

## 1. 目标与使用体验

蓝湖设计转 Android 串联设计稿读取、真实素材导出和 Android XML/必要代码实现。默认完成开发即结束，只有用户明确要求时才执行后续验证。

开发者在 Codex 中输入：

~~~~text
$design
~~~~

技能 仅接受 蓝湖链接，选择蓝湖账号和 Android 项目，再收集 蓝湖 任务参数。其他设计平台链接不支持，提示后停止。

**唯一入口是 $design，不是 /design。** Codex 技能 使用 $skill-name 显式调用；可以用 /skills 查看可用 技能。不要依赖旧式 自定义提示词 模拟斜杠命令。

首次安装时，用户把本 README 的绝对路径发给 Codex，而不是只上传 README 文件。Codex 必须能够访问克隆仓库根目录及其 scripts/ 文件夹。上传的 README 副本可以供阅读，但不能代替本机仓库访问权限。Codex 先完整阅读 README 和本手册，列出检查结果及首次安装计划，取得用户确认后执行；不要求用户手动输入 Python 命令。

## 2. 组件结构与职责

| 组件 | 文件/位置 | 职责 |
|---|---|---|
| 唯一 技能 | skills/design/SKILL.md | 定义 $design，只接受 蓝湖链接 并协调工作流 |
| 通用规则 | skills/design/AGENTS.md | 仅支持蓝湖 产品边界、Android 实现和验收规则 |
| 蓝湖 数据说明 | providers/README.md | 蓝湖原生图层数据、切图导出和安全边界 |
| 蓝湖 平台规则 | skills/design/platforms/lanhu/AGENTS.md | 账号、项目、需求与设计参数、蓝湖 MCP、图层和切图规则 |
| 蓝湖 MCP 服务 | providers/lanhu/bridge.py | 蓝湖画板/图层/素材读取、导出和 WebP 转换；配置窗口由 scripts/design_form.py + DesignForm.swift 提供 |
| 本机配置模块 | design_config.py | 管理本机蓝湖账号注册表和 Android 项目注册表 |
| 任务会话管理器 | scripts/design_session.py | 管理隔离任务状态，保存非敏感任务输入和进度 |
| Cookie 管理工具 | scripts/import_cookie.py | 本机多账号安全导入、切换、查看和删除蓝湖凭据 |
| 项目管理工具 | scripts/manage_projects.py | 本机 Android 项目登记、切换默认和撤销授权 |
| Codex 安装器 | scripts/install_codex.py | 安装唯一 技能、注册 蓝湖 MCP、合并项目允许列表 |
| 架构说明 | docs/ARCHITECTURE.md | 蓝湖 桥接服务、Android 实现和安全边界 |

技能 负责工作流与规则；蓝湖 MCP 负责蓝湖认证、设计数据和素材；Android 实现流程负责 XML、Kotlin/Java、资源和验证。蓝湖账号与 Android 项目互相独立。

## 3. 安装前提

- macOS。
- Codex 桌面端、命令行或集成开发环境扩展已安装并登录。
- Python 3.9 或更高版本。
- 目标 Android 仓库已在本机，且用户知道绝对路径。
- 当前使用 蓝湖 时，开发者自己的蓝湖账号具有目标项目和切图权限。

读取或更新 Codex 配置使用完整的 TOML 解析器，兼容内联 env 和独立 env 子表。Python 3.11 及以上使用标准库 tomllib，3.9/3.10 使用 tomli 或 pip 自带的 tomli。统一 PNG 导出与可选 WebP 转换均依赖 Pillow；安装器会在运行 MCP 的同一个 Python 环境安装并验证 Pillow 11.2.1 的编码能力。macOS sips 用于 SVG 栅格化，pbpaste 用于本机剪贴板读取。

## 4. 首次安装

### 4.1 获取源码

首次安装：

1. 打开维护者提供的 GitHub 仓库页面。
2. 点击代码按钮（界面标记为 `Code`），复制 HTTPS 或 SSH 克隆地址。
3. 在本机稳定目录克隆：

~~~~bash
mkdir -p "$HOME/Tools"
cd "$HOME/Tools"
git clone <本仓库的克隆地址>
cd design-to-android
~~~~

建议仓库名为 design-to-android。如果仓库是 私有，开发者必须先获得协作者权限，并在本机完成 GitHub 身份验证。不要把 个人访问令牌 写入克隆地址、脚本或配置文件。

已经克隆过的电脑：

1. 进入本地仓库，检查工作区、分支和远程地址：

~~~~bash
git status --short
git branch --show-current
git remote -v
~~~~

2. 如果有未提交改动，先妥善处理，不要直接覆盖。
3. 确认分支正确且工作区干净后，执行：

~~~~bash
git pull --ff-only
~~~~

4. 已通过目录链接安装时，下次调用 `$design` 即可读取更新后的技能和规则。旧版复制式安装按第 7.1 节迁移一次。

### 4.2 安装 技能 和 蓝湖 MCP

正常安装不要求用户手动运行 Python 命令。用户在 Codex 中发送：

~~~~text
请按 /你的绝对路径/design-to-android/README.md 完成首次安装。
~~~~

Codex 必须从该路径读取 README 和本手册，并在仓库目录中执行脚本。它应自动检查 macOS、Python、Pillow/WebP、Codex 技能/MCP 配置和现有本机注册表；只询问缺少的 Android 项目绝对路径、项目别名及必要账号信息。蓝湖 Cookie 只能由本机剪贴板导入，不得粘贴到聊天。

首次安装前，Codex 先运行安装计划预览，展示将修改的准确本机路径、MCP 条目、依赖及项目授权范围，并取得用户确认。确认后由 Codex 自行运行安装器；用户不需要复制或输入 Python 命令。

如果要登记多个 Android 项目，直接把项目路径和希望使用的别名告诉 Codex。Codex 将这些路径传给安装器或项目管理脚本。命令行参数仍保留为维护者的高级手动入口，但不是团队日常使用流程。

安装器执行以下操作：

1. 检查 macOS 和 Python 版本。
2. 将 `~/.agents/skills/design` 链接到本地仓库的 `skills/design/`。
3. 将可确认归属的旧版 `$design` 副本迁移为链接。已经指向当前仓库的链接直接保留；指向其他位置或失效的链接由用户核实后处理。无关技能和链接不受影响。
4. 注册或更新本地 lanhu_design MCP。保留其他 MCP、工具审批设置和环境变量。
5. 检查 Pillow 11.2.1 的 WebP 编码器；缺失时说明依赖安装计划并取得确认。
6. 将已登记项目的绝对路径合并到 LANHU_ALLOWED_PROJECT_ROOTS。
7. 如果旧版默认项目配置存在且有效，将其迁移到新的项目注册表；保留旧文件。

安装完成后，Codex 应检查当前对话能否发现唯一 $design 技能 和 lanhu_design MCP。两者均已加载时，提示用户在当前对话输入 $design 并直接继续；只有 MCP/技能 确实尚未重新加载时才要求重启或新开会话。

**已有 MCP 配置保护：** 安装器只更新本工具管理的 lanhu_design 条目，不覆盖其他 MCP、Cookie 路径、工具权限或环境变量；无法确认条目归属或配置格式不受支持时会停止。

### 4.3 登记多个 Android 项目

日常推荐直接在 Codex 中输入 `$design`，再用自然语言要求“登记项目”“切换项目”或“列出项目”。Codex 会运行本机项目管理脚本，只在缺少时询问项目别名和绝对路径。以下命令仅作为高级手动维护入口。

查看项目：

~~~~bash
python3 scripts/manage_projects.py list
~~~~

登记项目：

~~~~bash
python3 scripts/manage_projects.py add \
  --id hemachangting \
  --root "$HOME/Android/hemachangting" \
  --default
~~~~

继续添加其他项目：

~~~~bash
python3 scripts/manage_projects.py add \
  --id haimachangting \
  --root "$HOME/Android/haimachangting"
~~~~

切换默认项目：

~~~~bash
python3 scripts/manage_projects.py set-default --id haimachangting
~~~~

预览新增项目：

~~~~bash
python3 scripts/manage_projects.py add \
  --id songshuchangting \
  --root "$HOME/Android/songshuchangting" \
  --dry-run
~~~~

移除登记并撤销 MCP 路径授权：

~~~~bash
python3 scripts/manage_projects.py remove --id haimachangting
~~~~

命令行移除默认项前需要先切换默认项目。在窗口中点击 × 并确认后，工具会为被删除的默认项选择其他已登记项目。两种方式都会清理该项目的表单记录。若同一目录登记了多个别名，移除最后一个别名时才撤销该目录的写入授权。两种方式都保留 Android 工程。

项目别名是本机标识；项目根目录必须是已存在的绝对路径。注册表位于：

~~~~text
~/.design-to-android/projects/projects.json
~~~~

窗口按任务保存图片目录后缀。使用默认后缀时，图片目录为：

~~~~text
<Android 项目根目录>/app/src/main/res/drawable-xxhdpi
~~~~

**项目登记和 MCP 写入授权是两项独立检查。** 项目管理工具按当前允许列表增删目标目录，保留其他目录原有的授权状态。只有两者匹配，导出工具才允许写入。

### 4.4 管理多个 蓝湖 账号

日常推荐直接在 Codex 中输入 `$design`，再用自然语言要求“添加蓝湖账号”“切换账号”或“列出账号”。新增 Cookie 时，Codex 引导你登录蓝湖并将请求 Cookie 复制到本机剪贴板，然后在本机运行导入脚本；绝不要求你把 Cookie 粘贴到聊天。以下命令仅作为高级手动维护入口。

每位开发者使用自己的蓝湖账号。Cookie 只在本机导入，不得发给 ChatGPT/Codex。

首次导入：

1. 在浏览器登录自己的蓝湖账号，确认能够打开目标项目和切图详情。
2. 在 浏览器开发者工具 的 网络请求中复制蓝湖请求 Cookie 请求头或值。
3. 复制到本机剪贴板。
4. 在本机终端运行：

~~~~bash
python3 scripts/import_cookie.py \
  --account-id work \
  --label "工作账号" \
  --clipboard
~~~~

导入程序通过 macOS pbpaste 读取剪贴板，只保存必要的 session 和 user_token，写入本机权限受限文件，不会回显 Cookie。

查看账号：

~~~~bash
python3 scripts/import_cookie.py --list-accounts
~~~~

添加第二个账号：

~~~~bash
python3 scripts/import_cookie.py \
  --account-id client_a \
  --label "客户 A" \
  --clipboard
~~~~

切换默认账号：

~~~~bash
python3 scripts/import_cookie.py --set-default-account client_a
~~~~

删除账号（默认账号必须先切换）：

~~~~bash
python3 scripts/import_cookie.py --remove-account work
~~~~

每个账号拥有独立 Cookie 文件。账号标识 和显示名称存放在非敏感注册表中；凭据不会写入账号注册表。

账号凭据目录：

~~~~text
~/.design-to-android/providers/lanhu/accounts/
├── work/cookie
└── client_a/cookie
~~~~

每次 $design 任务选择一个 account_id，并在该任务的所有 蓝湖 MCP 调用中保持一致。默认账号只是单账号场景的便利选项；多账号时应让用户明确选择。不得通过修改进程全局账号来切换任务，以免并发任务串号。

旧版 ~/.lanhu/cookie 和 LANHU_COOKIE_FILE 仍作为 legacy-default 兼容读取。新账号使用新的独立目录，不覆盖或删除旧凭据。

### 4.5 验证并启用

- 先检查当前 Codex 对话是否能发现唯一的 design 技能 和 lanhu_design MCP；不要默认要求用户重启。
- MCP 应暴露八个工具：lanhu_list_accounts、design_list_android_projects、lanhu_auth_status、lanhu_inspect_url、lanhu_get_screens、lanhu_get_annotations、lanhu_get_assets、lanhu_export_assets。
- 使用选定的 account_id 调用 lanhu_auth_status 检查认证，不得输出 Cookie 内容。
- 如果当前对话已发现 技能 和 MCP，提示用户直接在当前对话输入 `$design`；只有主机尚未重新加载配置时，才要求重启 Codex 或开启新对话。

## 5. 日常使用

### 5.1 唯一入口

在 Codex 对话框输入：

~~~~text
$design
~~~~

同一个入口有两种模式：环境管理（检查/安装/更新、账号与项目登记）和设计开发（新建/继续任务、读取蓝湖、导出素材、实现 Android 页面）。新开 Codex 对话时输入一次；当前对话已加载 技能 后，日常开发不必反复输入。

### 5.2 任务会话与选择规则

1. 每个独立设计任务有自己的 任务标识，保存在 ~/.design-to-android/sessions/。它不是 Codex 对话标识，仅供工具内部恢复使用，正常对话中不向用户展示。
2. 当前对话已持有任务 ID 时继续使用该任务。没有 ID 时检查 active 任务，并把“stage 为 selecting 且设计稿链接、分组、画板均为空”的记录识别为空白草稿，不把它们当作独立设计任务。只有一个有设计输入的任务就恢复；多个则按分组/画板、项目、账号标签和中文进度说明询问，绝不展示 UUID、account_id、project_id 或原始 stage，也不能仅按最近更新时间选择。
3. 没有有设计输入的任务时，用户明确要求新建就直接新建；否则通过 `start --reuse-empty` 和空白草稿的账号、项目、WebP、质量配置恢复，取值和指定方式均匹配时复用一条，并将其余等价草稿标记为取消。恢复时只传原草稿明确指定的参数。配置不同时按账号标签、项目路径、WebP 和质量询问。没有空白草稿时才创建新任务。空白草稿超过 7 天后，在下次启动/复用时过期并标记取消；非空任务不会自动过期，也没有后台清理。
4. 新任务读取本机默认蓝湖账号和 Android 项目，但不修改默认值。任务级账号和项目分别保存。空白草稿明确指定工程时，窗口打开该工程并读取它保存的配置。明确指定的账号、WebP 开关和质量各自优先，未指定的选项沿用表单默认设置。旧草稿缺少选项来源记录时，保留草稿中已有的值。
5. 用户明确要求切换项目时，只更新当前任务的 project_id；切换账号时只更新 account_id。不要顺带更改另一个选择或持久默认值。
6. 新任务没有可用默认值且存在多个候选时才询问。已有有效任务选择不重复询问。
7. 项目别名改指向其他目录、原目录不可用或旧任务缺少已确认根目录时，活动任务列表和详情都显示待确认。项目图片路径从根目录与任务保存的 image_output_subpath 安全拼接；不保存第二个绝对图片路径。
8. 所有任务输入确认后才读取蓝湖远端设计数据或检查 Android 业务源码。

#### 任务会话命令（高级维护入口）

日常使用时，`$design` 会自动管理任务会话，用户不需要手动输入这些命令。维护者需要排查或手动恢复任务时，可在仓库根目录执行：

~~~~bash
# 只读查看账号、项目和活动任务
python3 -B scripts/design_session.py status

# 列出活动任务；列表只显示分组/设计图等识别信息，不显示完整设计稿 URL
python3 -B scripts/design_session.py list --status active

# 查看指定任务的完整已确认输入和当前项目默认图片输出路径（任务内自定义路径不持久化）
python3 -B scripts/design_session.py show --session-id <task-session-id>

# 显式创建新任务，并为本任务选择账号和 Android 项目
python3 -B scripts/design_session.py start --account-id work --project-id hemachangting

# 复用上面创建的草稿，沿用默认设置的 WebP 参数仍然省略
python3 -B scripts/design_session.py start --reuse-empty --account-id work --project-id hemachangting

# 只切换当前任务的蓝湖账号，不改变项目或全局默认账号
python3 -B scripts/design_session.py update --session-id <task-session-id> --account-id client_a

# 只切换当前任务的 Android 项目，不改变账号或全局默认项目
python3 -B scripts/design_session.py update --session-id <task-session-id> --project-id haimachangting

# 任务完成后保留历史记录并关闭
python3 -B scripts/design_session.py close --session-id <task-session-id> --status completed
~~~~

任务会话保存非敏感的账号/项目标识、设计链接与本地需求文档路径、分组/页面名称、图片相对目录、WebP 参数、固化范围及逐页进度，不保存 Cookie/Token 或第二个绝对图片路径。会话目录权限为700，文件权限为600。每个任务以紧凑 UTF-8 JSON 保存，上限为 64 KiB；超限时保留上一份记录。列出或创建任务时，异常会话文件会单独报告。已固定范围的任务在所有画板已实现、已核实跳过、已验证或已标注为说明稿后才可完成；其余页面会按名称和状态列出。

### 5.3 工具自带配置窗口与确认

输入 `$design` 后，技能 运行 `python3 -B scripts/design_form.py --session-id <当前任务>`，保持同一执行等待 macOS 配置窗口返回。无需聊天文本模板或第二条确认消息，不依赖 MCP Elicitation。窗口启动失败时停止，不能更改全局权限来绕过限制。

| 字段 | 输入与提示规则 |
|---|---|
| 蓝湖 Cookie | 无已保存凭据时显示“蓝湖 Cookie(必填)”；已有凭据时显示“更新蓝湖 Cookie(选填，留空使用已保存凭据)”；隐藏输入，不回填、不回传。账号选择隐藏，自动沿用当前任务/本机明确默认账号，首次有效确认后才创建本机默认凭据 |
| Android 项目(必填) | 选择已有项目可恢复其已保存的配置，也可输入新项目名称及根目录；确认后按项目保存设置 |
| 根目录(必填) | 选择已登记项目时核对其现有授权。新增项目须填写已存在的绝对目录；点击「确认开始」并通过校验后，自动登记并追加该根目录的精确授权 |
| 图片输出目录(必填) | 输入根目录后的路径，hint 为 /app/src/main/res/drawable-xxhdpi；不随根目录编辑改变；安全拼接后须仍在项目内 |
| 当前项目设计图链接(必填) | 蓝湖 HTTPS 链接；hint 提示粘贴蓝湖项目或设计图 HTTPS 链接，不内置真实业务项目地址 |
| 需求文档路径(必填) | 位于分组名称上方；点击输入框（含最右侧箭头）打开原生文件选择窗口，只选一个本地 PDF、Word（.doc/.docx）、Markdown（.md/.markdown）或 TXT 文件；按项目记住绝对路径并按任务隔离 |
| 分组名称(必填) | hint 为 河马v2.4.8 |
| 页面图片名称(选填，为空则范围是整个分组) | hint 为 支付提醒弹窗；空值明确表示整个指定分组，不能扩展到整个项目 |
| WebP 与质量 | 默认开启、100%；质量为0–100整数滑动条，显示百分比并记住上次选择。仅勾选转换时显示；标签不带必填，取消勾选隐藏但保留数值 |

窗口内“如何获取 Cookie”：在已登录蓝湖的浏览器打开项目 → 开发者工具 → Network（网络）→ 刷新 → 选择蓝湖请求 → Headers（标头）→ Request Headers（请求标头）→ 复制 Cookie 完整值到本机窗口。需要 session 和 user_token，不复制 Set-Cookie，不发送到聊天。

Hint 只是提示，不能当作提交值。成功确认的字段保存到工具本机 form-defaults.json，下次打开预填；已有非空任务优先恢复自己的输入及图片相对目录。取消、关闭、超时和校验失败不保存、不确认、不触发蓝湖或 Android 读取。

点击「确认开始」后先本地校验，错误在同一窗口修正；成功后原子确认当前任务并返回结构化值，同一执行自动继续。确认新项目时仅追加所选目录授权；涉及项目、凭据或任务文件的写入失败时回滚本次写入。`--preview` 是维护测试模式，始终不保存、不确认任务。

页面图片名称为空时，确认后读取蓝湖数据并核实分组归属；若工具不能证明分组成员，必须停止说明，不能猜测或处理整个项目。正式实现前需明确列出已核实的组内页面。

### 5.4 蓝湖 真实开发流程


1. 检查所选 Android 项目根目录、分支、HEAD、工作区改动及适用 AGENTS/开发规范。
2. 使用当前 task_session_id 和所选 account_id 调用 lanhu_auth_status。
3. 使用当前 task_session_id 和 account_id，根据设计稿链接获取分组/画板信息，按名称精确匹配目标设计图。
4. 完整分页读取图层和可导出切图，记录父子层级、坐标、尺寸、字体、颜色、圆角、阴影等数据；每次远程调用都传同一 task_session_id 和 account_id。
5. 只导出本页面真正使用且未已有可复用资源的切图，按 layer_id/layer_path 对应；结合需求、图层用途及当前项目命名风格确定业务名称，并通过 asset_names 映射逐张传入，禁止 lanhu_ 占位名。
6. 导出时传入当前 task_session_id、account_id 和选定的 project_id；桥接服务核对任务确认时保存的工程根目录、当前登记和 MCP 允许列表。项目别名改指向其他目录或旧任务未保存根目录时，先在窗口重新确认，再按所选工程复核已有页面记录。save_dir 必须与当前任务确认的图片子目录一致；WebP 开关和质量同样按当前任务核对。
7. 每次导出显式传 convert_to_webp 和 webp_quality。先生成并校验标准PNG，WebP成功转换后删除中间PNG；转换失败保留标准PNG并报告；动态素材不能静默丢帧转成静态图。
8. 直接开发真实 Android XML 和必要代码，图片是配合代码的素材，不是最终交付物。
9. 完成开发后直接结束；默认不运行构建、Lint、测试、安装、真机或模拟器截图验证，仅用户明确要求时执行。
10. 汇报实际改动和待接入项，如实说明默认未运行后续验证。不擅自提交、推送、切分支或部署。

### 5.5 所有项目统一的标注与切图配置

所有项目固定使用 Android 375 × 812 dp 参考视口、PNG、xxhdpi（3倍）、PNG不压缩。窗口确认的图片目录与可选WebP质量继续生效，不增加重复确认步骤。

工具保留源标注，同时按375 dp宽度提供明确的Android换算值；812 dp不限制长页面内容高度。取图时优先蓝湖原始PNG位图，按照网页Android下载的相同比例与舍入方式生成xxhdpi PNG，跳过减色压缩，并读回校验格式、像素尺寸和透明通道。勾选WebP后，再按所选质量转换，保持像素尺寸。

例如345×130 dp的切图，xxhdpi结果应为1035×390 px。放进xxhdpi目录不能代替实际尺寸校验。工具使用本机高质量重采样，不承诺与网页Canvas生成的文件逐字节或逐像素相同。具体换算、来源与失败处理见 [统一取图标准](../skills/design/references/android-export.md)。

## 6. 规则文件与强制检查

仓库中的唯一 技能 源码：

~~~~text
skills/design/SKILL.md
skills/design/AGENTS.md
skills/design/platforms/lanhu/AGENTS.md
~~~~

指向本地 `skills/design/` 源码目录的技能入口：

~~~~text
~/.agents/skills/design/
~~~~

每次新建、恢复或切换任务必须先完整读取通用规则和蓝湖平台规则。通用 AGENTS.md 第 4、5 节为所有项目统一的 XML 格式（含实际生效的 Android Studio Code Style/Arrangement）、资源命名与复用、dimens.xml、View、布局、屏幕适配、图片及动态状态规范；切换项目不会改变这些规范。交付前按第 7 节自行静态核对，不增加用户逐项确认，也不自动执行构建或设备验证。Android 具体实现还必须重新读取当前目标项目适用的 AGENTS 和 Android 开发规范。

## 7. 更新与维护

### 7.1 开发者更新

1. 开发者在原有本地仓库按第 4.1 节拉取更新，再调用 `$design`。技能和规则通过目录链接直接读取，无需为每次源码更新运行安装器。
2. 仍使用旧版副本时，从更新后的仓库按第 4.2 节预览并运行一次新版安装器，将副本迁移为链接。若预览涉及依赖安装、项目授权变化、数据迁移或其他本机配置，先展示准确计划并取得确认。
3. 搬迁仓库后，先核实并移除 `~/.agents/skills/design` 的旧路径链接。如已有 `lanhu_design` MCP 条目，核实其归属后将 `cwd` 和启动脚本参数改为新仓库路径，保留其余设置。再从新目录按第 4.2 节预览并安装，重新建立链接。
4. 若现有对话仍在使用旧版技能，开启新对话；若 Codex 尚未发现更新或需要重新加载 MCP，重启 Codex。默认不运行自检或单元测试，只有用户明确要求时才执行。

正常更新不需要重新导入 Cookie，不重置账号/项目注册表或任务会话，也不修改其他 MCP 设置。

### 7.2 维护者发布更新

1. 修改源码、技能 或规则后完成开发；默认不运行测试或其他后续验证，仅用户明确要求时执行。
2. 检查 git diff，确认没有 Cookie、Token、个人路径、临时文件、导出切图或其他本机数据。
3. 只提交通用源码、测试、安装脚本、技能、AGENTS 和公开文档。
4. 推送 GitHub 后，通知其他开发者按 7.1 节更新。

### 7.3 版本兼容

- 保持 lanhu_design MCP 工具名和既有工具行为兼容；新增账号/项目参数时同步更新 技能 和文档。
- 只安装和维护 $design，不保留 $lanhu 兼容入口。
- 旧版默认 Android 路径配置只用于迁移到新的项目注册表；新项目选择以 ~/.design-to-android/projects/projects.json 为准。
- 旧版 ~/.lanhu/cookie 和 LANHU_COOKIE_FILE 只作为 legacy-default 兼容读取。
- 当前产品范围仅支持 蓝湖；其他设计平台不在本项目范围内。

## 8. GitHub 分发与安全边界

- GitHub 仓库只保存通用源码、测试、安装脚本、唯一 技能、蓝湖 规则和公开文档。
- 私有 仓库的开发者必须先获得协作者权限；公开 仓库任何人可读取源码。
- 每位开发者必须使用自己的蓝湖账号，并在本机独立导入 Cookie。
- Cookie、Token、密码、个人 Codex 配置、默认项目路径和其他本机认证文件严禁上传。
- 不要在 GitHub 问题讨论、拉取请求、提交信息或截图中暴露凭据。
- 私有仓库的协作者权限由仓库所有者管理；撤销权限不会自动删除对方已经克隆的本地副本。

## 9. 给 Codex 的首次安装指令

同事克隆仓库后，将 README 的绝对路径发给 Codex（不要只上传 README 文件）：

~~~~text
请按 /你的绝对路径/design-to-android/README.md 完成 蓝湖设计转 Android 首次安装。请完整读取 README.md 和 docs/CODEX_SETUP_AND_USAGE.md，检查本机环境、Codex 技能/MCP 配置、已有 蓝湖 账号和 Android 项目注册情况。缺少路径或必要信息时再问我。先展示首次安装计划，得到确认后由你自己运行仓库脚本；不要让我手动输入 Python 命令。Cookie 只允许从本机剪贴板导入，绝不要求我把 Cookie/Token 发到聊天。保留一个 $design，支持多个独立 蓝湖 账号和 Android 项目；不要删除无关 技能 或其他 MCP 配置。安装完成后检查当前对话是否能发现 技能 和 MCP；如果可以，提示我在当前对话输入 $design。当前只支持蓝湖；不要修改 Android 业务源码，不要执行任何 Git 初始化、提交、推送、分支或远端操作。
~~~~

## 官方 Codex 文档

- [Codex 技能：安装位置、显式调用与 技能 结构](https://learn.chatgpt.com/docs/build-skills)
- [Codex 自定义能力：AGENTS.md、技能 与 MCP](https://learn.chatgpt.com/docs/customization/overview)
- [Codex 配置文件参考](https://learn.chatgpt.com/docs/config-file/config-reference)

## 版本分组、需求文档与增量开发（1.5.0）

- 配置窗口在“分组名称”上方使用“需求文档路径(必填)”。先从飞书等平台导出 PDF、Word、Markdown 或 TXT，点击输入框（含最右侧箭头）选择本机文件；沿用项目默认值、任务隔离、同窗校验及确认后继续规则。取消、预览、校验失败均不保存。设计图链接仍仅支持蓝湖。
- 页面图片名称非空，只实现准确版本分组下的这一个页面；允许在其他已有页面做必要的按钮入口、路由、参数和返回衔接，不重绘其他页面。页面名称为空，处理整个指定分组及其子分组，不扩大到整个项目。
- 蓝湖分组数据来自网页实际使用的 `/api/project/project_sectors`，将 sectors 的 id、parent_id、images 与画板关联。按分组标识筛选并保留父级路径，避免不同版本同名画板混淆；不完整或歧义数据停止猜测。
- 首次读取固化分组及页面版本。后续变更返回当前清单、原清单和变化标识；需说明变化并获得用户授权后才更新范围，新增页面不会静默混入当前任务。
- 先读取需求文档、实际源码和导航链路，按页列出“已完成并跳过、部分完成、待实现、状态/说明稿、阻塞”。已完成部分保留；部分完成页只补缺失内容；不能仅凭文件存在或旧进度认定完成。跨页必要衔接单独列明。
- 本机任务保存逐页状态、实际源码相对路径、SHA-256 与核验说明。恢复时重新核对文件和需求；完成记录不会替代源码审查，已有完成记录的页面默认阻止重复导出。进度通过 `scripts/design_session.py progress` 管理，详情见 `skills/design/references/version-scope.md`。
- 需求文档只在窗口正式确认后读取，文档权限与内容缺失不能被格式校验代替；旧任务仅有网页链接或文件失效时需要在同一窗口重新选择本地文件。Android 的实现、导航和业务完成度仍由 Codex 按需求核实，工具不会凭文件名自动判断。