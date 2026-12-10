"""WebUI auth, setup, CSRF, and request-safety helpers."""

from __future__ import annotations

import hashlib
import ipaddress
import logging
import secrets
import socket
import sqlite3
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Annotated, Any
from urllib.parse import urlencode

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from fastapi import Header, HTTPException, Request, Response
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from .db import (
    DatabaseError,
    init_db,
    inserted_row_id,
    open_db,
    utc_timestamp,
)
from .web_database import (
    delete_web_setting as _delete_web_setting,
)
from .web_database import (
    immediate_transaction as _immediate_transaction,
)
from .web_database import (
    set_web_setting as _set_web_setting,
)
from .web_database import (
    web_setting as _web_setting,
)
from .web_database import (
    web_setting_or_none as _web_setting_or_none,  # noqa: F401 - staged compatibility import
)
from .web_metadata import json_object as _json_object
from .web_models import (
    PASSWORD_MIN_LENGTH,
    AdminRecoveryClaim,
    AuthSessionResponse,
    CsrfResponse,
    LoginRequest,
    LoginThrottleEntry,
    ResetAdminClaimRequest,
    SetupClaimRequest,
    SetupStatusResponse,
    WebSettings,
)
from .web_redaction import (
    SENSITIVE_ENV_KEYS,  # noqa: F401 - staged compatibility import
    SENSITIVE_FIELD_KEY_PARTS,  # noqa: F401 - staged compatibility import
)
from .web_redaction import (
    redact_sensitive_text as _redact_sensitive_text,  # noqa: F401 - staged compatibility import
)
from .web_redaction import (
    redact_unknown_absolute_paths as _redact_unknown_absolute_paths,  # noqa: F401 - staged compatibility import
)
from .web_redaction import (
    safe_exception_detail as _safe_exception_detail,
)
from .web_redaction import (
    sanitize_support_bundle_text as _sanitize_support_bundle_text,  # noqa: F401 - staged compatibility import
)
from .web_redaction import (
    sanitize_support_bundle_value as _sanitize_support_bundle_value,  # noqa: F401 - staged compatibility import
)
from .web_redaction import (
    sanitize_support_bundle_value_with_secrets as _sanitize_support_bundle_value_with_secrets,  # noqa: F401 - staged compatibility import
)
from .web_redaction import (
    sensitive_mapping_key as _sensitive_mapping_key,  # noqa: F401 - staged compatibility import
)
from .web_redaction import (
    strip_validation_inputs as _strip_validation_inputs,
)
from .web_request_context import (
    effective_origin as _effective_origin,
)
from .web_request_context import (
    host_from_origin as _host_from_origin,
)
from .web_request_context import (
    normalize_host as _normalize_host,
)
from .web_request_context import (
    normalize_origin as _normalize_origin,
)
from .web_request_context import (
    raw_client_is_loopback as _raw_client_is_loopback,  # noqa: F401 - staged compatibility import
)
from .web_request_context import (
    request_client_address as _request_client_address,
)
from .web_request_context import (
    request_settings as _settings,
)
from .web_request_context import (
    trusted_forwarded_origin as _trusted_forwarded_origin,  # noqa: F401 - staged compatibility import
)

SESSION_MAX_AGE_SECONDS = 86_400
SETUP_CLAIM_MAX_AGE_SECONDS = 86_400
LOGIN_THROTTLE_MAX_FAILURES = 5
LOGIN_THROTTLE_COOLDOWN_SECONDS = 60.0
LOGIN_THROTTLE_MAX_ENTRIES = 1024
LOGIN_THROTTLE_MAX_CLIENT_ENTRIES = 1024
WEB_TOKEN_RECOMMENDED_MIN_LENGTH = 32
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS", "TRACE"})
TRUE_VALUES = frozenset({"1", "true", "yes", "on"})
FALSE_VALUES = frozenset({"", "0", "false", "no", "off"})
SECURE_COOKIE_MODES = frozenset({"auto", "true", "false"})
CSRF_HEADER = "x-wud-csrf-token"
CSRF_COOKIE = "wud_csrf_token"
SESSION_COOKIE = "wud_session"
SETUP_CLAIM_HASH_KEY = "setup_claim_hash"
SETUP_CLAIM_EXPIRES_KEY = "setup_claim_expires_at"
ONBOARDING_FIRST_RUN_AT_KEY = "onboarding_first_run_at"
RESET_ADMIN_CLAIM_HASH_KEY = "reset_admin_claim_hash"
RESET_ADMIN_CLAIM_EXPIRES_KEY = "reset_admin_claim_expires_at"
RESET_ADMIN_CLAIM_USER_ID_KEY = "reset_admin_claim_user_id"
DEFAULT_ALLOWED_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
# Shown for a wrong username, a wrong password, and a rate-limited attempt
# alike, so it never reveals which one it was.
LOGIN_FAILED_DETAIL = (
    "Sign-in failed. Check your username and password, then try again. After "
    "several failed attempts, wait a minute first."
)
SETUP_LINK_INVALID_DETAIL = (
    "This setup link is not valid. Use the newest one in the WUDup logs: "
    "docker compose logs wudup"
)
SETUP_LINK_EXPIRED_DETAIL = (
    "This setup link has expired. Run docker compose restart wudup, then use the "
    "new link in the WUDup logs: docker compose logs wudup"
)
HOST_NOT_ALLOWED_DETAIL = (
    "host is not allowed. In .env, set WUD_WEB_PUBLIC_ORIGIN to the address you "
    "open in the browser, or add its hostname or IP to WUD_WEB_ALLOWED_HOSTS, "
    "then run docker compose up -d."
)
ORIGIN_NOT_ALLOWED_DETAIL = (
    "origin is not allowed. Open the WebUI at the address set in "
    "WUD_WEB_PUBLIC_ORIGIN, or set it in .env to the address you are using and "
    "run docker compose up -d."
)
DATABASE_BUSY_DETAIL = (
    "WUDup could not use its database because another task, such as an "
    "update run, is using it. Try again in a few seconds."
)
DATABASE_BUSY_RETRY_AFTER_SECONDS = "5"
SETUP_DONE_BUSY_DETAIL = (
    "Your admin account was created, but WUDup could not sign you in because "
    "another task, such as an update run, is using its database. Sign in with "
    "your new username and password in a few seconds."
)
RESET_DONE_BUSY_DETAIL = (
    "Your admin password was reset, but WUDup could not sign you in because "
    "another task, such as an update run, is using its database. Sign in with "
    "your new password in a few seconds."
)
PASSWORD_HASHER = PasswordHasher()
LOGGER = logging.getLogger(__name__)


