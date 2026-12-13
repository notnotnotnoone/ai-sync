"""Local, preview-first synchronization of coding-agent configuration files."""

from __future__ import annotations

import argparse
import copy
import json
import os
import re
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import tomlkit

from sync_storage import (
    Change,
    SyncError,
    apply_changes,
    parse_json,
    plan_restore,
    read_bytes,
    sync_lock,
)

VERSION = "0.1.0"
TOOL_KEYS = {
    "claude_json": "claude",
    "codex_toml": "codex",
    "gemini_mcp": "gemini",
    "gemini_ide_mcp": "antigravity",
    "commandcode_mcp": "commandcode",
    "opencode_json": "opencode",
    "opencode_local_json": "opencode",
}
TOOLS = set(TOOL_KEYS.values())
START = "<!-- ai-sync:start -->"
END = "<!-- ai-sync:end -->"


def configure_paths(home: Path, user_home: Path | None = None) -> None:
    """Configure runtime paths without creating or modifying any files."""
    global USER_HOME, AI_SYNC_DIR, SKILLS_HUB, BACKUP_DIR, LOG_FILE, SYSTEM_PROMPT_SRC
    global CONFIG_PATHS, SKILL_TARGETS, PROMPT_TARGETS
    user = (user_home or Path.home()).expanduser().absolute()
    hub = home.expanduser().absolute()
    USER_HOME, AI_SYNC_DIR = str(user), str(hub)
    SKILLS_HUB, BACKUP_DIR = str(hub / "skills"), str(hub / "backups")
    LOG_FILE, SYSTEM_PROMPT_SRC = str(hub / "sync.log"), str(hub / "system_prompt.md")
    CONFIG_PATHS = {
        "claude_json": str(user / ".claude.json"),
        "codex_toml": str(user / ".codex" / "config.toml"),
        "gemini_mcp": str(user / ".gemini" / "settings.json"),
        "gemini_ide_mcp": str(user / ".gemini" / "antigravity" / "mcp_config.json"),
        "commandcode_mcp": str(user / ".commandcode" / "mcp.json"),
        "opencode_json": str(user / ".config" / "opencode" / "opencode.json"),
        "opencode_local_json": str(user / ".opencode" / "opencode.json"),
    }
    SKILL_TARGETS = [
        ("claude", str(user / ".claude" / "skills")),
        ("codex", str(user / ".agents" / "skills")),
        ("gemini", str(user / ".gemini" / "skills")),
        ("commandcode", str(user / ".commandcode" / "skills")),
        ("opencode", str(user / ".config" / "opencode" / "skills")),
    ]
    PROMPT_TARGETS = [
        ("claude", str(user / ".claude" / "CLAUDE.md")),
        ("codex", str(user / ".codex" / "AGENTS.md")),
        ("gemini", str(user / ".gemini" / "GEMINI.md")),
        ("commandcode", str(user / ".commandcode" / "AGENTS.md")),
        ("opencode", str(user / ".config" / "opencode" / "AGENTS.md")),
    ]


configure_paths(Path(os.environ.get("AI_SYNC_HOME", str(Path.home() / ".ai-sync"))))


def _read_document(key: str, path: Path) -> tuple[bytes | None, Any]:
    if path.is_symlink():
        raise SyncError(f"Refusing a symlink configuration file: {path}")
    if key.startswith("opencode") and path.with_suffix(".jsonc").exists():
        raise SyncError(f"JSONC configuration needs manual handling: {path.with_suffix('.jsonc')}")
    before = read_bytes(path)
    if before is None:
        return None, tomlkit.document() if key == "codex_toml" else {}
    try:
        text = before.decode("utf-8-sig")
        data = tomlkit.parse(text) if key == "codex_toml" else parse_json(text)
        if not isinstance(data, dict):
            raise ValueError("configuration must be an object")
        return before, data
    except (ValueError, UnicodeError, tomlkit.exceptions.ParseError) as error:
        raise SyncError(f"Cannot parse configuration; no files changed: {path}") from error


