# Design to Android

Design to Android turns Lanhu design boards into native Android pages. The workflow reads Lanhu design data and real assets, implements XML and necessary Kotlin/Java in an existing Android project, and stops after implementation. Builds, tests, Lint and device/screenshot verification run only when explicitly requested.

- One Codex Skill entry: $design; Lanhu is the only supported design platform.
- Multiple Lanhu accounts, selected independently from Android projects.
- Multiple registered Android projects, selected independently for each task.
- Local credentials and personal configuration never enter Git.
- 所有需要浏览器访问的链接使用外置浏览器：优先读取已打开的对应标签页并复用当前浏览器登录状态，没有可用外置浏览器时拉起系统默认浏览器；不使用 Codex 内置浏览器。蓝湖数据与切图仍通过 Bridge 读取。

## Current support

| Capability | Status | Notes |
|---|---|---|
| Codex Skill $design | Implemented | The only Skill entry; coordinates environment management and Lanhu design development |
| Local task-session manager | Implemented | Isolates task-level account/project/input/progress state without changing persistent defaults |
| Lanhu MCP Bridge | Implemented | Local lanhu_design server for design data and asset export; `$design` uses a tool-owned macOS input window and blocking structured confirmation. Both MCP and legacy WebCodex transports enforce the active confirmed task session. The legacy native-form endpoint is retained only for compatibility. |
| Multiple Lanhu accounts | Implemented | Per-account Cookie files; explicit account_id on every remote tool call |
| Android project registry | Implemented | Register, list, select default, remove and authorize multiple roots |
| Android implementation workflow | Skill-coordinated | Codex implements in the selected project; no standalone XML-generation engine is claimed |
| WebP conversion | Implemented | On success the original file is deleted and only WebP remains; on failure the original is retained |
| Other design platforms | Unsupported | The current product scope is Lanhu-only; no other platform adapter is maintained. |

## Architecture
~~~~text
Codex
└── $design
    ├── Environment management
    │   ├── Diagnose / install / update Skill and MCP
    │   └── Manage account and project registrations
    └── Design development
        ├── Create or resume task session
        ├── Select task-level account and Android project
        ├── Open tool-owned macOS form, validate and continue after confirmation
        ├── Lanhu MCP (providers/lanhu/bridge.py)
        ├── Read design data and export real assets
        └── Android implementation and delivery
~~~~
Lanhu authentication and source APIs stay inside the Lanhu Bridge. The Android implementation consumes Lanhu design data and never handles credentials.

See docs/ARCHITECTURE.md and providers/README.md for the Lanhu Bridge responsibilities and security boundaries.

## Environment requirements

- macOS.
- Python 3.9 or newer.
- Apple Command Line Tools with Swift/AppKit for the tool-owned configuration window.
- Codex desktop, CLI or IDE integration.
- A local Android project and the user's permission to modify it.
- For Lanhu: the developer's own Lanhu account with access to the target project and exportable slices.
- Pillow 11.2.1 for standardized Android PNG export and optional WebP conversion. The installer checks and installs it in the Python environment used by the MCP server.

The Lanhu adapter uses unofficial Lanhu API endpoints, not an official Lanhu SDK. Lanhu API changes may affect compatibility. The adapter never bypasses account roles, seats or export permissions.

## First-time setup

README is the first-install entry point. Prefer giving Codex the absolute path to this file while the cloned repository is accessible in the current Codex environment. Do not upload the README as a substitute for opening the repository: an uploaded copy can be read, but it does not grant access to the adjacent scripts.

Send Codex an instruction like this (replace the path with the real local path):

> Please read `/absolute/path/to/design-to-android/README.md` and `docs/CODEX_SETUP_AND_USAGE.md` completely, then carry out the first-time Design to Android installation. You may ask me for missing Android project paths or other required information. Inspect the plan first and ask before the first changes to Codex configuration, dependency installation, account credentials or MCP project authorization. Run the repository scripts yourself; do not ask me to type Python commands. Never ask me to paste Cookie or Token values into chat. Do not run any Git initialization, commit, push or branch/remote operation.

If the user uploads README instead, Codex can read it and prepare the steps, but must ask the user to open or provide the absolute path to the cloned repository before executing scripts. The repository root must be accessible to Codex.

### 1. Get the source

~~~~bash
mkdir -p "$HOME/Tools"
cd "$HOME/Tools"
git clone https://github.com/itdgq/design-to-android.git
cd design-to-android
~~~~

Use the actual repository clone URL and folder. For a private repository, complete GitHub authentication locally; never put a Personal Access Token in a URL or script.

### 2. Install the Skill and Lanhu MCP

Normally, do not run Python commands manually. Ask Codex to execute the installer from the accessible repository after reading this README and the setup guide. Codex should:

