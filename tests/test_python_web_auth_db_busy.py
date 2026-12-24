from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.web_test_helpers import WEB_DB_NAME, _client, _csrf_headers, _setup_admin

from wudup import db as db_module
from wudup import web_auth as web_auth_module


class _ShortLockWaitSqlite:
    """``sqlite3`` for ``wudup.db`` with a short lock wait; production waits 5 s."""

    def __getattr__(self, name: str) -> object:
        return getattr(sqlite3, name)

    @staticmethod
    def connect(*args, **kwargs) -> sqlite3.Connection:
        kwargs["timeout"] = 0.05
        return sqlite3.connect(*args, **kwargs)


@pytest.fixture
def short_lock_wait(monkeypatch) -> None:
    monkeypatch.setattr(db_module, "sqlite3", _ShortLockWaitSqlite())


@pytest.fixture
def signed_in_client(tmp_path: Path, short_lock_wait: None) -> TestClient:
    _setup_admin(_client(tmp_path))
    client = _client(tmp_path)
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "correct horse battery staple"},
        headers=_csrf_headers(client),
    )
    assert response.status_code == 200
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


@contextmanager
def _held_exclusive_lock(tmp_path: Path) -> Iterator[None]:
    # Exclusive locking mode blocks readers too, even in WAL mode.
    db_path = tmp_path / "state" / WEB_DB_NAME
    with closing(sqlite3.connect(db_path, isolation_level=None)) as holder:
        holder.execute("PRAGMA locking_mode = EXCLUSIVE")
        holder.execute("BEGIN EXCLUSIVE")
        try:
            yield
        finally:
            holder.rollback()


def _assert_busy(response) -> None:
    assert response.status_code == 503
    assert response.json() == {"detail": web_auth_module.DATABASE_BUSY_DETAIL}
    assert response.headers["retry-after"] == "5"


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
    signed_in_client.cookies.clear()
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


def test_logout_with_a_non_busy_error_still_signs_out_and_logs_it(
    signed_in_client: TestClient,
    monkeypatch,
    caplog,
) -> None:
    session_cookie = signed_in_client.cookies.get(web_auth_module.SESSION_COOKIE)
    assert session_cookie
    real_open_db = web_auth_module.open_db
    calls = 0

    @contextmanager
    def broken_first_open_db(*args, **kwargs) -> Iterator[sqlite3.Connection]:
        nonlocal calls
        calls += 1
        if calls == 1:
            raise sqlite3.DatabaseError("database disk image is malformed")
        with real_open_db(*args, **kwargs) as conn:
            yield conn

    monkeypatch.setattr(web_auth_module, "open_db", broken_first_open_db)
    with caplog.at_level("WARNING", logger="wudup.web_auth"):
        response = signed_in_client.post(
            "/api/v1/auth/logout",
            headers=_csrf_headers(signed_in_client),
        )

    assert response.status_code == 200
    assert response.json()["authenticated"] is False
    assert signed_in_client.cookies.get(web_auth_module.SESSION_COOKIE) is None
    assert "could not mark the session as signed out" in caplog.text
    assert "database disk image is malformed" in caplog.text
    assert session_cookie not in caplog.text
    assert web_auth_module._secret_hash(session_cookie) not in caplog.text