def _mapping(value: Any, label: str) -> dict:
    if not isinstance(value, dict):
        raise SyncError(f"Expected an object for {label}")
    return value


def normalize_server(server: dict, key: str = "canonical") -> dict:
    """Normalize portable connection fields; retain private target options in place."""
    server = _mapping(server, "MCP server")
    command = server.get("command", "")
    args = server.get("args", [])
    if key.startswith("opencode"):
        command_array = server.get("command", [])
        if not isinstance(command_array, list):
            raise SyncError("OpenCode MCP command must be an array")
        command, args = (command_array[0], command_array[1:]) if command_array else ("", [])
    url = server.get("httpUrl", server.get("url", ""))
    transport = server.get("transport", server.get("type"))
    if transport is not None and not isinstance(transport, str):
        raise SyncError("MCP transport must be a string")
    if transport in {"local", "remote", None}:
        transport = "http" if url else "stdio"
    if key == "gemini_mcp" and "url" in server and "httpUrl" not in server:
        transport = "sse"
    if transport not in {"stdio", "http", "sse"}:
        raise SyncError("Unsupported MCP transport")
    env = server.get("environment", server.get("env", {}))
    headers = server.get("http_headers", server.get("headers", {}))
    for label, values in (("env", env), ("headers", headers)):
        if not isinstance(values, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in values.items()
        ):
            raise SyncError(f"MCP {label} must contain string keys and values")
    if (
        not isinstance(command, str)
        or not isinstance(args, list)
        or not all(isinstance(arg, str) for arg in args)
    ):
        raise SyncError("MCP command must be a string and args an array of strings")
    if transport == "stdio":
        if not command or url:
            raise SyncError("Stdio MCP requires a command and no URL")
        if headers:
            raise SyncError("HTTP headers cannot be attached to a stdio MCP server")
    else:
        if not isinstance(url, str):
            raise SyncError("Remote MCP requires an HTTP(S) URL")
        try:
            parsed = urlsplit(url)
        except ValueError as error:
            raise SyncError("Remote MCP URL is malformed") from error
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise SyncError("Remote MCP requires an HTTP(S) URL")
        if command or args or env:
            raise SyncError("Remote MCP cannot include a local command, args or env")
    result = {
        "transport": transport,
        "command": command,
        "args": args,
        "env": dict(env),
        "url": url,
        "headers": dict(headers),
    }
    if "enabled" in server:
        if not isinstance(server["enabled"], bool):
            raise SyncError("MCP enabled must be a boolean")
        result["enabled"] = server["enabled"]
    if server.get("bearer_token_env_var") or server.get("env_http_headers"):
        result["native_auth"] = True
    return result


def load_canonical_mcps() -> dict[str, dict]:
    """Import existing global configurations, rejecting conflicting connection names."""
    canonical: dict[str, dict] = {}
    origins: dict[str, str] = {}
    for key, filename in CONFIG_PATHS.items():
        path = Path(filename)
        if not path.exists() and not path.with_suffix(".jsonc").exists():
            continue
        _, document = _read_document(key, path)
        field = (
            "mcp_servers"
            if key == "codex_toml"
            else ("mcp" if key.startswith("opencode") else "mcpServers")
        )
        for name, raw in _mapping(document.get(field, {}), field).items():
            if name == "node_repl":
                continue
            server = normalize_server(raw, key)
            comparable = {k: v for k, v in server.items() if k != "enabled"}
            if name in canonical:
                existing = {k: v for k, v in canonical[name].items() if k != "enabled"}
                if comparable != existing:
                    raise SyncError(
                        f"Conflicting MCP server {name!r} in {origins[name]} and {key}; "
                        "resolve it in the hub mcp.json instead."
                    )
                if server.get("enabled") is False:
                    canonical[name]["enabled"] = False
            else:
                canonical[name], origins[name] = server, key
    return canonical


