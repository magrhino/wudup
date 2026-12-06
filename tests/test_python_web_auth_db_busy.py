from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.web_test_helpers import WEB_DB_NAME, _client, _csrf_headers, _setup_admin

from wudup import web_auth as web_auth_module


@pytest.fixture
def signed_in_client(tmp_path: Path, monkeypatch) -> TestClient:
    _setup_admin(_client(tmp_path))
    client = _client(tmp_path)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "correct horse battery staple"},
        headers=_csrf_headers(client),
    )
    assert response.status_code == 200

    real_open_db = web_auth_module.open_db

    @contextmanager
    def short_wait_open_db(*args, **kwargs) -> Iterator[sqlite3.Connection]:
        # Keep the lock wait short; production waits five seconds.
        with real_open_db(*args, **kwargs) as conn:
            conn.execute("PRAGMA busy_timeout = 50")
            yield conn

    monkeypatch.setattr(web_auth_module, "open_db", short_wait_open_db)
    return client


@contextmanager
def _held_write_lock(tmp_path: Path) -> Iterator[None]:
    db_path = tmp_path / "state" / WEB_DB_NAME
    with closing(sqlite3.connect(db_path, isolation_level=None)) as writer:
        writer.execute("BEGIN IMMEDIATE")
        try:
            yield
        finally:
            writer.rollback()


def test_session_read_succeeds_while_another_writer_holds_the_lock(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    with _held_write_lock(tmp_path):
        status = signed_in_client.get("/api/v1/status")
        session = signed_in_client.get("/api/v1/auth/session")

    assert status.status_code == 200
    assert session.status_code == 200
    assert session.json()["authenticated"] is True


def test_session_write_blocked_by_lock_returns_busy_instead_of_401(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    with _held_write_lock(tmp_path):
        response = signed_in_client.post(
            "/api/v1/onboarding/dismiss",
            headers=_csrf_headers(signed_in_client),
        )

    assert response.status_code == 503
    assert response.json() == {"detail": web_auth_module.DATABASE_BUSY_DETAIL}
    assert response.headers["retry-after"] == "5"


def test_unknown_session_is_still_401_while_another_writer_holds_the_lock(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    # An unknown cookie makes the lookup read the database, unlike no cookie.
    signed_in_client.cookies.set(web_auth_module.SESSION_COOKIE, "not-a-session")
    with _held_write_lock(tmp_path):
        response = signed_in_client.get("/api/v1/status")

    assert response.status_code == 401


def test_setup_check_reports_busy_database_as_503(
    tmp_path: Path,
    signed_in_client: TestClient,
    monkeypatch,
) -> None:
    def busy_user_count(_conn: sqlite3.Connection) -> int:
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(web_auth_module, "_web_user_count", busy_user_count)
    response = signed_in_client.get("/api/v1/status")

    assert response.status_code == 503
    assert response.json() == {"detail": web_auth_module.DATABASE_BUSY_DETAIL}


def test_logout_blocked_by_lock_keeps_the_session_and_returns_busy(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    with _held_write_lock(tmp_path):
        response = signed_in_client.post(
            "/api/v1/auth/logout",
            headers=_csrf_headers(signed_in_client),
        )

    assert response.status_code == 503
    assert response.json() == {"detail": web_auth_module.DATABASE_BUSY_DETAIL}
    assert "set-cookie" not in response.headers
    session = signed_in_client.get("/api/v1/auth/session")
    assert session.json()["authenticated"] is True

    retry = signed_in_client.post(
        "/api/v1/auth/logout",
        headers=_csrf_headers(signed_in_client),
    )
    assert retry.status_code == 200
    assert signed_in_client.get("/api/v1/auth/session").json()["authenticated"] is False


def test_login_blocked_by_lock_returns_busy_without_counting_a_failure(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    signed_in_client.cookies.delete(web_auth_module.SESSION_COOKIE)
    credentials = {"username": "admin", "password": "correct horse battery staple"}
    with _held_write_lock(tmp_path):
        busy = signed_in_client.post(
            "/api/v1/auth/login",
            json=credentials,
            headers=_csrf_headers(signed_in_client),
        )

    assert busy.status_code == 503
    assert busy.json() == {"detail": web_auth_module.DATABASE_BUSY_DETAIL}
    assert not signed_in_client.app.state.web_login_throttle
    retry = signed_in_client.post(
        "/api/v1/auth/login",
        json=credentials,
        headers=_csrf_headers(signed_in_client),
    )
    assert retry.status_code == 200


def test_busy_classifier_uses_real_sqlite_error_codes(tmp_path: Path) -> None:
    db_path = tmp_path / "busy.sqlite"
    with (
        closing(sqlite3.connect(db_path, isolation_level=None)) as writer,
        closing(sqlite3.connect(db_path, timeout=0, isolation_level=None)) as other,
    ):
        writer.execute("BEGIN IMMEDIATE")
        with pytest.raises(sqlite3.OperationalError) as busy:
            other.execute("BEGIN IMMEDIATE")
        writer.rollback()
        with pytest.raises(sqlite3.OperationalError) as missing_table:
            other.execute("SELECT * FROM web_sessions")

    assert busy.value.sqlite_errorcode & 0xFF == sqlite3.SQLITE_BUSY
    assert web_auth_module._database_busy(busy.value)
    assert missing_table.value.sqlite_errorcode == sqlite3.SQLITE_ERROR
    assert not web_auth_module._database_busy(missing_table.value)


def test_table_lock_and_other_errors_are_not_reported_as_busy() -> None:
    table_locked = sqlite3.OperationalError("database table is locked")
    table_locked.sqlite_errorcode = sqlite3.SQLITE_LOCKED

    assert web_auth_module._database_busy(sqlite3.OperationalError("database is locked"))
    assert not web_auth_module._database_busy(table_locked)
    assert not web_auth_module._database_busy(
        sqlite3.OperationalError("database table is locked")
    )
    assert not web_auth_module._database_busy(sqlite3.DatabaseError("file is not a database"))
