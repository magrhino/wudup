from __future__ import annotations

import sqlite3
import tempfile
import unittest
from collections.abc import Iterator, Mapping
from contextlib import closing
from pathlib import Path
from unittest.mock import patch

from tests.db_helpers import db_connection

from wudup.db import (
    _EXPECTED_SCHEMAS_BY_VERSION,
    _MIGRATIONS_BY_TARGET_VERSION,
    _SECURITY_SCAN_CACHE_SCHEMA_V9_SQL,
    SCHEMA_VERSION,
    DatabaseError,
    _validate_schema,
    active_dependency_snooze_rows,
    active_release_skip_rows,
    active_snooze,
    active_tag_exclusion_rules,
    connect_db,
    init_db,
    insert_dependency_snooze,
    insert_pending_update,
    insert_snooze,
    insert_update_event,
    insert_update_run,
    inserted_row_id,
    open_db,
    release_skip_rows_with_status,
    service_updated_since,
    update_pending_update,
    upsert_known_image,
    upsert_tag_exclusion_rule,
)
from wudup.db_schema import _quote_identifier
from wudup.digest_provenance import (
    DIGEST_PROVENANCE_SQL_COLUMNS,
    DigestTagProvenance,
    digest_provenance_from_row,
    empty_digest_provenance_sql_values,
)


class FakeConnection:
    def __init__(self) -> None:
        self.row_factory = None
        self.statements: list[str] = []

    def execute(self, statement: str) -> None:
        self.statements.append(statement)


class FailingStatementConnection(sqlite3.Connection):
    fail_on = ""
    fail_next_commit = False
    block_executescript = False

    def commit(self) -> None:
        if self.fail_next_commit:
            self.fail_next_commit = False
            raise sqlite3.OperationalError("database is locked")
        super().commit()

    def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
        if self.fail_on and self.fail_on in sql:
            raise sqlite3.OperationalError("database is locked")
        return super().execute(sql, *args)

    def executescript(self, sql_script: str) -> sqlite3.Cursor:
        if self.block_executescript:
            raise AssertionError("executescript commits and breaks atomic migrations")
        return super().executescript(sql_script)


class RacingUpgradeConnection(sqlite3.Connection):
    racer_path: Path | None = None
    race_on_begin = 0
    begin_count = 0

    def execute(self, sql: str, *args: object) -> sqlite3.Cursor:
        if sql == "BEGIN IMMEDIATE":
            self.begin_count += 1
            # Another process upgrades just before this connection takes the lock.
            if self.begin_count == self.race_on_begin and self.racer_path is not None:
                with db_connection(self.racer_path) as racer:
                    init_db(racer)
        return super().execute(sql, *args)


def _downgrade_release_note_cache_to_v11(conn: sqlite3.Connection) -> None:
    conn.execute("DROP INDEX idx_release_note_cache_identity_digest")
    conn.execute("ALTER TABLE release_note_cache DROP COLUMN target_digest")
    conn.execute("ALTER TABLE release_note_cache DROP COLUMN body")
    conn.execute("DELETE FROM schema_migrations WHERE version >= 12")