1. Check macOS, Python, Pillow/WebP and the existing Codex environment.
2. Inspect the installer's dry-run plan and show the exact managed local paths it will change.
3. Ask for any missing Android project roots and account labels. Never ask for Cookie values in chat; the Cookie importer must read the local clipboard.
4. After the user approves first-time setup, run `scripts/install_codex.py` itself, passing registered project roots when the user supplied them.
5. Verify the installed `~/.agents/skills/design` files and the exact `lanhu_design` MCP entry while preserving unrelated Skills, MCP servers, environment variables and credentials.
6. Verify the Bridge self-test and unit tests, then check that the current Codex conversation can discover the local `lanhu_design` tools for account/project listing, authentication, design inspection, annotations, assets and export. The legacy `design_collect_task_inputs` endpoint may remain in the tool list, but the normal `$design` workflow must not call it.
7. The normal `$design` workflow opens the tool-owned macOS window through `scripts/design_form.py`, which waits for structured input. Confirmation validates locally and atomically confirms the task; no second chat message is required. It supports manual registered/allowlisted project roots, an editable project chooser that fills project-specific saved settings, an independent project-relative image suffix, an optional page name (blank means the verified group), and remembered successful inputs. No remote reads, Android inspection or export occurs before confirmation. Do not modify global approval settings or Codex configuration to force a window to run.
The installer installs/updates the single `$design` Skill, registers the local `lanhu_design` MCP, checks Pillow 11.2.1/WebP support, migrates a valid legacy default project when possible, and merges registered project roots into the managed MCP allowlist. If a proposed change would install/upgrade packages, alter authorization roots or affect unrelated configuration, explain and obtain approval first.

The normal `$design` workflow opens the tool-owned macOS window through `scripts/design_form.py`, which waits for structured input. Confirmation validates locally and atomically confirms the task; no second chat message is required. It supports manual registered/allowlisted project roots, an editable project chooser that fills project-specific saved settings, an independent project-relative image suffix, an optional page name (blank means the verified group), and remembered successful inputs. No remote reads, Android inspection or export occurs before confirmation. The window uses local registries, never reads existing Cookie contents, and offers an optional masked field to update only the selected account. Entered credentials stay on the machine and never enter task/default files or returned output.

### 3. Register Android projects


Normal workflow: ask `$design` to register, list, switch or remove an Android project. Codex runs the project manager and asks for the absolute project root and alias only when needed. The commands below are advanced manual alternatives.

List registered projects:

~~~~bash
python3 scripts/manage_projects.py list
~~~~

Add a project:

~~~~bash
python3 scripts/manage_projects.py add \
  --id hemachangting \
  --root "$HOME/Android/hemachangting" \
  --default
~~~~

Add another project:

~~~~bash
python3 scripts/manage_projects.py add \
  --id haimachangting \
  --root "$HOME/Android/haimachangting"
~~~~

Switch the default:

~~~~bash
python3 scripts/manage_projects.py set-default --id haimachangting
~~~~

Remove a registration and revoke its MCP path authorization:

~~~~bash
python3 scripts/manage_projects.py remove --id haimachangting
~~~~

Removing a registration never deletes the Android directory. Project aliases are local identifiers; each project root must be an existing absolute path. The image input is a suffix such as `/app/src/main/res/drawable-xxhdpi`; the actual destination is resolved safely beneath the selected root:

~~~~text
<Android project root>/app/src/main/res/drawable-xxhdpi
~~~~

Registration and MCP authorization are separate checks. The project manager updates both together.

### 4. Import a personal Lanhu account

Normal workflow: ask `$design` to add, list, switch or remove a Lanhu account. Codex can invoke the local account manager; for a new Cookie, it asks you to sign in and copy the request Cookie to the local clipboard, then runs the importer locally. Never paste credentials into chat. The commands below are advanced manual alternatives.

Each developer signs in to Lanhu using their own account, then imports the request Cookie locally:

~~~~bash
python3 scripts/import_cookie.py \
  --account-id work \
  --label "工作账号" \
  --clipboard
~~~~

The importer reads the macOS clipboard locally with pbpaste, extracts only the required session fields, and writes the account-specific file with restrictive permissions. It never displays the Cookie value.

List accounts:

~~~~bash
python3 scripts/import_cookie.py --list-accounts
~~~~

Add another account using another ID, then switch the default if desired:

~~~~bash
python3 scripts/import_cookie.py \
  --account-id client_a \
  --label "客户 A" \
  --clipboard

python3 scripts/import_cookie.py --set-default-account client_a
~~~~

Remove an account (the default account must be switched first):

~~~~bash
python3 scripts/import_cookie.py --remove-account work
~~~~

The selected account is passed as account_id on every Lanhu MCP call. A task never changes a process-global account, so concurrent tasks cannot silently switch credentials. The default account is a convenience only.

The previous ~/.lanhu/cookie and LANHU_COOKIE_FILE locations remain readable as a compatibility account named legacy-default. New accounts use the per-account store.

### 5. Verify and enable

After installation, first check whether the current Codex conversation can discover the installed `$design` Skill and the `lanhu_design` MCP tools. If both are available, do not restart: tell the user to enter `$design` in this same conversation. If the MCP configuration or Skill has not been reloaded by the host, explain exactly what is missing and ask the user to restart Codex or open a new conversation only when necessary.

After invoking `$design`, the Skill restores or creates an isolated task session, reuses valid task-level account/project selections, opens the configuration window with saved inputs and waits for its confirmation button. Explicitly switching the project does not change the selected Lanhu account, and vice versa.

