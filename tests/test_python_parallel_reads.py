"""Tests for running read-only lookups a few at a time."""

from __future__ import annotations

import logging
import threading

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wudup import request_scope, web_request_scope
from wudup.command import CommandError, CommandResult
from wudup.parallel_reads import map_in_order
from wudup.plan_issues import manifest_issues
from wudup.updater_models import TagUpdate


def test_results_keep_input_order_while_lookups_overlap() -> None:
    both_running = threading.Barrier(2, timeout=5)

    def lookup(item: int) -> int:
        both_running.wait()
        return item * 10

    assert map_in_order(lookup, [1, 2], max_workers=2) == [10, 20]


def test_first_error_in_input_order_is_raised() -> None:
    def lookup(item: int) -> int:
        if item:
            raise ValueError(f"lookup {item} failed")
        return item

    with pytest.raises(ValueError, match="lookup 1 failed"):
        map_in_order(lookup, [0, 1, 2], max_workers=3)


def test_workers_record_into_the_callers_request_scope() -> None:
    token = request_scope.begin(reuse_reads=True)
    try:
        map_in_order(
            lambda _item: request_scope.current().record("docker", 1.0),
            [1, 2, 3],
            max_workers=3,
        )
    finally:
        scope = request_scope.end(token)

    assert request_scope.phase_summary(scope) == "docker 3.0s in 3 calls"


class _RegistryDocker:
    def __init__(self, missing: set[str]) -> None:
        self.missing = missing
        self.checked: list[str] = []
        self._lock = threading.Lock()

    def check_manifest_available(self, image: str) -> None:
        with self._lock:
            self.checked.append(image)
        if image in self.missing:
            raise CommandError(
                CommandResult(
                    args=("docker", "manifest", "inspect", image),
                    cwd=None,
                    returncode=1,
                    stderr=f"no such manifest: {image}",
                )
            )


def test_plan_tag_checks_report_failures_in_update_order(monkeypatch) -> None:
    updates = [
        TagUpdate(f"repo/app{index}:1", "2", f"repo/app{index}:2", ("app",))
        for index in range(6)
    ]
    # Two services moving to one target are checked once.
    updates.append(TagUpdate("repo/other:1", "2", "repo/app4:2", ("other",)))
    monkeypatch.setattr("wudup.plan_issues._tag_updates", lambda _matches: updates)
    docker = _RegistryDocker(missing={"repo/app1:2", "repo/app4:2"})

    issues = manifest_issues(docker, ())  # type: ignore[arg-type]

    assert sorted(docker.checked) == [f"repo/app{index}:2" for index in range(6)]
    assert [issue.message for issue in issues] == [
        f"Invalid or unavailable remote tag {old} -> {new}: no such manifest: {new}"
        for old, new in (
            ("repo/app1:1", "repo/app1:2"),
            ("repo/app4:1", "repo/app4:2"),
            ("repo/other:1", "repo/app4:2"),
        )
    ]


def _timed_app() -> TestClient:
    app = FastAPI()
    app.middleware("http")(web_request_scope.request_scope_middleware)

    @app.get("/slow")
    def slow() -> dict[str, bool]:
        scope = request_scope.current()
        assert scope is not None
        scope.record("docker", 2.5)
        return {"ok": True}

    return TestClient(app)


def test_slow_request_is_logged_with_where_its_time_went(monkeypatch, caplog) -> None:
    monkeypatch.setattr(web_request_scope, "SLOW_REQUEST_LOG_SECONDS", 0.0)

    with caplog.at_level(logging.WARNING, logger="wudup.web_request_scope"):
        _timed_app().get("/slow?token=not-logged")

    (message,) = caplog.messages
    assert message.startswith("Slow WebUI request: GET /slow took ")
    assert message.endswith("s (docker 2.5s in 1 call)")
    assert "not-logged" not in message


def test_fast_request_is_not_logged(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="wudup.web_request_scope"):
        _timed_app().get("/slow")

    assert caplog.messages == []
