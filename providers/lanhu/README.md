# Lanhu Provider

The Lanhu provider is the first source adapter for Design to Android.

- MCP server name: lanhu_design
- Source URL family: lanhuapp.com / lanhu.com
- Credentials: per-account Cookie files under
  ~/.design-to-android/providers/lanhu/accounts/<account-id>/cookie
- Account metadata: ~/.design-to-android/providers/lanhu/accounts.json
- Android project registry: ~/.design-to-android/projects/projects.json

The normal `$design` workflow opens the tool-owned macOS window through `scripts/design_form.py`, which waits for structured input. Confirmation validates locally and atomically confirms the task; no second chat message is required. It supports manual registered/allowlisted project roots, an editable project chooser that fills project-specific saved settings, an independent project-relative image suffix, an optional page name (blank means the verified group), and remembered successful inputs. No remote reads, Android inspection or export occurs before confirmation.

The old MCP Elicitation endpoint remains compatibility-only. The normal workflow does not depend on client Elicitation support and never changes global permission settings. Window launch can still be restricted by the host; report failure and stop rather than bypassing restrictions.

The path helper resolves symlinks, rejects output paths outside the selected project root and returns a project-relative `save_dir` without creating the output directory. The export path independently rechecks `LANHU_ALLOWED_PROJECT_ROOTS` and path containment before writing.

Every remote read/export tool requires the current task_session_id and account_id. The $design workflow selects an account once and passes the same ID to every remote Lanhu call in the task. Local account/project registry tools remain available before confirmation. The default account is only a convenience for a single-account setup.
The adapter validates the selected account independently from the Android
project. Export additionally requires a registered project ID and an exact
matching path in LANHU_ALLOWED_PROJECT_ROOTS.

The previous ~/.lanhu/cookie and LANHU_COOKIE_FILE locations remain readable
as the compatibility account legacy-default. New credentials must be imported
into the per-account directory. No credential values are returned by tools.