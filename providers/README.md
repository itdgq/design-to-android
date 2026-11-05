# Lanhu MCP adapter

This directory contains the Lanhu source adapter used by Design to Android. Lanhu is the only supported design platform in the current product scope. No provider registry or cross-platform normalized contract is maintained.

## Adapter responsibilities

The implementation lives in lanhu/bridge.py and is registered locally as the lanhu_design MCP server. It owns:

1. Lanhu URL validation and parsing.
2. Local account discovery and request-scoped authentication.
3. Lanhu API transport and project/board discovery.
4. Complete, paginated annotation and layer extraction.
5. Exportable asset discovery and stable layer-to-asset matching.
6. Asset download, WebP conversion and safe output-path enforcement.

The Bridge never writes Android source code. It exports selected assets only beneath a registered Android project root that is also present in LANHU_ALLOWED_PROJECT_ROOTS.

## Lanhu design data

The Lanhu image API may return a flat info layer list or a nested artboard tree. The Bridge parses both as Lanhu response formats. The artboard-tree parser is not a second design-platform adapter.

Keep Lanhu-native layer IDs, parent relationships, layer paths, geometry, typography, fills, strokes, effects, image references and export metadata. Do not force these fields into an unused cross-platform schema.

## Account and project isolation

- Lanhu credentials live under the current user's ~/.design-to-android/providers/lanhu directory, never in Git.
- Multiple Lanhu accounts are selected explicitly per task. Pass the same account_id to every Lanhu MCP call; do not mutate a process-global active account.
- Android project registration and write authorization are separate from Lanhu authentication.
- Asset export requires a registered project ID and an exact matching root in the MCP allowlist.
- Cookie values, account metadata, personal configuration and project roots must never be committed.