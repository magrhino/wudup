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


def test_missing_session_is_still_401_while_another_writer_holds_the_lock(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    signed_in_client.cookies.delete(web_auth_module.SESSION_COOKIE)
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


def test_other_sqlite_errors_are_not_reported_as_busy() -> None:
    assert web_auth_module._database_busy(sqlite3.OperationalError("database is locked"))
    assert not web_auth_module._database_busy(
        sqlite3.OperationalError("no such table: web_sessions")
    )
    assert not web_auth_module._database_busy(sqlite3.DatabaseError("file is not a database"))
