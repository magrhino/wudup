from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace

import pytest
from tests.web_scheduler_test_helpers import _auto_update_tick
from tests.web_test_helpers import (
    _client,
    _csrf_headers,
    _fake_docker_calls,
    _fake_docker_env,
    _install_wud_api,
    _make_fake_stack,
    _wait_apply_job,
    _write_fake_container_labels,
    _wud_api_container,
)

from wudup import web_scheduler
from wudup.command import CommandError, CommandResult
from wudup.compose import ComposeCli
from wudup.db import open_db
from wudup.plans import _PlanSelectionScope
from wudup.updater_models import UpdateSelection
from wudup.web_scheduler_scope import AutoUpdateScope

SCHEDULED = datetime(2026, 5, 30, 14, 30, tzinfo=UTC)


@pytest.fixture
def scheduler(tmp_path: Path):
    fake_env, fake_root = _fake_docker_env(tmp_path)
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_TIMEZONE": "America/Chicago",
            **fake_env,
        },
    )
    client.app.state.web_auto_update_started_at = SCHEDULED - timedelta(minutes=30)
    (fake_root / "images" / "redis_7.id").write_text("old\n", encoding="utf-8")
    (fake_root / "images" / "redis_7.after_id").write_text("new\n", encoding="utf-8")
    return client, fake_root


LATE_LIMIT = SCHEDULED + timedelta(seconds=web_scheduler.AUTO_UPDATE_MAX_LATE_SECONDS)


def _state_operation(client, **operation) -> None:
    response = client.post(
        "/api/v1/state/operations",
        json=operation,
        headers=_csrf_headers(client),
    )
    assert response.status_code == 200, response.text


def _set_policy(client, service_key: str) -> None:
    _state_operation(
        client,
        kind="upsert_service_policy",
        service_key=service_key,
        update_mode="live",
        auto_update=True,
        auto_update_time="09:30",
        auto_update_days=["sat"],
    )


def _held(client) -> dict[str, str]:
    return client.app.state.web_auto_update_held


def _slot(service_key: str) -> str:
    return f"{service_key}|2026-05-30|09:30|America/Chicago"


def _changed_services(client, job: dict) -> set[tuple[str, str]]:
    detail = client.get(f"/api/v1/runs/{job['run_id']}").json()
    return {
        (event["stack_name"], event["service_name"]) for event in detail["events"]
    }


def _write_pending(tmp_path: Path, text: str) -> None:
    (tmp_path / "state" / "images.todo").write_text(text, encoding="utf-8")


def _mutations(fake_root: Path) -> list[str]:
    return [
        line
        for line in _fake_docker_calls(fake_root).splitlines()
        if any(f".yml {verb} " in line for verb in ("pull", "up", "stop", "pause"))
        and "--help" not in line
    ]


def _capture_submissions(monkeypatch) -> list:
    submitted: list = []

    def fake_submit(_state, _settings, plan, **kwargs):
        submitted.append((plan, kwargs["run_context"]))
        return web_scheduler.ApplyJobResponse(
            job_id=f"job-{len(submitted)}",
            status="queued",
            selected_line_numbers=list(plan.selected_line_numbers),
        )

    monkeypatch.setattr(
        web_scheduler.web_jobs, "_submit_apply_job_state", fake_submit
    )
    return submitted


def _wud_api_client(tmp_path: Path, host: str):
    fake_env, fake_root = _fake_docker_env(tmp_path)
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_PENDING_SOURCE": "api",
            # A host of its own keeps the shared WUD snapshot cache separate.
            "WUD_API_BASE_URL": f"https://wud.scheduler-{host}.test:3000",
            "WUD_TIMEZONE": "America/Chicago",
            **fake_env,
        },
    )
    client.app.state.web_auto_update_started_at = SCHEDULED - timedelta(minutes=30)
    return client, fake_root


def test_scheduled_update_changes_only_the_opted_in_stack(
    scheduler, tmp_path: Path
) -> None:
    client, fake_root = scheduler
    _make_fake_stack(tmp_path, fake_root, "test", [("redis", "redis:7", "cid-test")])
    _make_fake_stack(tmp_path, fake_root, "prod", [("redis", "redis:7", "cid-prod")])
    _write_pending(tmp_path, "redis:7\n")
    _set_policy(client, "test/redis")

    response = _auto_update_tick(client, SCHEDULED)

    assert response is not None
    job = _wait_apply_job(client, response.job_id)
    assert job["status"] == "success"
    assert _changed_services(client, job) == {("test", "redis")}
    mutations = _mutations(fake_root)
    assert any(".yml up -d " in call for call in mutations)
    assert {Path(call.split("\t")[0]).name for call in mutations} == {"test"}


