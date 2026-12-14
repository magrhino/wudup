"""Tests for running read-only lookups a few at a time."""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace
from typing import TypeVar

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from wudup import request_scope, web_request_scope, web_scheduler
from wudup.command import CommandError, CommandResult
from wudup.compose import ComposeStack
from wudup.parallel_reads import map_in_order
from wudup.plan_issues import manifest_issues
from wudup.tag_streams import plan_tag_stream_changes
from wudup.updater_models import Match, TagUpdate
from wudup.wud_file import parse_wud_text

_Result = TypeVar("_Result")


def _off_main_thread(work: Callable[[], _Result]) -> _Result:
    """Run ``work`` as a WebUI request or update job would: off the main thread."""

    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(work).result()


def _command_error(image: str, stderr: str) -> CommandError:
    return CommandError(
        CommandResult(
            args=("docker", "manifest", "inspect", image),
            cwd=None,
            returncode=1,
            stderr=stderr,
        )
    )


def test_results_keep_input_order_while_lookups_overlap() -> None:
    both_running = threading.Barrier(2, timeout=5)

    def lookup(item: int) -> int:
        both_running.wait()
        return item * 10

    assert _off_main_thread(
        lambda: map_in_order(lookup, [1, 2], max_workers=2)
    ) == [10, 20]


def test_main_thread_runs_lookups_one_at_a_time() -> None:
    # The CLI updater takes Ctrl+C and stop signals on the main thread; an
    # interrupt there must not wait for several commands to finish.
    threads = map_in_order(
        lambda _item: threading.current_thread(),
        [1, 2, 3],
        max_workers=3,
    )

    assert threads == [threading.main_thread()] * 3


