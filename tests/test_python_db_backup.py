from __future__ import annotations

import errno
import os
import re
import sqlite3
import stat
from contextlib import closing
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from tests.web_test_helpers import _web_env

from wudup import db_backup, web_startup
from wudup import web as web_module
from wudup.db import (
    _MIGRATIONS_BY_TARGET_VERSION,
    SCHEMA_VERSION,
    DatabaseError,
    init_db,
    open_db,
)
from wudup.db_schema import validate_schema_version
from wudup.file_ops import fsync_directory


def _set_marker(conn: sqlite3.Connection, value: str) -> None:
    with conn:
        conn.execute(
            "INSERT OR REPLACE INTO web_settings (key, value, updated_at) "
            "VALUES ('marker', ?, 'now')",
            (value,),
        )


def _marker(conn: sqlite3.Connection) -> str:
    return str(
        conn.execute("SELECT value FROM web_settings WHERE key = 'marker'").fetchone()[0]
    )


def _downgrade_to_v14(conn: sqlite3.Connection) -> None:
    with conn:
        conn.execute("DROP TABLE release_skips")
        conn.execute("DELETE FROM schema_migrations WHERE version >= 15")
    conn.execute("PRAGMA user_version = 14")


def _old_database(path: Path, marker: str = "before upgrade") -> Path:
    with open_db(path) as conn:
        init_db(conn)
        _set_marker(conn, marker)
        _downgrade_to_v14(conn)
    return path


def _version(path: Path) -> int:
    with closing(sqlite3.connect(path)) as conn:
        return int(conn.execute("PRAGMA user_version").fetchone()[0])


def _backup(path: Path, version: int = 14) -> Path:
    return path.with_name(f"{path.name}.schema-v{version}.bak")


def _write_backup(path: Path, version: int = 14) -> Path:
    """Leave a real backup, as an earlier upgrade from this version would."""

    backup = _backup(path, version)
    source = path.with_name("backup-source.sqlite")
    _old_database(source)
    with closing(sqlite3.connect(source)) as conn:
        conn.execute(f"PRAGMA user_version = {version}")
    db_backup._copy_database(source, backup)
    for suffix in db_backup._SIDECAR_SUFFIXES:
        Path(f"{source}{suffix}").unlink(missing_ok=True)
    return backup


def _names(path: Path) -> set[str]:
    return {item.name for item in path.parent.iterdir() if ".schema-v" in item.name}


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    return tmp_path.resolve() / "state" / "wudup.sqlite"


def test_upgrade_leaves_a_private_restorable_backup_including_wal_data(
    db_path: Path,
) -> None:
    _old_database(db_path)
    with closing(sqlite3.connect(db_path)) as holder:
        # An open connection keeps the latest commit in the WAL file only.
        holder.execute("PRAGMA wal_autocheckpoint = 0")
        _set_marker(holder, "only in wal")
        assert Path(f"{db_path}-wal").stat().st_size > 0
        with open_db(db_path) as conn:
            init_db(conn)
            _set_marker(conn, "after upgrade")

    backup = _backup(db_path)
    assert _version(db_path) == SCHEMA_VERSION
    assert _names(db_path) == {backup.name}
    assert stat.S_IMODE(backup.stat().st_mode) == 0o600

    restored = db_path.with_name("restored.sqlite")
    restored.write_bytes(backup.read_bytes())
    assert _version(restored) == 14
    with open_db(restored) as conn:
        assert _marker(conn) == "only in wal"
        init_db(conn)
        assert _marker(conn) == "only in wal"
    assert _version(restored) == SCHEMA_VERSION


def test_new_current_and_memory_databases_make_no_backup(db_path: Path) -> None:
    with patch.object(db_backup, "back_up_database") as back_up:
        for _ in range(2):
            with open_db(db_path) as conn:
                init_db(conn)
        # Current schema, but the locked path still backfills this record.
        with open_db(db_path) as conn:
            with conn:
                conn.execute("DELETE FROM schema_migrations WHERE version = 3")
            init_db(conn)
        with open_db(":memory:") as conn:
            init_db(conn)
            _downgrade_to_v14(conn)
            init_db(conn)
    back_up.assert_not_called()
    assert _names(db_path) == set()


