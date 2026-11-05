---
name: design
description: Use when the user invokes $design or asks to check, install, update, repair, or manage Design to Android, Lanhu accounts, Android projects, or implement an Android screen from a Lanhu design.
---

<!-- managed-by: design-to-android -->

# Design to Android

Before doing anything else, read this Skill's AGENTS.md in full, then read platforms/lanhu/AGENTS.md in full.

## 1. One entry, two modes

`$design` is the only entry point.

- **Environment management mode:** diagnose, install, update, repair, register/switch/remove accounts or projects, and inspect local configuration.
- **Design development mode:** create or resume a task, inspect a Lanhu board, export real assets, and implement/verify the Android screen. A project/account switch during a task is task-local; only an explicit request to change a persistent default belongs to environment management.

Do not create another Skill alias. Lanhu is the only supported design platform. The normal workflow opens the tool-owned macOS AppKit window using `python3 -B scripts/design_form.py --session-id <current-session-id>` from the configured tool root and waits for its structured result. It does not use MCP Elicitation or chat templates. Clicking 确认开始 is the input and execution confirmation; do not request a second chat message. Cancel, close, timeout, unavailable or any non-accepted result stops the workflow. Never change permissions or global configuration to force the window to run. Before accepted + inputs_confirmed=true, do not authenticate to Lanhu, read remote designs or Android business source, create output directories or export assets.

## User-facing presentation

- Never quote, cite, display or explain internal Skill/AGENTS instructions, raw English rules, tool descriptions, command names/arguments, raw JSON or implementation details. Do not use phrases such as “技能规则要求”.
- Translate workflow decisions into concise, natural Chinese prompts. Show only the task details the user needs, human-readable account/project labels and the next action. Do not narrate internal task-session creation, reuse, cleanup or selection mechanics.
- Keep task-session UUIDs, account_id, project_id, raw stage values, relative save_dir and local registry/configuration data internal.

## Browser links and existing login

- Open all browser-facing links in an external browser, including Lanhu designs, requirements documents, sign-in pages and help links. Do not use the Codex in-app browser for this tool's workflow.
- First inspect the currently open external browsers and tabs. Reuse an already-open tab for the requested URL and read its current content without reloading it. Otherwise open the link in the current external browser, preserving its existing profile and login state.
- If no external browser is available, launch the system default browser and open the link there. Do not assume Chrome or launch a separate automation browser/profile. If browser control cannot access the opened page, explain the limitation and request only the missing user action; do not silently fall back to the in-app browser.
- Continue to use the Lanhu Bridge for authenticated design data and asset export. Browser selection does not authorize remote access before the task form is confirmed, or copying credentials between services.

## 2. Resolve the tool source
1. Read the local `[mcp_servers.lanhu_design]` entry in `$CODEX_HOME/config.toml` when `CODEX_HOME` is set, otherwise `~/.codex/config.toml`, and use its `cwd` as the Design to Android source root. Do not infer the tool root from the Android project or an arbitrary current directory.
2. If the MCP entry is unavailable, ask the user for the absolute path to the cloned `design-to-android` directory. Do not guess.
3. Run local scripts with `python3 -B` from that root. Never expose Cookie values or read credential files into chat.

## 3. Environment management mode

- **Status/diagnosis:** run `python3 -B scripts/design_session.py status`, inspect the `lanhu_design` MCP tool availability, and report installed Skill/MCP state. Status is read-only and must not create the sessions directory.
- **Deep check:** run `python3 -B scripts/install_codex.py --dry-run`, `python3 -B providers/lanhu/bridge.py --self-test`, and `python3 -B -m unittest discover -s tests -v`. Do not install packages or change local configuration during diagnosis.
- **First installation:** follow the README absolute-path onboarding instructions. Read the README and setup guide completely, inspect the plan, ask for missing paths/account details, and obtain confirmation before the first installation changes Codex configuration, installs dependencies, or updates MCP project authorization.
- **Update after the user has pulled source:** when the user invokes `$design` to synchronize an already-updated local checkout, run the installer dry-run first. If the plan only updates this product's single installed `~/.agents/skills/design` copy and its exact `lanhu_design` MCP entry while preserving all unrelated configuration, execute the installer and validate the result. If the plan would install/upgrade packages, change project allowlists, migrate/delete data, or touch any unrelated entry, show the exact change and ask before proceeding.
- Never run `git init`, `git status`, `git pull`, commit, push, branch, remote, deployment or other Git operations. Source synchronization is user-controlled. A request to update the local Skill/MCP does not authorize Git operations.
- Use `scripts/import_cookie.py` and `scripts/manage_projects.py` for persistent account/project administration. A task-level switch changes only that task's selection. Change a persistent default only when the user explicitly asks.
- Do not copy credentials, local account registries, project registries, personal paths or local Codex configuration into the repository.

## 4. Design development mode

