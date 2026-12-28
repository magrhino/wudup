"""SQLite storage for release risk answers and the Claude calls behind them.

One row per call. A finished row is also the cached answer for its key, and
counting rows enforces the monthly limit, so the two can never disagree.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import cast

from .db import inserted_row_id
from .release_risk import ReleaseRiskAnswer, RiskLevel

# A crash can leave a call marked running; after this long it no longer blocks
# a new attempt, but still counts because it may have been billed.
RUNNING_CALL_TIMEOUT_SECONDS = 300
_LOOKUP_BATCH_SIZE = 500


@dataclass(frozen=True)
class StoredReleaseRisk:
    level: RiskLevel
    reason: str
    required_action: str
    model: str
    assessed_at: str


@dataclass(frozen=True)
class ReleaseRiskUsageTotals:
    calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    # Grows with every change to any call, so it orders two readings.
    revision: int = 0


class ReleaseRiskCallRunning(RuntimeError):
    """Raised when another request is already assessing the same notes."""


class ReleaseRiskLimitReached(RuntimeError):
    """Raised when this month's calls are used up."""


def stored_release_risks(
    conn: sqlite3.Connection,
    keys: Collection[str],
) -> dict[str, StoredReleaseRisk]:
    unique = list(dict.fromkeys(keys))
    found: dict[str, StoredReleaseRisk] = {}
    for start in range(0, len(unique), _LOOKUP_BATCH_SIZE):
        batch = unique[start : start + _LOOKUP_BATCH_SIZE]
        placeholders = ",".join("?" * len(batch))
        for row in conn.execute(
            f"""
            SELECT assessment_key, risk_level, reason, required_action, model, created_at
            FROM release_risk_calls
            WHERE status = 'ready' AND assessment_key IN ({placeholders})
            ORDER BY id
            """,
            batch,
        ):
            found[str(row["assessment_key"])] = StoredReleaseRisk(
                level=cast(RiskLevel, str(row["risk_level"])),
                reason=str(row["reason"]),
                required_action=str(row["required_action"]),
                model=str(row["model"]),
                assessed_at=str(row["created_at"]),
            )
    return found


def release_risk_usage(conn: sqlite3.Connection, now: str) -> ReleaseRiskUsageTotals:
    """Return calls and tokens for the calendar month (UTC) of ``now``."""

    row = conn.execute(
        """
        SELECT
            COUNT(*) AS calls,
            COALESCE(SUM(input_tokens), 0) AS input_tokens,
            COALESCE(SUM(output_tokens), 0) AS output_tokens,
            (
                SELECT COUNT(*) + COUNT(NULLIF(status, 'running'))
                FROM release_risk_calls
            ) AS revision
        FROM release_risk_calls
        WHERE status != 'not_sent' AND created_at >= ?
        """,
        (now[:7],),
    ).fetchone()
    return ReleaseRiskUsageTotals(
        calls=int(row["calls"]),
        input_tokens=int(row["input_tokens"]),
        output_tokens=int(row["output_tokens"]),
        revision=int(row["revision"]),
    )


def start_release_risk_call(
    conn: sqlite3.Connection,
    *,
    key: str,
    model: str,
    monthly_calls: int,
    now: str,
) -> int:
    """Reserve one call. Run inside an immediate transaction so it cannot race."""

    oldest_running = (
        datetime.fromisoformat(now) - timedelta(seconds=RUNNING_CALL_TIMEOUT_SECONDS)
    ).isoformat()
    running = conn.execute(
        """
        SELECT 1
        FROM release_risk_calls
        WHERE assessment_key = ? AND status = 'running' AND created_at > ?
        LIMIT 1
        """,
        (key, oldest_running),
    ).fetchone()
    if running is not None:
        raise ReleaseRiskCallRunning
    if release_risk_usage(conn, now).calls >= monthly_calls:
        raise ReleaseRiskLimitReached
    cursor = conn.execute(
        """
        INSERT INTO release_risk_calls (assessment_key, status, model, created_at)
        VALUES (?, 'running', ?, ?)
        """,
        (key, model, now),
    )
    return inserted_row_id(cursor)


def finish_release_risk_call(
    conn: sqlite3.Connection,
    call_id: int,
    answer: ReleaseRiskAnswer,
) -> None:
    with conn:
        conn.execute(
            """
            UPDATE release_risk_calls
            SET status = 'ready',
                risk_level = ?,
                reason = ?,
                required_action = ?,
                input_tokens = ?,
                output_tokens = ?
            WHERE id = ?
            """,
            (
                answer.level,
                answer.reason,
                answer.required_action,
                answer.input_tokens,
                answer.output_tokens,
                call_id,
            ),
        )


def fail_release_risk_call(
    conn: sqlite3.Connection,
    call_id: int,
    *,
    counts: bool,
    input_tokens: int,
    output_tokens: int,
) -> None:
    with conn:
        conn.execute(
            """
            UPDATE release_risk_calls
            SET status = ?, input_tokens = ?, output_tokens = ?
            WHERE id = ?
            """,
            ("failed" if counts else "not_sent", input_tokens, output_tokens, call_id),
        )
