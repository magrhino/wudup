"""WebUI configuration, display state, and call lifecycle for release risk checks.

Checks run only from an explicit ``POST``. Page loads, polling, note refreshes,
and the notification scheduler read stored answers and never call Claude.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing

from fastapi import HTTPException

from .config import ConfigError, parse_bool_env
from .credential_env import WUD_ANTHROPIC_API_KEY_ENV, WUD_ANTHROPIC_API_KEY_FILE_ENV
from .db import DatabaseError, init_db, open_db, utc_timestamp
from .release_risk import (
    DEFAULT_RELEASE_RISK_MODEL,
    DEFAULT_RELEASE_RISK_MONTHLY_CALLS,
    IMAGE_REBUILD_REASON,
    TOO_LITTLE_DETAIL_REASON,
    ReleaseRiskAnswer,
    ReleaseRiskConfig,
    ReleaseRiskError,
    ReleaseRiskRequest,
    assess_release_risk,
    lsio_app_notes_missing,
    release_risk_request,
)
from .release_risk_store import (
    ReleaseRiskCallRunning,
    ReleaseRiskLimitReached,
    StoredReleaseRisk,
    fail_release_risk_call,
    finish_release_risk_call,
    release_risk_usage,
    start_release_risk_call,
    stored_release_risks,
)
from .web_database import (
    ReadOnlyDatabaseMissing,
    connect_readonly_db,
    immediate_transaction,
)
from .web_models import (
    ReleaseNoteInfo,
    ReleaseRiskInfo,
    ReleaseRiskResponse,
    ReleaseRiskUsage,
    WebSettings,
)
from .web_redaction import safe_exception_detail
from .web_wud_transport import _configured_secret_value

LOGGER = logging.getLogger(__name__)

RELEASE_RISK_ENABLED_ENV = "WUD_RELEASE_RISK_ENABLED"
RELEASE_RISK_MODEL_ENV = "WUD_RELEASE_RISK_MODEL"
RELEASE_RISK_MONTHLY_CALLS_ENV = "WUD_RELEASE_RISK_MONTHLY_CALLS"


def configured_release_risk(environ: Mapping[str, str]) -> ReleaseRiskConfig:
    if not parse_bool_env(
        RELEASE_RISK_ENABLED_ENV, environ.get(RELEASE_RISK_ENABLED_ENV), default=False
    ):
        return ReleaseRiskConfig()
    api_key = _configured_secret_value(
        environ,
        direct_name=WUD_ANTHROPIC_API_KEY_ENV,
        file_name=WUD_ANTHROPIC_API_KEY_FILE_ENV,
    )
    if not api_key:
        LOGGER.warning(
            "Release risk checks are off because no Claude API key is set. Set %s "
            "or %s, then recreate the WUDup container.",
            WUD_ANTHROPIC_API_KEY_FILE_ENV,
            WUD_ANTHROPIC_API_KEY_ENV,
        )
    return ReleaseRiskConfig(
        enabled=True,
        api_key=api_key,
        model=environ.get(RELEASE_RISK_MODEL_ENV, "").strip()
        or DEFAULT_RELEASE_RISK_MODEL,
        monthly_calls=_parse_monthly_calls(environ.get(RELEASE_RISK_MONTHLY_CALLS_ENV)),
    )


def _parse_monthly_calls(value: str | None) -> int:
    if value is None or not value.strip():
        return DEFAULT_RELEASE_RISK_MONTHLY_CALLS
    try:
        parsed = int(value, 10)
    except ValueError as exc:
        raise ConfigError(
            f"{RELEASE_RISK_MONTHLY_CALLS_ENV} must be a whole number"
        ) from exc
    if parsed < 0:
        raise ConfigError(f"{RELEASE_RISK_MONTHLY_CALLS_ENV} must be 0 or greater")
    return parsed


def with_release_risk(
    settings: WebSettings,
    items: Sequence[ReleaseNoteInfo],
) -> tuple[list[ReleaseNoteInfo], ReleaseRiskUsage | None]:
    """Attach stored answers to notes. Reads SQLite only; never calls Claude."""

    config = settings.release_risk
    if not config.active:
        return list(items), None
    requests = {
        index: request
        for index, item in enumerate(items)
        if (request := _request_for_note(config, item)) is not None
    }
    try:
        with closing(connect_readonly_db(settings)) as conn:
            stored = stored_release_risks(
                conn, [request.key for request in requests.values()]
            )
            usage = _usage(config, conn)
    except ReadOnlyDatabaseMissing:
        stored = {}
        usage = _usage(config, None)
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        # Risk is optional; the release notes themselves must still load.
        LOGGER.warning(
            "%s", safe_exception_detail(settings, "could not read release risk", exc)
        )
        return list(items), None
    return [
        item.model_copy(
            update={"risk": _risk_info(item, requests.get(index), stored)}
        )
        for index, item in enumerate(items)
    ], usage


def _request_for_note(
    config: ReleaseRiskConfig,
    note: ReleaseNoteInfo,
) -> ReleaseRiskRequest | None:
    # The notes describe the app version that is already running.
    if note.classification.change_type == "image_rebuild":
        return None
    link_kinds = {link.kind for link in note.links}
    return release_risk_request(
        note,
        model=config.model,
        app_notes_missing=(
            "lsio_release" in link_kinds
            and note.upstream_repo != note.image_repo
            and lsio_app_notes_missing(
                note.body, app_release_found="github_release" in link_kinds
            )
        ),
    )


def _risk_info(
    note: ReleaseNoteInfo,
    request: ReleaseRiskRequest | None,
    stored: Mapping[str, StoredReleaseRisk],
) -> ReleaseRiskInfo | None:
    if note.status != "ready":
        # The row already says why there are no notes.
        return None
    if request is None:
        rebuild = note.classification.change_type == "image_rebuild"
        return ReleaseRiskInfo(
            status="skipped",
            reason=IMAGE_REBUILD_REASON if rebuild else TOO_LITTLE_DETAIL_REASON,
        )
    answer = stored.get(request.key)
    if answer is None:
        return ReleaseRiskInfo(key=request.key, status="not_checked")
    return _stored_info(request, answer)


def _stored_info(
    request: ReleaseRiskRequest,
    answer: StoredReleaseRisk,
) -> ReleaseRiskInfo:
    return ReleaseRiskInfo(
        key=request.key,
        status="ready",
        level=answer.level,
        reason=answer.reason,
        required_action=answer.required_action,
        partial=request.partial,
        model=answer.model,
        checked_at=answer.assessed_at,
    )


def _usage(
    config: ReleaseRiskConfig,
    conn: sqlite3.Connection | None,
) -> ReleaseRiskUsage:
    usage = ReleaseRiskUsage(model=config.model, monthly_calls=config.monthly_calls)
    if conn is None:
        return usage
    totals = release_risk_usage(conn, utc_timestamp())
    return usage.model_copy(
        update={
            "calls": totals.calls,
            "input_tokens": totals.input_tokens,
            "output_tokens": totals.output_tokens,
        }
    )


def require_release_risk_enabled(settings: WebSettings) -> None:
    if not settings.mutations_enabled:
        raise HTTPException(status_code=403, detail="mutations are disabled")
    if not settings.release_risk.active:
        raise HTTPException(
            status_code=403,
            detail=(
                f"Release risk checks are off. Set {RELEASE_RISK_ENABLED_ENV}=true and "
                f"{WUD_ANTHROPIC_API_KEY_FILE_ENV}, then recreate the WUDup container."
            ),
        )


def check_release_risk(
    settings: WebSettings,
    notes: Sequence[ReleaseNoteInfo],
    key: str,
) -> ReleaseRiskResponse:
    """Assess the notes the browser saw, or return the answer already stored."""

    config = settings.release_risk
    request = next(
        (
            candidate
            for note in notes
            if (candidate := _request_for_note(config, note)) is not None
            and candidate.key == key
        ),
        None,
    )
    if request is None:
        raise HTTPException(
            status_code=409,
            detail="These release notes changed. Refresh the page, then check again.",
        )
    call_id, response = _start_call(settings, request)
    if response is not None:
        return response
    try:
        answer = assess_release_risk(config, request)
    except ReleaseRiskError as exc:
        _record_failure(settings, call_id, exc)
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    LOGGER.info(
        "Release risk checked with %s: input_tokens=%d output_tokens=%d",
        config.model,
        answer.input_tokens,
        answer.output_tokens,
    )
    return _save_answer(settings, request, call_id, answer)


def _start_call(
    settings: WebSettings,
    request: ReleaseRiskRequest,
) -> tuple[int, ReleaseRiskResponse | None]:
    config = settings.release_risk
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            init_db(conn)
            with immediate_transaction(conn):
                stored = stored_release_risks(conn, [request.key]).get(request.key)
                if stored is not None:
                    return 0, ReleaseRiskResponse(
                        risk=_stored_info(request, stored), usage=_usage(config, conn)
                    )
                return (
                    start_release_risk_call(
                        conn,
                        key=request.key,
                        model=config.model,
                        monthly_calls=config.monthly_calls,
                        now=utc_timestamp(),
                    ),
                    None,
                )
    except ReleaseRiskCallRunning as exc:
        raise HTTPException(
            status_code=409,
            detail="These release notes are already being checked. Try again shortly.",
        ) from exc
    except ReleaseRiskLimitReached as exc:
        raise HTTPException(
            status_code=429,
            detail=(
                f"This month's limit of {config.monthly_calls} risk checks is used up. "
                f"Raise {RELEASE_RISK_MONTHLY_CALLS_ENV} or wait until next month."
            ),
        ) from exc
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise HTTPException(
            status_code=500,
            detail=safe_exception_detail(
                settings, "could not start the release risk check", exc
            ),
        ) from exc


def _save_answer(
    settings: WebSettings,
    request: ReleaseRiskRequest,
    call_id: int,
    answer: ReleaseRiskAnswer,
) -> ReleaseRiskResponse:
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            finish_release_risk_call(conn, call_id, answer)
            stored = stored_release_risks(conn, [request.key])[request.key]
            return ReleaseRiskResponse(
                risk=_stored_info(request, stored),
                usage=_usage(settings.release_risk, conn),
            )
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise HTTPException(
            status_code=500,
            detail=safe_exception_detail(
                settings, "could not save the release risk check", exc
            ),
        ) from exc


def _record_failure(
    settings: WebSettings,
    call_id: int,
    error: ReleaseRiskError,
) -> None:
    try:
        with open_db(settings.config.db_path, owner_uid=settings.config.out_uid) as conn:
            fail_release_risk_call(
                conn,
                call_id,
                counts=error.counts,
                input_tokens=error.input_tokens,
                output_tokens=error.output_tokens,
            )
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        # The row stays "running", which still counts and expires on its own.
        LOGGER.warning(
            "%s",
            safe_exception_detail(settings, "could not record a failed risk check", exc),
        )
