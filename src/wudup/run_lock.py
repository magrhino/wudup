"""Kernel locks that show whether the process behind an update run is alive.

Each run holds an exclusive ``flock`` on its own file beside the database. The
kernel drops the lock however the process ends, including SIGKILL and power
loss, and it works between containers that share the database folder, where
process IDs mean nothing. Commands the run started inherit the lock, so a run
also counts as alive while a Docker command it left behind is still working.
"""

from __future__ import annotations

import errno
import fcntl
import os
import re
import secrets
from contextlib import suppress
from pathlib import Path

from .file_ops import OwnerConfig, apply_configured_owner

_TOKEN_RE = re.compile(r"[0-9a-f]{32}", re.ASCII)


class RunLock:
    """An acquired run lock; ``release`` removes its file."""

    def __init__(self, path: Path, token: str, descriptor: int) -> None:
        self.path = path
        self.token = token
        self.descriptor = descriptor

    def release(self) -> None:
        if self.descriptor < 0:
            return
        with suppress(OSError):
            self.path.unlink(missing_ok=True)
        os.close(self.descriptor)
        self.descriptor = -1


class RunLockUnknown(RuntimeError):
    """Raised when WUDup cannot tell whether a run's process is alive."""


def _lock_path(db_path: Path, token: str) -> Path:
    return db_path.with_name(f".{db_path.name}.run-{token}.lock")


def acquire_run_lock(db_path: Path, owner: OwnerConfig) -> RunLock | None:
    """Create and hold a new run's lock, or return None where locks do not work."""
    if str(db_path) == ":memory:":
        return None
    token = secrets.token_hex(16)
    path = _lock_path(db_path, token)
    try:
        descriptor = os.open(
            path, os.O_RDWR | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600
        )
    except OSError:
        return None
    lock = RunLock(path, token, descriptor)
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
        apply_configured_owner(path, owner)
    except OSError:
        lock.release()
        return None
    return lock


def take_over_run_lock(db_path: Path, token: str) -> RunLock | None:
    """Take a dead run's lock, or return None while its run is still alive.

    A missing file means the run is gone: it is created before the run is
    recorded and removed only after the run ended. Raises ``RunLockUnknown``
    when the lock cannot be checked.
    """
    if not _TOKEN_RE.fullmatch(token):
        raise RunLockUnknown("the run did not record a usable lock")
    path = _lock_path(db_path, token)
    try:
        descriptor = os.open(path, os.O_RDWR | os.O_NOFOLLOW)
    except FileNotFoundError:
        return RunLock(path, token, -1)
    except OSError as exc:
        raise RunLockUnknown(str(exc)) from exc
    try:
        fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as exc:
        os.close(descriptor)
        if exc.errno in {errno.EWOULDBLOCK, errno.EACCES}:
            return None
        raise RunLockUnknown(str(exc)) from exc
    return RunLock(path, token, descriptor)


def run_lock_is_dead(db_path: Path, token: str) -> bool:
    """Return whether a run's process is gone, leaving its lock file in place."""
    lock = take_over_run_lock(db_path, token)
    if lock is None:
        return False
    if lock.descriptor >= 0:
        os.close(lock.descriptor)
    return True