def _render_server(server: dict, key: str, existing: dict) -> dict:
    result = copy.deepcopy(_mapping(existing, "existing MCP entry"))
    remote = server["transport"] != "stdio"
    old_url = existing.get("httpUrl", existing.get("url", ""))
    if (
        old_url
        and old_url != server["url"]
        and any(
            existing.get(field) for field in ("oauth", "bearer_token_env_var", "env_http_headers")
        )
    ):
        raise SyncError("Endpoint changes with native authentication require manual target updates")
    if server.get("native_auth"):
        raise SyncError("Environment-backed HTTP authentication requires manual per-tool setup")
    if server["transport"] == "sse" and key == "codex_toml":
        raise SyncError("SSE cannot be converted to Codex streamable HTTP")
    for field in (
        "command",
        "args",
        "env",
        "environment",
        "url",
        "httpUrl",
        "transport",
        "headers",
        "http_headers",
        "type",
    ):
        result.pop(field, None)
    if remote:
        field = "httpUrl" if key == "gemini_mcp" and server["transport"] == "http" else "url"
        result[field] = server["url"]
        if server["headers"]:
            result["http_headers" if key == "codex_toml" else "headers"] = server["headers"]
    else:
        result.pop("headers", None)
        result.pop("http_headers", None)
        if key.startswith("opencode"):
            result["command"] = [server["command"], *server["args"]]
        else:
            result["command"], result["args"] = server["command"], server["args"]
        if server["env"]:
            result["environment" if key.startswith("opencode") else "env"] = server["env"]
    if key.startswith("opencode"):
        result["type"] = "remote" if remote else "local"
    elif key == "claude_json":
        result["type"] = server["transport"]
    elif key == "commandcode_mcp":
        result["transport"] = server["transport"]
    elif key == "codex_toml":
        result.pop("type", None)
    if key.startswith("opencode") or key == "commandcode_mcp":
        result["enabled"] = existing.get("enabled", server.get("enabled", True))
    elif "enabled" in server and server["enabled"] is False and not existing:
        raise SyncError(f"Disabled MCP cannot be represented safely for {TOOL_KEYS[key]}")
    return result


def plan_mcp(canonical: dict[str, dict], tools: set[str] | None = None) -> list[Change]:
    normalized = {}
    for name, server in _mapping(canonical, "canonical MCP map").items():
        if not isinstance(name, str) or not re.fullmatch(r"[\w.-]+", name):
            raise SyncError("MCP names may contain letters, digits, underscores, dots or hyphens")
        if name != "node_repl":
            normalized[name] = normalize_server(server)
            if server.get("native_auth"):
                normalized[name]["native_auth"] = True
    changes = []
    for key, filename in CONFIG_PATHS.items():
        path = Path(filename)
        if tools is not None and TOOL_KEYS[key] not in tools:
            continue
        if tools is None and not path.exists() and not path.with_suffix(".jsonc").exists():
            continue
        if key == "opencode_local_json" and not path.exists():
            continue
        before, document = _read_document(key, path)
        original = copy.deepcopy(document)
        field = (
            "mcp_servers"
            if key == "codex_toml"
            else ("mcp" if key.startswith("opencode") else "mcpServers")
        )
        entries = _mapping(document.get(field, {}), field)
        rendered = {
            name: _render_server(server, key, entries.get(name, {}))
            for name, server in normalized.items()
        }
        if not rendered:
            continue
        if field not in document:
            document[field] = {}
        for name, server in rendered.items():
            document[field][name] = server
        if document == original:
            continue
        text = (
            tomlkit.dumps(document)
            if key == "codex_toml"
            else (json.dumps(document, indent=2, ensure_ascii=False) + "\n")
        )
        changes.append(Change(path.absolute(), before, text.encode("utf-8")))
    return changes


