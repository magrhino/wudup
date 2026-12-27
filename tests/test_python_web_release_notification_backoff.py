"""Scheduled release-note sends while the Discord webhook keeps failing."""

from __future__ import annotations

import json
import logging
import urllib.error
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import Message
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from tests.web_test_helpers import (
    _client,
    _csrf_headers,
    _fake_release_refresh,
    _install_wud_api,
    _store_web_setting,
    _wud_api_container,
)

from wudup import web_discord as discord_module
from wudup import web_release_notification_backoff as backoff
from wudup import web_release_notifications as notifications_module
from wudup import web_scheduler
from wudup.db import open_db

_SECRET = "webhook-secret"
_ENV = {
    "WUD_WEB_DEV_NO_AUTH": "true",
    "WUD_WEB_MUTATIONS_ENABLED": "true",
    "WUD_RELEASE_NOTES_ENABLED": "true",
    "DISCORD_WEBHOOK": f"https://discord.test/{_SECRET}",
    "WUD_PENDING_SOURCE": "api",
}


@dataclass
class _Scenario:
    """A WebUI with one pending update, a fake clock, and a fake Discord."""

    root: Path
    client: Any = None
    clock: float = 1_000.0
    error: OSError | None = None
    fail_from_post: int = 1
    posted: list[str] = field(default_factory=list)

    def post(self, webhook: str, _payload: object) -> None:
        self.posted.append(webhook)
        if self.error is not None and len(self.posted) >= self.fail_from_post:
            raise self.error

    def poll(self, count: int = 1) -> Any:
        response = None
        for _ in range(count):
            response = notifications_module.poll_wud_api_release_notifications(
                self.client.app.state.web_settings
            )
            self.clock += notifications_module.RELEASE_NOTIFICATION_POLL_SECONDS
        return response

    def runs(self) -> list[dict[str, Any]]:
        with open_db(self.root / "state" / "wud.sqlite") as conn:
            return [
                {
                    "id": row["id"],
                    "status": row["status"],
                    "metadata": json.loads(row["metadata_json"]),
                }
                for row in conn.execute("SELECT * FROM update_runs ORDER BY id")
            ]

    def event_count(self) -> int:
        with open_db(self.root / "state" / "wud.sqlite") as conn:
            return int(conn.execute("SELECT COUNT(*) FROM update_events").fetchone()[0])


def _http_error(code: int, headers: dict[str, str] | None = None) -> OSError:
    message = Message()
    for name, value in (headers or {}).items():
        message[name] = value
    return urllib.error.HTTPError(
        f"https://discord.test/{_SECRET}", code, f"failed {_SECRET}", message, None
    )


