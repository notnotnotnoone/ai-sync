import json
from pathlib import Path

import pytest

import ai_sync_engine as engine
from sync_storage import SyncError, apply_changes


@pytest.fixture
def configured(tmp_path, monkeypatch):
    engine.configure_paths(tmp_path / "hub", tmp_path / "user")
    monkeypatch.setattr(engine, "CONFIG_PATHS", dict(engine.CONFIG_PATHS))
    return tmp_path


def put(key, value):
    path = Path(engine.CONFIG_PATHS[key])
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(value, encoding="utf-8")
    return path


def test_conflicting_server_names_fail_without_silent_winner(configured):
    put("claude_json", '{"mcpServers":{"demo":{"command":"one"}}}')
    put("codex_toml", '[mcp_servers.demo]\ncommand = "two"\n')
    with pytest.raises(SyncError, match="Conflicting"):
        engine.load_canonical_mcps()


def test_malformed_target_aborts_entire_plan(configured):
    original = put("claude_json", "{}")
    bad = put("opencode_json", "{broken json")
    with pytest.raises(SyncError, match="parse"):
        engine.plan_mcp({"demo": {"command": "demo"}})
    assert original.read_text() == "{}"
    assert bad.read_text() == "{broken json"


def test_repeated_sync_makes_no_changes(configured):
    put("claude_json", "{}")
    canonical = {"demo": {"command": "demo", "args": ["--stdio"]}}
    changes = engine.plan_mcp(canonical)
    apply_changes(changes, Path(engine.BACKUP_DIR))
    assert engine.plan_mcp(canonical) == []


def test_sse_to_codex_fails_instead_of_silently_changing_transport(configured):
    put("codex_toml", "")
    with pytest.raises(SyncError, match="SSE"):
        engine.plan_mcp({"demo": {"transport": "sse", "url": "https://example.invalid/sse"}})


def test_http_headers_translate_without_removing_native_metadata(configured):
    put("codex_toml", '[mcp_servers.demo]\nurl="https://old.invalid"\nstartup_timeout_sec=25\n')
    changes = engine.plan_mcp(
        {
            "demo": {
                "url": "https://example.invalid/mcp",
                "headers": {"X-Example": "literal"},
            }
        }
    )
    apply_changes(changes, Path(engine.BACKUP_DIR))
    import tomllib

    server = tomllib.loads(Path(engine.CONFIG_PATHS["codex_toml"]).read_text())["mcp_servers"][
        "demo"
    ]
    assert server["http_headers"] == {"X-Example": "literal"}
    assert server["startup_timeout_sec"] == 25


def test_gemini_http_uses_httpurl(configured):
    target = put("gemini_mcp", '{"theme":"keep"}')
    apply_changes(
        engine.plan_mcp({"demo": {"url": "https://example.invalid/mcp"}}), Path(engine.BACKUP_DIR)
    )
    value = json.loads(target.read_text())
    assert value["mcpServers"]["demo"]["httpUrl"] == "https://example.invalid/mcp"
    assert "url" not in value["mcpServers"]["demo"]
    assert value["theme"] == "keep"


def test_prompt_sync_preserves_personal_instructions_and_is_idempotent(configured):
    source = Path(engine.SYSTEM_PROMPT_SRC)
    source.parent.mkdir(parents=True)
    source.write_text("Shared instructions")
    target = Path(engine.PROMPT_TARGETS[0][1])
    target.parent.mkdir(parents=True)
    target.write_text("My personal instructions\n")
    changes = engine.plan_prompts({"claude"})
    apply_changes(changes, Path(engine.BACKUP_DIR))
    assert target.read_text().startswith("My personal instructions\n")
    assert "Shared instructions" in target.read_text()
    assert engine.plan_prompts({"claude"}) == []


def test_skill_copy_never_deletes_existing_directory_or_extra_files(configured):
    hub = Path(engine.SKILLS_HUB)
    (hub / "demo").mkdir(parents=True)
    (hub / "demo" / "SKILL.md").write_text("new")
    target = Path(engine.SKILL_TARGETS[0][1])
    (target / "personal").mkdir(parents=True)
    (target / "personal" / "SKILL.md").write_text("keep")
    apply_changes(engine.plan_skills({"claude"}), Path(engine.BACKUP_DIR))
    assert (target / "personal" / "SKILL.md").read_text() == "keep"
    assert (target / "demo" / "SKILL.md").read_text() == "new"


def test_plugin_skills_with_conflicting_names_are_rejected(configured):
    roots = [configured / "plugin-one", configured / "plugin-two"]
    for index, root in enumerate(roots):
        (root / "same").mkdir(parents=True)
        (root / "same" / "SKILL.md").write_text(str(index))
    with pytest.raises(SyncError, match="collision"):
        engine.plan_harvest(roots)