def write_mcp_to_all_tools(canonical: dict[str, dict]) -> Path | None:
    """Low-level apply API; CLI previews unless --apply is supplied."""
    with sync_lock(Path(AI_SYNC_DIR)):
        return apply_changes(plan_mcp(canonical), Path(BACKUP_DIR))


def _is_link(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path.lstat(), "st_file_attributes", 0) & 0x0400)


def _tree_files(root: Path) -> dict[Path, bytes]:
    if _is_link(root):
        raise SyncError(f"Skill source cannot be a symlink or junction: {root}")
    files = {}
    for directory, subdirs, names in os.walk(root, followlinks=False):
        current = Path(directory)
        for name in [*subdirs, *names]:
            if _is_link(current / name):
                raise SyncError(f"Skill tree contains a symlink or junction: {current / name}")
        subdirs[:] = [name for name in subdirs if name not in {".git", "__pycache__"}]
        for name in names:
            path = current / name
            files[path.relative_to(root)] = path.read_bytes()
    return files


def _plan_copy(files: dict[Path, bytes], destination: Path) -> list[Change]:
    changes = []
    for relative, content in files.items():
        path = destination / relative
        for part in [path, *list(path.parents)[: len(relative.parts) - 1]]:
            if part.exists() and _is_link(part):
                raise SyncError(f"Skill destination contains a nested link: {part}")
        path = path.absolute()
        before = read_bytes(path)
        if content != before:
            changes.append(Change(path, before, content))
    return changes


def _warn(message: str) -> None:
    print(f"ai-sync skills: {message}", file=sys.stderr)


def _read_skill_manifest() -> tuple[set[str] | None, set[str]]:
    """Optional allowlist so bulk harvests/downloads never propagate on their own.

    File: <hub>/skills.manifest — one skill dirname per line, `#` full-line
    comments OK (inline `name # comment` is NOT stripped: keep names bare).
    Missing file means sync everything (legacy behavior, warned when
    provider overlays exist). Present file means only listed skills sync,
    for both common and per-provider overlays. Returns (names|None, unmatched
    checked by caller against on-disk skills).
    """
    path = Path(AI_SYNC_DIR) / "skills.manifest"
    raw = read_bytes(path)
    if raw is None:
        return None, set()
    names: set[str] = set()
    for line in raw.decode("utf-8-sig").splitlines():
        name = line.strip()
        if name and not name.startswith("#"):
            names.add(name)
    return names, names


def _skill_tree(skill_root: Path, prefix: Path) -> dict[Path, bytes]:
    files = _tree_files(skill_root)
    return {prefix / relative: content for relative, content in files.items()}


def _check_skill_dir(path: Path, *, kind: str) -> bool:
    """True if usable. Raises on links (fail closed, never silently follow).

    Returns False (skip, no warning needed) for non-dirs, dot/underscore
    names, or dirs without SKILL.md. Links raise SyncError so a planted or
    accidental junction can never vanish silently or be followed.
    """
    if _is_link(path):
        raise SyncError(f"Skill {kind} is a symlink or junction, refusing: {path}")
    if not path.is_dir() or path.name.startswith(".") or path.name.startswith("_"):
        return False
    if not (path / "SKILL.md").is_file():
        return False
    return True


