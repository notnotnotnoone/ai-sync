import json
import os
import subprocess
from pathlib import Path

import pytest

from sync_storage import Change, SyncError, apply_changes, plan_restore


def test_apply_creates_byte_exact_backup_and_restore_preserves_original(tmp_path):
    target = tmp_path / "settings.json"
    before = b'{\r\n  "original": true\r\n}\r\n'
    target.write_bytes(before)
    backup = apply_changes([Change(target, before, b'{"changed": true}')], tmp_path / "backups")
    assert target.read_bytes() == b'{"changed": true}'
    assert backup is not None
    apply_changes(plan_restore(backup, [tmp_path]), tmp_path / "backups")
    assert target.read_bytes() == before


def test_failed_backup_never_changes_original(tmp_path, monkeypatch):
    import sync_storage

    target = tmp_path / "config.json"
    target.write_bytes(b"original")

    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(sync_storage, "atomic_write", fail)
    with pytest.raises(OSError, match="disk full"):
        apply_changes([Change(target, b"original", b"new")], tmp_path / "backups")
    assert target.read_bytes() == b"original"


def test_concurrent_edit_aborts_before_changing_any_file(tmp_path):
    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"original")
    second.write_bytes(b"external edit")
    with pytest.raises(SyncError, match="changed"):
        apply_changes(
            [
                Change(first, b"original", b"new"),
                Change(second, b"original", b"new"),
            ],
            tmp_path / "backups",
        )
    assert first.read_bytes() == b"original"
    assert second.read_bytes() == b"external edit"


def test_restore_refuses_to_overwrite_later_user_edit(tmp_path):
    target = tmp_path / "config"
    target.write_bytes(b"original")
    backup = apply_changes([Change(target, b"original", b"new")], tmp_path / "backups")
    target.write_bytes(b"my later edit")
    with pytest.raises(SyncError, match="changed"):
        plan_restore(backup, [tmp_path])
    assert target.read_bytes() == b"my later edit"


def test_failed_second_write_rolls_back_first(tmp_path, monkeypatch):
    import sync_storage

    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    real_write = sync_storage.atomic_write

    def fail_second(path, content, **kwargs):
        if Path(path) == second and content == b"new two":
            raise OSError("destination unavailable")
        real_write(path, content, **kwargs)

    monkeypatch.setattr(sync_storage, "atomic_write", fail_second)
    with pytest.raises(SyncError, match="rolled back"):
        apply_changes(
            [
                Change(first, b"one", b"new one"),
                Change(second, b"two", b"new two"),
            ],
            tmp_path / "backups",
        )
    assert first.read_bytes() == b"one"
    assert second.read_bytes() == b"two"


def test_restore_rejects_tampered_backup_and_outside_target(tmp_path):
    target = tmp_path / "allowed" / "config"
    target.parent.mkdir()
    target.write_bytes(b"original")
    backup = apply_changes([Change(target, b"original", b"new")], tmp_path / "backups")
    manifest = json.loads((backup / "manifest.json").read_text())
    (backup / manifest["entries"][0]["backup"]).write_bytes(b"tampered")
    with pytest.raises(SyncError, match="integrity"):
        plan_restore(backup, [target.parent])
    with pytest.raises(SyncError, match="outside"):
        plan_restore(backup, [tmp_path / "elsewhere"])


def test_restoring_new_file_removes_only_that_file(tmp_path):
    target = tmp_path / "new"
    backup = apply_changes([Change(target, None, b"new")], tmp_path / "backups")
    apply_changes(plan_restore(backup, [tmp_path]), tmp_path / "backups")
    assert not target.exists()
    assert (backup / "manifest.json").is_file()


def test_interrupted_apply_rolls_back_written_files(tmp_path, monkeypatch):
    import sync_storage

    first, second = tmp_path / "first", tmp_path / "second"
    first.write_bytes(b"one")
    second.write_bytes(b"two")
    real_write = sync_storage.atomic_write

    def interrupt_second(path, content, **kwargs):
        if Path(path) == second and content == b"new two":
            raise KeyboardInterrupt
        real_write(path, content, **kwargs)

    monkeypatch.setattr(sync_storage, "atomic_write", interrupt_second)
    with pytest.raises(KeyboardInterrupt):
        apply_changes(
            [
                Change(first, b"one", b"new one"),
                Change(second, b"two", b"new two"),
            ],
            tmp_path / "backups",
        )
    assert first.read_bytes() == b"one"
    assert second.read_bytes() == b"two"


def test_directory_link_retargeted_since_plan_aborts_apply(tmp_path):
    first, second, link = tmp_path / "one", tmp_path / "two", tmp_path / "link"
    first.mkdir()
    second.mkdir()
    for directory in (first, second):
        (directory / "config").write_bytes(b"same original")

    def create_link(target):
        assert target.resolve().is_relative_to(tmp_path.resolve())
        assert link.absolute().is_relative_to(tmp_path.resolve())
        if os.name == "nt":
            subprocess.run(
                ["cmd", "/d", "/c", "mklink", "/J", str(link), str(target)],
                check=True,
                capture_output=True,
            )
        else:
            link.symlink_to(target, target_is_directory=True)

    create_link(first)
    change = Change(link / "config", b"same original", b"new")
    if os.name == "nt":
        os.rmdir(link)  # Remove only the verified temporary junction, never its target.
    else:
        link.unlink()
    create_link(second)
    with pytest.raises(SyncError, match="target changed"):
        apply_changes([change], tmp_path / "backups")
    assert (first / "config").read_bytes() == b"same original"
    assert (second / "config").read_bytes() == b"same original"