def test_only_the_two_newest_backups_are_kept(db_path: Path) -> None:
    _old_database(db_path)
    for age, version in enumerate((13, 11, 12), start=1):
        old = _backup(db_path, version)
        old.write_bytes(b"old")
        os.utime(old, (1_000_000 - age, 1_000_000 - age))
    unrelated = db_path.with_name("wudup.sqlite.schema-v9.bak.mine")
    unrelated.write_bytes(b"keep")

    with open_db(db_path) as conn:
        init_db(conn)

    assert _names(db_path) == {
        _backup(db_path, 14).name,
        _backup(db_path, 13).name,
        unrelated.name,
    }


def test_repeated_upgrade_replaces_the_backup_of_the_same_version(db_path: Path) -> None:
    _old_database(db_path, "first")
    with open_db(db_path) as conn:
        init_db(conn)
        _set_marker(conn, "second")
        _downgrade_to_v14(conn)
        init_db(conn)

    assert _names(db_path) == {_backup(db_path).name}
    with closing(sqlite3.connect(_backup(db_path))) as conn:
        assert _marker(conn) == "second"


def test_cleanup_failure_does_not_block_the_upgrade(db_path: Path, caplog) -> None:
    _old_database(db_path)
    with patch.object(
        db_backup, "_backups_newest_first", side_effect=PermissionError("denied")
    ), open_db(db_path) as conn:
        init_db(conn)
    assert _version(db_path) == SCHEMA_VERSION
    assert "Could not delete an old WUDup database backup" in caplog.text


@pytest.mark.parametrize("step", ["_copy_database", "_create_private_file"])
def test_failed_backup_stops_the_upgrade_and_keeps_the_previous_one(
    db_path: Path, step: str
) -> None:
    _old_database(db_path)
    _backup(db_path).write_bytes(b"previous")
    error = (
        sqlite3.OperationalError("database or disk is full")
        if step == "_copy_database"
        else OSError(28, "No space left on device")
    )
    with patch.object(db_backup, step, side_effect=error), open_db(db_path) as conn:
        with pytest.raises(DatabaseError, match="did not upgrade it") as caught:
            init_db(conn)
        assert not conn.in_transaction
    assert re.search("disk is full|No space left", str(caught.value))
    assert _version(db_path) == 14
    assert _names(db_path) == {_backup(db_path).name}
    assert _backup(db_path).read_bytes() == b"previous"

    with open_db(db_path) as conn:
        init_db(conn)
    assert _version(db_path) == SCHEMA_VERSION


def test_leftover_partial_copy_does_not_block_the_next_backup(db_path: Path) -> None:
    _old_database(db_path)
    partial = Path(f"{_backup(db_path)}.partial")
    partial.write_bytes(b"interrupted")
    Path(f"{partial}-journal").write_bytes(b"interrupted")
    with open_db(db_path) as conn:
        init_db(conn)
    assert _names(db_path) == {_backup(db_path).name}
    assert _version(_backup(db_path)) == 14


def test_second_startup_waits_and_does_not_back_up_the_upgraded_database(
    db_path: Path,
) -> None:
    _old_database(db_path)
    real_copy = db_backup._copy_database
    copies = []

    def copy_while_another_startup_tries(source: Path, target: Path) -> None:
        copies.append(target)
        with closing(sqlite3.connect(db_path, timeout=0.05)) as other:
            with pytest.raises(sqlite3.OperationalError, match="locked"):
                init_db(other)
        real_copy(source, target)

    with patch.object(db_backup, "_copy_database", copy_while_another_startup_tries):
        with open_db(db_path) as conn:
            init_db(conn)
        with open_db(db_path) as conn:
            init_db(conn)
    assert len(copies) == 1
    assert _version(_backup(db_path)) == 14


def test_interrupted_upgrades_keep_the_original_version_and_its_backup(
    db_path: Path,
) -> None:
    _old_database(db_path)
    with open_db(db_path) as conn:
        with conn:
            conn.execute("DROP INDEX idx_update_events_service_latest")
            conn.execute("DROP INDEX idx_release_note_cache_identity_digest")
            conn.execute("ALTER TABLE release_note_cache DROP COLUMN target_digest")
            conn.execute("DELETE FROM schema_migrations WHERE version >= 13")
        conn.execute("PRAGMA user_version = 12")

    # Each attempt gets one step further before it stops.
    for failing_step in (14, 15, 15):
        def stop(_conn: sqlite3.Connection) -> None:
            raise sqlite3.OperationalError("interrupted")

        with patch.dict(_MIGRATIONS_BY_TARGET_VERSION, {failing_step: stop}):
            with open_db(db_path) as conn, pytest.raises(
                DatabaseError, match="interrupted"
            ):
                init_db(conn)
        assert _version(db_path) == 12
        assert _names(db_path) == {_backup(db_path, 12).name}

    with open_db(db_path) as conn:
        init_db(conn)
        assert _marker(conn) == "before upgrade"
    assert _version(db_path) == SCHEMA_VERSION
    assert _names(db_path) == {_backup(db_path, 12).name}
    assert _version(_backup(db_path, 12)) == 12