def plan_skills(tools: set[str]) -> list[Change]:
    """Copy hub skills additively; never delete destination-only provider skills.

    Retains skills the destination already has (e.g. Claude-native artifacts /
    visualize-style provider skills): this planner only creates/updates files,
    it never emits deletions, so `plan_skills` + `apply_changes` cannot remove
    provider-specific skills that were installed by the provider itself.

    Layout (hub = `~/.ai-sync`, which holds `skills/` plus sidecars):
      skills/<skill>/              → synced to every selected tool (common)
      _providers/<tool>/<skill>/   → synced ONLY to that single provider.
        Lives OUTSIDE skills/ on purpose: on junction topologies where every
        tool target resolves to the same directory, anything inside skills/
        is physically visible to all harnesses regardless of planner logic.
      skills.manifest (hub root)   → optional allowlist; when present,
        only listed skill names sync at all, so ad-hoc harvests/downloads
        stay local until explicitly listed.

    visualize decision: kept COMMON (not Claude-only). Its contract (inline
    HTML conversation visuals) is harness-agnostic, and retention is
    guaranteed either way since the planner never deletes.
    """
    hub = Path(SKILLS_HUB)
    if not hub.exists():
        return []
    manifest, _ = _read_skill_manifest()
    provider_root = Path(AI_SYNC_DIR) / "_providers"
    if manifest is None and provider_root.is_dir():
        _warn("no skills.manifest — syncing everything (legacy fail-open). "
              "Add one to stop bulk harvests propagating.")
    common: list[str] = []
    for child in sorted(hub.iterdir()):
        if not _check_skill_dir(child, kind="common skill"):
            continue
        if manifest is not None and child.name not in manifest:
            continue
        common.append(child.name)
    provider_skills: dict[str, list[str]] = {}
    if provider_root.is_dir():
        for tool_dir in sorted(provider_root.iterdir()):
            if _is_link(tool_dir):
                raise SyncError(f"Provider overlay is a symlink or junction: {tool_dir}")
            if not tool_dir.is_dir() or tool_dir.name.startswith(".") or tool_dir.name.startswith("_"):
                continue
            if tool_dir.name not in TOOLS:
                _warn(f"unknown provider overlay {tool_dir.name!r} — no such tool, skipping")
                continue
            names: list[str] = []
            for skill_dir in sorted(tool_dir.iterdir()):
                if not _check_skill_dir(skill_dir, kind=f"{tool_dir.name} provider skill"):
                    continue
                if manifest is not None and skill_dir.name not in manifest:
                    continue
                names.append(skill_dir.name)
            if names:
                provider_skills[tool_dir.name] = names
    if manifest is not None:
        on_disk = set(common) | {s for names in provider_skills.values() for s in names}
        for name in sorted(manifest - on_disk):
            _warn(f"manifest entry {name!r} matches no on-disk skill — typo or stale after a move?")
    changes = []
    seen = {hub.resolve()}
    skipped: list[str] = []
    for name, filename in SKILL_TARGETS:
        if name not in tools:
            continue
        destination = Path(filename)
        resolved = destination.resolve()
        if resolved in seen:
            skipped.append(f"{name} ({filename})")
            continue
        seen.add(resolved)
        overlap = set(common) & set(provider_skills.get(name, []))
        for skill in sorted(overlap):
            _warn(f"{skill!r}: provider overlay beats common for {name} — stale copy?")
        files: dict[Path, bytes] = {}
        for skill in common:
            files.update(_skill_tree(hub / skill, Path(skill)))
        for skill in provider_skills.get(name, []):
            files.update(_skill_tree(provider_root / name / skill, Path(skill)))
        changes.extend(_plan_copy(files, destination))
    if skipped:
        _warn("destination resolves to an already-planned directory (junction topology?) "
              "— planner is a no-op for: " + ", ".join(skipped))
    return changes


def plan_harvest(roots: list[Path]) -> list[Change]:
    """Explicitly import trusted plugin skills, detecting collisions by file content."""
    sources: dict[str, dict[Path, bytes]] = {}
    for root in roots:
        if not root.is_dir() or _is_link(root):
            raise SyncError(f"Plugin source must be an ordinary directory: {root}")
        for directory, subdirs, names in os.walk(root, followlinks=False):
            current = Path(directory)
            subdirs[:] = [
                name
                for name in subdirs
                if name
                not in {
                    "node_modules",
                    ".git",
                    "tests",
                    "__pycache__",
                    "dist",
                    "build",
                }
                and not _is_link(current / name)
            ]
            if "SKILL.md" not in names:
                continue
            files = _tree_files(current)
            name = current.name
            if name in sources and files != sources[name]:
                raise SyncError(f"Plugin skill name collision: {name}")
            sources[name] = files
            subdirs.clear()
    changes = []
    for name, files in sources.items():
        changes.extend(_plan_copy(files, Path(SKILLS_HUB) / name))
    return changes