@pytest.fixture
def scenario(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[_Scenario]:
    yield from _scenario(tmp_path, monkeypatch, _ENV)


@pytest.fixture
def stored_webhook_scenario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> Iterator[_Scenario]:
    _store_web_setting(
        tmp_path,
        "release_notifications.discord_webhook",
        "https://discord.com/api/webhooks/1/old",
    )
    env = {key: value for key, value in _ENV.items() if key != "DISCORD_WEBHOOK"}
    yield from _scenario(tmp_path, monkeypatch, env)


def _scenario(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, env: dict[str, str]
) -> Iterator[_Scenario]:
    current = _Scenario(tmp_path)
    _install_wud_api(
        monkeypatch,
        containers=[_wud_api_container(name="app")],
        triggers={"docker.local.app": (200, [])},
    )
    _fake_release_refresh(monkeypatch)
    monkeypatch.setattr(discord_module, "_post_discord_payload", current.post)
    monkeypatch.setattr(
        backoff, "time", SimpleNamespace(monotonic=lambda: current.clock)
    )
    current.client = _client(tmp_path, env)
    # Only the test drives polls.
    notifications_module.shutdown_release_notification_scheduler_state(
        current.client.app.state
    )
    try:
        yield current
    finally:
        web_scheduler.shutdown_auto_update_scheduler_state(current.client.app.state)
        backoff._retries.clear()


def _send(scenario: _Scenario) -> Any:
    return scenario.client.post(
        "/api/v1/release-notifications/send",
        json={"line_numbers": [1], "confirmation": "send-release-notes"},
        headers=_csrf_headers(scenario.client),
    )


def _send_test(scenario: _Scenario) -> Any:
    return scenario.client.post(
        "/api/v1/release-notifications/test",
        json={"confirmation": "send-test-webhook"},
        headers=_csrf_headers(scenario.client),
    )


def test_permanent_failure_backs_off_and_keeps_one_history_row(
    scenario: _Scenario, caplog: pytest.LogCaptureFixture
) -> None:
    scenario.error = _http_error(404)

    with caplog.at_level(logging.DEBUG):
        scenario.poll(60)

    # Attempts at minutes 0, 2, 6, 14 and 30 instead of one every minute.
    assert len(scenario.posted) == 5
    [run] = scenario.runs()
    assert run["status"] == "failure"
    assert scenario.event_count() == 1
    assert run["metadata"]["failure_streak"]["failed_attempts"] == 5
    assert run["metadata"]["failure_streak"]["next_attempt_at"]
    assert "HTTP 404" in run["metadata"]["error"]
    assert "Create a new webhook in Discord" in run["metadata"]["error"]
    assert _SECRET not in json.dumps(run)
    assert "Create a new webhook in Discord" in caplog.text
    assert _SECRET not in caplog.text

    # The delay is capped, so a day of failures stays near one attempt an hour.
    scenario.poll(24 * 60)
    assert 5 + 23 <= len(scenario.posted) <= 5 + 25
    assert len(scenario.runs()) == 1
    assert scenario.event_count() == 1


def test_recovered_webhook_sends_pending_notification_without_restart(
    scenario: _Scenario,
) -> None:
    scenario.error = _http_error(503)
    scenario.poll(5)
    attempts = len(scenario.posted)
    scenario.error = None

    responses = [scenario.poll() for _ in range(60)]

    sent = [response for response in responses if response is not None]
    assert len(sent) == 1
    assert sent[0].sent is True
    assert len(scenario.posted) == attempts + 1
    failed, succeeded = scenario.runs()
    assert (failed["status"], succeeded["status"]) == ("failure", "success")
    assert sent[0].audit_run_id == succeeded["id"]
    assert succeeded["metadata"]["sent_count"] == 1
    assert not backoff._retries


def test_new_failure_after_recovery_starts_its_own_history_row(
    scenario: _Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    scenario.error = _http_error(404)
    scenario.poll()
    scenario.error = None
    scenario.poll(5)
    scenario.error = _http_error(404)
    _install_wud_api(
        monkeypatch,
        containers=[_wud_api_container(name="other", image="acme/other")],
        triggers={"docker.local.other": (200, [])},
    )

    scenario.poll(5)

    runs = scenario.runs()
    assert [run["status"] for run in runs] == ["failure", "success", "failure"]
    assert runs[-1]["metadata"]["failure_streak"]["failed_attempts"] == 2


def test_manual_send_during_backoff_works_immediately(scenario: _Scenario) -> None:
    scenario.error = _http_error(404)
    scenario.poll()
    scenario.error = None

    response = _send(scenario)

    assert response.status_code == 200
    assert len(scenario.posted) == 2
    assert [run["status"] for run in scenario.runs()] == ["failure", "success"]
    assert scenario.poll(60) is None
    assert len(scenario.posted) == 2


def test_failed_manual_send_is_recorded_and_does_not_end_the_streak(
    scenario: _Scenario,
) -> None:
    scenario.error = _http_error(404)
    scenario.poll()

    response = _send(scenario)
    scenario.poll(5)

    assert response.status_code == 500
    assert "Create a new webhook in Discord" in response.json()["detail"]
    scheduled, manual = scenario.runs()
    assert scheduled["metadata"]["failure_streak"]["failed_attempts"] == 2
    assert "failure_streak" not in manual["metadata"]


def test_successful_test_notification_resumes_scheduled_sends(
    scenario: _Scenario,
) -> None:
    scenario.error = _http_error(404)
    scenario.poll(30)
    scenario.error = None
    attempts = len(scenario.posted)

    assert _send_test(scenario).status_code == 200
    response = scenario.poll()

    assert response is not None
    assert response.sent is True
    assert len(scenario.posted) == attempts + 2


def test_changed_webhook_is_tried_on_the_next_poll(
    stored_webhook_scenario: _Scenario,
) -> None:
    scenario = stored_webhook_scenario
    scenario.error = _http_error(404)
    scenario.poll(30)
    attempts = len(scenario.posted)
    _store_web_setting(
        scenario.root,
        "release_notifications.discord_webhook",
        "https://discord.com/api/webhooks/2/new",
    )

    scenario.poll()

    assert len(scenario.posted) == attempts + 1
    assert scenario.posted[-1].endswith("/2/new")
    streaks = [run["metadata"]["failure_streak"] for run in scenario.runs()]
    assert [streak["failed_attempts"] for streak in streaks] == [attempts, 1]


def test_restart_continues_the_same_streak(scenario: _Scenario) -> None:
    scenario.error = _http_error(404)
    scenario.poll()
    backoff._retries.clear()  # What a restart does to the in-memory timer.

    scenario.poll()

    assert len(scenario.posted) == 2
    [run] = scenario.runs()
    assert run["metadata"]["failure_streak"]["failed_attempts"] == 2


def test_partial_send_keeps_its_own_history_row(
    scenario: _Scenario, monkeypatch: pytest.MonkeyPatch
) -> None:
    _store_web_setting(
        scenario.root, "release_notifications.mode", "per_container"
    )
    names = [f"app{index}" for index in range(12)]
    _install_wud_api(
        monkeypatch,
        containers=[
            _wud_api_container(name=name, image=f"acme/{name}") for name in names
        ],
        triggers={f"docker.local.{name}": (200, []) for name in names},
    )
    scenario.error = _http_error(500)
    scenario.poll()
    # The retry delivers its first message, then Discord fails again.
    scenario.fail_from_post = 3

    scenario.poll(10)

    first, partial, later = scenario.runs()
    assert first["metadata"]["failure_streak"]["failed_attempts"] == 1
    assert partial["metadata"]["sent_count"] > 0
    assert "failure_streak" not in partial["metadata"]
    assert later["metadata"]["sent_count"] == 0
    assert later["metadata"]["failure_streak"]["failed_attempts"] >= 1


def test_rate_limit_hint_extends_the_delay(scenario: _Scenario) -> None:
    scenario.error = _http_error(429, {"Retry-After": "7200"})

    scenario.poll(120)
    assert len(scenario.posted) == 1

    scenario.poll()
    assert len(scenario.posted) == 2


@pytest.mark.parametrize(
    ("value", "expected"),
    [("1.5", 1.5), ("", 0.0), ("soon", 0.0), ("nan", 0.0), ("inf", 0.0), ("-5", 0.0)],
)
def test_retry_after_ignores_unusable_values(value: str, expected: float) -> None:
    error = _http_error(429, {"Retry-After": value})

    assert discord_module._retry_after_seconds(error) == expected


def test_retry_delay_grows_to_a_cap_and_bounds_discord_hints() -> None:
    delays = [backoff.retry_delay_seconds(attempt) for attempt in range(1, 8)]

    assert delays == [120, 240, 480, 960, 1920, 3600, 3600]
    assert backoff.retry_delay_seconds(10_000) == backoff.MAX_RETRY_SECONDS
    assert backoff.retry_delay_seconds(1, 10**9) == backoff.MAX_RETRY_AFTER_SECONDS


@pytest.mark.parametrize(
    ("error", "expected"),
    [
        (_http_error(401), "Create a new webhook in Discord"),
        (_http_error(429), "Wait before sending again"),
        (_http_error(503), "Try again later"),
        (_http_error(400), "Discord refused the message"),
        (urllib.error.URLError("no route"), "internet access and DNS (no route)"),
        (TimeoutError("timed out"), "internet access and DNS (timed out)"),
        (OSError("the webhook URL is not valid"), "the webhook URL is not valid"),
    ],
)
def test_delivery_failure_reason_is_plain_language(
    error: OSError, expected: str
) -> None:
    assert expected in discord_module._delivery_failure_reason(error)


def test_failure_a_day_later_gets_a_visible_history_row(scenario: _Scenario) -> None:
    scenario.error = _http_error(404)
    scenario.poll(30)
    old_run = scenario.runs()[0]
    old_run["metadata"]["failure_streak"]["first_failed_at"] = (
        datetime.now(UTC) - timedelta(days=1, minutes=1)
    ).isoformat()
    with open_db(scenario.root / "state" / "wud.sqlite") as conn, conn:
        conn.execute(
            "UPDATE update_runs SET metadata_json = ? WHERE id = ?",
            (json.dumps(old_run["metadata"]), old_run["id"]),
        )

    scenario.poll(60)

    first, second = scenario.runs()
    assert first == old_run
    assert second["metadata"]["failure_streak"]["failed_attempts"] > 1