def _start(tmp_path: Path, monkeypatch, db_path: Path) -> int:
    for key, value in _web_env(tmp_path, {"WUD_DB_PATH": str(db_path)}).items():
        monkeypatch.setenv(key, value)
    monkeypatch.setattr(web_startup, "run_web_server", lambda *_args, **_kwargs: None)
    return web_module.run_web_from_namespace(SimpleNamespace(host=None, port=None))


@pytest.mark.parametrize("with_backup", [True, False])
def test_startup_with_a_newer_database_says_how_to_recover(
    tmp_path: Path, monkeypatch, capsys, db_path: Path, with_backup: bool
) -> None:
    with open_db(db_path) as conn:
        init_db(conn)
        conn.execute("PRAGMA user_version = 99")
    # A backup this version cannot read either must not be suggested.
    _write_backup(db_path, 98)
    if with_backup:
        _write_backup(db_path)

    assert _start(tmp_path, monkeypatch, db_path) == 1

    stderr = capsys.readouterr().err
    assert "last used by a newer WUDup version" in stderr
    assert "Use the newer WUDup image again" in stderr
    assert (_backup(db_path).name in stderr) is with_backup
    assert _backup(db_path, 98).name not in stderr
    assert str(db_path) in stderr
    assert "Traceback" not in stderr


@pytest.mark.parametrize("damage", ["not-sqlite", "truncated"])
@pytest.mark.parametrize("version", [14, SCHEMA_VERSION])
def test_startup_with_a_damaged_database_names_the_backup(
    tmp_path: Path, monkeypatch, capsys, db_path: Path, damage: str, version: int
) -> None:
    _old_database(db_path)
    if version == SCHEMA_VERSION:
        with open_db(db_path) as conn:
            init_db(conn)
    saved = _write_backup(db_path).read_bytes()
    data = db_path.read_bytes()
    damaged = b"not a database " * 500 if damage == "not-sqlite" else data[: len(data) // 2]
    db_path.write_bytes(damaged)

    assert _start(tmp_path, monkeypatch, db_path) == 1

    stderr = capsys.readouterr().err
    assert "its database is damaged" in stderr
    assert f"restore the backup {_backup(db_path).name}" in stderr
    assert "Traceback" not in stderr
    assert db_path.read_bytes() == damaged
    assert _backup(db_path).read_bytes() == saved


def test_damage_found_while_copying_is_not_reported_as_a_full_disk(
    tmp_path: Path, monkeypatch, capsys, db_path: Path
) -> None:
    _old_database(db_path)
    saved = _write_backup(db_path).read_bytes()
    with patch.object(
        db_backup, "_copy_database", side_effect=db_backup.DamagedDatabaseError("bad page")
    ):
        assert _start(tmp_path, monkeypatch, db_path) == 1
    stderr = capsys.readouterr().err
    assert "its database is damaged" in stderr
    assert "free space" not in stderr
    assert _backup(db_path).read_bytes() == saved
    assert _version(db_path) == 14


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (sqlite3.OperationalError("database is locked"), "could not open its database"),
        (PermissionError(13, "Permission denied"), "could not prepare its files"),
    ],
)
def test_other_startup_storage_errors_are_readable(
    tmp_path: Path, monkeypatch, capsys, db_path: Path, error: Exception, expected: str
) -> None:
    with patch.object(web_module, "create_app", side_effect=error):
        assert _start(tmp_path, monkeypatch, db_path) == 1
    stderr = capsys.readouterr().err
    assert expected in stderr
    assert "Traceback" not in stderr


def test_startup_reports_a_failed_backup(
    tmp_path: Path, monkeypatch, capsys, db_path: Path
) -> None:
    _old_database(db_path)
    with patch.object(
        db_backup,
        "_copy_database",
        side_effect=sqlite3.OperationalError("database or disk is full"),
    ):
        assert _start(tmp_path, monkeypatch, db_path) == 1
    stderr = capsys.readouterr().err
    assert "could not back up its database, so it did not upgrade it" in stderr
    assert "free space" in stderr
    assert _version(db_path) == 14


