# 蓝湖设计转 Android

本工具通过 Codex 读取蓝湖设计稿的标注和真实切图，在已有 Android 项目中实现 XML 页面及必要的 Kotlin/Java 代码。默认完成开发即结束，只有用户明确要求时才执行构建、测试、Lint 或设备截图验证。

- 唯一技能入口：`$design`，当前只支持蓝湖。
- 支持多个蓝湖账号，账号与 Android 项目独立选择。
- 支持登记多个 Android 项目，每项任务独立选择。
- 凭据和个人配置只保存在本机，不进入 Git。
- 浏览器链接优先使用 Codex 内置浏览器。只有内置浏览器不可用、无法完成必要操作或用户明确指定时，才说明原因并使用外置浏览器。蓝湖数据读取与切图导出仍通过桥接服务完成。

## 已支持的能力

| 能力 | 状态 | 说明 |
|---|---|---|
| `$design` 技能 | 已实现 | 环境管理和设计开发的唯一入口 |
| 本机任务管理 | 已实现 | 隔离任务中的账号、项目、输入和进度，不修改永久默认值 |
| 蓝湖 MCP 桥接服务 | 已实现 | 本机 `lanhu_design` 服务；配置由工具自带的 macOS 窗口收集，确认后自动继续。MCP 与旧版 WebCodex 传输均检查已确认任务；旧版表单接口仅用于兼容 |
| 多蓝湖账号 | 已实现 | 每个账号独立保存 Cookie，每次远程调用明确传入 `account_id` |
| Android 项目登记 | 已实现 | 支持登记、列出、切换默认项目、移除项目和精确路径授权 |
| Android 页面开发 | 由技能协调 | 在选定项目中实现页面，不宣称存在独立的 XML 自动生成引擎 |
| WebP 转换 | 已实现 | 成功后删除中间 PNG，仅保留 WebP；失败则保留标准 PNG |
| 其他设计平台 | 暂不支持 | 当前不维护其他平台的适配器 |

## 整体架构

```text
Codex
└── $design
    ├── 环境管理
    │   ├── 诊断、安装、更新技能与 MCP
    │   └── 管理账号与项目登记
    └── 设计开发
        ├── 创建或恢复任务
        ├── 选择本任务的账号与 Android 项目
        ├── 打开原生配置窗口，等待有效确认
        ├── 蓝湖桥接服务（providers/lanhu/bridge.py）
        ├── 读取标注，导出真实素材
        └── 实现 Android 页面并交付
```

蓝湖认证和接口调用只在桥接服务内处理。Android 实现只消费设计数据，不接触蓝湖凭据。职责边界见[架构说明](docs/ARCHITECTURE.md)和[适配层说明](providers/README.md)。

## 环境要求

- macOS。
- Python 3.9 或更高版本。3.9/3.10 使用 tomli（也可使用 pip 自带的版本）读取和更新 Codex 配置。
- Apple 命令行开发工具，包含编译原生配置窗口所需的 Swift 和 AppKit。
- Codex 桌面端、命令行或 IDE 集成环境。
- 本机已有 Android 项目，并获得用户对目标项目的修改授权。
- 使用者自己的蓝湖账号，能够访问目标设计和切图。
- Pillow 11.2.1，用于标准 PNG 导出与可选的 WebP 转换。安装程序会检查并按计划安装到 MCP 使用的 Python 环境。

本工具使用蓝湖的非官方接口，不是蓝湖官方 SDK。平台接口变化可能影响兼容性；工具不会绕过蓝湖账号角色、席位或导出权限。

## 首次安装

README 是首次安装入口。请先将仓库克隆到本机，再把此文件的绝对路径交给 Codex。只上传 README 文件不能让 Codex 访问旁边的安装脚本。

### 1. 获取源码

```bash
mkdir -p "$HOME/Tools"
cd "$HOME/Tools"
git clone https://github.com/itdgq/design-to-android.git
cd design-to-android
```

本仓库公开，无需登录 GitHub 即可克隆。如果使用私有副本，请在本机完成 GitHub 认证，不把个人访问令牌写进地址或脚本。

### 2. 让 Codex 完成安装

