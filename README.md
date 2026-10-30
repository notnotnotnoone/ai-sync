# AI Sync

A small local CLI for sharing MCP connections, skills and instructions between
coding agents. Python 3.11+. Windows is the primary platform; Linux is included in
CI. This is a **0.1 beta**: adapter fixtures and filesystem behavior are tested,
but live interoperability with every vendor is not certified.

## Install

From this checkout, in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install .
.venv\Scripts\ai-sync --version
.venv\Scripts\ai-sync init
```

The commands below assume the environment is activated or `ai-sync` is on PATH.
No administrator rights, junction creation, service installation or network API
access is required by this utility. Agent clients may later execute MCP commands.

## Preview, then apply

```powershell
ai-sync status
ai-sync sync
ai-sync sync --apply
```

`sync` previews target paths and operation counts; it never prints configuration
contents, headers or environment values. `--apply` recomputes the plan and saves
it, so a separate preview is informative rather than an immutable approval token.
By default only existing global config files are targets. To create configuration
for specific clients:

```powershell
ai-sync sync --tools claude,codex,gemini,opencode
ai-sync sync --tools claude,codex,gemini,opencode --apply
```

## One hub

Runtime data lives in `~/.ai-sync`, separate from the source checkout. Override it
with `AI_SYNC_HOME` or a global `--home PATH` argument before the subcommand.
`--user-home PATH` redirects all agent paths to a disposable home for testing.
Custom vendor-specific config-home environment variables are not discovered;
this version uses the paths below.

```text
~/.ai-sync/
  mcp.json             # Optional authoritative portable server map
  system_prompt.md     # Optional common instructions
  skills/              # Your trusted skills and supporting files
  backups/             # Private byte-exact snapshots and manifests
