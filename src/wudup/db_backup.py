"""Backup copies of the WUDup database made before a schema upgrade."""

from __future__ import annotations

import logging
import os
import re
import sqlite3
import stat
from collections.abc import Callable, Iterator
from contextlib import closing, contextmanager, suppress
from pathlib import Path

from .db_errors import DatabaseError, DatabaseUpgradeError
from .file_ops import fsync_directory

LOGGER = logging.getLogger(__name__)
# Raises unless the tables match the given schema version. Passed in because
# db_schema.py, which owns the schemas, imports this module.
SchemaCheck = Callable[[sqlite3.Connection, int], None]
KEPT_BACKUPS = 2
RESTORE_STEPS = (
    "To restore, stop WUDup, move the database file and any -wal, -shm, and "
    "-journal files next to it away, then copy the backup to the database file name."
)
_SIDECAR_SUFFIXES = ("", "-wal", "-shm", "-journal")


class DamagedDatabaseError(sqlite3.DatabaseError):
    """The copied database failed SQLite's own consistency check."""


def is_damaged_database_error(exc: BaseException) -> bool:
    """Return whether SQLite reported a corrupt, truncated, or non-SQLite file."""

    if isinstance(exc, DamagedDatabaseError):
        return True
    code = getattr(exc, "sqlite_errorcode", None)
    return isinstance(code, int) and code & 0xFF in (
        sqlite3.SQLITE_CORRUPT,
        sqlite3.SQLITE_NOTADB,
    )


def connection_path(conn: sqlite3.Connection) -> Path | None:
    """Return the main database file, or None for an in-memory database."""

    with closing(conn.execute("PRAGMA database_list")) as cursor:
        filename = next((row[2] for row in cursor if row[1] == "main"), "")
    return Path(filename) if filename else None


def newest_backup(db_path: Path, *, check_schema: SchemaCheck) -> Path | None:
    """Return the newest intact backup that this WUDup version can open."""

    try:
        backups = _backups_newest_first(db_path)
    except OSError:
        return None
    for version, path in backups:
        try:
            _check_backup(path, version, check_schema)
        except Exception as exc:  # noqa: BLE001 - any failure only skips this file
            # This runs while explaining another error, which must still be shown.
            LOGGER.warning("Skipped unusable database backup %s: %s", path.name, exc)
        else:
            return path
    return None


def _check_backup(path: Path, version: int, check_schema: SchemaCheck) -> None:
    """Raise unless the file is an intact database of the version in its name."""

    # immutable reads this one file only, as a restore would, and never creates
    # or changes -wal, -shm, or -journal files.
    uri = f"{path.absolute().as_uri()}?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        with closing(conn.execute("PRAGMA user_version")) as cursor:
            actual = int(cursor.fetchone()[0])
        if actual != version:
            raise DatabaseError(f"its schema version is {actual}, not {version}")
        check_schema(conn, version)
        _quick_check(conn)


def newer_schema_error(
    conn: sqlite3.Connection,
    version: int,
    *,
    supported_version: int,
    check_schema: SchemaCheck,
) -> DatabaseUpgradeError:
    """Explain a database this version cannot read and name a usable backup."""

    path = connection_path(conn)
    backup = newest_backup(path, check_schema=check_schema) if path else None
    restore = (
        f"restore the backup {backup.name} from the same folder"
        if backup
        else "restore a copy of the database made before the upgrade"
    )
    return DatabaseUpgradeError(
        "The database was last used by a newer WUDup version, and this older "
        "version cannot read it. Use the newer WUDup image again, or "
        f"{restore}. {RESTORE_STEPS} "
        f"(Unsupported database schema version: {version}; "
        f"this WUDup supports up to {supported_version}.)"
    )


def back_up_before_upgrade(conn: sqlite3.Connection, version: int) -> Path | None:
    """Back up a database file, or stop the upgrade with a clear error.

    Call it under the write lock, before the first schema change.
    """

    path = connection_path(conn)
    if path is None:
        return None
    try:
        return back_up_database(path, version)
    except (OSError, sqlite3.Error) as exc:
        if is_damaged_database_error(exc):
            raise
        reason = exc.strerror if isinstance(exc, OSError) else None
        raise DatabaseUpgradeError(
            "WUDup could not back up its database, so it did not upgrade it. "
            "The database was not changed. Check that the database folder is "
            "writable and its disk has free space, then start WUDup again. "
            f"(Reason: {reason or exc})"
        ) from exc