class DatabaseTests(unittest.TestCase):
    def test_connect_db_sets_driver_timeout_and_connection_pragmas(self) -> None:
        conn = FakeConnection()

        with patch("wudup.db.sqlite3.connect", return_value=conn) as connect:
            result = connect_db(":memory:")

        self.assertIs(result, conn)
        connect.assert_called_once_with(Path(":memory:"), timeout=5.0)
        self.assertIs(conn.row_factory, sqlite3.Row)
        self.assertEqual(
            conn.statements,
            [
                "PRAGMA foreign_keys = ON",
                "PRAGMA journal_mode = WAL",
            ],
        )
        self.assertNotIn("PRAGMA busy_timeout = 5000", conn.statements)

    def test_inserted_row_id_returns_the_new_row_id(self) -> None:
        with closing(sqlite3.connect(":memory:")) as conn:
            conn.execute("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)")
            conn.execute("INSERT INTO items (name) VALUES ('first')")
            cursor = conn.execute("INSERT INTO items (name) VALUES ('second')")

            self.assertEqual(inserted_row_id(cursor), 2)

    def test_inserted_row_id_fails_clearly_without_an_insert(self) -> None:
        with closing(sqlite3.connect(":memory:")) as conn:
            cursor = conn.cursor()

            with self.assertRaisesRegex(
                DatabaseError, "could not confirm the new database record"
            ):
                inserted_row_id(cursor)

    def test_unconfirmed_insert_is_rolled_back(self) -> None:
        with tempfile.TemporaryDirectory(prefix="wud-python-db.") as tmpdir:
            db_path = Path(tmpdir) / "wudup.sqlite"
            with open_db(db_path) as conn:
                init_db(conn)
                with patch(
                    "wudup.db.inserted_row_id",
                    side_effect=DatabaseError("unconfirmed insert"),
                ), self.assertRaises(DatabaseError):
                    insert_update_run(conn, status="success")

                count = conn.execute("SELECT COUNT(*) FROM update_runs").fetchone()[0]

            self.assertEqual(count, 0)

    def test_empty_digest_provenance_sql_values_returns_empty_columns(self) -> None:
        self.assertEqual(
            empty_digest_provenance_sql_values(),
            dict.fromkeys(DIGEST_PROVENANCE_SQL_COLUMNS, ""),
        )

    def test_digest_provenance_from_row_treats_missing_columns_as_empty(self) -> None:
        class SparseRow(Mapping[str, str]):
            def __getitem__(self, key: str) -> str:
                if key == "digest_source_image":
                    return "repo/app:latest"
                raise KeyError(key)

            def __iter__(self) -> Iterator[str]:
                return iter(("digest_source_image",))

            def __len__(self) -> int:
                return 1

        self.assertEqual(
            digest_provenance_from_row({"digest_source_image": "repo/app:latest"}),
            DigestTagProvenance(source_image="repo/app:latest"),
        )
        self.assertEqual(
            digest_provenance_from_row(SparseRow()),
            DigestTagProvenance(source_image="repo/app:latest"),
        )
        self.assertIsNone(digest_provenance_from_row({}))

    def test_initial_db_creation_creates_expected_tables(self) -> None:
        with tempfile.TemporaryDirectory(prefix="wud-python-db.") as tmpdir:
            db_path = Path(tmpdir) / "state" / "wudup.sqlite"

            with open_db(db_path) as conn:
                init_db(conn)
                tables = {
                    row["name"]
                    for row in conn.execute(
                        """
                        SELECT name
                        FROM sqlite_master
                        WHERE type = 'table'
                        """
                    )
                }

            self.assertTrue(db_path.is_file())
            self.assertGreaterEqual(
                tables,
                {
                    "schema_migrations",
                    "update_runs",
                    "update_events",
                    "snoozes",
                    "service_policy",
                    "auto_update_schedule_runs",
                    "known_images",
                    "pending_updates",
                    "release_note_cache",
                    "release_notification_history",
                    "release_skips",
                    "security_scan_cache",
                    "tag_exclusion_rules",
                    "web_users",
                    "web_sessions",
                    "web_settings",
                },
            )

    def test_init_db_is_idempotent(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            run_id = insert_update_run(
                conn,
                started_at="2026-05-18T12:00:00+00:00",
                status="started",
            )
            init_db(conn)

            row = conn.execute(
                "SELECT id, status FROM update_runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertIsNotNone(row)
        self.assertEqual(row["status"], "started")

    def test_v13_upgrade_adds_service_history_index_and_preserves_events(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            run_id = insert_update_run(conn, status="success")
            insert_update_event(
                conn, run_id=run_id, service_name="bindery",
                stack_name="bindery", image="repo/bindery:v1", status="success",
            )
            conn.execute("DROP INDEX idx_update_events_service_latest")
            conn.execute("DELETE FROM schema_migrations WHERE version = 14")
            conn.execute("PRAGMA user_version = 13")

            init_db(conn)
            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            indexes = {row[1] for row in conn.execute("PRAGMA index_list(update_events)")}
            event = conn.execute(
                "SELECT stack_name, service_name FROM update_events WHERE run_id = ?",
                (run_id,),
            ).fetchone()
            migration_count = conn.execute(
                "SELECT COUNT(*) FROM schema_migrations WHERE version = 14"
            ).fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIn("idx_update_events_service_latest", indexes)
        self.assertEqual(tuple(event), ("bindery", "bindery"))
        self.assertEqual(migration_count, 1)

    def test_v14_upgrade_adds_release_skips_table(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            conn.execute("DROP TABLE release_skips")
            conn.execute("DELETE FROM schema_migrations WHERE version = 15")
            conn.execute("PRAGMA user_version = 14")

            init_db(conn)
            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            columns = [
                row[1] for row in conn.execute("PRAGMA table_info(release_skips)")
            ]
            indexes = {row[1] for row in conn.execute("PRAGMA index_list(release_skips)")}
            migration_count = conn.execute(
                "SELECT COUNT(*) FROM schema_migrations WHERE version = 15"
            ).fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertEqual(
            columns,
            [
                "id",
                "service_key",
                "image_repo",
                "basis",
                "value",
                "scope",
                "skipped_tag",
                "reason",
                "created_at",
                "metadata_json",
            ],
        )
        self.assertIn("idx_release_skips_service_key", indexes)
        self.assertEqual(migration_count, 1)

    def test_v15_upgrade_adds_release_risk_calls_table(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            conn.execute("DROP TABLE release_risk_calls")
            conn.execute("DELETE FROM schema_migrations WHERE version = 16")
            conn.execute("PRAGMA user_version = 15")

            init_db(conn)
            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            indexes = {
                row[1] for row in conn.execute("PRAGMA index_list(release_risk_calls)")
            }
            migration_count = conn.execute(
                "SELECT COUNT(*) FROM schema_migrations WHERE version = 16"
            ).fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertEqual(
            indexes,
            {"idx_release_risk_calls_key", "idx_release_risk_calls_created_at"},
        )
        self.assertEqual(migration_count, 1)

    def test_active_release_skip_rows_drop_skips_cleared_by_an_update(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            for service_key, created_at in (
                ("media/qbittorrent", "2026-10-26T10:00:00+00:00"),
                ("media/sonarr", "2026-10-26T10:00:00+00:00"),
            ):
                conn.execute(
                    """
                    INSERT INTO release_skips (
                        service_key, basis, value, created_at
                    )
                    VALUES (?, 'version', '5.3.0', ?)
                    """,
                    (service_key, created_at),
                )
            run_id = insert_update_run(conn, status="success", mode="live")
            insert_update_event(
                conn,
                run_id=run_id,
                service_name="sonarr",
                stack_name="media",
                image="repo/sonarr:4.0.15",
                status="success",
                created_at="2026-10-27T10:00:00+00:00",
            )

            rows = active_release_skip_rows(
                conn,
                service_keys=("media/qbittorrent", "media/sonarr", "media/qbittorrent"),
            )
            empty = active_release_skip_rows(conn, service_keys=())

        self.assertEqual([row["service_key"] for row in rows], ["media/qbittorrent"])
        self.assertEqual(empty, ())

    def test_release_skip_lookups_use_one_query_and_agree_on_cleared_skips(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            for service_key in ("media/qbittorrent", "media/sonarr", "media/radarr"):
                conn.execute(
                    """
                    INSERT INTO release_skips (service_key, basis, value, created_at)
                    VALUES (?, 'version', '5.3.0', '2026-10-26T10:00:00+00:00')
                    """,
                    (service_key,),
                )
            run_id = insert_update_run(conn, status="success", mode="web-retag")
            insert_update_event(
                conn,
                run_id=run_id,
                service_name="sonarr",
                stack_name="media",
                image="repo/sonarr:4.0.15",
                status="success",
                created_at="2026-10-27T10:00:00+00:00",
            )
            statements: list[str] = []
            conn.set_trace_callback(statements.append)

            active = active_release_skip_rows(
                conn,
                service_keys=("media/qbittorrent", "media/sonarr", "media/radarr"),
            )
            listed = release_skip_rows_with_status(conn)
            conn.set_trace_callback(None)

        self.assertEqual(
            sorted(row["service_key"] for row in active),
            ["media/qbittorrent", "media/radarr"],
        )
        self.assertEqual(
            {row["service_key"]: row["cleared"] for row in listed},
            {"media/qbittorrent": 0, "media/sonarr": 1, "media/radarr": 0},
        )
        self.assertEqual(len(statements), 2)

    def test_service_updated_since_ignores_audit_and_dry_runs(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            since = "2026-10-26T10:00:00+00:00"
            later = "2026-10-27T10:00:00+00:00"
            for mode, dry_run in (("web-state", False), ("web-auth", False), ("live", True)):
                run_id = insert_update_run(
                    conn, status="success", mode=mode, dry_run=dry_run
                )
                insert_update_event(
                    conn,
                    run_id=run_id,
                    service_name="db",
                    stack_name="stack",
                    image="repo/db:1",
                    status="success",
                    created_at=later,
                )
            audit_only = service_updated_since(
                conn, service_key="stack/db", created_at=since
            )
            run_id = insert_update_run(conn, status="success", mode="pause")
            insert_update_event(
                conn,
                run_id=run_id,
                service_name="db",
                stack_name="stack",
                image="repo/db:2",
                status="success",
                created_at=later,
            )
            updated = service_updated_since(
                conn, service_key="stack/db", created_at=since
            )
            other_stack = service_updated_since(
                conn, service_key="other/db", created_at=since
            )

        self.assertFalse(audit_only)
        self.assertTrue(updated)
        self.assertFalse(other_stack)

    def test_init_db_sets_user_version_to_current_schema(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)

    def test_init_db_records_schema_migrations(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)

            rows = conn.execute(
                """
                SELECT version
                FROM schema_migrations
                ORDER BY version
                """
            ).fetchall()

        self.assertEqual(
            [row[0] for row in rows],
            list(range(1, SCHEMA_VERSION + 1)),
        )

    def test_init_db_on_current_schema_reads_without_the_write_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wud.sqlite"
            with open_db(path) as conn:
                init_db(conn)
            with (
                closing(sqlite3.connect(path, isolation_level=None)) as writer,
                closing(sqlite3.connect(path, timeout=0.05)) as reader,
            ):
                writer.execute("BEGIN IMMEDIATE")
                try:
                    init_db(reader)
                finally:
                    writer.rollback()

                self.assertEqual(reader.total_changes, 0)
                self.assertFalse(reader.in_transaction)

    def test_init_db_still_migrates_an_older_schema_under_the_write_lock(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "wud.sqlite"
            with open_db(path) as conn:
                init_db(conn)
                with conn:
                    conn.execute("DROP TABLE release_skips")
                    conn.execute("DELETE FROM schema_migrations WHERE version = 15")
                conn.execute("PRAGMA user_version = 14")
            with (
                closing(sqlite3.connect(path, isolation_level=None)) as writer,
                closing(sqlite3.connect(path, timeout=0.05)) as migrator,
            ):
                writer.execute("BEGIN IMMEDIATE")
                try:
                    with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                        init_db(migrator)
                finally:
                    writer.rollback()

                init_db(migrator)
                version = migrator.execute("PRAGMA user_version").fetchone()[0]
                skips_table = migrator.execute(
                    "SELECT name FROM sqlite_master WHERE name = 'release_skips'"
                ).fetchone()
                recorded = migrator.execute(
                    "SELECT COUNT(*) FROM schema_migrations WHERE version = 15"
                ).fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIsNotNone(skips_table)
        self.assertEqual(recorded, 1)

    def test_init_db_backfills_a_missing_migration_record_on_current_schema(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            with conn:
                conn.execute("DELETE FROM schema_migrations WHERE version = 3")

            init_db(conn)
            versions = [
                row[0]
                for row in conn.execute(
                    "SELECT version FROM schema_migrations ORDER BY version"
                )
            ]

        self.assertEqual(versions, list(range(1, SCHEMA_VERSION + 1)))

    def test_init_db_rejects_current_version_with_a_missing_table(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            conn.execute("DROP TABLE release_skips")

            with self.assertRaisesRegex(
                DatabaseError, "Missing expected table: release_skips"
            ):
                init_db(conn)

    def test_migration_registries_cover_supported_versions(self) -> None:
        self.assertEqual(
            set(_EXPECTED_SCHEMAS_BY_VERSION),
            set(range(1, SCHEMA_VERSION + 1)),
        )
        self.assertEqual(
            set(_MIGRATIONS_BY_TARGET_VERSION),
            set(range(2, SCHEMA_VERSION + 1)),
        )

    def test_schema_validation_treats_table_name_as_pragma_value(self) -> None:
        table_name = 'safe"; DROP TABLE update_runs; --'
        quoted_table_name = '"' + table_name.replace('"', '""') + '"'
        with db_connection(":memory:") as conn:
            conn.execute("CREATE TABLE update_runs (id INTEGER)")
            conn.execute(f"CREATE TABLE {quoted_table_name} (id TEXT NOT NULL)")

            _validate_schema(
                conn,
                expected_schema={table_name: (("id", "TEXT", 1, None, 0),)},
            )
            existing = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'update_runs'
                """
            ).fetchone()

        self.assertIsNotNone(existing)

    def test_quote_identifier_rejects_unknown_schema_identifier(self) -> None:
        with self.assertRaisesRegex(DatabaseError, "Unexpected schema identifier"):
            _quote_identifier('known_images"; DROP TABLE update_runs; --')

    def test_init_db_accepts_matching_version_zero_table(self) -> None:
        with db_connection(":memory:") as conn:
            conn.execute(
                """
                CREATE TABLE update_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL,
                    finished_at TEXT,
                    status TEXT NOT NULL,
                    dry_run INTEGER NOT NULL DEFAULT 0,
                    mode TEXT NOT NULL DEFAULT '',
                    wud_file TEXT NOT NULL DEFAULT '',
                    log_file TEXT NOT NULL DEFAULT '',
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )

            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)

    def test_init_db_migrates_v1_schema_to_current(self) -> None:
        with db_connection(":memory:") as conn:
            conn.executescript(V1_SCHEMA_SQL)
            conn.execute("PRAGMA user_version = 1")

            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = {
                row[0]
                for row in conn.execute(
                    """
                    SELECT name
                    FROM sqlite_master
                    WHERE type = 'table'
                    """
                )
            }

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertGreaterEqual(tables, {"pending_updates", "tag_exclusion_rules"})

    def test_init_db_migrates_v2_schema_to_current(self) -> None:
        with db_connection(":memory:") as conn:
            conn.executescript(V2_SCHEMA_SQL)
            conn.execute("PRAGMA user_version = 2")

            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            exclusion_table = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'tag_exclusion_rules'
                """
            ).fetchone()
            web_users_table = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'web_users'
                """
            ).fetchone()

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIsNotNone(exclusion_table)
        self.assertIsNotNone(web_users_table)

    def test_init_db_migrates_v3_schema_and_preserves_update_rows(self) -> None:
        with db_connection(":memory:") as conn:
            conn.executescript(V3_SCHEMA_SQL)
            conn.execute("PRAGMA user_version = 3")
            conn.execute(
                """
                INSERT INTO update_runs (started_at, status)
                VALUES ('2026-05-18T12:00:00+00:00', 'success')
                """
            )

            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            run = conn.execute("SELECT status FROM update_runs").fetchone()
            migration_versions = [
                row[0]
                for row in conn.execute(
                    """
                    SELECT version
                    FROM schema_migrations
                    ORDER BY version
                    """
                )
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertEqual(run[0], "success")
        self.assertEqual(migration_versions, list(range(1, SCHEMA_VERSION + 1)))

    def test_init_db_migrates_v5_schema_and_preserves_policy_rows(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            conn.executescript(V5_SCHEMA_SQL)
            conn.execute("PRAGMA user_version = 5")
            conn.execute(
                """
                INSERT INTO service_policy (
                    service_key,
                    update_mode,
                    auto_update,
                    snooze_default_seconds,
                    created_at,
                    updated_at,
                    metadata_json
                )
                VALUES (
                    'stack/app',
                    'live',
                    0,
                    3600,
                    '2026-05-28T12:00:00+00:00',
                    '2026-05-28T12:00:00+00:00',
                    '{"source":"test"}'
                )
                """
            )

            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            policy = conn.execute(
                """
                SELECT *
                FROM service_policy
                WHERE service_key = 'stack/app'
                """
            ).fetchone()
            schedule_table = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'auto_update_schedule_runs'
                """
            ).fetchone()
            migration_versions = [
                row[0]
                for row in conn.execute(
                    """
                    SELECT version
                    FROM schema_migrations
                    ORDER BY version
                    """
                )
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIsNotNone(schedule_table)
        self.assertEqual(policy["update_mode"], "live")
        self.assertEqual(policy["auto_update"], 0)
        self.assertIsNone(policy["auto_update_time"])
        self.assertEqual(policy["auto_update_days_json"], "[]")
        self.assertEqual(migration_versions, list(range(1, SCHEMA_VERSION + 1)))

    def test_init_db_migrates_v8_schema_and_adds_security_scan_cache(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            _downgrade_release_note_cache_to_v11(conn)
            conn.execute("DROP TABLE security_scan_cache")
            conn.execute("DELETE FROM schema_migrations WHERE version = 9")
            conn.execute("PRAGMA user_version = 8")

            init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            table = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'security_scan_cache'
                """
            ).fetchone()
            columns = [
                row[1]
                for row in conn.execute("PRAGMA table_info(security_scan_cache)")
            ]
            expected_columns = [
                column[0]
                for column in _EXPECTED_SCHEMAS_BY_VERSION[SCHEMA_VERSION][
                    "security_scan_cache"
                ]
            ]
            indexes = [
                row[1]
                for row in conn.execute("PRAGMA index_list('security_scan_cache')")
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIsNotNone(table)
        self.assertEqual(columns, expected_columns)
        self.assertIn("idx_security_scan_cache_request", indexes)
        self.assertIn("idx_security_scan_cache_image_digest_platform", indexes)

    def test_init_db_migrates_v8_with_existing_v9_security_cache(self) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="wud-python-db.") as tmpdir,
            db_connection(Path(tmpdir) / "wudup.sqlite") as conn,
        ):
            init_db(conn)
            _downgrade_release_note_cache_to_v11(conn)
            conn.execute(
                "ALTER TABLE security_scan_cache RENAME TO old_security_scan_cache"
            )
            conn.executescript(_SECURITY_SCAN_CACHE_SCHEMA_V9_SQL)
            conn.execute("DROP TABLE old_security_scan_cache")
            conn.execute("DELETE FROM schema_migrations WHERE version >= 9")
            conn.execute("PRAGMA user_version = 8")

            init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            columns = [
                column[1]
                for column in conn.execute("PRAGMA table_info(security_scan_cache)")
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIn("findings_json", columns)

    def test_init_db_migrates_v9_security_cache_and_preserves_rows(self) -> None:
        with (
            tempfile.TemporaryDirectory(prefix="wud-python-db.") as tmpdir,
            db_connection(Path(tmpdir) / "wudup.sqlite") as conn,
        ):
            init_db(conn)
            _downgrade_release_note_cache_to_v11(conn)
            conn.execute(
                "ALTER TABLE security_scan_cache RENAME TO old_security_scan_cache"
            )
            conn.executescript(_SECURITY_SCAN_CACHE_SCHEMA_V9_SQL)
            conn.execute(
                """
                INSERT INTO security_scan_cache (
                    cache_key,
                    request_key,
                    state,
                    created_at,
                    updated_at
                )
                VALUES ('cache', 'request', 'complete', 'now', 'now')
                """
            )
            conn.execute("DROP TABLE old_security_scan_cache")
            conn.execute("DELETE FROM schema_migrations WHERE version = 10")
            conn.execute("PRAGMA user_version = 9")

            init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            row = conn.execute(
                """
                SELECT findings_json
                FROM security_scan_cache
                WHERE cache_key = 'cache'
                """
            ).fetchone()
            columns = [
                column[1]
                for column in conn.execute("PRAGMA table_info(security_scan_cache)")
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertEqual(row[0], "[]")
        self.assertIn("findings_json", columns)

    def test_init_db_migrates_v10_and_adds_release_notification_history(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            conn.execute("DROP TABLE release_notification_history")
            _downgrade_release_note_cache_to_v11(conn)
            conn.execute("DELETE FROM schema_migrations WHERE version = 11")
            conn.execute("PRAGMA user_version = 10")

            init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            table = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'release_notification_history'
                """
            ).fetchone()
            columns = [
                column[1]
                for column in conn.execute(
                    "PRAGMA table_info(release_notification_history)"
                )
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIsNotNone(table)
        self.assertEqual(
            columns,
            [
                column[0]
                for column in _EXPECTED_SCHEMAS_BY_VERSION[SCHEMA_VERSION][
                    "release_notification_history"
                ]
            ],
        )

    def test_init_db_migrates_v11_and_adds_release_note_body(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            _downgrade_release_note_cache_to_v11(conn)
            conn.execute("PRAGMA user_version = 11")

            init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            columns = [
                column[1]
                for column in conn.execute("PRAGMA table_info(release_note_cache)")
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertIn("body", columns)

    def test_init_db_migrates_v12_and_adds_release_note_target_digest(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            conn.execute(
                """
                INSERT INTO release_note_cache (
                    cache_key,
                    provider,
                    status,
                    created_at,
                    updated_at
                )
                VALUES ('cache', 'github', 'ready', 'now', 'now')
                """
            )
            conn.execute("DROP INDEX idx_release_note_cache_identity_digest")
            conn.execute("ALTER TABLE release_note_cache DROP COLUMN target_digest")
            conn.execute("DELETE FROM schema_migrations WHERE version = 13")
            conn.execute("PRAGMA user_version = 12")

            init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            row = conn.execute(
                "SELECT provider, target_digest FROM release_note_cache"
            ).fetchone()
            indexes = {
                item[1]
                for item in conn.execute("PRAGMA index_list('release_note_cache')")
            }

        self.assertEqual(version, SCHEMA_VERSION)
        self.assertEqual(row, ("github", ""))
        self.assertIn("idx_release_note_cache_identity_digest", indexes)

    def test_interrupted_v12_migration_rolls_back_and_retries(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "wudup.db"
            with closing(
                sqlite3.connect(db_path, factory=FailingStatementConnection)
            ) as conn:
                init_db(conn)
                conn.execute("DROP INDEX idx_release_note_cache_identity_digest")
                conn.execute("ALTER TABLE release_note_cache DROP COLUMN target_digest")
                conn.execute("DELETE FROM schema_migrations WHERE version >= 13")
                conn.execute("PRAGMA user_version = 12")
                conn.commit()
                conn.fail_on = "idx_release_note_cache_identity_digest"

                with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                    init_db(conn)

                self.assertFalse(conn.in_transaction)

            with db_connection(db_path) as conn:
                version = conn.execute("PRAGMA user_version").fetchone()[0]
                columns = {
                    column[1]
                    for column in conn.execute("PRAGMA table_info(release_note_cache)")
                }
                self.assertEqual(version, 12)
                self.assertNotIn("target_digest", columns)

                init_db(conn)

                version = conn.execute("PRAGMA user_version").fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)

    def test_interrupted_scripted_migration_rolls_back_every_statement(self) -> None:
        with closing(
            sqlite3.connect(":memory:", factory=FailingStatementConnection)
        ) as conn:
            conn.executescript(V5_SCHEMA_SQL)
            conn.execute("PRAGMA user_version = 5")
            conn.fail_on = "CREATE TABLE IF NOT EXISTS auto_update_schedule_runs"

            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            columns = {
                column[1] for column in conn.execute("PRAGMA table_info(service_policy)")
            }
            migrations = conn.execute(
                "SELECT MAX(version) FROM schema_migrations"
            ).fetchone()[0]

            conn.fail_on = ""
            init_db(conn)
            upgraded_version = conn.execute("PRAGMA user_version").fetchone()[0]

        self.assertEqual(version, 5)
        self.assertNotIn("auto_update_time", columns)
        self.assertEqual(migrations, 5)
        self.assertEqual(upgraded_version, SCHEMA_VERSION)

    def test_concurrent_upgrade_skips_steps_applied_by_another_process(self) -> None:
        # Lock 1 validates and backfills; lock 2 runs the first migration step.
        for race_on_begin in (1, 2):
            with self.subTest(race_on_begin=race_on_begin):
                with tempfile.TemporaryDirectory() as tmpdir:
                    db_path = Path(tmpdir) / "wudup.db"
                    with db_connection(db_path) as conn:
                        init_db(conn)
                        conn.execute("DROP INDEX idx_release_note_cache_identity_digest")
                        conn.execute(
                            "ALTER TABLE release_note_cache DROP COLUMN target_digest"
                        )
                        conn.execute("DELETE FROM schema_migrations WHERE version >= 13")
                        conn.execute("PRAGMA user_version = 12")
                        conn.commit()

                    with closing(
                        sqlite3.connect(db_path, factory=RacingUpgradeConnection)
                    ) as conn:
                        conn.racer_path = db_path
                        conn.race_on_begin = race_on_begin
                        init_db(conn)
                        version = conn.execute("PRAGMA user_version").fetchone()[0]
                        migration_count = conn.execute(
                            "SELECT COUNT(*) FROM schema_migrations WHERE version >= 13"
                        ).fetchone()[0]

                self.assertEqual(version, SCHEMA_VERSION)
                self.assertEqual(migration_count, SCHEMA_VERSION - 12)

    def test_init_db_commits_pending_caller_writes_first(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            db_path = Path(tmpdir) / "wudup.db"
            with db_connection(db_path) as conn:
                init_db(conn)
                conn.execute(
                    "INSERT INTO web_settings (key, value, updated_at) "
                    "VALUES ('pending', 'kept', 'now')"
                )
                self.assertTrue(conn.in_transaction)

                init_db(conn)

                self.assertFalse(conn.in_transaction)
                with db_connection(db_path) as other:
                    row = other.execute(
                        "SELECT value FROM web_settings WHERE key = 'pending'"
                    ).fetchone()

        self.assertEqual(row, ("kept",))

    def test_failed_commit_of_pending_caller_writes_rolls_them_back(self) -> None:
        with closing(
            sqlite3.connect(":memory:", factory=FailingStatementConnection)
        ) as conn:
            init_db(conn)
            conn.execute(
                "INSERT INTO web_settings (key, value, updated_at) "
                "VALUES ('pending', 'dropped', 'now')"
            )
            conn.fail_next_commit = True

            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                init_db(conn)

            self.assertFalse(conn.in_transaction)
            row = conn.execute(
                "SELECT value FROM web_settings WHERE key = 'pending'"
            ).fetchone()

        self.assertIsNone(row)

    def test_schema_creation_and_migrations_never_use_executescript(self) -> None:
        with closing(
            sqlite3.connect(":memory:", factory=FailingStatementConnection)
        ) as conn:
            conn.block_executescript = True
            init_db(conn)
        with closing(
            sqlite3.connect(":memory:", factory=FailingStatementConnection)
        ) as conn:
            conn.executescript(V1_SCHEMA_SQL)
            conn.execute("PRAGMA user_version = 1")
            conn.block_executescript = True
            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]

        self.assertEqual(version, SCHEMA_VERSION)

    def test_interrupted_initial_creation_leaves_empty_database(self) -> None:
        with closing(
            sqlite3.connect(":memory:", factory=FailingStatementConnection)
        ) as conn:
            conn.fail_on = "CREATE TABLE IF NOT EXISTS security_scan_cache"

            with self.assertRaisesRegex(sqlite3.OperationalError, "locked"):
                init_db(conn)

            version = conn.execute("PRAGMA user_version").fetchone()[0]
            tables = conn.execute(
                "SELECT COUNT(*) FROM sqlite_master WHERE type = 'table'"
            ).fetchone()[0]

        self.assertEqual(version, 0)
        self.assertEqual(tables, 0)

    def test_init_db_rejects_v8_schema_with_conflicting_security_cache(self) -> None:
        with db_connection(":memory:") as conn:
            init_db(conn)
            _downgrade_release_note_cache_to_v11(conn)
            conn.execute("DROP TABLE security_scan_cache")
            conn.execute("CREATE VIEW security_scan_cache AS SELECT 1 AS dummy_column")
            conn.execute("DELETE FROM schema_migrations WHERE version = 9")
            conn.execute("PRAGMA user_version = 8")

            with self.assertRaisesRegex(
                DatabaseError,
                "Expected security_scan_cache to be a table, found view",
            ):
                init_db(conn)

    def test_init_db_migrates_v6_schema_and_preserves_digestless_rows(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            conn.executescript(V6_SCHEMA_SQL)
            conn.execute("PRAGMA user_version = 6")
            conn.execute(
                """
                INSERT INTO update_runs (id, started_at, status)
                VALUES (1, '2026-06-01T12:00:00+00:00', 'success')
                """
            )
            conn.execute(
                """
                INSERT INTO update_events (
                    run_id,
                    created_at,
                    service_name,
                    image,
                    status
                )
                VALUES (
                    1,
                    '2026-06-01T12:01:00+00:00',
                    'app',
                    'repo/app:latest',
                    'success'
                )
                """
            )
            conn.execute(
                """
                INSERT INTO pending_updates (
                    run_id,
                    line_no,
                    raw,
                    image,
                    status,
                    created_at,
                    updated_at
                )
                VALUES (
                    1,
                    7,
                    'repo/app:latest',
                    'repo/app:latest',
                    'resolved',
                    '2026-06-01T12:00:00+00:00',
                    '2026-06-01T12:01:00+00:00'
                )
                """
            )
            conn.execute(
                """
                INSERT INTO known_images (
                    service_key,
                    image,
                    updated_at
                )
                VALUES (
                    'stack/app',
                    'repo/app:latest',
                    '2026-06-01T12:01:00+00:00'
                )
                """
            )

            init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            event = conn.execute("SELECT * FROM update_events").fetchone()
            pending = conn.execute("SELECT * FROM pending_updates").fetchone()
            known = conn.execute("SELECT * FROM known_images").fetchone()
            migration_versions = [
                row[0]
                for row in conn.execute(
                    """
                    SELECT version
                    FROM schema_migrations
                    ORDER BY version
                    """
                )
            ]

        self.assertEqual(version, SCHEMA_VERSION)
        for row in (event, pending, known):
            self.assertEqual(row["digest_source_image"], "")
            self.assertEqual(row["digest_resolved_tag"], "")
            self.assertEqual(row["digest_watch_tag"], "")
            self.assertEqual(row["digest_target_digest"], "")
            self.assertEqual(row["digest_final_image"], "")
            self.assertEqual(row["digest_provenance_source"], "")
            self.assertEqual(row["digest_provenance_confidence"], "")
        self.assertEqual(migration_versions, list(range(1, SCHEMA_VERSION + 1)))

    def test_init_db_rejects_malformed_existing_pending_updates(self) -> None:
        with db_connection(":memory:") as conn:
            conn.execute(
                """
                CREATE TABLE pending_updates (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    run_id INTEGER NOT NULL
                )
                """
            )

            with self.assertRaisesRegex(
                DatabaseError,
                "Unexpected columns for table pending_updates",
            ):
                init_db(conn)

    def test_init_db_rejects_existing_table_with_missing_columns(self) -> None:
        with db_connection(":memory:") as conn:
            conn.execute(
                """
                CREATE TABLE update_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    started_at TEXT NOT NULL
                )
                """
            )

            with self.assertRaisesRegex(
                DatabaseError,
                "Unexpected columns for table update_runs",
            ):
                init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            created_table = conn.execute(
                """
                SELECT name
                FROM sqlite_master
                WHERE type = 'table'
                  AND name = 'update_events'
                """
            ).fetchone()

        self.assertEqual(version, 0)
        self.assertIsNone(created_table)

    def test_init_db_rejects_existing_table_with_wrong_column_definition(
        self,
    ) -> None:
        with db_connection(":memory:") as conn:
            conn.execute(
                """
                CREATE TABLE snoozes (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    service_key TEXT NOT NULL,
                    snoozed_until INTEGER NOT NULL,
                    reason TEXT NOT NULL DEFAULT '',
                    created_at TEXT NOT NULL,
                    metadata_json TEXT NOT NULL DEFAULT '{}'
                )
                """
            )

            with self.assertRaisesRegex(
                DatabaseError,
                "Unexpected column definition for table snoozes",
            ):
                init_db(conn)
            version = conn.execute("PRAGMA user_version").fetchone()[0]

        self.assertEqual(version, 0)

    def test_init_db_rejects_current_version_with_missing_schema(self) -> None:
        with db_connection(":memory:") as conn:
            conn.execute("PRAGMA user_version = 1")

            with self.assertRaisesRegex(
                DatabaseError,
                "Missing expected table: update_runs",
            ):
                init_db(conn)

    def test_insert_update_run(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)

            run_id = insert_update_run(
                conn,
                started_at="2026-05-18T12:00:00+00:00",
                status="success",
                dry_run=True,
                mode="stop",
                wud_file="/srv/wud/images.todo",
                log_file="/srv/wud/update.log",
            )
            row = conn.execute(
                "SELECT * FROM update_runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(row["status"], "success")
        self.assertEqual(row["dry_run"], 1)
        self.assertEqual(row["mode"], "stop")
        self.assertEqual(row["metadata_json"], "{}")

    def test_insert_update_event(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            run_id = insert_update_run(
                conn,
                started_at="2026-05-18T12:00:00+00:00",
            )

            event_id = insert_update_event(
                conn,
                run_id=run_id,
                created_at="2026-05-18T12:01:00+00:00",
                service_name="app",
                stack_name="stack",
                image="repo/app:1.0",
                target_image="repo/app:2.0",
                status="updated",
                digest_provenance=DigestTagProvenance(
                    source_image="repo/app:latest",
                    resolved_tag="latest",
                    watch_tag="latest",
                    target_digest="sha256:target",
                    final_image="repo/app@sha256:target",
                    provenance_source="apply",
                    provenance_confidence="verified",
                ),
            )
            row = conn.execute(
                "SELECT * FROM update_events WHERE id = ?",
                (event_id,),
            ).fetchone()

        self.assertEqual(row["run_id"], run_id)
        self.assertEqual(row["service_name"], "app")
        self.assertEqual(row["target_image"], "repo/app:2.0")
        self.assertEqual(row["metadata_json"], "{}")
        self.assertEqual(row["digest_source_image"], "repo/app:latest")
        self.assertEqual(row["digest_resolved_tag"], "latest")
        self.assertEqual(row["digest_target_digest"], "sha256:target")
        self.assertEqual(row["digest_final_image"], "repo/app@sha256:target")
        self.assertEqual(row["digest_provenance_source"], "apply")
        self.assertEqual(row["digest_provenance_confidence"], "verified")

    def test_active_snooze_lookup_returns_latest_unexpired_snooze(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            insert_snooze(
                conn,
                service_key="stack/app",
                snoozed_until="2026-05-18T11:00:00+00:00",
                reason="expired",
                created_at="2026-05-18T10:00:00+00:00",
            )
            insert_snooze(
                conn,
                service_key="stack/app",
                snoozed_until="2026-05-18T13:00:00+00:00",
                reason="maintenance",
                created_at="2026-05-18T10:00:00+00:00",
            )
            insert_snooze(
                conn,
                service_key="stack/other",
                snoozed_until="2026-05-18T14:00:00+00:00",
                reason="other service",
                created_at="2026-05-18T10:00:00+00:00",
            )

            row = active_snooze(
                conn,
                service_key="stack/app",
                now="2026-05-18T12:00:00+00:00",
            )
            missing = active_snooze(
                conn,
                service_key="stack/missing",
                now="2026-05-18T12:00:00+00:00",
            )

        self.assertIsNotNone(row)
        self.assertEqual(row["reason"], "maintenance")
        self.assertIsNone(missing)

    def test_dependency_snooze_helpers_return_only_unsatisfied_blockers(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            run_id = insert_update_run(
                conn,
                started_at="2026-05-18T12:00:00+00:00",
                status="success",
                mode="stop",
            )
            insert_dependency_snooze(
                conn,
                service_key="stack/app",
                wait_for_service_key="stack/db",
                reason="wait for db",
                created_at="2026-05-18T11:00:00+00:00",
            )
            insert_dependency_snooze(
                conn,
                service_key="stack/worker",
                wait_for_service_key="stack/cache",
                reason="wait for cache",
                created_at="2026-05-18T11:00:00+00:00",
            )
            insert_update_event(
                conn,
                run_id=run_id,
                service_name="cache",
                stack_name="stack",
                image="repo/cache:latest",
                status="success",
                created_at="2026-05-18T12:30:00+00:00",
            )

            active_rows = active_dependency_snooze_rows(conn)
            blocking_rows = active_dependency_snooze_rows(
                conn,
                service_keys=("stack/app", "stack/worker"),
            )
            dependency_pending_rows = active_dependency_snooze_rows(
                conn,
                service_keys=("stack/app", "stack/db"),
            )
            insert_update_event(
                conn,
                run_id=run_id,
                service_name="db",
                stack_name="stack",
                image="repo/db:latest",
                status="success",
                created_at="2026-05-18T13:00:00+00:00",
            )
            satisfied_rows = active_dependency_snooze_rows(
                conn,
                service_keys=("stack/app", "stack/db"),
            )

        self.assertEqual([row["service_key"] for row in active_rows], ["stack/app"])
        self.assertEqual(
            [row["service_key"] for row in blocking_rows],
            ["stack/app"],
        )
        self.assertEqual(
            [row["service_key"] for row in dependency_pending_rows],
            ["stack/app"],
        )
        self.assertEqual(satisfied_rows, ())

    def test_pending_update_helpers_insert_and_update_status(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)
            run_id = insert_update_run(conn)

            pending_id = insert_pending_update(
                conn,
                run_id=run_id,
                line_no=7,
                raw="repo/app:latest",
                image="repo/app:latest",
                target_digest="sha256:target",
                service_key="stack/app",
            )
            update_pending_update(
                conn,
                run_id=run_id,
                line_no=7,
                status="resolved",
                status_reason="updated",
                stack_name="stack",
                service_name="app",
                digest_provenance=DigestTagProvenance(
                    source_image="repo/app:latest",
                    resolved_tag="latest",
                    watch_tag="latest",
                    target_digest="sha256:target",
                    final_image="repo/app@sha256:target",
                    provenance_source="apply",
                    provenance_confidence="verified",
                ),
            )
            row = conn.execute(
                "SELECT * FROM pending_updates WHERE id = ?",
                (pending_id,),
            ).fetchone()

        self.assertEqual(row["line_no"], 7)
        self.assertEqual(row["target_digest"], "sha256:target")
        self.assertEqual(row["service_key"], "stack/app")
        self.assertEqual(row["stack_name"], "stack")
        self.assertEqual(row["service_name"], "app")
        self.assertEqual(row["status"], "resolved")
        self.assertEqual(row["status_reason"], "updated")
        self.assertEqual(row["digest_source_image"], "repo/app:latest")
        self.assertEqual(row["digest_watch_tag"], "latest")
        self.assertEqual(row["digest_target_digest"], "sha256:target")
        self.assertEqual(row["digest_provenance_source"], "apply")

    def test_known_image_upsert_replaces_service_state(self) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)

            upsert_known_image(
                conn,
                service_key="stack/app",
                image="repo/app:1.0",
                image_id="old",
                digest="sha256:old",
                updated_at="2026-05-18T12:00:00+00:00",
            )
            upsert_known_image(
                conn,
                service_key="stack/app",
                image="repo/app:2.0",
                image_id="new",
                digest="sha256:new",
                updated_at="2026-05-18T12:01:00+00:00",
                digest_provenance=DigestTagProvenance(
                    source_image="repo/app:latest",
                    resolved_tag="latest",
                    watch_tag="latest",
                    target_digest="sha256:target",
                    final_image="repo/app@sha256:target",
                    provenance_source="apply",
                    provenance_confidence="verified",
                ),
            )
            rows = conn.execute("SELECT * FROM known_images").fetchall()

        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["service_key"], "stack/app")
        self.assertEqual(rows[0]["image"], "repo/app:2.0")
        self.assertEqual(rows[0]["image_id"], "new")
        self.assertEqual(rows[0]["digest"], "sha256:new")
        self.assertEqual(rows[0]["digest_source_image"], "repo/app:latest")
        self.assertEqual(rows[0]["digest_resolved_tag"], "latest")
        self.assertEqual(rows[0]["digest_target_digest"], "sha256:target")
        self.assertEqual(rows[0]["digest_provenance_source"], "apply")

    def test_tag_exclusion_upsert_is_idempotent_and_active_lookup_merges_scopes(
        self,
    ) -> None:
        with db_connection(":memory:") as conn:
            conn.row_factory = sqlite3.Row
            init_db(conn)

            first_id = upsert_tag_exclusion_rule(
                conn,
                scope="image_repo",
                image_repo="repo/app",
                tag="2.0",
                regex_fragment="2\\.0",
                created_at="2026-05-18T12:00:00+00:00",
                updated_at="2026-05-18T12:00:00+00:00",
            )
            second_id = upsert_tag_exclusion_rule(
                conn,
                scope="image_repo",
                image_repo="repo/app",
                tag="2.0",
                regex_fragment="2\\.0",
                updated_at="2026-05-18T12:01:00+00:00",
            )
            upsert_tag_exclusion_rule(
                conn,
                scope="service",
                image_repo="repo/app",
                service_key="app/api",
                tag="3.0",
                regex_fragment="3\\.0",
            )
            upsert_tag_exclusion_rule(
                conn,
                scope="service",
                image_repo="repo/app",
                service_key="app/other",
                tag="4.0",
                regex_fragment="4\\.0",
            )

            rows = active_tag_exclusion_rules(
                conn,
                image_repo="repo/app",
                service_key="app/api",
            )

        self.assertEqual(first_id, second_id)
        self.assertEqual([row["tag"] for row in rows], ["2.0", "3.0"])


V1_SCHEMA_SQL = """
CREATE TABLE update_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT,
    status TEXT NOT NULL,
    dry_run INTEGER NOT NULL DEFAULT 0,
    mode TEXT NOT NULL DEFAULT '',
    wud_file TEXT NOT NULL DEFAULT '',
    log_file TEXT NOT NULL DEFAULT '',
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE update_events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    service_name TEXT NOT NULL,
    stack_name TEXT NOT NULL DEFAULT '',
    image TEXT NOT NULL,
    target_image TEXT NOT NULL DEFAULT '',
    old_image_id TEXT NOT NULL DEFAULT '',
    new_image_id TEXT NOT NULL DEFAULT '',
    old_digest TEXT NOT NULL DEFAULT '',
    new_digest TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (run_id) REFERENCES update_runs(id) ON DELETE CASCADE
);

CREATE TABLE snoozes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    service_key TEXT NOT NULL,
    snoozed_until TEXT NOT NULL,
    reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE service_policy (
    service_key TEXT PRIMARY KEY,
    update_mode TEXT NOT NULL DEFAULT '',
    auto_update INTEGER NOT NULL DEFAULT 1,
    snooze_default_seconds INTEGER,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);

CREATE TABLE known_images (
    service_key TEXT PRIMARY KEY,
    image TEXT NOT NULL,
    image_id TEXT NOT NULL DEFAULT '',
    digest TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
"""

V2_SCHEMA_SQL = (
    V1_SCHEMA_SQL
    + """
CREATE TABLE pending_updates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id INTEGER NOT NULL,
    line_no INTEGER NOT NULL,
    raw TEXT NOT NULL,
    image TEXT NOT NULL,
    target_digest TEXT NOT NULL DEFAULT '',
    desired_tag TEXT NOT NULL DEFAULT '',
    service_key TEXT NOT NULL DEFAULT '',
    stack_name TEXT NOT NULL DEFAULT '',
    service_name TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    status_reason TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (run_id, line_no),
    FOREIGN KEY (run_id) REFERENCES update_runs(id) ON DELETE CASCADE
);
"""
)

V3_SCHEMA_SQL = (
    V2_SCHEMA_SQL
    + """
CREATE TABLE tag_exclusion_rules (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    scope TEXT NOT NULL,
    image_repo TEXT NOT NULL,
    service_key TEXT NOT NULL DEFAULT '',
    match_type TEXT NOT NULL,
    tag TEXT NOT NULL,
    regex_fragment TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    UNIQUE (scope, image_repo, service_key, match_type, tag)
);
"""
)

V4_SCHEMA_SQL = (
    V3_SCHEMA_SQL
    + """
CREATE TABLE schema_migrations (
    version INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    applied_at TEXT NOT NULL
);

CREATE TABLE web_users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    username TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    role TEXT NOT NULL DEFAULT 'admin',
    created_at TEXT NOT NULL,
    password_updated_at TEXT NOT NULL,
    disabled_at TEXT
);

CREATE TABLE web_sessions (
    id_hash TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL,
    created_at TEXT NOT NULL,
    last_seen_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    user_agent_hash TEXT NOT NULL DEFAULT '',
    revoked_at TEXT,
    FOREIGN KEY (user_id) REFERENCES web_users(id) ON DELETE CASCADE
);

CREATE TABLE web_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
"""
)

V5_SCHEMA_SQL = (
    V4_SCHEMA_SQL
    + """
CREATE TABLE release_note_cache (
    cache_key TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    image_repo TEXT NOT NULL DEFAULT '',
    upstream_repo TEXT NOT NULL DEFAULT '',
    current_tag TEXT NOT NULL DEFAULT '',
    target_tag TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL,
    release_tag TEXT NOT NULL DEFAULT '',
    title TEXT NOT NULL DEFAULT '',
    published_at TEXT NOT NULL DEFAULT '',
    breaking INTEGER NOT NULL DEFAULT 0,
    breaking_reasons_json TEXT NOT NULL DEFAULT '[]',
    links_json TEXT NOT NULL DEFAULT '[]',
    error TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}'
);
"""
)

V6_SCHEMA_SQL = (
    V5_SCHEMA_SQL
    + """
ALTER TABLE service_policy
    ADD COLUMN auto_update_time TEXT;
ALTER TABLE service_policy
    ADD COLUMN auto_update_days_json TEXT NOT NULL DEFAULT '[]';

CREATE TABLE auto_update_schedule_runs (
    schedule_key TEXT PRIMARY KEY,
    service_key TEXT NOT NULL,
    scheduled_for TEXT NOT NULL,
    run_id INTEGER,
    status TEXT NOT NULL,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    FOREIGN KEY (run_id) REFERENCES update_runs(id) ON DELETE SET NULL
);
"""
)


if __name__ == "__main__":
    unittest.main()