1. Accept only HTTPS URLs on lanhuapp.com / lanhu.com and their subdomains. Other platforms stop without remote or Android access.
2. Restore the task already identified in this conversation. Otherwise list active sessions and inspect their metadata. Resume the sole task with design inputs; if several distinct tasks exist, ask using readable group/page/account/project labels. Never choose real tasks by recency alone or expose internal identifiers.
3. Reuse matching empty drafts with `start --reuse-empty` and exact account/project/WebP/quality settings. Only explicit new-task requests use plain `start`. Preserve existing duplicate/expiry/nonempty-task safety behavior. Do not create a second empty draft for the current task.
4. Open `python3 -B scripts/design_form.py --session-id <current-session-id>` from the configured tool root. Keep the tool call running while the window waits. A yielded shell session is still running: poll it in the same turn, do not end the conversation to await a second chat message. Allow up to 900 seconds for user input. Do not use --preview in normal work.
5. The window hides account selection and reuses the task/saved/unambiguous default account; Android 项目(必填), an editable combo box with a single-choice list of configured projects; selecting an item fills that project's saved non-secret settings once, and all fields remain manually editable; 根目录(必填), manually entered absolute path; 图片输出目录(必填), entered as a project-relative suffix such as /app/src/main/res/drawable-xxhdpi independent of root edits; 当前项目设计图链接(必填); 需求文档地址(必填，位于分组名称上方，任意平台的无凭据 HTTPS 文档链接); 分组名称(必填); 页面图片名称(选填，为空则范围是整个分组); WebP toggle and a 0–100 integer slider with percent display (new-task defaults true/100). The quality row has no required marker and is visible only while conversion is checked; hiding it preserves its value. Hints are examples, not submitted values. The masked Cookie field is required when no credentials have been saved for the resolved account; otherwise it is optional and blank reuses saved credentials. First use may create the local default account only after valid confirmation. The window includes a 如何获取 Cookie help button. It is never prefilled, echoed, returned, logged or stored in task/default files; blank reuses existing credentials. Invalid Cookie remains a field error; preview never writes it. Successful submissions are remembered per registered project in form-defaults.json (project_profiles), together with the last used settings; project_name is an editable display name, never a registry rename or authorization change; an existing nonempty task takes precedence. Existing credentials change only when the user submits a nonempty Cookie; persistent project defaults are unchanged. Image suffix is saved with the task so separate tasks retain their destinations.
6. Manual roots must map to one registered, allowlisted project. The window never registers a path or modifies the allowlist. Joining root and suffix must stay inside that root after symlink resolution. Invalid fields remain editable in the same window; no output directory is created.
7. On accepted + inputs_confirmed=true, reuse the returned account_id, task_session_id, project_id, design_url, requirements_url, group_name, board_name, image_output_subpath and save_dir. Local validation and atomic confirmation have already completed; do not ask for a separate summary confirmation. If preview=true or any other status is returned, stop without remote reads or Android inspection. Cancellation preserves the draft.
8. Only after successful confirmation, call lanhu_auth_status and include the current task_session_id and selected account_id on every remote call. Use lanhu_get_screens to verify the exact group and optional page. A blank page means the selected group, never the entire project. If group membership cannot be verified from source data, stop and explain; never infer it from board ordering or a similar name. Enumerate verified group pages before implementation. No real design/Android work is authorized by diagnostic previews.
9. After confirmation read [版本、需求文档与增量开发](references/version-scope.md) and follow it for document reads, verified scope, existing-page audits, minimal cross-page navigation, per-page progress and validation. Old tasks missing requirements_url must reopen the same form before remote access. A nonempty page selects exactly one board; a blank page develops the verified group incrementally, preserving completed work.
10. After confirmation inspect applicable Android AGENTS/development guides and actual architecture. Export only needed real assets using returned project_id/save_dir and explicit WebP settings. Preserve both transport safety gates and path checks. 开发完成后记录 implemented 并结束任务。默认不运行构建、Gradle、Lint、测试、安装、真机或模拟器操作、截图比较等后续验证；只有用户另行明确要求时才执行，不声称未执行的验证通过。

## 所有项目统一取图标准

Read [统一 Android 标注与切图标准](references/android-export.md) before annotations, assets or Android implementation. All projects use Android 375×812 dp reference viewport, PNG, xxhdpi (3×), no PNG compression/quantization, then optional WebP at the confirmed quality. Use explicit android_dp once and preserve source values. This is fixed product behavior, not another per-task confirmation.

## 5. Session and safety rules

- Account, Android project, design URL, requirements URL, group, board, WebP choice, quality and progress are isolated per task. Every remote Lanhu call must include the current `task_session_id` and selected `account_id`; the Bridge enforces this for both MCP and legacy WebCodex transports. These identifiers are internal transport fields and must never be displayed in normal user-facing task prompts or summaries.
- New tasks default to WebP enabled and quality 100. These are per-task initial values, not permanent preferences.
- Task files live under `~/.design-to-android/sessions/` with directory mode 700 and file mode 600. They contain non-secret task metadata only.
- Do not store Cookie, Token, passwords, authorization headers or other secrets in task-session files. The helper rejects non-Lanhu and credential-like URL parameters.
- The image input is a project-relative suffix (leading / is a UI convention). Persist the suffix with the task and remember successful form inputs locally. Never store a second absolute image path or credentials. Export revalidates containment and allowlist.
- Do not modify Android business repositories, installed Skills, Codex/MCP configuration, packages or persistent defaults except through the corresponding authorized management workflow.
- Do not commit, push, switch branches, deploy or initialize Git.