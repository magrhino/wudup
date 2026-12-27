"""One blocked stack must not stop the other stacks in a scheduled update."""

from __future__ import annotations

import json
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from tests.web_scheduler_test_helpers import _auto_update_tick
from tests.web_test_helpers import (
    _client,
    _csrf_headers,
    _fake_docker_env,
    _make_fake_stack,
    _wait_apply_job,
)

from wudup import web_scheduler
from wudup.db import open_db
from wudup.plans import DryRunPlanIssue

SCHEDULED = datetime(2026, 5, 30, 14, 30, tzinfo=UTC)
LATE_LIMIT = SCHEDULED + timedelta(seconds=web_scheduler.AUTO_UPDATE_MAX_LATE_SECONDS)


def _write_image(fake_root: Path, name: str) -> None:
    images = fake_root / "images"
    (images / f"{name}.id").write_text("old\n", encoding="utf-8")
    (images / f"{name}.after_id").write_text("new\n", encoding="utf-8")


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
    for image in ("redis_7", "repo_app_latest"):
        _write_image(fake_root, image)
    return client, fake_root


@pytest.fixture
def plans(monkeypatch) -> list:
    """Every plan the scheduler builds."""
    built: list = []
    build_plan = web_scheduler._build_auto_update_plan

    def counted(*args, **kwargs):
        built.append(build_plan(*args, **kwargs))
        return built[-1]

    monkeypatch.setattr(web_scheduler, "_build_auto_update_plan", counted)
    return built


def _set_policy(client, service_key: str, mode: str = "live") -> None:
    response = client.post(
        "/api/v1/state/operations",
        json={
            "kind": "upsert_service_policy",
            "service_key": service_key,
            "update_mode": mode,
            "auto_update": True,
            "auto_update_time": "09:30",
            "auto_update_days": ["sat"],
        },
        headers=_csrf_headers(client),
    )
    assert response.status_code == 200, response.text


def _stack(tmp_path: Path, fake_root: Path, name: str) -> None:
    """Add a stack whose own image has a pending update."""
    image = f"repo/{name}:latest"
    _make_fake_stack(tmp_path, fake_root, name, [("app", image, f"cid-{name}")])
    _write_image(fake_root, f"repo_{name}_latest")
    with (tmp_path / "state" / "images.todo").open("a", encoding="utf-8") as file:
        file.write(f"{image}\n")


def _write_config(fake_root: Path, stack: str, services: dict) -> None:
    (fake_root / "stacks" / stack / "config_json").write_text(
        json.dumps({"name": stack, "services": services}), encoding="utf-8"
    )


def _break_port(fake_root: Path, stack: str) -> None:
    app = {"image": f"repo/{stack}:latest", "expose": ["bad-port"]}
    _write_config(fake_root, stack, {"app": app})


def _write_pending(tmp_path: Path, text: str) -> None:
    (tmp_path / "state" / "images.todo").write_text(text, encoding="utf-8")


def _held(client) -> dict[str, str]:
    return client.app.state.web_auto_update_held


def _slot(service_key: str) -> str:
    return f"{service_key}|2026-05-30|09:30|America/Chicago"


def _missed_slots(tmp_path: Path) -> list[dict]:
    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        rows = conn.execute(
            "SELECT metadata_json FROM update_runs WHERE mode = ? ORDER BY id",
            (web_scheduler.AUTO_UPDATE_MISSED_MODE,),
        ).fetchall()
    return [slot for row in rows for slot in json.loads(row[0])["slots"]]


def _updated_stacks(client, job: dict) -> set[str]:
    detail = client.get(f"/api/v1/runs/{job['run_id']}").json()
    return {event["stack_name"] for event in detail["events"]}