def _failing_step(conn: sqlite3.Connection) -> None:
    conn.execute("DELETE FROM web_settings")
    raise sqlite3.IntegrityError("UNIQUE constraint failed")


def _incomplete_step(conn: sqlite3.Connection) -> None:
    # The step "succeeds", so only the final schema check can notice.
    conn.execute("PRAGMA user_version = 15")


@pytest.mark.parametrize(
    ("step", "reason"),
    [
        (_failing_step, "UNIQUE constraint failed"),
        (_incomplete_step, "Missing expected table: release_skips"),
    ],
)
def test_startup_reports_a_failed_upgrade_and_keeps_the_old_database(
    tmp_path: Path, monkeypatch, capsys, db_path: Path, step, reason: str
) -> None:
    _old_database(db_path)
    with patch.dict(_MIGRATIONS_BY_TARGET_VERSION, {15: step}):
        assert _start(tmp_path, monkeypatch, db_path) == 1

    stderr = capsys.readouterr().err
    assert "The database upgrade failed and was undone" in stderr
    assert "Go back to the previous WUDup image" in stderr
    assert f"A backup from before the upgrade is in {_backup(db_path).name}" in stderr
    assert reason in stderr
    assert "damaged" not in stderr
    assert "empty database" not in stderr
    assert "Traceback" not in stderr
    assert _version(db_path) == 14
    with closing(sqlite3.connect(db_path)) as conn:
        assert _marker(conn) == "before upgrade"


def test_failed_upgrade_without_a_backup_file_does_not_name_one() -> None:
    with open_db(":memory:") as conn:
        init_db(conn)
        _downgrade_to_v14(conn)
        with patch.dict(_MIGRATIONS_BY_TARGET_VERSION, {15: _failing_step}):
            with pytest.raises(DatabaseError, match="failed and was undone") as caught:
                init_db(conn)
    assert "A backup" not in str(caught.value)


def test_damage_found_during_an_upgrade_step_is_still_reported_as_damage(
    tmp_path: Path, monkeypatch, capsys, db_path: Path
) -> None:
    def damaged_step(_conn: sqlite3.Connection) -> None:
        raise db_backup.DamagedDatabaseError("bad page")

    _old_database(db_path)
    with patch.dict(_MIGRATIONS_BY_TARGET_VERSION, {15: damaged_step}):
        assert _start(tmp_path, monkeypatch, db_path) == 1
    assert "its database is damaged" in capsys.readouterr().err
    assert _version(db_path) == 14


@pytest.mark.parametrize("version", [14, SCHEMA_VERSION])
def test_startup_with_unexpected_tables_is_not_reported_as_damage(
    tmp_path: Path, monkeypatch, capsys, db_path: Path, version: int
) -> None:
    _old_database(db_path)
    with open_db(db_path) as conn:
        if version == SCHEMA_VERSION:
            init_db(conn)
        with conn:
            conn.execute("DROP TABLE snoozes")

    assert _start(tmp_path, monkeypatch, db_path) == 1

    stderr = capsys.readouterr().err
    assert "does not have the tables this version expects" in stderr
    assert "Missing expected table: snoozes" in stderr
    assert "damaged" not in stderr
    assert "empty database" not in stderr
    assert "upgrade failed" not in stderr
    assert _version(db_path) == version


def test_restore_steps_name_every_database_side_file() -> None:
    for suffix in db_backup._SIDECAR_SUFFIXES:
        assert suffix in db_backup.RESTORE_STEPS


class _FullDiskOnCommitConnection(sqlite3.Connection):
    def commit(self) -> None:
        if self.in_transaction:
            raise sqlite3.OperationalError("database or disk is full")
        super().commit()


def test_failed_commit_is_reported_as_a_failed_upgrade(db_path: Path) -> None:
    _old_database(db_path)
    with closing(sqlite3.connect(db_path, factory=_FullDiskOnCommitConnection)) as conn:
        with pytest.raises(DatabaseError, match="failed and was undone") as caught:
            init_db(conn)
        assert not conn.in_transaction
    assert _backup(db_path).name in str(caught.value)
    assert "disk is full" in str(caught.value)
    assert _version(db_path) == 14