将下面的指令发给 Codex，并把示例路径替换成实际绝对路径：

```text
请完整读取 /你的绝对路径/design-to-android/README.md 和 docs/CODEX_SETUP_AND_USAGE.md，完成蓝湖设计转 Android 工具的首次安装。缺少 Android 项目路径或必要信息时再问我。先查看并展示安装计划，在首次修改 Codex 配置、安装依赖、写入账号凭据或更新 MCP 项目授权前取得确认；由你运行仓库脚本，不要让我手动输入 Python 命令。Cookie 和 Token 不发送到聊天。不要执行 Git 初始化、提交、推送、分支或远端操作。
```

Codex 应按以下步骤安装：

1. 检查 macOS、Python、Pillow/WebP 和已有 Codex 环境。
2. 读取[完整使用手册](docs/CODEX_SETUP_AND_USAGE.md)，预览安装计划，说明本次涉及的本机路径。
3. 仅询问缺失的项目根目录和账号名称；Cookie 由本机窗口或剪贴板处理，不在聊天中收集。
4. 用户确认首次安装计划后，从仓库根目录运行 `scripts/install_codex.py`，按已提供信息登记项目。
5. 检查 `~/.agents/skills/design` 是否链接到本地仓库的 `skills/design/`，并检查精确的 `lanhu_design` MCP 条目，保留其他技能、服务、环境变量和凭据。
6. 确认当前对话能发现技能和 MCP 工具。默认不运行测试；需要深度诊断时，由用户明确提出。
7. 日常 `$design` 使用工具自带的 macOS 配置窗口。点击“确认开始”完成输入与执行确认，不再要求第二条聊天确认。窗口不可用时停止，不通过更改全局权限强制启动。

安装器管理本工具的单一技能与 MCP 条目，并检查 Pillow 11.2.1/WebP 支持。项目目录授权以本次明确指定的目录为准，更新时保留现有允许列表。没有项目登记文件且未指定新项目时，可以迁移已确认的旧版默认项目。依赖安装、授权范围变化、数据迁移或无关配置变更必须先说明并取得相应授权。

