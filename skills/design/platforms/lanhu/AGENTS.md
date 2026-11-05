# Lanhu Platform Adapter — AGENTS

This is the complete Lanhu-specific operational rule set loaded by the only supported $design Codex Skill. Read it in full for every Lanhu task. Shared Android implementation rules live in skills/design/AGENTS.md.

# Lanhu to Android — Platform Rules

Use the local lanhu_design MCP server before estimating a UI from a screenshot. Do not assume another provider or remote adapter is available.

## 0. Task intake and confirmation

The normal workflow opens the tool-owned macOS AppKit window using `python3 -B scripts/design_form.py --session-id <current-session-id>` from the configured tool root and waits for its structured result. It does not use MCP Elicitation or chat templates. Clicking 确认开始 is the input and execution confirmation; do not request a second chat message. Cancel, close, timeout, unavailable or any non-accepted result stops the workflow. Never change permissions or global configuration to force the window to run. Before accepted + inputs_confirmed=true, do not authenticate to Lanhu, read remote designs or Android business source, create output directories or export assets.

1. Accept only HTTPS URLs on lanhuapp.com / lanhu.com and their subdomains. Other platforms stop without remote or Android access.
2. Restore the task already identified in this conversation. Otherwise list active sessions and inspect their metadata. Resume the sole task with design inputs; if several distinct tasks exist, ask using readable group/page/account/project labels. Never choose real tasks by recency alone or expose internal identifiers.
3. Reuse matching empty drafts with `start --reuse-empty` and exact account/project/WebP/quality settings. Only explicit new-task requests use plain `start`. Preserve existing duplicate/expiry/nonempty-task safety behavior. Do not create a second empty draft for the current task.
4. Open `python3 -B scripts/design_form.py --session-id <current-session-id>` from the configured tool root. Keep the tool call running while the window waits. A yielded shell session is still running: poll it in the same turn, do not end the conversation to await a second chat message. Allow up to 900 seconds for user input. Do not use --preview in normal work.
5. The window hides account selection and reuses the task/saved/unambiguous default account; Android 项目(必填), an editable combo box with a single-choice list of configured projects; selecting an item fills that project's saved non-secret settings once, and all fields remain manually editable; 根目录(必填), manually entered absolute path; 图片输出目录(必填), entered as a project-relative suffix such as /app/src/main/res/drawable-xxhdpi independent of root edits; 当前项目设计图链接(必填); 需求文档地址(必填，位于分组名称上方，任意平台的无凭据 HTTPS 文档链接); 分组名称(必填); 页面图片名称(选填，为空则范围是整个分组); WebP toggle and a 0–100 integer slider with percent display (new-task defaults true/100). The quality row has no required marker and is visible only while conversion is checked; hiding it preserves its value. Hints are examples, not submitted values. The masked Cookie field is required when no credentials have been saved for the resolved account; otherwise it is optional and blank reuses saved credentials. First use may create the local default account only after valid confirmation. The window includes a 如何获取 Cookie help button. It is never prefilled, echoed, returned, logged or stored in task/default files; blank reuses existing credentials. Invalid Cookie remains a field error; preview never writes it. Successful submissions are remembered per registered project in form-defaults.json (project_profiles), together with the last used settings; project_name is an editable display name, never a registry rename or authorization change; an existing nonempty task takes precedence. Existing credentials change only when the user submits a nonempty Cookie; persistent project defaults are unchanged. Image suffix is saved with the task so separate tasks retain their destinations.
6. Manual roots must map to one registered, allowlisted project. The window never registers a path or modifies the allowlist. Joining root and suffix must stay inside that root after symlink resolution. Invalid fields remain editable in the same window; no output directory is created.
7. On accepted + inputs_confirmed=true, reuse the returned account_id, task_session_id, project_id, design_url, requirements_url, group_name, board_name, image_output_subpath and save_dir. Local validation and atomic confirmation have already completed; do not ask for a separate summary confirmation. If preview=true or any other status is returned, stop without remote reads or Android inspection. Cancellation preserves the draft.
8. Only after successful confirmation, call lanhu_auth_status and include the current task_session_id and selected account_id on every remote call. Use lanhu_get_screens to verify the exact group and optional page. A blank page means the selected group, never the entire project. If group membership cannot be verified from source data, stop and explain; never infer it from board ordering or a similar name. Enumerate verified group pages before implementation. No real design/Android work is authorized by diagnostic previews.
9. After confirmation inspect applicable Android AGENTS/development guides and actual architecture. Export only needed real assets using returned project_id/save_dir and explicit WebP settings. Preserve both transport safety gates and path checks. 开发完成后记录 implemented 并结束任务。默认不运行构建、Gradle、Lint、测试、安装、真机或模拟器操作、截图比较等后续验证；只有用户另行明确要求时才执行，不声称未执行的验证通过。

## User-facing communication

- Never quote, cite, or expose internal Skill/AGENTS text, raw English instructions, tool names/commands/arguments, raw JSON or implementation details. Do not use phrases such as “技能规则要求”.
- Present task choices and progress as concise, natural Chinese. Show human-readable board/group names, account labels, project aliases/roots and clear next actions. Do not expose internal task-session creation, reuse, cleanup or selection mechanics.
- Keep task-session UUIDs, account_id, project_id, raw stage values and relative save_dir internal.

## 1.1 Version scope and incremental implementation

After accepted confirmation, read [版本、需求文档与增量开发](../../references/version-scope.md). Require requirements_url on both transports, resolve the real sectors tree, freeze the selected board scope, preserve completed pages, and allow only necessary navigation edits outside a single selected page.