@pytest.mark.parametrize("healthy", [["stack"], ["alpha", "stack", "zulu"]])
def test_healthy_stacks_update_and_only_the_blocked_one_is_missed(
    scheduler, plans, tmp_path: Path, healthy: list[str]
) -> None:
    client, fake_root = scheduler
    for name in (*healthy, "other"):
        _stack(tmp_path, fake_root, name)
        _set_policy(client, f"{name}/app")
    _break_port(fake_root, "other")

    response = _auto_update_tick(client, SCHEDULED)

    assert response is not None
    job = _wait_apply_job(client, response.job_id)
    assert job["status"] == "success"
    assert _updated_stacks(client, job) == set(healthy)
    # One combined plan and one without the blocked stack, however many stacks.
    assert len(plans) == 2
    assert _held(client).keys() == {_slot("other/app")}

    # The healthy slots are claimed, so later ticks only retry the blocked one.
    assert _auto_update_tick(client, SCHEDULED + timedelta(minutes=10)) is None
    assert _auto_update_tick(client, LATE_LIMIT) is None
    missed = _missed_slots(tmp_path)
    assert [slot["service_key"] for slot in missed] == ["other/app"]
    reason = missed[0]["reason"]
    assert "Service app in stack other could not be updated" in reason
    assert "invalid expose value 'bad-port'" in reason


def test_every_blocked_stack_gets_its_own_reason(
    scheduler, plans, tmp_path: Path
) -> None:
    client, fake_root = scheduler
    for name in ("one", "two", "three"):
        _stack(tmp_path, fake_root, name)
        _break_port(fake_root, name)
        _set_policy(client, f"{name}/app")

    assert _auto_update_tick(client, SCHEDULED) is None

    assert len(plans) == 1
    assert _held(client).keys() == {
        _slot(f"{name}/app") for name in ("one", "two", "three")
    }
    for name in ("one", "two", "three"):
        assert f"in stack {name} could not" in _held(client)[_slot(f"{name}/app")]
    assert _auto_update_tick(client, LATE_LIMIT) is None
    assert len(_missed_slots(tmp_path)) == 3


def test_services_sharing_a_network_are_refused_or_updated_together(
    scheduler, tmp_path: Path
) -> None:
    client, fake_root = scheduler
    for name in ("good", "bad"):
        _make_fake_stack(
            tmp_path,
            fake_root,
            name,
            [
                ("vpn", "redis:7", f"cid-{name}-vpn"),
                ("app", "repo/app:latest", f"cid-{name}-app"),
            ],
        )
        app = {"image": "repo/app:latest", "network_mode": "service:vpn"}
        if name == "bad":
            app["expose"] = ["bad-port"]
        _write_config(fake_root, name, {"vpn": {"image": "redis:7"}, "app": app})
        _set_policy(client, f"{name}/vpn")
        _set_policy(client, f"{name}/app")
    _write_pending(tmp_path, "redis:7\nrepo/app:latest\n")

    response = _auto_update_tick(client, SCHEDULED)

    assert response is not None
    job = _wait_apply_job(client, response.job_id)
    assert job["status"] == "success"
    assert _updated_stacks(client, job) == {"good"}
    # Only app is broken, but vpn must not be updated without it.
    assert _held(client).keys() == {_slot("bad/vpn"), _slot("bad/app")}
    assert "Service app in stack bad" in _held(client)[_slot("bad/vpn")]


def test_healthy_stack_in_another_mode_runs_after_the_first_job(
    scheduler, tmp_path: Path
) -> None:
    client, fake_root = scheduler
    for name, mode in (("live", "live"), ("other", "live"), ("stop", "stop")):
        _stack(tmp_path, fake_root, name)
        _set_policy(client, f"{name}/app", mode)
    _break_port(fake_root, "other")

    updated = []
    for minutes in (0, 10):
        response = _auto_update_tick(client, SCHEDULED + timedelta(minutes=minutes))
        assert response is not None
        job = _wait_apply_job(client, response.job_id)
        assert job["status"] == "success"
        updated.append(_updated_stacks(client, job))

    assert updated == [{"live"}, {"stop"}]
    assert _held(client).keys() == {_slot("other/app")}


def _blocked_by(monkeypatch, *issues: DryRunPlanIssue, stack: str = "") -> None:
    """Add issues to plans, only while they contain the given stack."""
    build_plan = web_scheduler._build_auto_update_plan

    def build(*args, **kwargs):
        plan = build_plan(*args, **kwargs)
        if stack and stack not in {item.name for item in plan.stacks}:
            return plan
        return replace(plan, status="blocked", issues=(*plan.issues, *issues))

    monkeypatch.setattr(web_scheduler, "_build_auto_update_plan", build)


