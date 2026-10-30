"""Byte-preserving snapshots and guarded, individually atomic file replacements."""

from __future__ import annotations

import hashlib
import json
import os
import stat
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path


class SyncError(RuntimeError):
    """An actionable error which must prevent a successful sync exit status."""


def parse_json(text: str):
    """Reject ambiguous objects and non-JSON numeric constants recursively."""

    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise SyncError("Duplicate JSON object key; resolve ambiguity before syncing")
            result[key] = value
        return result

    def reject_constant(value):
        raise SyncError("Non-finite numeric constants are not valid JSON")

    return json.loads(text, object_pairs_hook=unique, parse_constant=reject_constant)


def read_bytes(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def digest(content: bytes | None) -> str | None:
    return hashlib.sha256(content).hexdigest() if content is not None else None


@dataclass(frozen=True)
class Change:
    path: Path
    before: bytes | None
    after: bytes | None
    resolved: Path = field(init=False, repr=False)

    def __post_init__(self):
        object.__setattr__(self, "resolved", self.path.resolve())


def atomic_write(path: Path, content: bytes, *, mode: int = 0o600) -> None:
    """Flush a sibling temporary file before replacement; retain existing file mode."""
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        mode = stat.S_IMODE(path.stat().st_mode)
    fd, temporary = tempfile.mkstemp(prefix=f".{path.name}.", dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(content)
            stream.flush()
            os.fsync(stream.fileno())
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


@contextmanager
def sync_lock(home: Path) -> Iterator[None]:
    """Serialize this tool's writers. Never guess whether another process is stale."""
    home.mkdir(parents=True, exist_ok=True)
    lock = home / ".sync.lock"
    try:
        fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError as error:
        raise SyncError(
            f"Another sync holds {lock}. If it crashed, stop all watchers before removing the lock."
        ) from error
    try:
        with os.fdopen(fd, "w") as stream:
            stream.write(str(os.getpid()))
        yield
    finally:
        lock.unlink(missing_ok=True)


def _check(change: Change) -> None:
    if change.path.resolve() != change.resolved:
        raise SyncError(f"Directory target changed since planning: {change.path}")
    if change.path.is_symlink():
        raise SyncError(f"Refusing a symlink file target: {change.path}")
    if read_bytes(change.path) != change.before:
        raise SyncError(f"File changed since preview; retry: {change.path}")


def _write(change: Change) -> None:
    if change.after is None:
        change.path.unlink(missing_ok=True)
    else:
        atomic_write(change.path, change.after)


def apply_changes(changes: list[Change], backup_root: Path) -> Path | None:
    """Back up every original before touching targets; compensate on ordinary failures.

    Callers must hold sync_lock. External applications don't honor our lock, so
    compare the bytes again immediately before each replacement. This is not a
    cross-process filesystem compare-and-swap or a crash-atomic multi-file commit.
    """
    changes = [change for change in changes if change.before != change.after]
    if not changes:
        return None
    paths = [change.resolved for change in changes]
    if len(set(paths)) != len(paths):
        raise SyncError("The plan contains duplicate destinations")
    for change in changes:
        _check(change)
    snapshot = backup_root / (
        datetime.now(UTC).strftime("%Y%m%dT%H%M%S") + "-" + uuid.uuid4().hex[:12]
    )
    snapshot.mkdir(parents=True, mode=0o700)
    entries = []
    for index, change in enumerate(changes):
        backup_name = f"{index}.bin" if change.before is not None else None
        if backup_name:
            atomic_write(snapshot / backup_name, change.before)
        entries.append(
            {
                "path": str(change.path.absolute()),
                "resolved": str(change.resolved),
                "backup": backup_name,
                "before": digest(change.before),
                "after": digest(change.after),
            }
        )
    manifest = {"version": 1, "status": "prepared", "entries": entries}

    def save_manifest() -> None:
        atomic_write(snapshot / "manifest.json", json.dumps(manifest, indent=2).encode())

    save_manifest()
    applied = []
    try:
        for change in changes:
            _check(change)
            _write(change)
            applied.append(change)
        manifest["status"] = "complete"
        save_manifest()
    except (OSError, SyncError, KeyboardInterrupt) as error:
        failures = []
        for change in reversed(applied):
            try:
                reverse = Change(change.path, change.after, change.before)
                if reverse.resolved != change.resolved:
                    raise SyncError(f"Directory target changed during rollback: {change.path}")
                _check(reverse)
                _write(reverse)
            except (OSError, SyncError):
                failures.append(str(change.path))
        manifest["status"] = "rollback_incomplete" if failures else "rolled_back"
        try:
            save_manifest()
        except OSError:
            pass  # The prepared manifest and original blobs still permit recovery.
        if failures:
            raise SyncError(
                f"Sync failed; rollback incomplete for {failures}. Snapshot: {snapshot}"
            ) from error
        if isinstance(error, KeyboardInterrupt):
            raise
        raise SyncError(
            f"Sync failed and changes were rolled back. Snapshot: {snapshot}"
        ) from error
    return snapshot


def plan_restore(snapshot: Path, allowed_roots: list[Path]) -> list[Change]:
    """Validate the entire snapshot before returning any reverse changes."""
    try:
        manifest = parse_json((snapshot / "manifest.json").read_text(encoding="utf-8"))
        if manifest["version"] != 1 or not isinstance(manifest["entries"], list):
            raise ValueError("unsupported snapshot format")
        result = []
        for entry in manifest["entries"]:
            target = Path(entry["path"])
            resolved = target.resolve()
            if not target.is_absolute() or not any(
                resolved.is_relative_to(root.resolve()) for root in allowed_roots
            ):
                raise SyncError(f"Snapshot target is outside configured roots: {target}")
            if resolved != Path(entry["resolved"]):
                raise SyncError(f"Directory target changed since sync: {target}")
            if target.is_symlink():
                raise SyncError(f"Refusing a symlink file target: {target}")
            name = entry["backup"]
            if name is not None and (
                not isinstance(name, str)
                or not name.endswith(".bin")
                or not name[:-4].isdigit()
                or (snapshot / name).is_symlink()
            ):
                raise SyncError("Invalid snapshot backup filename")
            before = (snapshot / name).read_bytes() if name is not None else None
            if digest(before) != entry["before"]:
                raise SyncError(f"Snapshot integrity check failed: {snapshot}")
            current = read_bytes(target)
            if current == before:
                continue  # Already restored, or this entry was never applied.
            if digest(current) != entry["after"]:
                raise SyncError(f"File changed after sync; refusing restore: {target}")
            result.append(Change(target, current, before))
        return result
    except (KeyError, TypeError, ValueError) as error:
        raise SyncError(f"Invalid snapshot manifest: {snapshot}") from error