从旧版复制式安装升级时，更新源码后运行一次新版安装器，将旧版技能目录迁移为链接。之后在同一个本地仓库拉取更新，下次调用 `$design` 即可读取新版技能和规则。仓库搬迁时按[使用手册](docs/CODEX_SETUP_AND_USAGE.md#71-开发者更新)重新安装链接。

### 3. 登记 Android 项目

日常打开「从蓝湖设计稿开始」窗口后，在现有的「Android 项目」可编辑下拉框中选择已有项目，或直接输入新项目名称并填写已经存在的 Android 项目绝对根目录。点击「确认开始」后，工具在其他字段校验通过时自动登记新项目、追加 MCP 精确目录授权并保存项目独立配置；下次打开可从同一下拉框选择，无需新增按钮或单独执行登记命令。预览、取消、输入错误不会新增项目，已有项目和永久默认选择保持不变。仍可使用项目管理脚本列出、切换默认值或移除项目。

下拉列表中每条已保存记录的右侧有「×」，点击后确认即可删除该项目的登记、历史表单配置及独占的 MCP 目录授权；如果删的是默认项目，工具会选择另一个已登记项目作为默认值。此操作不删除 Android 工程、切图或其他项目的数据。


以下是高级手动操作示例：

```bash
# 列出项目
python3 -B scripts/manage_projects.py list

# 添加项目并设为默认
python3 -B scripts/manage_projects.py add \
  --id android_a \
  --root "$HOME/Android/project-a" \
  --default

# 添加另一个项目
python3 -B scripts/manage_projects.py add \
  --id android_b \
  --root "$HOME/Android/project-b"

# 切换默认项目
python3 -B scripts/manage_projects.py set-default --id android_b

# 移除登记并撤销对应的 MCP 路径授权
python3 -B scripts/manage_projects.py remove --id android_a
```

移除登记不会删除 Android 目录。项目登记和 MCP 写入授权是两项独立检查，管理器会同时更新。图片输出目录输入为相对项目根目录的后缀，例如 `/app/src/main/res/drawable-xxhdpi`，实际路径为：

```text
<Android 项目根目录>/app/src/main/res/drawable-xxhdpi
```

### 4. 配置自己的蓝湖账号

每位使用者使用自己的蓝湖账号。日常直接让 `$design` 添加、列出、切换或移除账号。也可在首次配置窗口的隐藏输入框中填写 Cookie；已有凭据时留空即可复用。

高级手动导入方式：先在浏览器登录自己的蓝湖账号，将请求中的 Cookie 复制到本机剪贴板，再运行：

```bash
python3 -B scripts/import_cookie.py \
  --account-id work \
  --label "工作账号" \
  --clipboard

# 列出账号
python3 -B scripts/import_cookie.py --list-accounts

# 添加第二个账号
python3 -B scripts/import_cookie.py \
  --account-id client_a \
  --label "客户 A" \
  --clipboard

# 切换默认账号
python3 -B scripts/import_cookie.py --set-default-account client_a

# 移除账号；不能直接移除当前默认账号
python3 -B scripts/import_cookie.py --remove-account work
```

导入器通过本机 `pbpaste` 读取剪贴板，只保存必要会话字段，设置严格文件权限，不回显 Cookie。每次远程调用使用本任务选定的 `account_id`，不会切换进程全局账号，避免并发串号。

旧版 `~/.lanhu/cookie` 和 `LANHU_COOKIE_FILE` 继续作为 `legacy-default` 兼容读取；新账号使用独立目录，不覆盖旧凭据。

### 5. 启用并开始使用

安装后先确认当前对话能否发现 `$design` 和 `lanhu_design` 工具。如果已经可用，直接在当前对话输入 `$design`；只有配置确实尚未被主机重新加载时，才需要重启 Codex 或新开对话。

窗口会恢复本任务或项目已保存的配置。填写项目、根目录、图片输出后缀、蓝湖链接、本地需求文档文件（PDF、Word、Markdown 或 TXT）和分组名称。点击文档路径输入框（含最右侧箭头）打开本机文件选择窗口；页面名称留空表示整个指定分组，填写则仅开发对应页面。

点击“确认开始”后自动继续。取消、关闭、超时或校验失败不会触发远程读取、Android 源码检查或切图导出。

## 更新工具

1. 使用者按自己的 Git 流程更新本机源码，例如在仓库中执行 `git pull`；`$design` 本身不代为拉取、提交或推送。
2. 源码更新完成后，在 Codex 输入 `$design`。
3. 技能从 `lanhu_design` MCP 配置的 `cwd` 找到源码，先预览安装计划。
4. 如果只更新本工具管理的单一技能和精确 MCP 条目，直接同步；涉及依赖、项目授权、数据迁移或无关配置时，先说明并取得相应授权。
5. 正常更新保留本机账号、Cookie、项目登记、任务和其他 Codex 配置。默认不运行测试；需要时由用户明确要求。

## 默认开发约定

所有项目执行同一份[设计转码专用 AGENTS.md](skills/design/AGENTS.md)。新建/恢复任务、切换 Android 项目时重新读取；目标项目只补充自己的业务命名与实现约定。新 XML 按实际生效的 Android Studio XML Code Style/Arrangement 格式化和重排属性，小数 dp 缺少同值资源时按统一规则向下复用或取整，缺少整数 dp 资源时按数值升序补入对应模块 `values/dimens.xml`，图片结合业务和当前项目命名后才导出，不使用 `lanhu_` 占位资源名。颜色、字符串、背景资源、常用 View、布局层级、屏幕适配、滚动和动态状态遵守专用规则第 4 节，交付前按第 7 节自行静态核对。

- 默认有切图导出权限，直接执行导出；只有实际被蓝湖拒绝时才提示缺少权限，不增加权限询问。
- XML 文字只分加粗和普通；字号用 dp，优先复用 `@dimen/dp_xx`；不设置 `lineHeight`、`fontFamily`、额外行距或字距。
- ImageView 高度按设计标注；背景图宽度用 `match_parent`，非背景图宽度按标注。
- 完成开发后记录进度并结束。默认不运行构建、Lint、测试、安装、真机、模拟器或截图比较；只有用户明确要求时才执行。
- 复用目标 Android 项目的基类、图片加载、导航、存储和尺寸约定；已有适用通用顶部导航栏时必须直接复用，禁止重复实现标题、返回控件及对应逻辑，专属业务入口仅做局部适配（见专用规则第 4.9 节）。不引入无关重构。

## 版本分组与增量开发

一个蓝湖分组对应一个版本。页面名称非空时，只开发该页面并补必要的入口和返回衔接；留空时，处理已核实的整个分组及子分组，不扩大到整个项目。

先读取需求文档并核对真实源码。已经满足需求的页面跳过；部分完成的页面只补缺失部分。首次读取固化设计范围和源版本，后续变化需说明并获得更新范围的授权。

进度保存在本机，不提交到仓库。详细流程见[版本、需求文档与增量开发](skills/design/references/version-scope.md)。

## 统一取图标准

所有项目使用 Android 375 × 812 dp 参考视口，先生成 PNG、xxhdpi（3 倍）素材，不压缩、不减色；校验实际格式和尺寸后，再按窗口确认的质量转换为 WebP。

源标注保留原始值，并提供明确的 `android_dp` 换算结果，只换算一次。长页面保留内容高度，不强行缩放到 812 dp。WebP 质量 100 表示最高质量的有损转换，不是无损。

具体来源、尺寸换算和失败处理见[统一 Android 标注与切图标准](skills/design/references/android-export.md)。

## 测试与自检

仅在用户明确要求深度诊断或测试时执行：

```bash
python3 -B -m unittest discover -s tests -v
python3 -B providers/lanhu/bridge.py --self-test
```

单元测试使用临时目录和虚构凭据，不访问蓝湖或修改 Android 项目。

## 本机数据与凭据边界

以下内容只保存在各使用者电脑上，不上传 GitHub：

| 本机路径 | 用途 |
|---|---|
| `~/.design-to-android/providers/lanhu/accounts.json` | 账号标识与显示名称，不保存 Cookie |
| `~/.design-to-android/providers/lanhu/accounts/<id>/cookie` | 各账号 Cookie |
| `~/.design-to-android/projects/projects.json` | Android 项目别名、根目录与默认选择 |
| `~/.design-to-android/form-defaults.json` | 成功确认的表单输入，不含凭据 |
| `~/.design-to-android/exports/` | 按任务、画板和批次保存的切图清单，导出结果返回本机绝对路径 |
| `~/.design-to-android/sessions/` | 各独立任务的非秘密状态 |
| `~/.codex/config.toml` | 本机 Codex MCP 配置与允许路径 |
| `~/.agents/skills/design` | 指向本地仓库 `skills/design/` 的技能目录链接 |
| `~/.lanhu/cookie` | 旧版 Cookie 兼容位置 |

账号目录和 Cookie 文件使用严格权限。仓库仅包含通用源码、测试、安装程序、技能和公开文档。Cookie、Token、密码、个人路径和认证配置不得写入聊天、文档、规则、问题讨论或日志。

`.gitignore` 已排除本机配置目录、Cookie 文件、Python 缓存、备份和导出清单；上传前仍须检查实际提交内容。

## 仓库目录

| 路径 | 内容 |
|---|---|
| `design_config.py` | 本机账号、项目和配置管理 |
| `providers/lanhu/bridge.py` | 蓝湖 MCP 桥接服务 |
| `scripts/DesignForm.swift` | macOS 原生配置窗口 |
| `scripts/design_form.py` | 窗口启动与确认处理 |
| `scripts/design_session.py` | 任务与页面进度管理 |
| `scripts/import_cookie.py` | 本机蓝湖凭据导入 |
| `scripts/install_codex.py` | 技能和 MCP 安装程序 |
| `scripts/manage_projects.py` | Android 项目登记与授权 |
| `skills/design/` | `$design` 技能及规则 |
| `docs/` | 架构与完整使用说明 |
| `tests/` | 本机单元测试 |

本仓库公开供下载和拉取，仅维护者具有仓库写权限。同事克隆后按本文安装，分别配置自己的蓝湖账号和 Android 项目。
