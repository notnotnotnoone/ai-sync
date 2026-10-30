"""Real temporary configs catch the configuration loss found in the initial review."""

import json
import tomllib
from pathlib import Path

import pytest

import ai_sync_engine as engine


@pytest.fixture
def sandbox(tmp_path, monkeypatch):
    paths = {
        key: str(tmp_path / (key + (".toml" if key == "codex_toml" else ".json")))
        for key in (
            "claude_json",
            "codex_toml",
            "gemini_mcp",
            "gemini_ide_mcp",
            "commandcode_mcp",
            "opencode_json",
            "opencode_local_json",
        )
    }
    for key, path in paths.items():
        Path(path).write_text("" if key == "codex_toml" else "{}", encoding="utf-8")
    monkeypatch.setattr(engine, "CONFIG_PATHS", paths)
    monkeypatch.setattr(engine, "AI_SYNC_DIR", str(tmp_path / "hub"))
    monkeypatch.setattr(engine, "BACKUP_DIR", str(tmp_path / "backups"))
    monkeypatch.setattr(engine, "LOG_FILE", str(tmp_path / "sync.log"))
    monkeypatch.setattr(engine, "USER_HOME", str(tmp_path))
    return paths


def remote():
    return {
        "example": {
            "transport": "http",
            "command": "",
            "args": [],
            "env": {},
            "url": "https://example.invalid/mcp",
        }
    }


def test_mcp_sync_preserves_project_trust_and_toml_comments(sandbox):
    path = Path(sandbox["codex_toml"])
    path.write_text('# Keep this comment\n[projects."C:/demo"]\ntrust_level = "trusted"\n')
    engine.write_mcp_to_all_tools(remote())
    result = path.read_text()
    assert tomllib.loads(result)["projects"]["C:/demo"]["trust_level"] == "trusted"
    assert "# Keep this comment" in result


def test_remote_url_survives_every_adapter(sandbox):
    engine.write_mcp_to_all_tools(remote())
    for key, path in sandbox.items():
        value = Path(path).read_text()
        assert "https://example.invalid/mcp" in value, key
        data = tomllib.loads(value) if key == "codex_toml" else json.loads(value)
        servers = data.get("mcpServers", data.get("mcp_servers", data.get("mcp")))
        assert not servers["example"].get("command"), key


def test_disabled_opencode_server_and_private_metadata_survive(sandbox):
    path = Path(sandbox["opencode_json"])
    path.write_text(
        json.dumps(
            {
                "mcp": {
                    "example": {
                        "type": "remote",
                        "url": "https://example.invalid/mcp",
                        "enabled": False,
                        "oauth": {"clientId": "keep-me"},
                    }
                },
                "theme": "system",
            }
        )
    )
    engine.write_mcp_to_all_tools(remote())
    result = json.loads(path.read_text())
    assert result["mcp"]["example"]["enabled"] is False
    assert result["mcp"]["example"]["oauth"] == {"clientId": "keep-me"}
    assert result["theme"] == "system"