@pytest.mark.parametrize(
    "hold",
    [
        {
            "kind": "create_snooze",
            "service_key": "prod/redis",
            "snoozed_until": "2099-01-01T00:00:00+00:00",
        },
        {
            "kind": "create_dependency_snooze",
            "service_key": "prod/redis",
            "wait_for_service_key": "prod/db",
        },
        {
            "kind": "create_release_skip",
            "service_keys": ["prod/redis"],
            "image": "redis:7",
            "digest": "sha256:" + "c" * 64,
        },
    ],
    ids=["snooze", "dependency-snooze", "release-skip"],
)
def test_scheduled_update_leaves_a_held_stack_alone(
    scheduler, tmp_path: Path, monkeypatch, hold: dict
) -> None:
    client, fake_root = scheduler
    _make_fake_stack(tmp_path, fake_root, "test", [("redis", "redis:7", "cid-test")])
    _make_fake_stack(tmp_path, fake_root, "prod", [("redis", "redis:7", "cid-prod")])
    _write_pending(tmp_path, "redis:7@sha256:" + "c" * 64 + "\n")
    _set_policy(client, "test/redis")
    _set_policy(client, "prod/redis")
    _state_operation(client, **hold)
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is not None

    plan, _run_context = submitted[0]
    assert [stack.name for stack in plan.stacks] == ["test"]


