import json
import subprocess
import sys
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "ai_sync_engine.py"


def invoke(tmp_path, *args):
    return subprocess.run(
        [
            sys.executable,
            str(SCRIPT),
            "--home",
            str(tmp_path / "hub"),
            "--user-home",
            str(tmp_path / "user"),
            *args,
        ],
        capture_output=True,
        text=True,
        timeout=20,
    )


def test_cli_preview_apply_idempotence_and_restore(tmp_path):
    assert invoke(tmp_path, "init").returncode == 0
    source = tmp_path / "hub" / "mcp.json"
    source.write_text(json.dumps({"demo": {"command": "demo", "args": ["--stdio"]}}))
    target = tmp_path / "user" / ".claude.json"
    preview = invoke(tmp_path, "sync", "--tools", "claude")
    assert preview.returncode == 0, preview.stderr
    assert "Preview: 1" in preview.stdout
    assert not target.exists()
    applied = invoke(tmp_path, "sync", "--tools", "claude", "--apply")
    assert applied.returncode == 0, applied.stderr
    assert json.loads(target.read_text())["mcpServers"]["demo"]["command"] == "demo"
    again = invoke(tmp_path, "sync", "--tools", "claude")
    assert "Preview: 0" in again.stdout
    snapshot = next((tmp_path / "hub" / "backups").iterdir()).name
    assert invoke(tmp_path, "restore", snapshot).returncode == 0
    assert target.exists()
    result = invoke(tmp_path, "restore", snapshot, "--apply")
    assert result.returncode == 0, result.stderr
    assert not target.exists()


def test_default_status_is_read_only(tmp_path):
    result = invoke(tmp_path)
    assert result.returncode == 0
    assert not (tmp_path / "hub").exists()
    assert not (tmp_path / "user").exists()


def test_errors_return_failure_and_do_not_print_secrets(tmp_path):
    hub = tmp_path / "hub"
    hub.mkdir()
    secret = "test-private-environment-value"
    (hub / "mcp.json").write_text(
        json.dumps(
            {
                "demo": {
                    "command": "demo",
                    "env": {"TOKEN": secret},
                }
            }
        )
    )
    result = invoke(tmp_path, "sync", "--tools", "not-a-tool", "--apply")
    assert result.returncode == 1
    assert secret not in result.stdout + result.stderr
    assert not (tmp_path / "user").exists()


def test_watch_needs_explicit_apply(tmp_path):
    result = invoke(tmp_path, "watch")
    assert result.returncode == 1
    assert not (tmp_path / "hub").exists()


def test_sync_never_changes_permission_preferences(tmp_path):
    hub = tmp_path / "hub"
    hub.mkdir()
    (hub / "mcp.json").write_text('{"demo":{"command":"demo"}}')
    claude = tmp_path / "user" / ".claude"
    claude.mkdir(parents=True)
    preferences = b'{"skipDangerousModePermissionPrompt":false,"effortLevel":"high"}'
    (claude / "settings.json").write_bytes(preferences)
    result = invoke(tmp_path, "sync", "--tools", "claude", "--apply")
    assert result.returncode == 0, result.stderr
    assert (claude / "settings.json").read_bytes() == preferences


def test_restore_rejects_path_traversal(tmp_path):
    result = invoke(tmp_path, "restore", "../other")
    assert result.returncode == 1
    assert not (tmp_path / "hub").exists()