```

`init` creates the skills directory without importing settings. If `mcp.json` is
absent, the tool imports the union of discovered global MCP definitions in memory.
Conflicting connections with the same name stop the whole operation. An explicit
hub file resolves those conflicts; it does not delete target-only servers.

Copy [examples/mcp.json](examples/mcp.json) into the hub and edit it. The format is
a server-name map, **without** an enclosing `mcpServers` key:

```json
{
  "local-example": {
    "transport": "stdio",
    "command": "python",
    "args": ["-m", "your_mcp_server"],
    "env": {}
  },
  "remote-example": {
    "transport": "http",
    "url": "https://example.invalid/mcp",
    "headers": {}
  }
}
```

These example endpoints are placeholders, not a bundled MCP service. Connection
values are literal: environment interpolation conventions differ by client and
are not translated. Copying actual env values or headers also copies credentials
into each selected tool's configuration and into local backups.

## Supported paths and scope

| Tool selector | Global MCP configuration | Shared instructions |
| --- | --- | --- |
| `claude` | `~/.claude.json` | `~/.claude/CLAUDE.md` |
| `codex` | `~/.codex/config.toml` | `~/.codex/AGENTS.md` |
| `gemini` | `~/.gemini/settings.json` | `~/.gemini/GEMINI.md` |
| `opencode` | `~/.config/opencode/opencode.json` | `~/.config/opencode/AGENTS.md` |
| `antigravity` (experimental) | `~/.gemini/antigravity/mcp_config.json` | Not synchronized |
| `commandcode` (experimental) | `~/.commandcode/mcp.json` | `~/.commandcode/AGENTS.md` |

An existing `~/.opencode/opencode.json` is also handled. Project-local configs
and app-managed MCPs are not imported; the internal `node_repl` daemon is excluded.

Portable MCP fields are command, args, local env, HTTP/SSE URL and literal HTTP
headers. Unrelated document fields and target-specific server options are retained.
Existing disabled flags remain local. Unsupported conversions stop the plan:
SSE to Codex, environment-backed HTTP auth, and disabled imports into clients whose
disabled representation is not supported. OAuth sessions, native authentication,
timeouts and advanced transport options are not translated between clients.
Changing a remote endpoint with native authentication attached requires manual
target updates. Empty canonical headers clear old literal headers rather than
retaining stale credentials.

OpenCode JSONC is deliberately refused, including a `.jsonc` sibling of a JSON
target, rather than stripped of comments or silently shadowed. TOML uses a
comment-preserving parser; edited connection fields may be reformatted. JSON is
reformatted only when its semantic content changes. Malformed targets abort the
whole plan before writing. Models, permission policies and sandbox settings are
never synchronized.

## Skills and instructions

```powershell
ai-sync sync --skills --prompts
ai-sync sync --skills --prompts --apply
ai-sync harvest "C:\path\to\trusted\plugin"          # preview an import
ai-sync harvest "C:\path\to\trusted\plugin" --apply
```

Skill copying is additive: changed files get backups; destination-only files and
directories are never removed. Target roots may already be junctions, but the
tool never creates, replaces or removes them. Links nested inside skill trees are
refused. Codex skills go to `~/.agents/skills`; other supported targets use their
native skill directories. Antigravity skill installation is not supported.

Harvesting scans only explicitly provided trusted directories. Same-name skills
with different contents in one import are rejected. Existing hub files can be
updated with a snapshot; deleted upstream files are retained. Skills can contain
executable code: inspect them and their dependencies before importing. No
third-party skills are distributed in this repository.

Shared instructions update only the `<!-- ai-sync:start -->` through
`<!-- ai-sync:end -->` block, preserving surrounding personal instructions.
Ambiguous or damaged block markers stop the operation.

## Backups and recovery

Each applied batch backs up every original before changing any target. Replacements
are atomic **per file**. A normal write failure triggers compensating rollback;
this is not a crash-atomic transaction across several files. A durable prepared
manifest permits recovery after interruption. Backups can contain credentials;
keep the runtime hub private and check its inherited Windows access permissions.

```powershell
ai-sync restore 20261029T120000-012345abcdef          # substitute a real snapshot ID
ai-sync restore 20261029T120000-012345abcdef --apply
```

Use an actual directory name from the hub's `backups` folder. Restoration verifies
backup hashes, constrains paths, and refuses to overwrite later user edits. A
restore itself creates a recovery snapshot. To undo multiple batches, restore
them newest first. Restoring a newly created file removes that file only; empty
directories remain. There is no automatic backup pruning.

Writers hold a hub lock and compare target bytes again before replacement.
External editors do not honor that lock, so avoid editing agent config while an
apply is running. If a process crashes, stop all watchers and remove the hub's
`.sync.lock` before retrying or restoring. Never remove another running process's
lock.

## Watch and uninstall

```powershell
ai-sync watch --apply --skills --prompts --interval 30
```

Watch is foreground-only, requires explicit `--apply`, and stops on an error.
Ctrl+C stops it. Nothing installs itself at login. Uninstall the Python package
with `python -m pip uninstall ai-sync-local`; it leaves settings and backups in
place. Restore snapshots first if you want to undo configuration changes.

For users of the original personal script: stop its old watcher and remove its
startup launcher before adopting this version. Old unmanifested backups are not
automatically restored. This release does not alter existing startup entries,
skill junctions or the checkout's private `skills/` directory. Do not mix old and
new writers on the same configurations.

## Development

```powershell
.venv\Scripts\python -m pip install -e ".[dev]"
.venv\Scripts\python -m pytest
.venv\Scripts\python -m ruff check ai_sync_engine.py sync_storage.py setup_links.py tests
.venv\Scripts\python -m ruff format --check ai_sync_engine.py sync_storage.py setup_links.py tests
.venv\Scripts\python -m build
```

With uv installed, `uv sync --extra dev --locked` sets up the development
environment using the committed dependency lockfile.

Tests use disposable homes and cover preservation, transport conversion, malformed
inputs, collisions, backups, recovery and the CLI lifecycle. CI runs on Windows
and Ubuntu with Python 3.11 and 3.13. The test suite does not launch real MCP
servers or change live agent configuration. See [CONTRIBUTING.md](CONTRIBUTING.md),
[SECURITY.md](SECURITY.md) and [CLAUDE.md](CLAUDE.md).
