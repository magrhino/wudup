"""The Claude API key saved from Settings, in a private file beside the database.

It is not in SQLite, so database copies and backups never contain it. Only this
module reads, writes, or removes the file.
"""

from __future__ import annotations

import os
import stat
from contextlib import suppress
from pathlib import Path

from .file_ops import fsync_directory

_KEY_FILE_NAME = "wudup-claude-api-key"
_MAX_BYTES = 4_096

# Callers change the file only while holding the database write lock, so one name for
# the unfinished copy is enough and a copy left by a crash is always found.


def saved_key_path(db_path: Path) -> Path:
    return db_path.parent / _KEY_FILE_NAME


def _partial_path(db_path: Path) -> Path:
    return db_path.parent / f".{_KEY_FILE_NAME}.partial"


def read_saved_key(db_path: Path) -> str:
    """Return the saved key, or an empty string when none is saved."""

    try:
        # Never follow a link, or wait on something that is not a file.
        fd = os.open(
            saved_key_path(db_path), os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
        )
    except FileNotFoundError:
        return ""
    with os.fdopen(fd, "rb") as key_file:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise OSError("The saved Claude API key is not a regular file")
        data = key_file.read(_MAX_BYTES + 1)
    try:
        key = data.decode("ascii").strip()
    except UnicodeDecodeError:
        key = ""
    if not key or len(data) > _MAX_BYTES:
        raise OSError("The saved Claude API key file is damaged")
    return key


def write_saved_key(db_path: Path, key: str) -> None:
    """Replace the saved key. The file is private before the key is written."""

    path = saved_key_path(db_path)
    partial = _partial_path(db_path)
    partial.unlink(missing_ok=True)
    fd = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="ascii") as key_file:
            os.fchmod(fd, 0o600)
            # Root may be maintaining files that belong to OUT_UID.
            if os.geteuid() == 0:
                owner = db_path.stat()
                os.fchown(fd, owner.st_uid, owner.st_gid)
            key_file.write(f"{key}\n")
            key_file.flush()
            os.fsync(fd)
        os.replace(partial, path)
    except BaseException:
        with suppress(OSError):
            partial.unlink(missing_ok=True)
        raise
    fsync_directory(path.parent)


def delete_saved_key(db_path: Path) -> None:
    path = saved_key_path(db_path)
    path.unlink(missing_ok=True)
    _partial_path(db_path).unlink(missing_ok=True)
    fsync_directory(path.parent)