def plan_prompts(tools: set[str]) -> list[Change]:
    source = read_bytes(Path(SYSTEM_PROMPT_SRC))
    if source is None:
        return []
    content = source.decode("utf-8-sig").strip()
    if START in content or END in content:
        raise SyncError("Shared instructions cannot contain ai-sync block markers")
    block = f"{START}\n{content}\n{END}"
    changes = []
    for name, filename in PROMPT_TARGETS:
        if name not in tools:
            continue
        path = Path(filename)
        if path.is_symlink():
            raise SyncError(f"Refusing a symlink prompt file: {path}")
        before = read_bytes(path)
        existing = before.decode("utf-8") if before is not None else ""
        if existing.count(START) != existing.count(END) or existing.count(START) > 1:
            raise SyncError(f"Ambiguous managed instruction block: {path}")
        if START in existing:
            start, end = existing.index(START), existing.index(END)
            if end < start:
                raise SyncError(f"Invalid managed instruction block: {path}")
            text = existing[:start] + block + existing[end + len(END) :]
        else:
            text = existing + ("\n" if existing and not existing.endswith("\n\n") else "")
            text += block + "\n"
        after = text.encode("utf-8")
        if before != after:
            changes.append(Change(path.absolute(), before, after))
    return changes


def _tools(value: str | None) -> set[str] | None:
    if value is None:
        return None
    result = set(value.lower().split(","))
    if not result <= TOOLS or not result:
        raise SyncError("Unknown tool; choose from: " + ", ".join(sorted(TOOLS)))
    return result


def _canonical() -> dict[str, dict]:
    path = Path(AI_SYNC_DIR) / "mcp.json"
    if path.exists():
        try:
            return _mapping(parse_json(path.read_text(encoding="utf-8-sig")), "hub mcp.json")
        except (ValueError, UnicodeError) as error:
            raise SyncError("Cannot parse the hub mcp.json") from error
    return load_canonical_mcps()


def _plan(args: argparse.Namespace) -> list[Change]:
    tools = _tools(args.tools)
    discovered = {TOOL_KEYS[key] for key, path in CONFIG_PATHS.items() if Path(path).exists()}
    selected = tools if tools is not None else discovered
    changes = plan_mcp(_canonical(), tools)
    if args.skills:
        changes.extend(plan_skills(selected))
    if args.prompts:
        changes.extend(plan_prompts(selected))
    return changes


def _show(changes: list[Change], apply: bool) -> None:
    print(f"{'Apply' if apply else 'Preview'}: {len(changes)} file(s) to change")
    for change in changes:
        action = (
            "create" if change.before is None else ("remove" if change.after is None else "update")
        )
        print(f"  {action}: {change.path}")