def test_problem_that_fits_no_stack_refuses_every_slot(
    scheduler, plans, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    for name in ("one", "two"):
        _stack(tmp_path, fake_root, name)
        _set_policy(client, f"{name}/app")
    _blocked_by(monkeypatch, DryRunPlanIssue("error", "x", "Docker did not answer."))

    assert _auto_update_tick(client, SCHEDULED) is None

    assert len(plans) == 1
    reason = (
        "The scheduled update could not run: Docker did not answer. "
        "Open Pending updates to review it."
    )
    assert _held(client) == {_slot("one/app"): reason, _slot("two/app"): reason}


def test_reason_hides_paths_and_counts_further_problems(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    for name in ("one", "two"):
        _stack(tmp_path, fake_root, name)
        _set_policy(client, f"{name}/app")
    _blocked_by(
        monkeypatch,
        DryRunPlanIssue("error", "x", "Cannot use /secret/place.", stack="two"),
        DryRunPlanIssue("error", "y", "Something else.", stack="two"),
        stack="two",
    )

    assert _auto_update_tick(client, SCHEDULED) is not None

    reason = _held(client)[_slot("two/app")]
    assert reason.startswith("Stack two could not be updated: Cannot use ")
    assert "/secret/place" not in reason
    assert reason.endswith("1 more problem also blocked it.")


def test_outdated_wud_details_hold_back_only_their_own_stack(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    for name in ("one", "two"):
        _stack(tmp_path, fake_root, name)
        _set_policy(client, f"{name}/app")
    build_plan = web_scheduler._build_auto_update_plan

    def build(*args, **kwargs):
        plan = build_plan(*args, **kwargs)
        source = replace(plan.source, metadata_status_by_line={2: "retained"})
        return replace(plan, source=source)

    monkeypatch.setattr(web_scheduler, "_build_auto_update_plan", build)

    assert _auto_update_tick(client, SCHEDULED) is not None

    assert _held(client).keys() == {_slot("two/app")}
    reason = _held(client)[_slot("two/app")]
    assert "WUD's last check of repo/two:latest failed" in reason


def test_pending_line_shared_with_a_blocked_stack_still_updates_the_other(
    scheduler, tmp_path: Path
) -> None:
    client, fake_root = scheduler
    for name in ("good", "bad"):
        _make_fake_stack(
            tmp_path, fake_root, name, [("app", "redis:7", f"cid-{name}")]
        )
        _set_policy(client, f"{name}/app")
    _write_config(
        fake_root, "bad", {"app": {"image": "redis:7", "expose": ["bad-port"]}}
    )
    _write_pending(tmp_path, "redis:7\n")

    response = _auto_update_tick(client, SCHEDULED)

    assert response is not None
    job = _wait_apply_job(client, response.job_id)
    assert job["status"] == "success"
    assert _updated_stacks(client, job) == {"good"}
    assert _held(client).keys() == {_slot("bad/app")}


def test_plan_reaching_outside_one_stack_refuses_only_that_stack(
    scheduler, tmp_path: Path, monkeypatch
) -> None:
    client, fake_root = scheduler
    for name in ("one", "two"):
        _stack(tmp_path, fake_root, name)
        _set_policy(client, f"{name}/app")
    build_plan = web_scheduler._build_auto_update_plan

    def build(*args, **kwargs):
        plan = build_plan(*args, **kwargs)
        stacks = tuple(
            replace(stack, services=("app", "db")) if stack.name == "two" else stack
            for stack in plan.stacks
        )
        return replace(plan, stacks=stacks)

    monkeypatch.setattr(web_scheduler, "_build_auto_update_plan", build)

    response = _auto_update_tick(client, SCHEDULED)

    assert response is not None
    job = _wait_apply_job(client, response.job_id)
    assert _updated_stacks(client, job) == {"one"}
    assert _held(client).keys() == {_slot("two/app")}
    assert "not set to auto-update" in _held(client)[_slot("two/app")]
    assert "two/db" in _held(client)[_slot("two/app")]