def test_setup_status_returns_busy_while_the_database_is_locked(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    with _held_exclusive_lock(tmp_path):
        response = signed_in_client.get("/api/v1/setup/status")

    _assert_busy(response)
    assert signed_in_client.get("/api/v1/setup/status").json()["authenticated"] is True


def test_setup_status_reports_busy_session_lookup_instead_of_signed_out(
    tmp_path: Path,
    signed_in_client: TestClient,
    monkeypatch,
) -> None:
    # Let the setup check pass so the session lookup is the step that finds
    # the database locked.
    monkeypatch.setattr(web_auth_module, "_setup_required", lambda _settings: False)
    with _held_exclusive_lock(tmp_path):
        response = signed_in_client.get("/api/v1/setup/status")

    _assert_busy(response)


def test_setup_claim_blocked_by_lock_returns_busy_and_can_be_retried(
    tmp_path: Path,
    short_lock_wait: None,
) -> None:
    client = _client(tmp_path)
    headers = _csrf_headers(client)
    payload = {
        "claim": client.app.state.web_setup_claim,
        "username": "admin",
        "password": "correct horse battery staple",
    }
    with _held_write_lock(tmp_path):
        busy = client.post("/api/v1/setup/claim", json=payload, headers=headers)

    _assert_busy(busy)
    assert client.cookies.get(web_auth_module.SESSION_COOKIE) is None
    retry = client.post("/api/v1/setup/claim", json=payload, headers=headers)
    assert retry.status_code == 200
    assert retry.json()["authenticated"] is True


def test_admin_recovery_blocked_by_lock_returns_busy_and_can_be_retried(
    tmp_path: Path,
    signed_in_client: TestClient,
) -> None:
    settings = signed_in_client.app.state.web_settings
    recovery = web_auth_module.issue_admin_recovery_claim(settings, "admin")
    client = _client(tmp_path)
    headers = _csrf_headers(client)
    payload = {
        "claim": recovery.claim,
        "username": "admin",
        "password": "a different horse battery staple",
    }
    with _held_write_lock(tmp_path):
        busy = client.post("/api/v1/auth/reset-admin/claim", json=payload, headers=headers)

    _assert_busy(busy)
    retry = client.post("/api/v1/auth/reset-admin/claim", json=payload, headers=headers)
    assert retry.status_code == 200
    assert retry.json()["authenticated"] is True


@contextmanager
def _lock_before_session_insert(tmp_path: Path, monkeypatch) -> Iterator[None]:
    # Take the write lock while the session INSERT is being prepared, after
    # the setup or recovery transaction has already committed.
    db_path = tmp_path / "state" / WEB_DB_NAME
    original_user_agent_hash = web_auth_module._user_agent_hash
    with closing(
        sqlite3.connect(db_path, isolation_level=None, check_same_thread=False)
    ) as writer:

        def lock_then_hash(request) -> str:
            if not writer.in_transaction:
                writer.execute("BEGIN IMMEDIATE")
            return original_user_agent_hash(request)

        with monkeypatch.context() as patch:
            patch.setattr(web_auth_module, "_user_agent_hash", lock_then_hash)
            try:
                yield
            finally:
                if writer.in_transaction:
                    writer.rollback()


def test_setup_claim_busy_after_admin_created_says_to_sign_in(
    tmp_path: Path,
    short_lock_wait: None,
    monkeypatch,
) -> None:
    client = _client(tmp_path)
    headers = _csrf_headers(client)
    payload = {
        "claim": client.app.state.web_setup_claim,
        "username": "admin",
        "password": "correct horse battery staple",
    }
    with _lock_before_session_insert(tmp_path, monkeypatch):
        busy = client.post("/api/v1/setup/claim", json=payload, headers=headers)

    assert busy.status_code == 503, busy.text
    assert busy.json() == {"detail": web_auth_module.SETUP_DONE_BUSY_DETAIL}
    assert client.cookies.get(web_auth_module.SESSION_COOKIE) is None
    assert client.post("/api/v1/setup/claim", json=payload, headers=headers).status_code == 409
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": "correct horse battery staple"},
        headers=headers,
    )
    assert login.status_code == 200


def test_admin_recovery_busy_after_reset_says_to_sign_in(
    tmp_path: Path,
    signed_in_client: TestClient,
    monkeypatch,
) -> None:
    settings = signed_in_client.app.state.web_settings
    recovery = web_auth_module.issue_admin_recovery_claim(settings, "admin")
    client = _client(tmp_path)
    headers = _csrf_headers(client)
    new_password = "a different horse battery staple"
    payload = {"claim": recovery.claim, "username": "admin", "password": new_password}
    with _lock_before_session_insert(tmp_path, monkeypatch):
        busy = client.post("/api/v1/auth/reset-admin/claim", json=payload, headers=headers)

    assert busy.status_code == 503
    assert busy.json() == {"detail": web_auth_module.RESET_DONE_BUSY_DETAIL}
    retry = client.post("/api/v1/auth/reset-admin/claim", json=payload, headers=headers)
    assert retry.status_code != 200
    login = client.post(
        "/api/v1/auth/login",
        json={"username": "admin", "password": new_password},
        headers=headers,
    )
    assert login.status_code == 200