def _execute(args: argparse.Namespace) -> None:
    if args.apply:
        with sync_lock(Path(AI_SYNC_DIR)):
            changes = _plan(args)
            _show(changes, True)
            snapshot = apply_changes(changes, Path(BACKUP_DIR))
            if snapshot:
                print(f"Snapshot: {snapshot.name}")
    else:
        _show(_plan(args), False)
        print("No files written. Add --apply to save after reviewing the target paths.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version", action="version", version=VERSION)
    parser.add_argument("--home", type=Path, help="Runtime hub (AI_SYNC_HOME or ~/.ai-sync)")
    parser.add_argument(
        "--user-home", type=Path, help="Override the agent home, e.g. for a sandbox"
    )
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("init", help="Create an empty runtime hub without importing private configs")
    sub.add_parser("status", help="List config files without printing secrets")
    for command in ("sync", "watch"):
        child = sub.add_parser(command)
        child.add_argument("--apply", action="store_true", help="Actually write planned changes")
        child.add_argument("--tools", help="Comma-separated targets; default: existing configs")
        child.add_argument("--skills", action="store_true", help="Also copy hub skills additively")
        child.add_argument(
            "--prompts", action="store_true", help="Also update managed instructions"
        )
        if command == "watch":
            child.add_argument("--interval", type=int, default=30, help="Poll seconds (minimum 5)")
    restore = sub.add_parser("restore", help="Preview or restore one snapshot")
    restore.add_argument("snapshot")
    restore.add_argument("--apply", action="store_true")
    harvest = sub.add_parser("harvest", help="Import skills from explicitly trusted directories")
    harvest.add_argument("roots", type=Path, nargs="+")
    harvest.add_argument("--apply", action="store_true")
    argv = list(sys.argv[1:] if argv is None else argv)
    argv = [{"--status": "status", "--watch": "watch"}.get(arg, arg) for arg in argv]
    args = parser.parse_args(argv or ["status"])
    if args.command is None:
        parser.print_help()
        return 0
    if args.home is not None or args.user_home is not None:
        configure_paths(args.home or Path(AI_SYNC_DIR), args.user_home or Path(USER_HOME))
    try:
        if args.command == "init":
            with sync_lock(Path(AI_SYNC_DIR)):
                Path(SKILLS_HUB).mkdir(parents=True, exist_ok=True)
            print(f"Runtime hub: {AI_SYNC_DIR}. Add skills, mcp.json or system_prompt.md yourself.")
        elif args.command == "status":
            print(f"AI Sync {VERSION}\nRuntime hub: {AI_SYNC_DIR}")
            for key, path in CONFIG_PATHS.items():
                print(f"  {'present' if Path(path).is_file() else 'absent'}: {key}: {path}")
            print("Presence does not imply synchronization; run sync to preview differences.")
        elif args.command == "sync":
            _execute(args)
        elif args.command == "watch":
            if not args.apply or args.interval < 5:
                raise SyncError("watch requires --apply and an interval of at least 5 seconds")
            print("Watching; press Ctrl+C to stop. No startup task is installed.")
            while True:
                _execute(args)
                time.sleep(args.interval)
        elif args.command == "harvest":
            if args.apply:
                with sync_lock(Path(AI_SYNC_DIR)):
                    changes = plan_harvest(args.roots)
                    _show(changes, True)
                    snapshot = apply_changes(changes, Path(BACKUP_DIR))
                    if snapshot:
                        print(f"Snapshot: {snapshot.name}")
            else:
                _show(plan_harvest(args.roots), False)
        elif args.command == "restore":
            if not re.fullmatch(r"\d{8}T\d{6}-[a-f0-9]{12}", args.snapshot):
                raise SyncError("Invalid snapshot ID; use a directory name from the backups folder")
            snapshot = Path(BACKUP_DIR) / args.snapshot
            if snapshot.is_symlink() or snapshot.resolve().parent != Path(BACKUP_DIR).resolve():
                raise SyncError("Snapshot must be inside the configured backups directory")
            roots = [Path(USER_HOME), Path(AI_SYNC_DIR)]
            roots.extend(Path(path).resolve() for _, path in SKILL_TARGETS)
            if args.apply:
                with sync_lock(Path(AI_SYNC_DIR)):
                    changes = plan_restore(snapshot, roots)
                    _show(changes, True)
                    recovery = apply_changes(changes, Path(BACKUP_DIR))
                    if recovery:
                        print(f"Recovery snapshot: {recovery.name}")
            else:
                _show(plan_restore(snapshot, roots), False)
        return 0
    except KeyboardInterrupt:
        print("Stopped.", file=sys.stderr)
        return 130
    except (SyncError, OSError, UnicodeError) as error:
        print(f"Error: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