def test_provider_overlay_syncs_only_to_single_tool(configured):
    hub = Path(engine.SKILLS_HUB)
    (hub / "common").mkdir(parents=True)
    (hub / "common" / "SKILL.md").write_text("common")
    providers = Path(engine.AI_SYNC_DIR) / "_providers"
    (providers / "claude" / "claude-only").mkdir(parents=True)
    (providers / "claude" / "claude-only" / "SKILL.md").write_text("claude")
    claude_target = Path(dict(engine.SKILL_TARGETS)["claude"])
    codex_target = Path(dict(engine.SKILL_TARGETS)["codex"])
    apply_changes(engine.plan_skills({"claude", "codex"}), Path(engine.BACKUP_DIR))
    assert (claude_target / "common" / "SKILL.md").read_text() == "common"
    assert (claude_target / "claude-only" / "SKILL.md").read_text() == "claude"
    assert (codex_target / "common" / "SKILL.md").read_text() == "common"
    assert not (codex_target / "claude-only").exists()


def test_manifest_allowlist_blocks_unlisted_downloads(configured):
    hub = Path(engine.SKILLS_HUB)
    (hub / "keep").mkdir(parents=True)
    (hub / "keep" / "SKILL.md").write_text("keep")
    (hub / "bulk-download").mkdir(parents=True)
    (hub / "bulk-download" / "SKILL.md").write_text("junk")
    Path(engine.AI_SYNC_DIR, "skills.manifest").write_text("keep\n")
    target = Path(dict(engine.SKILL_TARGETS)["claude"])
    apply_changes(engine.plan_skills({"claude"}), Path(engine.BACKUP_DIR))
    assert (target / "keep" / "SKILL.md").read_text() == "keep"
    assert not (target / "bulk-download").exists()


def test_jsonc_sibling_is_not_shadowed_by_new_json(configured):
    target = Path(engine.CONFIG_PATHS["opencode_json"])
    target.parent.mkdir(parents=True)
    target.with_suffix(".jsonc").write_text('{/* existing */ "mcp":{}}')
    with pytest.raises(SyncError, match="JSONC"):
        engine.plan_mcp({"demo": {"command": "demo"}}, {"opencode"})
    assert not target.exists()


@pytest.mark.parametrize(
    "server",
    [
        {"command": "demo", "transport": []},
        {"url": "http://["},
        {"command": "demo", "env": None},
        {"command": "demo", "args": None},
    ],
)
def test_malformed_connection_fields_fail_with_actionable_error(configured, server):
    with pytest.raises(SyncError):
        engine.plan_mcp({"demo": server}, {"claude"})
    assert not Path(engine.CONFIG_PATHS["claude_json"]).exists()


def test_empty_canonical_headers_clear_old_credentials(configured):
    target = put(
        "claude_json",
        json.dumps(
            {
                "mcpServers": {
                    "demo": {
                        "type": "http",
                        "url": "https://old.invalid/mcp",
                        "headers": {"Authorization": "stale-private-token"},
                    }
                }
            }
        ),
    )
    apply_changes(
        engine.plan_mcp({"demo": {"url": "https://new.invalid/mcp", "headers": {}}}),
        Path(engine.BACKUP_DIR),
    )
    server = json.loads(target.read_text())["mcpServers"]["demo"]
    assert "headers" not in server
    assert "http_headers" not in server


@pytest.mark.parametrize("key", ["claude_json", "gemini_mcp"])
def test_duplicate_json_keys_abort_without_collapsing_personal_data(configured, key):
    target = put(key, '{"personal":"keep","personal":"other"}')
    before = target.read_bytes()
    with pytest.raises(SyncError, match="Duplicate"):
        engine.plan_mcp({"demo": {"command": "demo"}})
    assert target.read_bytes() == before


def test_duplicate_canonical_server_names_are_rejected(configured):
    hub = Path(engine.AI_SYNC_DIR)
    hub.mkdir()
    (hub / "mcp.json").write_text('{"demo":{"command":"one"},"demo":{"command":"two"}}')
    with pytest.raises(SyncError, match="Duplicate"):
        engine._canonical()


def test_disabled_source_cannot_be_lost_by_discovery_order(configured):
    put("claude_json", '{"mcpServers":{"demo":{"command":"demo","args":[]}}}')
    put("opencode_json", '{"mcp":{"demo":{"type":"local","command":["demo"],"enabled":false}}}')
    canonical = engine.load_canonical_mcps()
    assert canonical["demo"]["enabled"] is False
    with pytest.raises(SyncError, match="Disabled"):
        engine.plan_mcp(canonical, {"codex"})


def test_transport_change_clears_stale_gemini_type(configured):
    target = put("gemini_mcp", '{"mcpServers":{"demo":{"command":"demo","type":"stdio"}}}')
    apply_changes(
        engine.plan_mcp({"demo": {"url": "https://example.invalid/mcp"}}), Path(engine.BACKUP_DIR)
    )
    assert "type" not in json.loads(target.read_text())["mcpServers"]["demo"]


def test_endpoint_change_cannot_reuse_native_authentication(configured):
    target = put(
        "codex_toml",
        '[mcp_servers.demo]\nurl="https://old.invalid/mcp"\nbearer_token_env_var="PRIVATE_TOKEN"\n',
    )
    before = target.read_bytes()
    with pytest.raises(SyncError, match="authentication"):
        engine.plan_mcp({"demo": {"url": "https://new.invalid/mcp"}})
    assert target.read_bytes() == before
