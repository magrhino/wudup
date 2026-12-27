"""Backoff and failure-streak tracking for scheduled release-note sends.

The retry timer lives in memory, so a restart tries again at once. The streak
itself is read from its History row, so a restart does not add another row.
"""

from __future__ import annotations

import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path
from threading import Lock

from .web_metadata import json_object_or_empty

INITIAL_RETRY_SECONDS = 120.0
MAX_RETRY_SECONDS = 3_600.0
# Discord can ask for a longer pause than our own limit. Bound it so a bad
# header cannot stop scheduled sends for good.
MAX_RETRY_AFTER_SECONDS = 86_400.0
# History lists only the newest runs, so an old row can be out of sight.
MAX_STREAK_AGE = timedelta(days=1)


@dataclass(frozen=True)
class _ScheduledRetry:
    webhook: str
    not_before: float


@dataclass(frozen=True)
class FailureStreak:
    """Consecutive failed scheduled sends that share one History row."""

    run_id: int
    failed_attempts: int
    first_failed_at: str


_retries: dict[Path, _ScheduledRetry] = {}
_retries_lock = Lock()


def retry_delay_seconds(failed_attempts: int, retry_after: float = 0.0) -> float:
    doublings = min(max(failed_attempts, 1) - 1, 10)
    delay = min(INITIAL_RETRY_SECONDS * 2**doublings, MAX_RETRY_SECONDS)
    return max(delay, min(retry_after, MAX_RETRY_AFTER_SECONDS))


def scheduled_send_waiting(db_path: Path, webhook: str) -> bool:
    """Whether to hold scheduled sends; a changed webhook is tried at once."""
    with _retries_lock:
        retry = _retries.get(db_path)
    return (
        retry is not None
        and retry.webhook == webhook
        and time.monotonic() < retry.not_before
    )


def webhook_changed_since_failure(db_path: Path, webhook: str) -> bool:
    with _retries_lock:
        retry = _retries.get(db_path)
    return retry is not None and retry.webhook != webhook


def defer_scheduled_sends(db_path: Path, webhook: str, delay: float) -> None:
    with _retries_lock:
        _retries[db_path] = _ScheduledRetry(webhook, time.monotonic() + delay)


def resume_scheduled_sends(db_path: Path) -> None:
    with _retries_lock:
        _retries.pop(db_path, None)


def current_failure_streak(
    conn: sqlite3.Connection,
    *,
    now: str,
) -> FailureStreak | None:
    """Return the open streak, or None once it is a day old or a send worked."""
    row = conn.execute(
        """
        SELECT id, status, metadata_json
        FROM update_runs
        WHERE mode = 'web-release-notifications'
          AND json_valid(metadata_json)
          AND (
              status = 'success'
              OR json_extract(metadata_json, '$.sent_count') > 0
              OR json_type(metadata_json, '$.failure_streak') = 'object'
          )
        ORDER BY id DESC
        LIMIT 1
        """
    ).fetchone()
    if row is None or str(row["status"]) != "failure":
        return None
    streak = json_object_or_empty(row["metadata_json"]).get("failure_streak")
    if not isinstance(streak, dict):
        return None
    first_failed_at = str(streak.get("first_failed_at") or "")
    if _streak_expired(first_failed_at, now):
        return None
    failed_attempts = streak.get("failed_attempts")
    return FailureStreak(
        run_id=int(row["id"]),
        failed_attempts=failed_attempts if isinstance(failed_attempts, int) else 1,
        first_failed_at=first_failed_at,
    )


def _streak_expired(first_failed_at: str, now: str) -> bool:
    try:
        started_at = datetime.fromisoformat(first_failed_at)
        return datetime.fromisoformat(now) >= started_at + MAX_STREAK_AGE
    except (TypeError, ValueError):
        return True


def failure_streak_metadata(
    streak: FailureStreak | None,
    *,
    now: str,
    delay: float,
) -> dict[str, object]:
    return {
        "failed_attempts": 1 if streak is None else streak.failed_attempts + 1,
        "first_failed_at": now if streak is None else streak.first_failed_at,
        "last_failed_at": now,
        "next_attempt_at": (
            datetime.fromisoformat(now) + timedelta(seconds=delay)
        ).isoformat(),
    }
