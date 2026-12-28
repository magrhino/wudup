"""WebUI configuration, display state, and call lifecycle for release risk checks.

Checks run only from an explicit ``POST``. Page loads, polling, note refreshes,
and the notification scheduler read stored answers and never call Claude.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Mapping, Sequence
from contextlib import closing
from datetime import UTC, datetime

from fastapi import HTTPException

from .config import ConfigError
from .db import DatabaseError, init_db, open_db, utc_timestamp
from .release_note_changelog import points_to_changelog_only
from .release_risk import (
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
from .web_release_risk_settings import effective_release_risk

LOGGER = logging.getLogger(__name__)



def with_release_risk(
    settings: WebSettings,
    items: Sequence[ReleaseNoteInfo],
) -> tuple[list[ReleaseNoteInfo], ReleaseRiskUsage | None]:
    """Attach stored answers to notes. Reads SQLite only; never calls Claude."""

    try:
        config = effective_release_risk(settings)
    except (ConfigError, OSError, sqlite3.Error, DatabaseError) as exc:
        # Risk is optional; the release notes themselves must still load.
        LOGGER.warning(
            "%s",
            safe_exception_detail(settings, "could not read release risk settings", exc),
        )
        return list(items), None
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
        changelog_missing=(
            "changelog" not in link_kinds
            and points_to_changelog_only(note.body, note.upstream_repo)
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
    now = utc_timestamp()
    usage = ReleaseRiskUsage(
        model=config.model,
        monthly_calls=config.monthly_calls,
        as_of=datetime.now(UTC).isoformat(timespec="microseconds"),
    )
    if conn is None:
        return usage
    totals = release_risk_usage(conn, now)
    return usage.model_copy(
        update={
            "calls": totals.calls,
            "input_tokens": totals.input_tokens,
            "output_tokens": totals.output_tokens,
        }
    )


def require_release_risk_enabled(settings: WebSettings) -> ReleaseRiskConfig:
    """Return the settings in use, or explain why checks cannot run."""

    if not settings.mutations_enabled:
        raise HTTPException(status_code=403, detail="mutations are disabled")
    try:
        config = effective_release_risk(settings)
    except ConfigError as exc:
        raise HTTPException(
            status_code=403, detail=f"Release risk checks are off. {exc}."
        ) from exc
    except (OSError, sqlite3.Error, DatabaseError) as exc:
        raise HTTPException(
            status_code=500,
            detail=safe_exception_detail(
                settings, "could not read release risk settings", exc
            ),
        ) from exc
    if not config.active:
        raise HTTPException(
            status_code=403,
            detail=(
                "Release risk checks are off. Turn them on in Settings and enter a "
                "Claude API key."
            ),
        )
    return config


def check_release_risk(
    settings: WebSettings,
    config: ReleaseRiskConfig,
    notes: Sequence[ReleaseNoteInfo],
    key: str,
) -> ReleaseRiskResponse:
    """Assess the notes the browser saw, or return the answer already stored."""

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
    call_id, response = _start_call(settings, config, request)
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
    return _save_answer(settings, config, request, call_id, answer)


def _start_call(
    settings: WebSettings,
    config: ReleaseRiskConfig,
    request: ReleaseRiskRequest,
) -> tuple[int, ReleaseRiskResponse | None]:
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
                "Raise the limit in Settings or wait until next month."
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
    config: ReleaseRiskConfig,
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
                usage=_usage(config, conn),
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
