# Design to Android — Shared AGENTS

<!-- managed-by: design-to-android -->

This project supports Lanhu only. $design is the only Codex Skill entry; other design platforms are outside the current product scope.

## 1. Product scope

- $design is the only Codex Skill entry. Do not create platform-specific aliases such as $lanhu.
- Accept only HTTPS Lanhu design URLs on lanhuapp.com or lanhu.com, including their subdomains.
- Any non-Lanhu design URL is unsupported. Explain that this project currently supports Lanhu only and stop before remote access or Android-project inspection.
- android_design_engine describes the Android implementation responsibility; it is not a currently existing executable package or MCP server.
- Read skills/design/platforms/lanhu/AGENTS.md in full before every Lanhu task. providers/lanhu/README.md and providers/lanhu/bridge.py are maintenance references; do not assume this repository is the current working directory during an Android task.

## 2. Architecture boundaries

Keep Lanhu source access separate from Android implementation:

1. Codex Skill ($design): restores the task, selects a local Lanhu account, opens the tool-owned macOS configuration window, waits for validated confirmation, loads rules and manages the workflow.
2. Lanhu MCP Bridge: owns local project choices and path validation, Lanhu authentication/API transport, project/board discovery, annotations, asset discovery and export. The normal workflow uses scripts/design_form.py and DesignForm.swift; legacy MCP Elicitation is compatibility-only.
3. Lanhu design data: retains Lanhu-native IDs, source payload fields, source units, layer paths and provenance. Do not maintain a cross-provider normalized schema while Lanhu is the only supported source.
4. Android implementation engine: consumes Lanhu design data plus the target project's actual architecture and development guide. It is responsible for Android XML, necessary Kotlin/Java, resource placement, dimensions and bindings. It must not contain Lanhu authentication or HTTP calls.
5. Delivery: stop after implementation. Builds, tests and device/screenshot verification require an explicit user request.

The Lanhu JSON endpoint may return either a flat info layer list or a nested artboard tree. The Bridge parses both as Lanhu response formats; the artboard parser is not a separate design-platform adapter.

Do not create a fake android_design_engine package merely to match this architecture. Extract reusable code only when implementation demonstrates a stable need.

浏览器访问统一遵守 SKILL.md 的 “Browser links and existing login”：所有链接使用外置浏览器，先复用已打开的浏览器及对应标签页，没有可用外置浏览器时拉起系统默认浏览器。蓝湖 Bridge 的数据读取与切图导出保持原流程。

## 3. Required startup sequence

Resolve the tool root from the lanhu_design MCP cwd in the local Codex config. Read both rule files completely. The normal workflow opens the tool-owned macOS AppKit window using `python3 -B scripts/design_form.py --session-id <current-session-id>` from the configured tool root and waits for its structured result. It does not use MCP Elicitation or chat templates. Clicking 确认开始 is the input and execution confirmation; do not request a second chat message. Cancel, close, timeout, unavailable or any non-accepted result stops the workflow. Never change permissions or global configuration to force the window to run. Before accepted + inputs_confirmed=true, do not authenticate to Lanhu, read remote designs or Android business source, create output directories or export assets.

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
- Present workflow decisions as concise, natural Chinese prompts. Show only human-readable task details and the next action; do not narrate internal task-session creation, reuse, cleanup or selection mechanics.
- Keep task-session UUIDs, account_id, project_id, raw stage values and relative save_dir internal.

## 3.1 Version scope and requirements

After accepted confirmation, follow [版本、需求文档与增量开发](references/version-scope.md). Read the required requirements_url; select exactly one board for a nonempty page name, or incrementally develop the verified version group for a blank page. Audit actual implementation before skipping completed work; retain cross-page navigation through minimal changes to existing entry points.

## 所有项目统一取图标准

Read [统一 Android 标注与切图标准](references/android-export.md) before annotations, assets or Android implementation. All projects use Android 375×812 dp reference viewport, PNG, xxhdpi (3×), no PNG compression/quantization, then optional WebP at the confirmed quality. Use explicit android_dp once and preserve source values. This is fixed product behavior, not another per-task confirmation.

## 4. Android fidelity and layout rules


