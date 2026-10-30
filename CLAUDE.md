# AI Sync development guide

## Purpose and scope

AI Sync is a Python 3.11+ local CLI for synchronizing coding-agent MCP
configuration, opt-in skill copies, and managed instruction blocks. It is a
0.1 beta, with Windows as the primary platform and Linux included in CI.
Live vendor interoperability has not been certified. Read README.md and
AGENTS.md before changing behavior. Keep the tool small and inspectable.

## Architecture

- `ai_sync_engine.py`: path configuration, portable MCP normalization, per-client
  adapters, skill/prompt planning, and argparse CLI. Importing it does not write.
- `sync_storage.py`: immutable `Change` records, per-file atomic replacement,
  exclusive hub lock, exact-byte snapshots, compensation and guarded restore.
- `setup_links.py`: compatibility wrapper that previews additive skill copying;
  it no longer creates or replaces junctions.
- `tests/`: synthetic configurations, temporary homes, filesystem failure cases,
  and subprocess CLI lifecycle tests.
- `examples/mcp.json`: portable server-map format. Examples are placeholders.
- `.github/workflows/ci.yml`: Windows/Ubuntu, Python 3.11/3.13 checks.

The default runtime hub is `~/.ai-sync`, configurable through `AI_SYNC_HOME` or
`--home`. `--user-home` redirects all client paths, especially for sandbox tests.
Custom client config-home environment variables are not supported yet.

## Commands

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check ai_sync_engine.py sync_storage.py setup_links.py tests
.venv\Scripts\python -m ruff format --check ai_sync_engine.py sync_storage.py setup_links.py tests
.venv\Scripts\python -m build
```

CLI operations: `init`, `status`, `sync`, `watch`, `harvest`, `restore`.
Global path options precede the subcommand. Mutations require `--apply`;
`watch` refuses to run without it. No startup service is installed.

## Invariants

1. Never test mutations against real agent homes. Use disposable directories and
   explicit `--home` and `--user-home` values. Never launch real MCP commands.
2. Default to preview and do not print config contents, URLs, tokens, headers or
   environment values. Show paths/counts only.
3. Validate the entire plan before writing; back up all originals before touching
   any target. Atomicity is per file, not a cross-file crash guarantee.
4. Preserve unrelated settings, project trust, target-only server metadata and
   disabled state. Never impose models, permissions or sandbox preferences.
5. Refuse ambiguous names, malformed inputs and unsupported transport/auth
   conversion. Do not silently downgrade SSE or erase JSONC comments.
6. Skill copies are additive. Never delete or replace original skill folders.
   Never create junctions automatically. Prompt edits stay inside managed blocks.
7. Restore must verify backup hashes and refuse overwriting later user edits.
8. Keep personal `skills/`, `backups/`, prompts, logs, secrets and third-party
   plugin caches out of Git and build artifacts.
9. Reproduce bugs with regression tests; verify tests, lint, formatting and build
   before reporting success. State integration limitations honestly.
10. Never use desktop control, SendKeys or injected mouse/keyboard automation.

## Adapter boundaries

Claude, Codex, Gemini and OpenCode have synthetic fixtures. Antigravity and
CommandCode are experimental adapters. OAuth sessions, advanced authentication,
timeouts and environment interpolation are not portable in this release.
All config homes use the documented default paths. The hub MCP map is additive;
removing its entry does not delete target-only servers. Old personal-script
backups and launchers require manual migration as documented in README.md.