@contextmanager
def explain_failed_upgrade(backup: Path | None) -> Iterator[None]:
    """Turn a failed migration step into an error that says how to continue.

    Use it inside the migration transaction, which then rolls every step back.
    """

    try:
        yield
    except (sqlite3.Error, DatabaseError) as exc:
        if is_damaged_database_error(exc):
            raise
        saved = f" A backup from before the upgrade is in {backup.name}." if backup else ""
        raise DatabaseUpgradeError(
            "The database upgrade failed and was undone, so the database is still "
            "at its previous version with its data unchanged. Go back to the "
            f"previous WUDup image, which can still open it.{saved} If the reason "
            "is a full or read-only disk, fix that and start this version again "
            f"instead. (Reason: {exc})"
        ) from exc


def back_up_database(db_path: Path, version: int) -> Path:
    """Copy the committed database next to itself and drop older backups.

    The caller must hold the write lock and must not have written yet. SQLite
    cannot copy from a connection with an open write transaction, so a second
    connection reads the committed state. One name per schema version means a
    restart loop replaces its own backup instead of pushing out older ones.
    """

    backup = db_path.with_name(f"{db_path.name}.schema-v{version}.bak")
    partial = backup.with_name(f"{backup.name}.partial")
    _remove_partial(partial)
    try:
        _create_private_file(partial, like=db_path)
        _copy_database(db_path, partial)
        os.replace(partial, backup)
        # Without this, a power cut could keep the upgrade but lose the backup.
        fsync_directory(backup.parent)
    except BaseException:
        with suppress(OSError):
            _remove_partial(partial)
        raise
    _remove_old_backups(db_path, keep=backup)
    return backup


def _create_private_file(path: Path, *, like: Path) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.fchmod(fd, 0o600)
        # Root may be maintaining a database that belongs to OUT_UID.
        if os.geteuid() == 0:
            owner = like.stat()
            os.fchown(fd, owner.st_uid, owner.st_gid)
    finally:
        os.close(fd)


def _copy_database(source_path: Path, target_path: Path) -> None:
    with (
        closing(sqlite3.connect(source_path, timeout=5.0)) as source,
        closing(sqlite3.connect(target_path, timeout=5.0)) as target,
    ):
        source.backup(target)
        # Leave one self-contained file that needs no WAL to restore.
        target.execute("PRAGMA journal_mode = DELETE").close()
        _quick_check(target)


def _quick_check(conn: sqlite3.Connection) -> None:
    with closing(conn.execute("PRAGMA quick_check(1)")) as cursor:
        result = str(cursor.fetchone()[0])
    if result != "ok":
        raise DamagedDatabaseError(result)


def _remove_partial(partial: Path) -> None:
    for suffix in _SIDECAR_SUFFIXES:
        Path(f"{partial}{suffix}").unlink(missing_ok=True)


def _backups_newest_first(db_path: Path) -> list[tuple[int, Path]]:
    pattern = re.compile(re.escape(db_path.name) + r"\.schema-v(\d+)\.bak")
    found: list[tuple[int, int, Path]] = []
    for path in db_path.parent.iterdir():
        match = pattern.fullmatch(path.name)
        if match is None:
            continue
        try:
            metadata = path.lstat()
        except FileNotFoundError:
            # Another startup replaced or removed it after the listing.
            continue
        if stat.S_ISREG(metadata.st_mode):
            found.append((metadata.st_mtime_ns, int(match[1]), path))
    return [(version, path) for _, version, path in sorted(found, reverse=True)]


def _remove_old_backups(db_path: Path, *, keep: Path) -> None:
    try:
        others = [path for _, path in _backups_newest_first(db_path) if path != keep]
        for path in others[KEPT_BACKUPS - 1 :]:
            path.unlink(missing_ok=True)
    except OSError as exc:
        # The new backup is safe, so a leftover old one must not block startup.
        LOGGER.warning("Could not delete an old WUDup database backup: %s", exc)
