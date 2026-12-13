# ai-sync

One hub for your coding agents. Sync MCP servers, skills, and instructions across Claude, Codex, Gemini, Opencode, and CommandCode — preview first, apply when happy.

- **Preview-first.** Nothing writes until you pass `--apply`.
- **Additive skills.** Never deletes destination-only files.
- **Provider overlays.** Ship a skill to one agent without leaking it to the rest.
- **Allowlist.** An optional manifest decides exactly which skills sync.

Python 3.11+, Windows-first, Linux in CI. `0.1 beta`.

---

## Install

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\ai-sync --version
.venv\Scripts\ai-sync init
```

That's it. Runtime lives in `~/.ai-sync`, separate from this checkout.

## Daily use

```powershell
ai-sync status                    # what exists, no secrets printed
ai-sync sync                      # preview MCP changes
ai-sync sync --apply               # write them

ai-sync sync --skills              # preview skill copies
ai-sync sync --skills --apply      # write them

ai-sync sync --tools claude --skills --apply   # one agent only
```

`sync` recomputes the plan on every `--apply`, so preview → review → apply is the whole workflow.

## Skills

```
~/.ai-sync/
  skills/                 # common: goes to every selected agent
  _providers/claude/      # Claude-only: never touches other agents
  _providers/codex/       # Codex-only, same idea
  skills.manifest          # optional allowlist, one skill per line
  mcp.json                # optional canonical MCP map
  system_prompt.md        # optional shared instructions
```

- Put a shared skill in `skills/<name>/` (needs a `SKILL.md`).
- Put an agent-specific skill in `_providers/<agent>/<name>/`.
- Add its name to `skills.manifest` and only listed skills sync. No manifest = sync everything (legacy). This stops bulk downloads from propagating on their own.
- Existing files on the destination (e.g. Claude-native skills) are kept. The planner only creates/updates — it never deletes.

Import from a plugin you trust:

```powershell
ai-sync harvest "C:\path\to\plugin"           # preview
ai-sync harvest "C:\path\to\plugin" --apply   # copy into the hub
```

Inspect anything you harvest. Skills can run code.

## MCP servers

Without a hub `mcp.json`, ai-sync merges what it finds in your agents and stops on conflicts. To take control, copy `examples/mcp.json` to `~/.ai-sync/mcp.json` (a name → server map, no `mcpServers` wrapper):

```json
{
  "local-example": { "transport": "stdio", "command": "python", "args": ["-m", "demo"], "env": {} },
  "remote-example": { "transport": "http", "url": "https://example.invalid/mcp", "headers": {} }
}
```

Per-agent quirks (Gemini `httpUrl`, Opencode command arrays, Codex TOML) are translated for you. Things that can't be translated stop the plan instead of guessing: SSE → Codex, env-backed HTTP auth, unsupported disabled-flag shapes. Your other settings are left alone.

## Shared instructions

```powershell
ai-sync sync --prompts --apply
```

Updates only the `<!-- ai-sync:start -->` … `<!-- ai-sync:end -->` block in each agent's instructions file, preserving your personal text around it.

| Agent | MCP config | Instructions |
|---|---|---|
| `claude` | `~/.claude.json` | `~/.claude/CLAUDE.md` |
| `codex` | `~/.codex/config.toml` | `~/.codex/AGENTS.md` |
| `gemini` | `~/.gemini/settings.json` | `~/.gemini/GEMINI.md` |
| `opencode` | `~/.config/opencode/opencode.json` | `~/.config/opencode/AGENTS.md` |
| `commandcode` | `~/.commandcode/mcp.json` | `~/.commandcode/AGENTS.md` |

## Safety

- Every `--apply` snapshots originals into `backups/` first. Per-file atomic writes, rollback on failure.
- Restore a batch newest-first:

```powershell
ai-sync restore 20261029T120000-012345abcdef
ai-sync restore 20261029T120000-012345abcdef --apply
```

- Backups can contain credentials. Keep `~/.ai-sync` private.
- One writer at a time (hub lock). Don't edit agent configs mid-apply.

## Development

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check .
```

Tests use disposable homes and never touch live config. See `CONTRIBUTING.md`, `SECURITY.md`, `CLAUDE.md`.

## License

MIT.