def test_scheduler_thread_runs_lookups_one_at_a_time(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # Python waits for pool workers at exit, so a stalled lookup started from
    # the scheduler's daemon thread must not sit in a pool.
    seen: list[tuple[threading.Thread, list[threading.Thread]]] = []

    def tick(*_args: object, **_kwargs: object) -> None:
        seen.append(
            (
                threading.current_thread(),
                map_in_order(
                    lambda _item: threading.current_thread(),
                    [1, 2, 3],
                    max_workers=3,
                ),
            )
        )

    monkeypatch.setattr(web_scheduler, "_auto_update_tick", tick)
    stopped = threading.Event()
    stopped.set()

    _off_main_thread(
        lambda: web_scheduler._auto_update_scheduler_loop(
            None, None, stopped, lambda _settings: None
        )
    )

    [(scheduler_thread, lookup_threads)] = seen
    assert scheduler_thread is not threading.main_thread()
    assert lookup_threads == [scheduler_thread] * 3


def test_first_error_in_input_order_is_raised() -> None:
    def lookup(item: int) -> int:
        if item:
            raise ValueError(f"lookup {item} failed")
        return item

    with pytest.raises(ValueError, match="lookup 1 failed"):
        _off_main_thread(lambda: map_in_order(lookup, [0, 1, 2], max_workers=3))


def test_workers_record_into_the_callers_request_scope() -> None:
    def work() -> request_scope.RequestScope | None:
        token = request_scope.begin(reuse_reads=True)
        try:
            map_in_order(
                lambda _item: request_scope.current().record("docker", 1.0),
                [1, 2, 3],
                max_workers=3,
            )
        finally:
            scope = request_scope.end(token)
        return scope

    assert request_scope.phase_summary(_off_main_thread(work)) == (
        "docker 3.0s in 3 calls"
    )


def test_phase_summary_is_empty_without_a_scope_and_counts_reused_lookups() -> None:
    assert request_scope.phase_summary(None) == ""

    token = request_scope.begin(reuse_reads=True)
    try:
        request_scope.reuse_read("key", lambda: 1)
        request_scope.reuse_read("key", lambda: 1)
        request_scope.current().record("wud", 0.25)
    finally:
        scope = request_scope.end(token)

    assert request_scope.phase_summary(scope) == "wud 0.2s in 1 call, 1 lookup reused"


class _RegistryDocker:
    def __init__(self, missing: set[str]) -> None:
        self.missing = missing
        self.checked: list[str] = []
        self._lock = threading.Lock()

    def check_manifest_available(self, image: str) -> None:
        with self._lock:
            self.checked.append(image)
        if image in self.missing:
            raise _command_error(image, f"no such manifest: {image}")


def test_plan_tag_checks_report_failures_in_update_order(monkeypatch) -> None:
    updates = [
        TagUpdate(f"repo/app{index}:1", "2", f"repo/app{index}:2", ("app",))
        for index in range(6)
    ]
    # Two services moving to one target are checked once.
    updates.append(TagUpdate("repo/other:1", "2", "repo/app4:2", ("other",)))
    monkeypatch.setattr("wudup.plan_issues._tag_updates", lambda _matches: updates)
    docker = _RegistryDocker(missing={"repo/app1:2", "repo/app4:2"})

    issues = _off_main_thread(
        lambda: manifest_issues(docker, ())  # type: ignore[arg-type]
    )

    assert sorted(docker.checked) == [f"repo/app{index}:2" for index in range(6)]
    assert [issue.message for issue in issues] == [
        f"Invalid or unavailable remote tag {old} -> {new}: no such manifest: {new}"
        for old, new in (
            ("repo/app1:1", "repo/app1:2"),
            ("repo/app4:1", "repo/app4:2"),
            ("repo/other:1", "repo/app4:2"),
        )
    ]


def _stream_matches(line_no_images: dict[str, tuple[str, ...]]) -> tuple[Match, ...]:
    targets = parse_wud_text(
        "".join(f"{images[0]} tag=2.34.4\n" for images in line_no_images.values())
    ).targets
    matches: list[Match] = []
    for index, (target, (name, images)) in enumerate(
        zip(targets, line_no_images.items(), strict=True)
    ):
        stack = ComposeStack(
            index=index,
            directory=Path(f"/stacks/{name}"),
            file="docker-compose.yml",
            name=name,
            images=images,
            service_images=(),
        )
        matches.extend(
            Match(
                stack=stack,
                target=target,
                resolved=image,
                compose_image=image,
                service=f"service{position}",
            )
            for position, image in enumerate(images)
        )
    return tuple(matches)


def test_stream_check_looks_up_one_same_stream_tag_per_line() -> None:
    matches = _stream_matches(
        {
            "one": ("repo/one:2.33.5-distroless",),
            "two": ("repo/two:2.33.5-distroless",),
        }
    )
    docker = _RegistryDocker(missing=set())

    result = _off_main_thread(
        lambda: plan_tag_stream_changes(docker, matches)  # type: ignore[arg-type]
    )

    assert sorted(docker.checked) == [
        "repo/one:2.34.4-distroless",
        "repo/two:2.34.4-distroless",
    ]
    assert [issue.code for issue in result.issues] == ["tag-stream-change"] * 2


def test_stream_check_stops_at_a_lines_first_missing_tag() -> None:
    matches = _stream_matches(
        {"one": ("repo/a:2.33.5-distroless", "repo/b:2.33.5-distroless")}
    )
    docker = _RegistryDocker(missing={"repo/a:2.34.4-distroless"})

    result = _off_main_thread(
        lambda: plan_tag_stream_changes(docker, matches)  # type: ignore[arg-type]
    )

    # The second image is never looked up, as before the checks overlapped.
    assert docker.checked == ["repo/a:2.34.4-distroless"]
    assert [issue.code for issue in result.issues] == ["possible-tag-stream-change"]


def _timed_app() -> TestClient:
    app = FastAPI()
    app.middleware("http")(web_request_scope.request_scope_middleware)

    @app.get("/slow/{name}")
    def slow(name: str) -> dict[str, bool]:
        scope = request_scope.current()
        assert scope is not None
        scope.record("docker", 2.5)
        return {"ok": True}

    return TestClient(app)


def test_slow_request_is_logged_with_where_its_time_went(monkeypatch, caplog) -> None:
    monkeypatch.setattr(web_request_scope, "SLOW_REQUEST_LOG_SECONDS", 0.0)

    with caplog.at_level(logging.WARNING, logger="wudup.web_request_scope"):
        _timed_app().get("/slow/run?token=not-logged")

    (message,) = caplog.messages
    assert message.startswith("Slow WebUI request: GET '/slow/run' took ")
    assert message.endswith("s (docker 2.5s in 1 call)")
    assert "not-logged" not in message


def test_slow_request_log_escapes_a_line_break_in_the_path(caplog) -> None:
    # The path arrives percent-decoded, so %0A would otherwise start a new line.
    request = SimpleNamespace(
        method="GET",
        url=SimpleNamespace(path="/slow/run\nFORGED entry"),
    )

    with caplog.at_level(logging.WARNING, logger="wudup.web_request_scope"):
        web_request_scope._log_slow_request(request, 6.0, None)  # type: ignore[arg-type]

    assert caplog.messages == [
        r"Slow WebUI request: GET '/slow/run\nFORGED entry' took 6.0s"
    ]


def test_fast_request_is_not_logged(caplog) -> None:
    with caplog.at_level(logging.WARNING, logger="wudup.web_request_scope"):
        _timed_app().get("/slow/run")

    assert caplog.messages == []