- Implement the real requested page in the target project. Downloaded images are supporting assets, not the final deliverable.
- Preserve source hierarchy, visibility, opacity, text spans, fills, borders, radii, shadows, image references and parent-child relationships.
- Use exact source coordinates and dimensions as source units. Establish the source canvas, target logical viewport and project scaling convention before conversion. Never assume px equals dp or apply a fixed scale factor without evidence.
- Keep source pixel values and conversion provenance. Convert each value once.
- Plain text controls must not have design-bound width/height copied blindly. A text-only TextView with neither its own background image nor background color should normally use wrap_content; preserve placement through parent constraints, margins and gravity. Fixed bounds are appropriate only for a real visual container such as a button/tag with its own background image or color, and only for the dimensions that define that container.
- Use responsive parent/child constraints where the source hierarchy supports them. Do not turn an entire page into absolute coordinates merely because the design file contains absolute positions.
- XML 文字只分加粗和不加粗，使用 textStyle="bold" 或默认普通文字；字号使用 dp，优先 @dimen/dp_xx。不设置 lineHeight、fontFamily、字距、额外行距、字体字重或自定义字体等排版属性。保留必要文案、颜色和对齐。
- ImageView 高度明确使用设计标注换算后的 dp 尺寸，不能因父容器同高写成 match_parent；背景图宽度用 match_parent，非背景图宽度明确使用设计标注尺寸。XML 尺寸优先 @dimen/dp_xx。
- Use a real exported asset for image layers. Do not replace an image with AI artwork, a hand-written SVG, or a shape drawable. Shape/vector drawables are appropriate only for source layers that are genuinely simple vector geometry or fills and have no corresponding image asset.
- Export only assets used by the requested screen. Match by source IDs/path or other stable source metadata, never by filename guesswork alone.

## 5. Project-specific Android rules

- Before edits, inspect the target project's module structure, resource folders, build configuration, existing layouts, navigation, image-loading path, ViewBinding and relevant call chains.
- Follow the current global and repository AGENTS rules plus the target project's own Android development guide. Prefer the project's established dp2px/dimension utilities and @dimen conventions over inventing new conversions.
- Add XML IDs only when code, constraints, transitions or tests actually need to reference the view. Follow the target project's ID naming rules.
- Apply project-specific TextView, LinearLayout gravity, image scaleType, font-padding and dp/sp conventions. Do not assume all Android projects share the same implementation details.
- Do not add dependencies, refactor unrelated code, change unrelated pages, or create broad abstractions just to support a single design screen.
- Preserve each edited file's original end-of-file newline state. Do not introduce unrelated formatting changes or trailing blank lines.
- Do not leave temporary test files or generated artifacts in the Android project after verification.

## 6. Asset and credential safety

- Each Lanhu account is independent from each Android project. Never bind a Lanhu credential to one Android project.
- Include the current task_session_id and selected account_id in every remote Lanhu call over MCP or the legacy WebCodex transport. The Bridge independently checks the active confirmed session and matching account/design/project. Never paste Cookie values into ChatGPT/Codex. Never read, print, quote, log, commit or include credentials in generated files.
- Lanhu credentials, account metadata, personal configuration and default project paths stay on the developer's machine. Never commit them or place them in README/AGENTS.
- Respect provider project roles, seats and export permissions. Do not bypass access restrictions.
- Keep downloaded/exported files within the explicitly selected registered Android project and its confirmed resource path. Do not write to arbitrary locations or outside the target repository unless the user explicitly authorizes it.
- If a required source asset is unavailable or permission is denied, report it. Do not fabricate a substitute.

## 7. 开发结束

开发完成后记录 implemented 并结束任务。默认不运行构建、Gradle、Lint、测试、安装、真机或模拟器操作、截图比较等后续验证；只有用户另行明确要求时才执行，不声称未执行的验证通过。
- 保留实现所需的源码、标注读取、切图导出和素材尺寸校验。
- 不提交、不推送、不切分支、不部署、不清理用户工作区。

## 8. Final report

Report Lanhu as the source platform, selected account label (never account_id or credential values), Lanhu project/group/board/frame, exact design link, selected Android project alias and root, source canvas and units, coordinate conversion, layers/nodes and assets read/exported, exact Android files changed, implementation result and remaining work. State that build, Lint and device/screenshot verification were not run by default. Clearly distinguish implemented, validated, failed and not-yet-implemented work.