def _damage_backup(backup: Path, damage: str) -> None:
    data = backup.read_bytes()
    if damage == "empty":
        backup.write_bytes(b"")
    elif damage == "garbage":
        backup.write_bytes(b"not a database " * 500)
    elif damage == "truncated":
        backup.write_bytes(data[: len(data) // 2])
    elif damage == "unreadable":
        backup.chmod(0)
    else:
        with closing(sqlite3.connect(backup)) as conn:
            if damage == "wrong version":
                conn.execute("PRAGMA user_version = 15")
            else:
                conn.execute("DROP TABLE web_settings")


@pytest.mark.parametrize("with_older", [True, False])
@pytest.mark.parametrize(
    "damage",
    ["empty", "garbage", "truncated", "unreadable", "wrong version", "missing table"],
)
@pytest.mark.parametrize("problem", ["newer", "damaged"])
def test_startup_only_recommends_an_intact_backup(
    tmp_path: Path,
    monkeypatch,
    capsys,
    db_path: Path,
    problem: str,
    damage: str,
    with_older: bool,
) -> None:
    if damage == "unreadable" and os.geteuid() == 0:
        pytest.skip("root can read every file")
    with open_db(db_path) as conn:
        init_db(conn)
        conn.execute("PRAGMA user_version = 99")
    if problem == "damaged":
        db_path.write_bytes(b"not a database " * 500)
    bad = _write_backup(db_path, 14)
    _damage_backup(bad, damage)
    if with_older:
        # Formats 13 and 14 have the same tables.
        os.utime(_write_backup(db_path, 13), (1_000_000, 1_000_000))

    assert _start(tmp_path, monkeypatch, db_path) == 1

    stderr = capsys.readouterr().err
    assert bad.name not in stderr
    assert (_backup(db_path, 13).name in stderr) is with_older
    if not with_older:
        no_backup = {
            "newer": "restore a copy of the database made before the upgrade",
            "damaged": "restore your own copy of the database",
        }
        assert no_backup[problem] in stderr
    assert "Traceback" not in stderr


def test_checking_backups_changes_nothing_in_the_folder(db_path: Path) -> None:
    backup = _write_backup(db_path)
    with closing(sqlite3.connect(backup)) as conn:
        # Opening a WAL database normally creates -wal and -shm files.
        conn.execute("PRAGMA journal_mode = WAL")
    before = {
        item.name: (item.read_bytes(), item.stat().st_mtime_ns)
        for item in db_path.parent.iterdir()
    }

    found = db_backup.newest_backup(db_path, check_schema=validate_schema_version)

    assert found == backup
    assert before == {
        item.name: (item.read_bytes(), item.stat().st_mtime_ns)
        for item in db_path.parent.iterdir()
    }


def _fail_directory_sync(code: int):
    real_fsync = os.fsync

    def fsync(fd: int) -> None:
        if stat.S_ISDIR(os.fstat(fd).st_mode):
            raise OSError(code, os.strerror(code))
        real_fsync(fd)

    return patch("wudup.file_ops.os.fsync", side_effect=fsync)


def test_failed_folder_sync_stops_the_upgrade_and_keeps_every_backup(
    db_path: Path,
) -> None:
    _old_database(db_path)
    for version in (12, 13):
        _backup(db_path, version).write_bytes(b"old")
    with _fail_directory_sync(errno.EIO), open_db(db_path) as conn:
        with pytest.raises(DatabaseError, match="did not upgrade it") as caught:
            init_db(conn)
    assert os.strerror(errno.EIO) in str(caught.value)
    assert _version(db_path) == 14
    assert _names(db_path) == {_backup(db_path, v).name for v in (12, 13, 14)}

    with open_db(db_path) as conn:
        init_db(conn)
    assert _version(db_path) == SCHEMA_VERSION


def test_folder_is_synced_after_the_rename_even_if_that_is_unsupported(
    db_path: Path,
) -> None:
    _old_database(db_path)
    synced = []

    def sync(folder: Path) -> None:
        synced.append((folder, _names(db_path)))
        fsync_directory(folder)

    with _fail_directory_sync(errno.EINVAL), patch.object(
        db_backup, "fsync_directory", side_effect=sync
    ), open_db(db_path) as conn:
        init_db(conn)
    assert synced == [(db_path.parent, {_backup(db_path).name})]
    assert _version(db_path) == SCHEMA_VERSION
