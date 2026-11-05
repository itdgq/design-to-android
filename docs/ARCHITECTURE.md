# Design to Android — Lanhu-only architecture

## 1. Product scope and current support

Design to Android currently supports Lanhu only. It has one Codex Skill entry, $design, and one local MCP server, lanhu_design. Other design-platform URLs are unsupported and must stop before remote design access or Android-project inspection.

| Component | Current status |
|---|---|
| $design Skill | Implemented; the only supported Skill entry for environment management and design development |
| Lanhu MCP Bridge | Remote design tools with confirmed-session gates; intake uses the tool-owned macOS window |
| Multiple Lanhu accounts | Implemented; account_id is selected per tool call |
| Android project registry | Implemented; aliases, roots, default selection and MCP allowlist |
| Local task-session manager | Implemented; task-level account/project/input/progress isolation under ~/.design-to-android/sessions |
| Android implementation workflow | Coordinated by the Skill; not extracted as a standalone executable engine |
| WebP conversion | Implemented; successful conversion replaces the original, failed conversion retains it |
| Other design platforms | Unsupported; outside the current Lanhu-only product scope |

Do not maintain a provider registry, cross-platform normalized schema, or planned adapter for an unsupported design platform. The Skill and Bridge must reject non-Lanhu URLs before reading remote design data.

## 2. Architecture

~~~~text
Codex
└── $design
    ├── Environment management
    │   ├── Diagnose / install / update the managed Skill and MCP
    │   ├── Manage Lanhu accounts and Android project registrations
    │   └── Inspect task-session state
    └── Design development
        ├── Create or resume an isolated task session
        ├── Select task-level Lanhu account and Android project
        ├── Validate Lanhu URL and confirm task inputs including required requirements URL
        ├── Lanhu MCP (providers/lanhu/bridge.py)
        ├── Read Lanhu design data and export real assets
        └── Android implementation and validation
~~~~

### 2.1 Skill orchestration

The $design Skill is responsible for:

- validating that the supplied design URL belongs to Lanhu;
- refusing other design platforms clearly before remote access or project inspection;
- reading the shared Lanhu rules and the complete Lanhu platform rules;
- listing local Lanhu accounts and selecting one account for the task;
- listing registered Android projects and selecting one project ID;
- checking the Lanhu MCP connection and authentication state;
- opening the tool-owned macOS form, waiting for structured submission and continuing after local validation and atomic task confirmation;
- creating/resuming an isolated task session and restoring its account/project/input/progress selections;
- coordinating design-data reads, selected asset export and Android implementation; builds and visual verification require an explicit user request.

The Skill is workflow orchestration, not a credential store or platform API implementation.

### 2.2 Lanhu Bridge boundary

The Lanhu adapter lives at providers/lanhu/bridge.py and is registered as the local Codex MCP server lanhu_design.

It owns:

- local project selection and output-path validation. The legacy native MCP Elicitation endpoint remains for backward compatibility with older Skill revisions, but the current `$design` workflow must not call it; the blocking tool-owned window is launched by the Skill. Before any remote Lanhu call, the Bridge independently verifies the active confirmed task-session ID and matching account/design URL/project across both MCP and legacy WebCodex transports;
- local account discovery and authentication;
- Lanhu API transport and project permissions;
- source project, board and page discovery;
- paginated annotations and layer hierarchy;
- exportable asset discovery and stable layer-to-asset matching;
- asset download and WebP conversion.

The Bridge exports assets only beneath a registered Android project root that is also present in LANHU_ALLOWED_PROJECT_ROOTS. It does not implement Android layouts or write Android source code.

### 2.3 Lanhu design data

The Bridge fetches design JSON through the Lanhu project-image API. The response may contain a flat info layer list or a nested artboard tree. Both are parsed as Lanhu response formats; the artboard parser is not a separate design-platform adapter.

The Bridge preserves the source layer IDs, parent relationships, layer paths, bounds, typography, fills, borders, radii, shadows, export metadata and other fields it exposes. Source pixel values remain source design pixels; the scale_hint is heuristic and must not be treated as authoritative dp.

No cross-provider normalized design contract is maintained while Lanhu is the only supported source. Do not discard useful Lanhu-native fields merely to force them into a generic schema.

### 2.4 Android implementation boundary

The Android implementation workflow consumes:

- Lanhu design data and its source units/provenance;
- the actual selected Android repository and its applicable AGENTS/development guide;
- the selected registered project ID and its derived resource destination;
- successfully exported assets.

It produces only the requested XML, necessary Kotlin/Java, dimensions, drawables and resource references. It reuses the target project's base classes, ViewBinding, image loader, navigation, dimension helpers and existing architecture. It does not contain Lanhu authentication or HTTP calls.

Do not create a fake android_design_engine package merely to match this document. Extract reusable code only when implementation demonstrates a stable need.

## 3. Lanhu MCP tools

The local lanhu_design server exposes:

1. design_collect_task_inputs — legacy native Codex MCP Elicitation endpoint retained for older Skill revisions. The current `$design` workflow does not call it; the Skill instead runs scripts/design_form.py and continues on a validated confirmation result.
2. lanhu_list_accounts — list local account IDs, labels, default selection and credential-file presence without exposing Cookie values.
3. design_list_android_projects — list local registered Android project IDs, roots and default selection.
4. lanhu_auth_status — verify the selected account and list accessible team information without returning credentials.
5. lanhu_inspect_url — parse a Lanhu URL and list project boards, including a selected board when the URL contains an image ID.
6. lanhu_get_screens — resolve verified version-group hierarchy, filter the optional exact board, pin scope and source versions, and return progress without silently expanding scope.
7. lanhu_get_annotations — read paginated layer coordinates, dimensions, hierarchy, typography, colors, radii, borders and shadows.
8. lanhu_get_assets — list exportable source slices and stable layer-to-asset references.
9. lanhu_export_assets — export selected assets beneath a registered and authorized Android project root.
Every remote Lanhu read/export tool requires the current task_session_id and selected account_id. The Bridge verifies that the session is active and in inputs_confirmed or a later stage, then checks the account and design URL; export additionally checks the selected project (or the current WebCodex project root for the legacy transport). Local registry tools lanhu_list_accounts and design_list_android_projects do not require a task session. The Bridge uses request-scoped account context so concurrent calls do not mutate a process-global active account.

The export tool requires project_id, which resolves through the local project registry. The resolved root must also match LANHU_ALLOWED_PROJECT_ROOTS. A manually typed path or registry entry alone is not sufficient authorization.

For every export, pass the confirmed convert_to_webp boolean and webp_quality integer explicitly. Always produce and validate standard xxhdpi PNG first. If WebP conversion is disabled, retain that PNG. If conversion succeeds, replace it with WebP; if conversion fails, retain the PNG and report the failure. Animated sources are rejected rather than silently flattened.

## 4. Local account and project configuration

All user-specific data lives outside the repository under ~/.design-to-android.

~~~~text
~/.design-to-android/
├── providers/
│   └── lanhu/
│       ├── accounts.json
│       └── accounts/
│           ├── work/
│           │   └── cookie
│           └── client_a/
│               └── cookie
├── projects/
│   └── projects.json
└── sessions/
    ├── <task-session-id>.json
    └── .lock
~~~~

Account metadata stores IDs and labels only. Each Cookie is stored in its own account directory with restrictive permissions. The old ~/.lanhu/cookie and LANHU_COOKIE_FILE locations remain readable as legacy-default for migration compatibility.

The Android project registry stores project aliases, absolute roots and a default project ID. The MCP allowlist separately authorizes exact roots for asset export. Project registration and write authorization are independent checks.

The task-session manager stores one non-secret JSON record per independent design task. It records the selected Lanhu account ID, Android project ID, Lanhu URL, requirements URL, group/board names, frozen source scope, per-page evidence, WebP settings and workflow stage. It does not store Cookie/Token values or a second image output path; the destination is resolved from the task root plus its saved image_output_subpath. Successful form inputs are remembered in form-defaults.json, without credentials. A blank page name explicitly scopes the task to the verified group, not the whole project. Session directories use mode 700 and session/lock files use mode 600. Account and project changes are task-local unless the user explicitly asks to change a persistent default.

Neither account IDs nor project aliases are secrets. Credential values, personal paths, account metadata and project registry files must never be committed.

## 5. Security and permissions

- Each developer authenticates to Lanhu on their own machine.
- Cookie, access tokens, passwords and personal Codex settings never enter the project.
- Multiple Lanhu accounts are selected per task; never switch a process-global active account during a task.
- Task-level account and Android project selections are isolated per task session; switching one never changes the other or a persistent default.
- A Lanhu account does not imply access to every team or board.
- A registered Android project does not imply permission to write to it; export requires an exact MCP allowlist match.
- Respect Lanhu roles, seats and export permissions. Never bypass access restrictions.
- Never write exported assets outside the selected project root.
- The installer and project manager preserve unrelated Codex MCP entries, environment keys and approval settings.

## 版本范围与增量进度（1.5.0）

Bridge 将 `/api/project/images` 与网页实际使用的 `/api/project/project_sectors` 关联，保留 sectors 的 id、parent_id、images 和分组路径。按已确认任务筛选唯一分组及可选页面；首次读取固化页面标识和源更新时间/版本，后续变化返回当前与原始范围，未经授权不扩大范围。标注、切图读取及导出均检查该范围。

需求文档地址必填，允许任意平台的无凭据 HTTPS 链接，仅在正式确认后由 Codex 读取。旧任务缺少地址时两种传输均阻止远程访问。会话保存逐页状态、源码相对路径、SHA-256 和核验说明，已完成页默认阻止重复导出。

是否已完成以及跨页导航由 Codex 结合需求、真实源码和调用链核实；Bridge 不按文件名自动判断，也不生成 Android 页面。详细决策与恢复方式见 [版本工作流](../skills/design/references/version-scope.md)。

## 统一 Android 导出（1.5.1）

固定的 ANDROID_EXPORT_PROFILE 为 Android 375×812 dp、PNG、xxhdpi、PNG不压缩。Bridge 保留源标注并提供独立 android_dp，按明确的375 dp画板宽度换算。切图先在允许的输出目录内暂存，优先原始 PNG bitmap，其次网页四倍栅格源；按网页3/4比例与Math.round规则渲染3倍PNG，无减色、无PNG压缩，读回核实尺寸后原子发布，已有同名资源不覆盖。可选WebP在此后执行并保留尺寸；失败保留标准PNG。源格式、实际源/目标像素与比例写入导出结果。具体证据和限制见 [统一取图标准](../skills/design/references/android-export.md)。