def test_scheduled_update_runs_every_opted_in_stack_on_one_line(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    _make_fake_stack(tmp_path, fake_root, "test", [("redis", "redis:7", "cid-test")])
    _make_fake_stack(tmp_path, fake_root, "prod", [("redis", "redis:7", "cid-prod")])
    _write_pending(tmp_path, "redis:7\n")
    _set_policy(client, "test/redis")
    _set_policy(client, "prod/redis")
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is not None

    plan, run_context = submitted[0]
    assert [stack.name for stack in plan.stacks] == ["prod", "test"]
    assert all(item.selection_id for item in plan.selected_selections)
    assert run_context.allowed_service_keys == {"prod/redis", "test/redis"}


@pytest.mark.parametrize("twin_image", ["redis:7", "other:1"])
def test_scheduled_update_refuses_a_policy_key_two_stacks_share(
    scheduler, tmp_path: Path, monkeypatch, twin_image: str
) -> None:
    client, fake_root = scheduler
    for parent, image in (("one", "redis:7"), ("two", twin_image)):
        directory = _make_fake_stack(
            tmp_path,
            fake_root,
            f"immich-{parent}",
            [("cache", image, f"cid-{parent}")],
            parent=tmp_path / "docker" / parent,
        )
        directory.rename(directory.with_name("immich"))
    _make_fake_stack(tmp_path, fake_root, "solo", [("cache", "redis:7", "cid-solo")])
    _write_pending(tmp_path, "redis:7\n")
    _set_policy(client, "immich/cache")
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is None
    assert submitted == []
    reason = _held(client)[_slot("immich/cache")]
    assert "More than one Compose stack provides immich/cache" in reason

    # The shared key must not hold back another stack's own policy.
    _set_policy(client, "solo/cache")
    assert _auto_update_tick(client, SCHEDULED + timedelta(minutes=1)) is not None
    plan, _run_context = submitted[0]
    assert [stack.name for stack in plan.stacks] == ["solo"]


def _stack_recreate_case(tmp_path: Path, fake_root: Path) -> None:
    _make_fake_stack(
        tmp_path,
        fake_root,
        "stack",
        [("cache", "redis:7", "cid-cache"), ("db", "postgres:17", "cid-db")],
    )
    _write_fake_container_labels(
        fake_root, "cid-cache", {"WUD-UPDATER-RECREATE-STACK": "true"}
    )
    _make_fake_stack(tmp_path, fake_root, "solo", [("cache", "redis:7", "cid-solo")])
    _write_pending(tmp_path, "redis:7\n")


@pytest.mark.parametrize("db_state", ["not-opted-in", "snoozed", "skipped"])
def test_scheduled_update_refuses_to_recreate_services_not_opted_in(
    scheduler, tmp_path: Path, monkeypatch, db_state: str
) -> None:
    client, fake_root = scheduler
    _stack_recreate_case(tmp_path, fake_root)
    _set_policy(client, "stack/cache")
    _set_policy(client, "solo/cache")
    if db_state != "not-opted-in":
        _set_policy(client, "stack/db")
    if db_state == "snoozed":
        _state_operation(
            client,
            kind="create_snooze",
            service_key="stack/db",
            snoozed_until="2099-01-01T00:00:00+00:00",
        )
    if db_state == "skipped":
        _state_operation(
            client,
            kind="create_release_skip",
            service_keys=["stack/db"],
            image="postgres:17",
            digest="sha256:" + "d" * 64,
        )
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is not None

    plan, _run_context = submitted[0]
    assert [stack.name for stack in plan.stacks] == ["solo"]
    assert _held(client).keys() == {_slot("stack/cache")}
    assert "stack/db" in _held(client)[_slot("stack/cache")]


def test_scheduled_update_recreates_other_opted_in_services(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    _stack_recreate_case(tmp_path, fake_root)
    _set_policy(client, "stack/cache")
    _set_policy(client, "stack/db")
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is not None

    plan, run_context = submitted[0]
    assert [stack.name for stack in plan.stacks] == ["stack"]
    assert run_context.allowed_service_keys == {"stack/cache", "stack/db"}


def test_scheduled_plan_outside_the_selection_is_refused(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    _make_fake_stack(tmp_path, fake_root, "test", [("redis", "redis:7", "cid-test")])
    _make_fake_stack(tmp_path, fake_root, "prod", [("redis", "redis:7", "cid-prod")])
    _write_pending(tmp_path, "redis:7\n")
    _set_policy(client, "test/redis")
    submitted = _capture_submissions(monkeypatch)
    build_plan = web_scheduler.build_dry_run_plan_from_pending_source

    def line_wide_plan(*args, **kwargs):
        kwargs["selection_scope"] = _PlanSelectionScope(
            update_selections=(UpdateSelection(line_no=1),)
        )
        return build_plan(*args, **kwargs)

    monkeypatch.setattr(
        web_scheduler, "build_dry_run_plan_from_pending_source", line_wide_plan
    )

    assert _auto_update_tick(client, SCHEDULED) is None

    assert submitted == []
    assert "prod/redis" in _held(client)[_slot("test/redis")]


def test_scope_that_grows_after_the_plan_is_not_applied(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    _make_fake_stack(
        tmp_path,
        fake_root,
        "stack",
        [("cache", "redis:7", "cid-cache"), ("db", "postgres:17", "cid-db")],
    )
    _write_pending(tmp_path, "redis:7\n")
    _set_policy(client, "stack/cache")
    submit = web_scheduler.web_jobs._submit_apply_job_state

    def label_then_submit(*args, **kwargs):
        _write_fake_container_labels(
            fake_root, "cid-cache", {"WUD-UPDATER-RECREATE-STACK": "true"}
        )
        return submit(*args, **kwargs)

    monkeypatch.setattr(
        web_scheduler.web_jobs, "_submit_apply_job_state", label_then_submit
    )

    response = _auto_update_tick(client, SCHEDULED)

    assert response is not None
    job = _wait_apply_job(client, response.job_id)
    assert job["status"] == "failure"
    assert _mutations(fake_root) == []
    assert any(
        "may not touch: db" in event["message"] for event in job["progress"]
    )


def test_scheduled_plan_for_a_whole_stack_is_refused() -> None:
    stack = SimpleNamespace(
        name="stack",
        lines=(SimpleNamespace(service=""),),
        services=(),
        pull_services=(),
        stop_services=(),
        digest_pin_updates=(),
        digest_unpin_updates=(),
    )

    outside = AutoUpdateScope().outside_selection(
        SimpleNamespace(stacks=(stack,)), ("stack/cache",)
    )

    assert outside == {"stack/(all services)"}


def test_slot_is_held_then_recorded_when_wud_cannot_be_reached(
    tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = _wud_api_client(tmp_path, "unreachable")
    _make_fake_stack(tmp_path, fake_root, "stack", [("app", "repo/app:latest", "cid")])
    _install_wud_api(monkeypatch, health_error=OSError("connection refused"))
    _set_policy(client, "stack/app")

    for minutes in (0, 20):
        now = SCHEDULED + timedelta(minutes=minutes)
        assert _auto_update_tick(client, now) is None
        assert _held(client) == {
            _slot("stack/app"): web_scheduler.AUTO_UPDATE_HOLD_WUD_UNAVAILABLE
        }
    assert _auto_update_tick(client, LATE_LIMIT) is None
    assert _auto_update_tick(client, LATE_LIMIT + timedelta(minutes=1)) is None

    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        rows = conn.execute(
            "SELECT metadata_json FROM update_runs WHERE mode = ?",
            (web_scheduler.AUTO_UPDATE_MISSED_MODE,),
        ).fetchall()
    assert len(rows) == 1
    assert "could not get the list of updates from WUD" in rows[0]["metadata_json"]


def test_slot_held_for_wud_runs_once_wud_is_back(tmp_path: Path, monkeypatch) -> None:
    client, fake_root = _wud_api_client(tmp_path, "recovers")
    _make_fake_stack(tmp_path, fake_root, "stack", [("app", "repo/app:latest", "cid")])
    _install_wud_api(monkeypatch, health_error=OSError("connection refused"))
    _set_policy(client, "stack/app")
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is None
    _install_wud_api(
        monkeypatch,
        containers=[
            _wud_api_container(
                tag="latest",
                remote_tag="",
                remote_digest="sha256:" + "c" * 64,
                update_kind="digest",
            )
        ],
    )

    assert _auto_update_tick(client, SCHEDULED + timedelta(minutes=30)) is not None
    plan, _run_context = submitted[0]
    assert [stack.name for stack in plan.stacks] == ["stack"]


def test_slot_is_released_when_a_reachable_wud_reports_nothing(
    tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = _wud_api_client(tmp_path, "empty")
    _make_fake_stack(tmp_path, fake_root, "stack", [("app", "repo/app:latest", "cid")])
    _install_wud_api(monkeypatch, containers=[])
    _set_policy(client, "stack/app")

    assert _auto_update_tick(client, SCHEDULED) is None
    assert _held(client) == {}


def _network_case(tmp_path: Path, fake_root: Path) -> None:
    """An app on the updated VPN's network that also depends on a stopped db."""
    _make_fake_stack(
        tmp_path,
        fake_root,
        "media",
        [
            ("vpn", "redis:7", "cid-vpn"),
            ("app", "app:1", "cid-app"),
            ("db", "postgres:17", None),
        ],
    )
    (fake_root / "stacks" / "media" / "config_json").write_text(
        json.dumps(
            {
                "name": "media",
                "services": {
                    "vpn": {"image": "redis:7"},
                    "app": {
                        "image": "app:1",
                        "network_mode": "service:vpn",
                        "depends_on": {"db": {"condition": "service_started"}},
                    },
                    "db": {"image": "postgres:17"},
                },
            }
        ),
        encoding="utf-8",
    )
    _write_pending(tmp_path, "redis:7\n")


def test_scheduled_network_update_leaves_dependencies_alone(
    scheduler, tmp_path: Path
) -> None:
    client, fake_root = scheduler
    _network_case(tmp_path, fake_root)
    _set_policy(client, "media/vpn")
    _set_policy(client, "media/app")

    response = _auto_update_tick(client, SCHEDULED)

    assert response is not None
    job = _wait_apply_job(client, response.job_id)
    assert job["status"] == "success"
    ups = [call for call in _mutations(fake_root) if ".yml up " in call]
    # Without --no-deps, Compose would also start db, which is not opted in.
    assert [call.split(" --no-deps ")[1:] for call in ups] == [["vpn app"]]


def test_scheduled_network_update_needs_the_sharing_service_opted_in(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    _network_case(tmp_path, fake_root)
    _set_policy(client, "media/vpn")
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is None

    assert submitted == []
    assert "media/app" in _held(client)[_slot("media/vpn")]


@pytest.mark.parametrize(
    ("wait_for", "runs"), [("media/vpn", True), ("media/db", False)]
)
def test_dependency_snooze_only_blocks_updates_it_is_not_waiting_for(
    scheduler, tmp_path: Path, wait_for: str, runs: bool
) -> None:
    client, fake_root = scheduler
    _network_case(tmp_path, fake_root)
    _set_policy(client, "media/vpn")
    _set_policy(client, "media/app")
    _state_operation(
        client,
        kind="create_dependency_snooze",
        service_key="media/app",
        wait_for_service_key=wait_for,
    )

    response = _auto_update_tick(client, SCHEDULED)

    if not runs:
        assert response is None
        assert "media/app" in _held(client)[_slot("media/vpn")]
        return
    assert response is not None
    # A finished job means the plan and the updater allowed it too.
    assert _wait_apply_job(client, response.job_id)["status"] == "success"


def test_dependency_snooze_on_several_services_waits_for_all_of_them() -> None:
    scope = AutoUpdateScope(
        recreatable_service_keys=frozenset({"s/free"}),
        waits_for={"s/app": frozenset({"s/vpn", "s/db"})},
    )

    assert scope.recreatable_with({"s/vpn"}) == {"s/free"}
    assert scope.recreatable_with({"s/vpn", "s/db"}) == {"s/free", "s/app"}


def test_update_with_an_unknown_recreate_scope_is_refused() -> None:
    reason = AutoUpdateScope().refusal(("stack/cache",), ())

    assert "could not determine which services updating stack/cache" in reason


def test_ambiguous_service_is_not_recreated_by_another_update(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    for parent, services in (
        ("one", [("cache", "redis:7", "cid-cache"), ("db", "postgres:17", "cid-db")]),
        ("two", [("db", "postgres:17", "cid-db2")]),
    ):
        directory = _make_fake_stack(
            tmp_path,
            fake_root,
            f"immich-{parent}",
            services,
            parent=tmp_path / "docker" / parent,
        )
        directory.rename(directory.with_name("immich"))
    _write_fake_container_labels(
        fake_root, "cid-cache", {"WUD-UPDATER-RECREATE-STACK": "true"}
    )
    _write_pending(tmp_path, "redis:7\n")
    _set_policy(client, "immich/cache")
    _set_policy(client, "immich/db")
    submitted = _capture_submissions(monkeypatch)

    assert _auto_update_tick(client, SCHEDULED) is None

    assert submitted == []
    assert "immich/db" in _held(client)[_slot("immich/cache")]


def _redis_container(stack: str, running: str, offered: str) -> dict[str, object]:
    container = _wud_api_container(
        name=f"{stack}-redis",
        image="redis",
        tag="7",
        remote_tag="",
        remote_digest=offered,
        update_kind="digest",
        update_available=running != offered,
    )
    container["id"] = f"cid-{stack}"
    container["image"]["digest"] = {"value": running}
    return container


DIGESTS = ["sha256:" + letter * 64 for letter in "abc"]


def test_updated_stack_does_not_run_again_while_another_stack_waits(
    tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = _wud_api_client(tmp_path, "repeat-slots")
    _make_fake_stack(tmp_path, fake_root, "test", [("redis", "redis:7", "cid-test")])
    _make_fake_stack(tmp_path, fake_root, "prod", [("redis", "redis:7", "cid-prod")])
    _set_policy(client, "test/redis")
    submitted = _capture_submissions(monkeypatch)
    old, new, newer = DIGESTS

    def slot(week: int, *, running: str, offered: str):
        _install_wud_api(
            monkeypatch,
            containers=[
                _redis_container("test", running, offered),
                _redis_container("prod", old, offered),
            ],
        )
        return _auto_update_tick(client, SCHEDULED + timedelta(weeks=week))

    assert slot(0, running=old, offered=new) is not None
    # prod still needs the update, so WUD keeps reporting it.
    assert slot(1, running=new, offered=new) is None
    assert _held(client) == {}
    # A newer build must still reach the opted-in stack.
    assert slot(2, running=new, offered=newer) is not None
    assert [[stack.name for stack in plan.stacks] for plan, _ in submitted] == [
        ["test"],
        ["test"],
    ]


@pytest.mark.parametrize("doubt", ["replaced", "no-digest", "second-replica", "ps-fails"])
def test_update_still_runs_when_the_running_image_is_uncertain(
    tmp_path: Path, monkeypatch, doubt: str
) -> None:
    client, fake_root = _wud_api_client(tmp_path, f"uncertain-{doubt}")
    _make_fake_stack(tmp_path, fake_root, "test", [("redis", "redis:7", "cid-test")])
    _make_fake_stack(tmp_path, fake_root, "prod", [("redis", "redis:7", "cid-prod")])
    _set_policy(client, "test/redis")
    submitted = _capture_submissions(monkeypatch)
    old, new, _newer = DIGESTS
    current = _redis_container("test", new, new)
    cids = fake_root / "stacks" / "test" / "cids-redis.txt"
    if doubt == "replaced":
        # Recreated since WUD's last scan, so WUD's digest is for another container.
        cids.write_text("cid-replacement\n", encoding="utf-8")
    elif doubt == "no-digest":
        current["image"]["digest"] = {}
    elif doubt == "second-replica":
        cids.write_text("cid-test\ncid-test-2\n", encoding="utf-8")
    else:
        ps = ComposeCli.ps_quiet_checked

        failures: list[str] = []

        def failing_ps(*args, **kwargs):
            # Only the scheduler's own lookup fails; later checks can read Docker.
            if kwargs.get("all_containers") and not failures:
                failures.append("ps")
                raise CommandError(CommandResult(("docker",), None, 1))
            return ps(*args, **kwargs)

        monkeypatch.setattr(ComposeCli, "ps_quiet_checked", failing_ps)
    _install_wud_api(
        monkeypatch, containers=[current, _redis_container("prod", old, new)]
    )

    assert _auto_update_tick(client, SCHEDULED) is not None
    assert [stack.name for stack in submitted[0][0].stacks] == ["test"]