## Updating

1. The developer updates the source checkout themselves using their normal Git workflow. The Skill never runs `git status`, `git pull`, branch, commit or push commands.
2. After the source update has completed, enter `$design` in Codex.
3. The Skill resolves the tool root from the configured `lanhu_design` MCP `cwd`, runs the installer dry-run, and synchronizes only the managed `$design` Skill and `lanhu_design` MCP entry when the plan is limited to those owned components.
4. If the plan requires package installation, project allowlist changes, data migration or any unrelated configuration change, Codex shows the exact plan and asks before proceeding.
5. Codex validates the Bridge self-test and unit tests, then reports whether the current conversation can use the updated Skill/MCP or needs a reload.

Normal updates preserve local Cookie files, account labels, project registrations, task sessions and unrelated Codex settings. No account needs to be re-imported unless its Lanhu authentication has expired.

To add an Android project or Lanhu account, ask `$design` in natural language. Codex runs the existing project/account management scripts and asks only for the missing path, label or local clipboard action. The Python commands shown later in this README are advanced manual alternatives, not the normal team workflow.

## Tests and self-check

~~~~bash
python3 -B -m unittest discover -s tests -v
python3 -B providers/lanhu/bridge.py --self-test
~~~~

Unit tests use temporary directories and fake credentials. They do not access Lanhu or modify Android projects.

## Local-only data and credential safety

These locations are per-user local data and must never be committed:

| Local path | Purpose |
|---|---|
| ~/.design-to-android/providers/lanhu/accounts.json | Lanhu account IDs and display labels; no Cookie values |
| ~/.design-to-android/providers/lanhu/accounts/<id>/cookie | Each Lanhu account's Cookie credentials |
| ~/.design-to-android/projects/projects.json | Android project aliases, roots and default selection |
| ~/.design-to-android/form-defaults.json | Last successfully confirmed form inputs, without credentials |
| ~/.design-to-android/sessions/ | Non-secret task-session state, one file per independent design task |
| ~/.codex/config.toml | Local Codex MCP configuration and allowlist |
| ~/.agents/skills/design | Installed copy of the single $design Skill |
| ~/.lanhu/cookie | Legacy Cookie location, retained for compatibility |

Account directories and Cookie files use restrictive permissions. The repository contains only public source, tests, Skill rules, installation scripts and documentation. Never paste credentials into ChatGPT/Codex, README, AGENTS, issue trackers or logs.

The repository .gitignore excludes local config directories, Cookie files, Python caches, backups and generated asset manifests. Review it before initializing a Git repository.

## Repository layout

~~~~text
design-to-android/
├── design_config.py
├── providers/
│   ├── __init__.py
│   ├── README.md
│   └── lanhu/
│       ├── __init__.py
│       ├── README.md
│       └── bridge.py
├── scripts/
│   ├── DesignForm.swift
│   ├── design_form.py
│   ├── design_session.py
│   ├── import_cookie.py
│   ├── install_codex.py
│   └── manage_projects.py
├── skills/
│   └── design/
│       ├── SKILL.md
│       ├── AGENTS.md
│       └── platforms/
│           └── lanhu/AGENTS.md
├── docs/
│   ├── ARCHITECTURE.md
│   └── CODEX_SETUP_AND_USAGE.md
├── tests/
│   ├── test_design_config.py
│   ├── test_design_session.py
│   ├── test_import_cookie.py
│   ├── test_install_codex.py
│   ├── test_lanhu_bridge.py
│   └── test_manage_projects.py
├── .gitignore
└── README.md
~~~~

## 版本分组、需求文档与增量开发（1.5.0）

配置窗口新增必填“需求文档地址”，位于“分组名称”上方，沿用按项目记忆和任务隔离。页面名称非空时只开发该页并补必要导航；留空时按真实版本分组增量开发，核对实际源码后跳过已完成部分。

蓝湖分组归属、范围版本固化、逐页进度与验证方式见 [使用手册](docs/CODEX_SETUP_AND_USAGE.md#版本分组需求文档与增量开发150)；开发工作流见 [版本、需求文档与增量开发](skills/design/references/version-scope.md)。

## 所有项目统一取图配置（1.5.1）

固定采用 Android 375 × 812 dp 参考视口、PNG、xxhdpi（3倍）、PNG不压缩；先校验PNG格式与实际像素尺寸，再进行可选WebP转换。标注保留源值并提供明确的Android dp换算，长页面不强制缩放到812 dp高度。详见 [统一取图标准](skills/design/references/android-export.md)。

## 默认开发约定

- 切图默认直接导出，不询问权限；实际被蓝湖拒绝时才提示缺少权限。
- XML 字号用 dp，文字只分加粗和普通，不设置 lineHeight、fontFamily 等排版属性。
- ImageView 高度按设计标注；背景宽度用 match_parent，非背景宽度按设计标注。
- 完成开发即结束，默认不运行构建、Lint、测试、安装或设备截图验证；只有用户明确要求时才执行。

仓库公开供下载和拉取，仅维护者有仓库写权限；每位使用者的蓝湖凭据和 Android 项目配置保存在自己的电脑。