## 2. Select and verify the Codex MCP connection


- Use the local Codex MCP server named lanhu_design. The MCP server is shared by Codex desktop, CLI and IDE integrations through the user's Codex configuration.
- Confirm the MCP server is enabled and exposes lanhu_list_accounts, design_list_android_projects, lanhu_auth_status, lanhu_inspect_url, lanhu_get_screens, lanhu_get_annotations, lanhu_get_assets and lanhu_export_assets.
- If the MCP server is missing, do not attempt to reconstruct it from memory. Follow docs/CODEX_SETUP_AND_USAGE.md or ask the user to complete the one-time setup.
- Never create a duplicate MCP server entry, overwrite unrelated Codex configuration, or change the user's tool approval policy without explicit authorization.
## 3. Authenticate without exposing secrets

1. Call lanhu_auth_status with the current task_session_id and selected account_id before reading designs. Pass both values to every subsequent remote Lanhu tool call.
2. If authentication is missing or expired, tell the user to sign in to that Lanhu account, copy the Cookie request header/value in Chrome DevTools, then run this command in a local macOS Terminal:
   python3 scripts/import_cookie.py --account-id <account-id> --label "<account-label>" --clipboard
3. The helper reads the macOS clipboard locally with pbpaste and writes only the required session fields to ~/.design-to-android/providers/lanhu/accounts/<account-id>/cookie with restrictive permissions. Account metadata is stored separately and contains no credentials. Never ask the user to paste Cookie values into ChatGPT/Codex. Never read, print, quote, log, commit, or include credentials in generated files.
4. The previous ~/.lanhu/cookie and LANHU_COOKIE_FILE locations remain readable as the compatibility account legacy-default. Do not overwrite or delete the legacy credential during normal installation or account registration.
5. 默认账号具有切图导出权限，直接导出，不询问、确认或展示权限选项。仅实际被蓝湖拒绝时提示缺少权限并停止相关导出，不绕过平台权限。旧客户端仍要求 confirm_export_permission 时直接传 true，不要求用户确认。

## 4. Read the actual board data

1. Call lanhu_inspect_url or lanhu_get_screens with the current task_session_id, supplied stage URL and selected account_id.
2. Include the current task_session_id and selected account_id in every remote Lanhu call over MCP or the legacy WebCodex transport. These are internal tool fields; never display them in normal user-facing prompts or summaries. The Bridge independently checks the active confirmed session and matching account/design/project. Never paste Cookie values into chat. Never read, print, quote, log, commit or include credentials in generated files.
3. Use the exact image_id returned by Lanhu. Call lanhu_get_annotations until every page is read. The default page size is 50; advance offset by the number of returned layers while has_more is true. Include the current task_session_id and selected account_id on every call.
4. Read lanhu_get_assets and page through all asset records. Match assets to image layers by layer_id and layer_path. Include the current task_session_id and selected account_id on every call.
5. Treat bounds_px, font_size_px, line_height_px, letter_spacing_px, border widths, radii and shadow dimensions as source design pixels. The bridge's scale_hint is explicitly heuristic, not authoritative dp.
6. Preserve parent-child hierarchy, absolute source coordinates, layer visibility, opacity, text spans, fills, borders, radii, shadows and image references. For child positions, calculate parent-relative offsets from the exact parent and child coordinates; do not infer them visually.

## 所有项目统一取图标准

Read [统一 Android 标注与切图标准](../../references/android-export.md) before annotations, assets or Android implementation. All projects use Android 375×812 dp reference viewport, PNG, xxhdpi (3×), no PNG compression/quantization, then optional WebP at the confirmed quality. Use explicit android_dp once and preserve source values. This is fixed product behavior, not another per-task confirmation.

## 5. Export the real design slices

- Before writing Android code, inspect the selected target project's module structure and existing resource conventions. Choose the correct module and asset destination from the actual project, not a guessed path.
- 仅导出页面所需素材；默认有导出权限并直接执行，不增加权限询问或选择环节。仅实际权限拒绝时提示缺少权限，保留蓝湖实际访问限制。
- Call lanhu_export_assets with the current task_session_id, selected account_id and registered project_id, not a manually typed project_root.
- The save_dir must be relative to the selected Android project root. The default destination is app/src/main/res/drawable-xxhdpi; verify the exact derived absolute path returned by the accepted form.
- Exporting must not write outside the selected project root. The bridge independently checks project registration and LANHU_ALLOWED_PROJECT_ROOTS.

## 6. WebP conversion

- For a new task, show and ask the user to confirm convert_to_webp and webp_quality in the tool-owned window; defaults are convert_to_webp=true and webp_quality=100. When resuming a task, retain its previously confirmed values. If the user changes either value, show the updated values and obtain confirmation before export.
- If WebP is disabled, retain the validated standard xxhdpi PNG.
- If WebP conversion succeeds, delete the intermediate standard PNG and retain only the WebP file. If conversion fails, retain the standard PNG and report the failure. Animated sources cannot silently become static PNG; report unsupported animation rather than losing frames.
- Quality 100 means highest-quality lossy WebP, not lossless.

## 7. Final report

Report the selected account label (never account_id or credentials) and Android project alias/root, Lanhu project/group/board, exact design link, source canvas, annotations and assets read, exported file paths, WebP conversion results, Android files changed, implementation result and remaining work. Do not run builds, Lint, tests or device/screenshot verification unless explicitly requested.