class WebConfigError(ValueError):
    """Raised when WebUI configuration is invalid."""


class WebAdminResetError(RuntimeError):
    """Raised when local admin recovery cannot be issued."""


def _password_hasher() -> Any:
    return PASSWORD_HASHER


def _login_throttle_max_failures() -> int:
    return LOGIN_THROTTLE_MAX_FAILURES


def _login_throttle_cooldown_seconds() -> float:
    return LOGIN_THROTTLE_COOLDOWN_SECONDS


def _login_throttle_max_entries() -> int:
    return LOGIN_THROTTLE_MAX_ENTRIES


def _login_throttle_max_client_entries() -> int:
    return LOGIN_THROTTLE_MAX_CLIENT_ENTRIES


async def request_safety_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
    settings: WebSettings,
) -> Response:
    host_error = _host_header_error(request, settings)
    if host_error is not None:
        return host_error
    if _requires_csrf_origin_check(request):
        error = _csrf_origin_error(request, settings)
        if error is not None:
            return error
    return await call_next(request)


def require_auth(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> None:
    settings = _settings(request)
    if settings.dev_no_auth:
        return
    if _setup_required(settings):
        raise HTTPException(status_code=403, detail="setup required")
    if _bearer_token_accepted(settings, request, authorization):
        return
    if _session_user(settings, request) is not None:
        return
    raise HTTPException(
        status_code=401,
        detail="authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def api_setup_status(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> SetupStatusResponse:
    settings = _settings(request)
    setup_required = _setup_required(settings)
    return SetupStatusResponse(
        setup_required=setup_required,
        claim_required=setup_required and not settings.dev_no_auth,
        authenticated=_request_authenticated(settings, request, authorization),
        auth_required=settings.auth_required,
        dev_auth_bypass=settings.dev_no_auth,
        mutations_enabled=settings.mutations_enabled,
        password_min_length=PASSWORD_MIN_LENGTH,
    )


def api_setup_claim(
    payload: SetupClaimRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    settings = _settings(request)
    if settings.dev_no_auth:
        return _auth_session_response(
            settings,
            authenticated=True,
            setup_required=False,
        )
    username = _normalize_username(payload.username)
    if not username:
        raise HTTPException(status_code=422, detail="username is required")
    user_id, password_hash = _claim_initial_admin(
        settings, payload.claim, username, payload.password
    )
    session_id = _create_session_after_account_change(
        settings,
        user_id=user_id,
        password_hash=password_hash,
        request=request,
        busy_detail=SETUP_DONE_BUSY_DETAIL,
    )
    if session_id is None:
        raise _auth_failed()
    _set_session_cookie(response, session_id, request, settings)
    return _auth_session_response(
        settings,
        authenticated=True,
        setup_required=False,
        username=username,
    )


def api_auth_csrf(request: Request, response: Response) -> CsrfResponse:
    csrf_token = secrets.token_urlsafe(32)
    _set_csrf_cookie(response, csrf_token, request, _settings(request))
    return CsrfResponse(csrf_token=csrf_token)


def api_auth_login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    settings = _settings(request)
    if settings.dev_no_auth:
        return _auth_session_response(
            settings,
            authenticated=True,
            setup_required=False,
        )
    if _setup_required(settings):
        raise HTTPException(status_code=403, detail="setup required")
    username = _normalize_username(payload.username)
    # Reserve the attempt before the slow password check so concurrent
    # requests cannot all pass the throttle before any failure is recorded.
    if not _reserve_login_attempt(request, settings, username):
        raise _login_failed()
    try:
        user = _verify_web_user(settings, payload.username, payload.password)
        if user is None:
            _record_login_failure(request, settings, username)
            raise _login_failed()
        session_id = _create_web_session(
            settings,
            user_id=int(user["id"]),
            password_hash=str(user["password_hash"]),
            request=request,
        )
        if session_id is None:
            _record_login_failure(request, settings, username)
            raise _login_failed()
        _clear_login_throttle(request, settings, username)
    finally:
        _release_login_attempt(request, settings, username)
    _set_session_cookie(response, session_id, request, settings)
    return _auth_session_response(
        settings,
        authenticated=True,
        setup_required=False,
        username=str(user["username"]),
    )


def api_auth_reset_admin_claim(
    payload: ResetAdminClaimRequest,
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    settings = _settings(request)
    username = _normalize_username(payload.username)
    if not username:
        raise HTTPException(status_code=422, detail="username is required")
    user_id, password_hash = _redeem_admin_recovery_claim(
        settings,
        claim=payload.claim,
        username=username,
        password=payload.password,
    )
    session_id = _create_session_after_account_change(
        settings,
        user_id=user_id,
        password_hash=password_hash,
        request=request,
        busy_detail=RESET_DONE_BUSY_DETAIL,
    )
    if session_id is None:
        raise _auth_failed()
    _set_session_cookie(response, session_id, request, settings)
    return _auth_session_response(
        settings,
        authenticated=True,
        setup_required=False,
        username=username,
    )


def api_auth_logout(
    request: Request,
    response: Response,
) -> AuthSessionResponse:
    settings = _settings(request)
    _revoke_web_session(settings, request.cookies.get(SESSION_COOKIE, ""))
    _clear_session_cookie(response)
    _clear_csrf_cookie(response)
    return _auth_session_response(
        settings,
        authenticated=settings.dev_no_auth,
        setup_required=_setup_required(settings),
    )


def api_auth_session(
    request: Request,
    authorization: Annotated[str | None, Header()] = None,
) -> AuthSessionResponse:
    settings = _settings(request)
    setup_required = _setup_required(settings)
    user = _session_user(settings, request)
    authenticated = (
        settings.dev_no_auth
        or (
            not setup_required
            and _bearer_token_accepted(settings, request, authorization)
        )
        or user is not None
    )
    return _auth_session_response(
        settings,
        authenticated=authenticated,
        setup_required=setup_required,
        username=None if user is None else str(user["username"]),
    )


def _auth_session_response(
    settings: WebSettings,
    *,
    authenticated: bool,
    setup_required: bool,
    username: str | None = None,
) -> AuthSessionResponse:
    return AuthSessionResponse(
        authenticated=authenticated,
        setup_required=setup_required,
        auth_required=settings.auth_required,
        dev_auth_bypass=settings.dev_no_auth,
        mutations_enabled=settings.mutations_enabled,
        username=username,
    )


async def _validation_exception_handler(
    _request: Request,
    exc: RequestValidationError,
) -> JSONResponse:
    return JSONResponse(
        status_code=422,
        content={"detail": jsonable_encoder(_strip_validation_inputs(exc.errors()))},
    )


def _prepare_web_auth_state(settings: WebSettings) -> str:
    with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
        init_db(conn)
        user_count = _web_user_count(conn)
        if user_count > 0:
            _delete_web_setting(conn, SETUP_CLAIM_HASH_KEY)
            _delete_web_setting(conn, SETUP_CLAIM_EXPIRES_KEY)
            return ""
        claim = secrets.token_urlsafe(32)
        with conn:
            _set_web_setting(conn, SETUP_CLAIM_HASH_KEY, _secret_hash(claim))
            _set_web_setting(
                conn,
                SETUP_CLAIM_EXPIRES_KEY,
                _utc_timestamp_after(SETUP_CLAIM_MAX_AGE_SECONDS),
            )
        return claim


def _setup_required(settings: WebSettings) -> bool:
    if settings.dev_no_auth:
        return False
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            return _web_user_count(conn) == 0
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise _auth_database_error(settings, "could not read web auth state", exc) from exc


def _claim_initial_admin(
    settings: WebSettings,
    claim: str,
    username: str,
    password: str,
) -> tuple[int, str]:
    now = utc_timestamp()
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            with _immediate_transaction(conn):
                if _web_user_count(conn) > 0:
                    raise HTTPException(status_code=409, detail="setup is complete")
                expected_hash = _web_setting(conn, SETUP_CLAIM_HASH_KEY)
                expires_at = _web_setting(conn, SETUP_CLAIM_EXPIRES_KEY)
                if not expected_hash or not expires_at:
                    raise HTTPException(status_code=403, detail=SETUP_LINK_INVALID_DETAIL)
                if expires_at < now:
                    raise HTTPException(status_code=403, detail=SETUP_LINK_EXPIRED_DETAIL)
                if not secrets.compare_digest(expected_hash, _secret_hash(claim)):
                    raise HTTPException(status_code=403, detail=SETUP_LINK_INVALID_DETAIL)
                password_hash = _password_hasher().hash(password)
                cursor = conn.execute(
                    """
                    INSERT INTO web_users (
                        username,
                        password_hash,
                        role,
                        created_at,
                        password_updated_at
                    )
                    VALUES (?, ?, 'admin', ?, ?)
                    """,
                    (username, password_hash, now, now),
                )
                _delete_web_setting(conn, SETUP_CLAIM_HASH_KEY)
                _delete_web_setting(conn, SETUP_CLAIM_EXPIRES_KEY)
                _set_web_setting(conn, ONBOARDING_FIRST_RUN_AT_KEY, now)
                return inserted_row_id(cursor), password_hash
    except HTTPException:
        raise
    except sqlite3.IntegrityError as exc:
        raise HTTPException(status_code=409, detail="username is unavailable") from exc
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise _auth_database_error(settings, "could not complete setup", exc) from exc


def issue_admin_recovery_claim(
    settings: WebSettings,
    username: str,
) -> AdminRecoveryClaim:
    normalized = _normalize_username(username)
    if not normalized:
        raise WebAdminResetError("username is required")

    db_path = settings.config.db_path
    if str(db_path) != ":memory:" and not db_path.is_file():
        raise WebAdminResetError(f"database file does not exist: {db_path}")

    now = utc_timestamp()
    claim = secrets.token_urlsafe(32)
    expires_at = _utc_timestamp_after(SETUP_CLAIM_MAX_AGE_SECONDS)
    disabled_password_hash = _password_hasher().hash(secrets.token_urlsafe(96))
    try:
        with open_db(db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            with _immediate_transaction(conn):
                user = _active_admin_user(conn, normalized)
                if user is None:
                    if _web_user_count(conn) == 0:
                        raise WebAdminResetError("WebUI setup is not complete")
                    raise WebAdminResetError(f"active admin user not found: {normalized}")
                user_id = int(user["id"])
                conn.execute(
                    """
                    UPDATE web_users
                    SET password_hash = ?,
                        password_updated_at = ?
                    WHERE id = ?
                    """,
                    (disabled_password_hash, now, user_id),
                )
                revoked_sessions = conn.execute(
                    """
                    UPDATE web_sessions
                    SET revoked_at = ?
                    WHERE user_id = ?
                      AND revoked_at IS NULL
                    """,
                    (now, user_id),
                ).rowcount
                _set_web_setting(conn, RESET_ADMIN_CLAIM_HASH_KEY, _secret_hash(claim))
                _set_web_setting(conn, RESET_ADMIN_CLAIM_EXPIRES_KEY, expires_at)
                _set_web_setting(conn, RESET_ADMIN_CLAIM_USER_ID_KEY, str(user_id))
                audit_run_id = _insert_auth_audit(
                    conn,
                    settings,
                    source="cli",
                    operation="admin_reset_claim_issued",
                    username=normalized,
                    user_id=user_id,
                    before={
                        "password_updated_at": str(user["password_updated_at"]),
                    },
                    after={
                        "claim_expires_at": expires_at,
                        "password_invalidated": True,
                        "revoked_sessions": max(0, int(revoked_sessions)),
                    },
                )
                return AdminRecoveryClaim(
                    username=normalized,
                    claim=claim,
                    expires_at=expires_at,
                    revoked_sessions=max(0, int(revoked_sessions)),
                    audit_run_id=audit_run_id,
                )
    except WebAdminResetError:
        raise
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise WebAdminResetError(f"could not issue admin recovery claim: {exc}") from exc


def _redeem_admin_recovery_claim(
    settings: WebSettings,
    *,
    claim: str,
    username: str,
    password: str,
) -> tuple[int, str]:
    now = utc_timestamp()
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            with _immediate_transaction(conn):
                expected_hash = _web_setting(conn, RESET_ADMIN_CLAIM_HASH_KEY)
                expires_at = _web_setting(conn, RESET_ADMIN_CLAIM_EXPIRES_KEY)
                user_id_raw = _web_setting(conn, RESET_ADMIN_CLAIM_USER_ID_KEY)
                if not expected_hash or not expires_at or not user_id_raw:
                    raise HTTPException(
                        status_code=403,
                        detail="admin recovery claim is invalid",
                    )
                if expires_at < now:
                    raise HTTPException(
                        status_code=403,
                        detail="admin recovery claim expired",
                    )
                if not secrets.compare_digest(expected_hash, _secret_hash(claim)):
                    raise HTTPException(
                        status_code=403,
                        detail="admin recovery claim is invalid",
                    )
                try:
                    user_id = int(user_id_raw)
                except ValueError as exc:
                    raise HTTPException(
                        status_code=403,
                        detail="admin recovery claim is invalid",
                    ) from exc
                user = conn.execute(
                    """
                    SELECT *
                    FROM web_users
                    WHERE id = ?
                      AND username = ?
                      AND role = 'admin'
                      AND disabled_at IS NULL
                    LIMIT 1
                    """,
                    (user_id, username),
                ).fetchone()
                if user is None:
                    raise HTTPException(
                        status_code=403,
                        detail="admin recovery claim is invalid",
                    )
                password_hash = _password_hasher().hash(password)
                conn.execute(
                    """
                    UPDATE web_users
                    SET password_hash = ?,
                        password_updated_at = ?
                    WHERE id = ?
                    """,
                    (password_hash, now, user_id),
                )
                _delete_admin_recovery_claim(conn)
                _insert_auth_audit(
                    conn,
                    settings,
                    source="webui",
                    operation="admin_reset_password_changed",
                    username=username,
                    user_id=user_id,
                    before={
                        "claim_expires_at": expires_at,
                    },
                    after={
                        "password_updated_at": now,
                    },
                )
                return user_id, password_hash
    except HTTPException:
        raise
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise _auth_database_error(settings, "could not reset admin password", exc) from exc


def _verify_web_user(
    settings: WebSettings,
    username: str,
    password: str,
) -> sqlite3.Row | None:
    normalized = _normalize_username(username)
    if not normalized:
        return None
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            user = conn.execute(
                """
                SELECT *
                FROM web_users
                WHERE username = ?
                  AND disabled_at IS NULL
                LIMIT 1
                """,
                (normalized,),
            ).fetchone()
            if user is None:
                # Do the same Argon2 work as for a real user, so response
                # timing does not reveal whether the username exists.
                try:
                    _password_hasher().verify(_dummy_password_hash(), password)
                except (InvalidHashError, VerificationError, VerifyMismatchError):
                    pass
                return None
            try:
                verified = _password_hasher().verify(
                    str(user["password_hash"]),
                    password,
                )
            except (InvalidHashError, VerificationError, VerifyMismatchError):
                return None
            if not verified:
                return None
            if _password_hasher().check_needs_rehash(
                str(user["password_hash"])
            ):
                return _rehash_web_user(conn, user, password)
            return user
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise _auth_database_error(settings, "could not verify credentials", exc) from exc


@cache
def _dummy_password_hash() -> str:
    return _password_hasher().hash(secrets.token_urlsafe(32))


def _rehash_web_user(
    conn: sqlite3.Connection,
    user: sqlite3.Row,
    password: str,
) -> sqlite3.Row | None:
    with conn:
        cursor = conn.execute(
            """
            UPDATE web_users
            SET password_hash = ?,
                password_updated_at = ?
            WHERE id = ?
              AND password_hash = ?
              AND disabled_at IS NULL
            """,
            (
                _password_hasher().hash(password),
                utc_timestamp(),
                user["id"],
                user["password_hash"],
            ),
        )
        # Capture the current credential before releasing the write transaction.
        user = conn.execute(
            "SELECT * FROM web_users WHERE id = ?", (user["id"],)
        ).fetchone()
    if cursor.rowcount == 1:
        return user
    # Another login may have rehashed the same password. Verify the current
    # credential before allowing session issuance.
    if user is None or user["disabled_at"] is not None:
        return None
    try:
        if not _password_hasher().verify(user["password_hash"], password):
            return None
    except (InvalidHashError, VerificationError, VerifyMismatchError):
        return None
    return user


def _auth_failed() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail="authentication required",
        headers={"WWW-Authenticate": "Bearer"},
    )


def _login_failed() -> HTTPException:
    return HTTPException(
        status_code=401,
        detail=LOGIN_FAILED_DETAIL,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _reserve_login_attempt(
    request: Request,
    settings: WebSettings,
    username: str,
) -> bool:
    """Count an in-flight attempt toward the limit; release it when done."""
    client_address = _request_client_address(request, settings)
    key = _login_throttle_key(username, client_address)
    now = time.monotonic()
    with request.app.state.web_login_throttle_lock:
        throttle: dict[tuple[str, str], LoginThrottleEntry] = (
            request.app.state.web_login_throttle
        )
        client_throttle: dict[str, LoginThrottleEntry] = (
            request.app.state.web_login_client_throttle
        )
        pending: dict[tuple[str, str], int] = request.app.state.web_login_pending
        client_pending: dict[str, int] = request.app.state.web_login_client_pending
        _prune_login_throttle(throttle, now)
        _prune_login_throttle(client_throttle, now)
        if _login_attempts_exhausted(
            throttle.get(key), pending.get(key, 0), now
        ) or _login_attempts_exhausted(
            client_throttle.get(client_address),
            client_pending.get(client_address, 0),
            now,
        ):
            return False
        pending[key] = pending.get(key, 0) + 1
        client_pending[client_address] = client_pending.get(client_address, 0) + 1
        return True


def _release_login_attempt(
    request: Request,
    settings: WebSettings,
    username: str,
) -> None:
    client_address = _request_client_address(request, settings)
    key = _login_throttle_key(username, client_address)
    with request.app.state.web_login_throttle_lock:
        _decrement_pending(request.app.state.web_login_pending, key)
        _decrement_pending(request.app.state.web_login_client_pending, client_address)


def _decrement_pending(pending: dict[Any, int], key: object) -> None:
    remaining = pending.get(key, 0) - 1
    if remaining > 0:
        pending[key] = remaining
    else:
        pending.pop(key, None)


def _login_attempts_exhausted(
    entry: LoginThrottleEntry | None,
    pending: int,
    now: float,
) -> bool:
    if entry is not None and entry.locked_until > now:
        return True
    failures = 0 if entry is None else entry.failures
    return failures + pending >= _login_throttle_max_failures()


def _record_login_failure(
    request: Request,
    settings: WebSettings,
    username: str,
) -> None:
    client_address = _request_client_address(request, settings)
    key = _login_throttle_key(username, client_address)
    now = time.monotonic()
    with request.app.state.web_login_throttle_lock:
        throttle: dict[tuple[str, str], LoginThrottleEntry] = (
            request.app.state.web_login_throttle
        )
        client_throttle: dict[str, LoginThrottleEntry] = (
            request.app.state.web_login_client_throttle
        )
        _prune_login_throttle(throttle, now)
        _prune_login_throttle(client_throttle, now)
        _record_login_client_failure(
            client_throttle,
            client_address,
            now,
        )
        entry = throttle.get(key)
        if entry is None:
            if (
                len(throttle) >= _login_throttle_max_entries()
                and not _evict_login_throttle_entry(throttle, now)
            ):
                return
            entry = LoginThrottleEntry(
                failures=1,
                first_failed_at=now,
                last_failed_at=now,
            )
            throttle[key] = entry
        else:
            entry.failures += 1
            entry.last_failed_at = now
        if entry.failures >= _login_throttle_max_failures():
            entry.locked_until = now + _login_throttle_cooldown_seconds()


def _clear_login_throttle(
    request: Request,
    settings: WebSettings,
    username: str,
) -> None:
    client_address = _request_client_address(request, settings)
    key = _login_throttle_key(username, client_address)
    with request.app.state.web_login_throttle_lock:
        request.app.state.web_login_throttle.pop(key, None)
        request.app.state.web_login_client_throttle.pop(client_address, None)


def _login_throttle_key(
    username: str,
    client_address: str,
) -> tuple[str, str]:
    return (
        _normalize_username(username).casefold(),
        client_address,
    )


def _record_login_client_failure(
    throttle: dict[str, LoginThrottleEntry],
    client_address: str,
    now: float,
) -> None:
    entry = throttle.get(client_address)
    if entry is None:
        if len(throttle) >= _login_throttle_max_client_entries():
            _evict_login_throttle_entry(throttle, now, preserve_locked=False)
        entry = LoginThrottleEntry(
            failures=1,
            first_failed_at=now,
            last_failed_at=now,
        )
        throttle[client_address] = entry
    else:
        entry.failures += 1
        entry.last_failed_at = now
    if entry.failures >= _login_throttle_max_failures():
        entry.locked_until = now + _login_throttle_cooldown_seconds()


def _prune_login_throttle(
    throttle: dict[Any, LoginThrottleEntry],
    now: float,
) -> None:
    for key, entry in list(throttle.items()):
        if now - entry.last_failed_at >= _login_throttle_cooldown_seconds():
            throttle.pop(key, None)


def _evict_login_throttle_entry(
    throttle: dict[Any, LoginThrottleEntry],
    now: float,
    *,
    preserve_locked: bool = True,
) -> bool:
    evictable = [
        (key, entry)
        for key, entry in throttle.items()
        if not preserve_locked or entry.locked_until <= now
    ]
    if not evictable:
        return False
    key, _entry = min(
        evictable,
        key=lambda item: (item[1].last_failed_at, item[1].first_failed_at),
    )
    throttle.pop(key, None)
    return True


def _create_web_session(
    settings: WebSettings,
    *,
    user_id: int,
    password_hash: str,
    request: Request,
) -> str | None:
    session_id = secrets.token_urlsafe(48)
    now = utc_timestamp()
    expires_at = _utc_timestamp_after(SESSION_MAX_AGE_SECONDS)
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            with conn:
                # Recovery either changes the hash first, or revokes this session
                # after insertion. The credential check and insert must be atomic.
                cursor = conn.execute(
                    """
                    INSERT INTO web_sessions (
                        id_hash,
                        user_id,
                        created_at,
                        last_seen_at,
                        expires_at,
                        user_agent_hash
                    )
                    SELECT ?, id, ?, ?, ?, ?
                    FROM web_users
                    WHERE id = ?
                      AND password_hash = ?
                      AND disabled_at IS NULL
                    """,
                    (
                        _secret_hash(session_id),
                        now,
                        now,
                        expires_at,
                        _user_agent_hash(request),
                        user_id,
                        password_hash,
                    ),
                )
                if cursor.rowcount != 1:
                    return None
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise _auth_database_error(settings, "could not create session", exc) from exc
    return session_id


def _create_session_after_account_change(
    settings: WebSettings,
    *,
    user_id: int,
    password_hash: str,
    request: Request,
    busy_detail: str,
) -> str | None:
    """Create a session once setup or recovery has already committed.

    Retrying the request cannot succeed because its claim is used up, so a
    busy database tells the operator to sign in instead of to retry.
    """

    try:
        return _create_web_session(
            settings, user_id=user_id, password_hash=password_hash, request=request
        )
    except HTTPException as exc:
        if exc.status_code == 503:
            raise _database_busy_http_error(busy_detail) from exc
        raise


def _session_user(
    settings: WebSettings,
    request: Request,
    *,
    touch: bool | None = None,
) -> sqlite3.Row | None:
    session_id = request.cookies.get(SESSION_COOKIE, "")
    if not session_id:
        return None
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            row = conn.execute(
                """
                SELECT web_sessions.id_hash, web_users.*
                FROM web_sessions
                JOIN web_users ON web_users.id = web_sessions.user_id
                WHERE web_sessions.id_hash = ?
                  AND web_sessions.revoked_at IS NULL
                  AND web_sessions.expires_at >= ?
                  AND web_users.disabled_at IS NULL
                LIMIT 1
                """,
                (_secret_hash(session_id), utc_timestamp()),
            ).fetchone()
            if row is None:
                return None
            if touch is None:
                touch = str(getattr(request, "method", "")).upper() not in SAFE_METHODS
            if touch:
                with conn:
                    conn.execute(
                        """
                        UPDATE web_sessions
                        SET last_seen_at = ?
                        WHERE id_hash = ?
                        """,
                        (utc_timestamp(), row["id_hash"]),
                    )
            return row
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        if _database_busy(exc):
            raise _database_busy_http_error() from exc
        return None


def _database_busy(exc: BaseException) -> bool:
    """Return True when SQLite gave up waiting for another connection's lock.

    Only SQLITE_BUSY clears on retry. SQLITE_LOCKED is a conflict inside one
    connection, so it keeps the ordinary error path.
    """

    if not isinstance(exc, sqlite3.OperationalError):
        return False
    code = getattr(exc, "sqlite_errorcode", None)
    if code is None:
        return str(exc) == "database is locked"
    return code & 0xFF == sqlite3.SQLITE_BUSY


def _database_busy_http_error(detail: str = DATABASE_BUSY_DETAIL) -> HTTPException:
    # A busy database is not a missing session: answering 401 would look like
    # a sign-out even though the session may be valid.
    return HTTPException(
        status_code=503,
        detail=detail,
        headers={"Retry-After": DATABASE_BUSY_RETRY_AFTER_SECONDS},
    )


def _auth_database_error(
    settings: WebSettings,
    action: str,
    exc: BaseException,
) -> HTTPException:
    if _database_busy(exc):
        return _database_busy_http_error()
    return HTTPException(
        status_code=500,
        detail=_safe_exception_detail(settings, action, exc),
    )


def _revoke_web_session(settings: WebSettings, session_id: str) -> None:
    if not session_id:
        return
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            with conn:
                conn.execute(
                    """
                    UPDATE web_sessions
                    SET revoked_at = ?
                    WHERE id_hash = ?
                    """,
                    (utc_timestamp(), _secret_hash(session_id)),
                )
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        if _database_busy(exc):
            # Fail before the cookies are cleared so the operator can retry;
            # a busy database clears within seconds.
            raise _database_busy_http_error() from exc
        LOGGER.warning(
            "Sign-out cleared the browser cookies, but WUDup could not mark the "
            "session as signed out in its database, so it stays valid until it "
            "expires. Check the WUDup database file and its permissions. "
            "Details: %s",
            exc,
        )


def _request_authenticated(
    settings: WebSettings,
    request: Request,
    authorization: str | None,
) -> bool:
    if settings.dev_no_auth:
        return True
    if _setup_required(settings):
        return False
    return _bearer_token_accepted(settings, request, authorization) or _session_user(
        settings,
        request,
    ) is not None


def _active_admin_user(
    conn: sqlite3.Connection,
    username: str,
) -> sqlite3.Row | None:
    return conn.execute(
        """
        SELECT *
        FROM web_users
        WHERE username = ?
          AND role = 'admin'
          AND disabled_at IS NULL
        LIMIT 1
        """,
        (username,),
    ).fetchone()


def _web_user_count(conn: sqlite3.Connection) -> int:
    row = conn.execute("SELECT COUNT(*) FROM web_users").fetchone()
    return int(row[0])


def _delete_admin_recovery_claim(conn: sqlite3.Connection) -> None:
    _delete_web_setting(conn, RESET_ADMIN_CLAIM_HASH_KEY)
    _delete_web_setting(conn, RESET_ADMIN_CLAIM_EXPIRES_KEY)
    _delete_web_setting(conn, RESET_ADMIN_CLAIM_USER_ID_KEY)


def _insert_auth_audit(
    conn: sqlite3.Connection,
    settings: WebSettings,
    *,
    source: str,
    operation: str,
    username: str,
    user_id: int,
    before: dict[str, Any] | None,
    after: dict[str, Any] | None,
) -> int:
    now = utc_timestamp()
    metadata = {
        "source": source,
        "operation": operation,
        "actor_type": "cli" if source == "cli" else "reset_claim",
        "resource_type": "web_user",
        "resource_id": str(user_id),
        "target": {
            "user_id": user_id,
            "username": username,
        },
    }
    cursor = conn.execute(
        """
        INSERT INTO update_runs (
            started_at,
            finished_at,
            status,
            dry_run,
            mode,
            wud_file,
            log_file,
            metadata_json
        )
        VALUES (?, ?, 'success', 0, 'web-auth', ?, '', ?)
        """,
        (
            now,
            now,
            str(settings.config.wud_out_file),
            _json_object(metadata),
        ),
    )
    run_id = inserted_row_id(cursor)
    conn.execute(
        """
        INSERT INTO update_events (
            run_id,
            created_at,
            service_name,
            stack_name,
            image,
            target_image,
            status,
            metadata_json
        )
        VALUES (?, ?, ?, '', 'web_user', ?, 'success', ?)
        """,
        (
            run_id,
            now,
            username,
            str(user_id),
            _json_object({**metadata, "before": before, "after": after}),
        ),
    )
    return run_id


def _bearer_token_accepted(
    settings: WebSettings,
    request: Request,
    authorization: str | None,
) -> bool:
    """Check a bearer token, throttling wrong tokens per client address.

    Bearer failures use their own bucket so a client with a stale token
    cannot lock browser password logins out of the same address.
    """
    if not settings.auth_token:
        return False
    scheme, separator, token = (authorization or "").partition(" ")
    # An empty token can never match, so it does not count as a guess.
    if separator != " " or scheme.lower() != "bearer" or not token:
        return False
    client_address = _request_client_address(request, settings)
    now = time.monotonic()
    with request.app.state.web_login_throttle_lock:
        throttle: dict[str, LoginThrottleEntry] = (
            request.app.state.web_bearer_throttle
        )
        _prune_login_throttle(throttle, now)
        entry = throttle.get(client_address)
        if entry is not None and entry.locked_until > now:
            return False
        if _bearer_token_valid(settings, authorization):
            return True
        _record_login_client_failure(throttle, client_address, now)
        return False


def _bearer_token_valid(settings: WebSettings, authorization: str | None) -> bool:
    if not settings.auth_token:
        return False
    scheme, separator, token = (authorization or "").partition(" ")
    return (
        separator == " "
        and scheme.lower() == "bearer"
        and secrets.compare_digest(token, settings.auth_token)
    )


def request_actor_type(settings: WebSettings, request: Request) -> str:
    if settings.dev_no_auth:
        return "dev"
    authorization = request.headers.get("authorization")
    if _bearer_token_valid(settings, authorization):
        return "bearer"
    if request.cookies.get(SESSION_COOKIE):
        return "session"
    return "unknown"


def _normalize_username(value: str) -> str:
    return value.strip()


def _secret_hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def _user_agent_hash(request: Request) -> str:
    user_agent = request.headers.get("user-agent", "")
    return "" if not user_agent else _secret_hash(user_agent)


def _utc_timestamp_after(seconds: int) -> str:
    return (
        datetime.now(UTC).replace(microsecond=0)
        + timedelta(seconds=seconds)
    ).isoformat()


def _set_csrf_cookie(
    response: Response,
    csrf_token: str,
    request: Request,
    settings: WebSettings,
) -> None:
    response.set_cookie(
        CSRF_COOKIE,
        csrf_token,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=False,
        samesite="strict",
        path="/",
        secure=_secure_cookie(settings, request),
    )


def _clear_csrf_cookie(response: Response) -> None:
    response.delete_cookie(CSRF_COOKIE, path="/", samesite="strict")


def _set_session_cookie(
    response: Response,
    session: str,
    request: Request,
    settings: WebSettings,
) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        session,
        max_age=SESSION_MAX_AGE_SECONDS,
        httponly=True,
        samesite="strict",
        path="/",
        secure=_secure_cookie(settings, request),
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/", samesite="strict")


def _requires_csrf_origin_check(request: Request) -> bool:
    return request.method.upper() not in SAFE_METHODS and request.url.path.startswith(
        "/api/v1/"
    )


def _csrf_origin_error(
    request: Request,
    settings: WebSettings,
) -> JSONResponse | None:
    origin = request.headers.get("origin", "")
    if not origin:
        return _forbidden("origin header is required")
    if not _origin_allowed(request, settings, origin):
        return _forbidden(ORIGIN_NOT_ALLOWED_DETAIL)
    csrf_header = request.headers.get(CSRF_HEADER, "")
    csrf_cookie = request.cookies.get(CSRF_COOKIE, "")
    if not csrf_header or not csrf_cookie:
        return _forbidden("csrf token is required")
    if not secrets.compare_digest(csrf_header, csrf_cookie):
        return _forbidden("csrf token is invalid")
    return None


def _host_header_error(
    request: Request,
    settings: WebSettings,
) -> JSONResponse | None:
    host = request.headers.get("host", "")
    normalized = _normalize_host(host)
    if normalized and normalized in settings.allowed_hosts:
        return None
    return JSONResponse({"detail": HOST_NOT_ALLOWED_DETAIL}, status_code=400)


def _origin_allowed(
    request: Request,
    settings: WebSettings,
    origin: str,
) -> bool:
    normalized = _normalize_origin(origin)
    if not normalized:
        return False
    if normalized in settings.allowed_origins:
        return True
    same_origin = _effective_origin(request, settings)
    return secrets.compare_digest(normalized, same_origin)


def _secure_cookie(settings: WebSettings, request: Request) -> bool:
    if settings.secure_cookies == "true":
        return True
    if settings.secure_cookies == "false":
        return False
    return _effective_origin(request, settings).startswith("https://")


def _forbidden(detail: str) -> JSONResponse:
    return JSONResponse({"detail": detail}, status_code=403)


def weak_auth_token_warning(settings: WebSettings) -> str:
    if not settings.auth_token or (
        len(settings.auth_token) >= WEB_TOKEN_RECOMMENDED_MIN_LENGTH
    ):
        return ""
    return (
        f"WUD_WEB_TOKEN is shorter than {WEB_TOKEN_RECOMMENDED_MIN_LENGTH} "
        "characters, so a client that can reach the WebUI could guess it. "
        "Replace it with a long random value, for example from "
        "`openssl rand -hex 32`."
    )


def _validate_startup_auth(settings: WebSettings) -> None:
    if settings.secure_cookies not in SECURE_COOKIE_MODES:
        raise WebConfigError("WUD_WEB_SECURE_COOKIES must be auto, true, or false")


def _validate_bind_host_allowed(settings: WebSettings, host: str) -> None:
    normalized = _normalize_host(host)
    if not normalized or normalized in {"0.0.0.0", "::"}:
        return
    if normalized in settings.allowed_hosts:
        return
    raise WebConfigError(
        f"WUD_WEB_ALLOWED_HOSTS must include {normalized} when binding "
        "the WebUI to that host. Set WUD_WEB_PUBLIC_ORIGIN to the "
        "browser-visible origin, or add extra aliases to WUD_WEB_ALLOWED_HOSTS."
    )


def _setup_url(settings: WebSettings, *, host: str, port: int, claim: str) -> str:
    origin = settings.public_origin
    if not origin:
        display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
        if ":" in display_host and not display_host.startswith("["):
            display_host = f"[{display_host}]"
        origin = f"http://{display_host}:{port}"
    query = urlencode({"claim": claim})
    return f"{origin}/#/setup?{query}"


def _reset_admin_url(
    settings: WebSettings,
    *,
    host: str,
    port: int,
    claim: str,
    username: str,
) -> str:
    origin = settings.public_origin
    if not origin:
        display_host = "127.0.0.1" if host in {"0.0.0.0", "::"} else host
        if ":" in display_host and not display_host.startswith("["):
            display_host = f"[{display_host}]"
        origin = f"http://{display_host}:{port}"
    query = urlencode({"claim": claim, "user": username})
    return f"{origin}/#/reset-admin?{query}"


def _parse_bool(value: str | None, *, default: bool) -> bool:
    if value is None:
        return default
    normalized = value.strip().lower()
    if normalized in TRUE_VALUES:
        return True
    if normalized in FALSE_VALUES:
        return False
    raise WebConfigError(f"invalid boolean value: {value}")


def _parse_origins(value: str) -> frozenset[str]:
    return frozenset(
        origin
        for origin in (_normalize_origin(item) for item in value.split(","))
        if origin
    )


def _parse_public_origin(value: str) -> str:
    if not value.strip():
        return ""
    origin = _normalize_origin(value)
    if not origin:
        raise WebConfigError("WUD_WEB_PUBLIC_ORIGIN must be an http(s) origin")
    return origin


def _parse_allowed_hosts(
    value: str,
    *,
    public_origin: str,
    bind_host: str,
) -> frozenset[str]:
    hosts = set(DEFAULT_ALLOWED_HOSTS)
    if public_origin:
        public_host = _host_from_origin(public_origin)
        if public_host:
            hosts.add(public_host)
    bind = _normalize_host(bind_host)
    if bind and bind not in {"0.0.0.0", "::"}:
        hosts.add(bind)
    for item in value.split(","):
        host = _normalize_host(item)
        if host:
            hosts.add(host)
    return frozenset(hosts)


def _parse_trusted_proxies(
    value: str,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    seen: set[ipaddress.IPv4Network | ipaddress.IPv6Network] = set()
    for item in value.split(","):
        raw = item.strip()
        if not raw:
            continue
        try:
            network = ipaddress.ip_network(raw, strict=False)
        except ValueError as exc:
            if "/" in raw:
                raise WebConfigError(
                    f"WUD_WEB_TRUSTED_PROXIES contains invalid address: {raw}"
                ) from exc
            for network in _resolve_trusted_proxy_hostname(raw):
                if network not in seen:
                    networks.append(network)
                    seen.add(network)
            continue
        if network not in seen:
            networks.append(network)
            seen.add(network)
    return tuple(networks)


def _resolve_trusted_proxy_hostname(
    hostname: str,
) -> tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]:
    try:
        results = socket.getaddrinfo(
            hostname,
            None,
            family=socket.AF_UNSPEC,
            type=socket.SOCK_STREAM,
        )
    except socket.gaierror as exc:
        raise WebConfigError(
            f"WUD_WEB_TRUSTED_PROXIES contains unresolvable hostname: {hostname}"
        ) from exc

    networks: list[ipaddress.IPv4Network | ipaddress.IPv6Network] = []
    for family, _socktype, _proto, _canonname, sockaddr in results:
        if family not in {socket.AF_INET, socket.AF_INET6}:
            continue
        try:
            address = ipaddress.ip_address(sockaddr[0])
        except (IndexError, ValueError):
            continue
        prefix = 32 if address.version == 4 else 128
        network = ipaddress.ip_network(f"{address}/{prefix}", strict=False)
        networks.append(network)

    if not networks:
        raise WebConfigError(
            "WUD_WEB_TRUSTED_PROXIES hostname did not resolve to an IP address: "
            f"{hostname}"
        )
    return tuple(networks)


def _parse_secure_cookie_mode(value: str) -> str:
    normalized = value.strip().lower() or "auto"
    if normalized not in SECURE_COOKIE_MODES:
        raise WebConfigError("WUD_WEB_SECURE_COOKIES must be auto, true, or false")
    return normalized




# Actor classification validates credentials, so its policy remains in auth.
_request_actor_type = request_actor_type
