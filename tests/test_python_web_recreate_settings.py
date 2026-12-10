"""WebUI plans, retags, and tracking repair block a recreate that would move app data."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from tests.web_retag_test_helpers import (
    _LIVE_ENV,
    _apply_retag_plan,
    _create_retag_plan,
    _make_retag_fixture,
)
from tests.web_scheduler_test_helpers import _auto_update_tick
from tests.web_test_helpers import (
    _client,
    _csrf_headers,
    _fake_docker_calls,
    _fake_docker_env,
    _fake_image_state_file,
    _make_fake_stack,
    _wait_apply_job,
)

from wudup import web_jobs, web_scheduler

_MUTATION_CALLS = re.compile(r"compose -f \S+ (?:pull|stop|pause|up -d)")
_MOVED = "app: /data would move from /home/me/appdata to /tmp/appdata"


def _set_container(fake_root: Path, source: str = "/home/me/appdata") -> None:
    (fake_root / "containers" / "cid-app.settings.json").write_text(
        json.dumps({
            "Service": "app",
            "Env": [],
            "Mounts": [{"Type": "bind", "Source": source, "Destination": "/data"}],
            "Binds": None,
            "RequestedMounts": None,
        }),
        encoding="utf-8",
    )


def _set_compose_service(fake_root: Path, **service: object) -> None:
    (fake_root / "stacks" / "stack" / "config_json").write_text(
        json.dumps({
            "name": "stack",
            "services": {"app": {
                **service,
                "volumes": [{"type": "bind", "source": "/tmp/appdata", "target": "/data"}],
            }},
        }),
        encoding="utf-8",
    )


def _assert_not_mutated(fake_root: Path) -> None:
    assert not _MUTATION_CALLS.search(_fake_docker_calls(fake_root))


@pytest.fixture
def plan_client(tmp_path: Path) -> tuple[TestClient, Path]:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    client = _client(
        tmp_path, {"WUD_WEB_DEV_NO_AUTH": "true", **_LIVE_ENV, "HOME": "/tmp", **fake_env}
    )
    (tmp_path / "state" / "images.todo").write_text("repo/app:latest\n", encoding="utf-8")
    _make_fake_stack(tmp_path, fake_root, "stack", [("app", "repo/app:latest", "cid-app")])
    _set_compose_service(fake_root, image="repo/app:latest")
    return client, fake_root


def _create_plan(client: TestClient) -> dict[str, object]:
    response = client.post(
        "/api/v1/plans", json={"line_numbers": [1]}, headers=_csrf_headers(client)
    )
    assert response.status_code == 200
    return response.json()


def test_plan_shows_a_recreate_that_would_move_app_data(
    plan_client: tuple[TestClient, Path],
) -> None:
    client, fake_root = plan_client
    _set_container(fake_root)

    plan = _create_plan(client)

    assert plan["can_apply"] is False
    assert [issue["code"] for issue in plan["issues"]] == ["recreate-settings-changed"]
    issue = plan["issues"][0]
    assert (issue["severity"], issue["stack"], issue["service"]) == ("error", "stack", "app")
    assert _MOVED in issue["message"]
    assert "set HOST_HOME=/home/me in WUDup's .env file" in issue["message"]
    checks = {check["code"]: check for check in plan["apply_preflight"]["checks"]}
    assert checks["bind-mounts-safe"]["status"] == "FAIL"
    assert _MOVED in checks["bind-mounts-safe"]["detail"]


def test_plan_allows_an_app_whose_data_stays_in_place(
    plan_client: tuple[TestClient, Path],
) -> None:
    client, fake_root = plan_client
    _set_container(fake_root, "/tmp/appdata")

    plan = _create_plan(client)

    assert plan["can_apply"] is True
    assert plan["issues"] == []


def test_plan_compares_dependencies_compose_also_recreates(
    plan_client: tuple[TestClient, Path],
) -> None:
    client, fake_root = plan_client
    (fake_root / "stacks" / "stack" / "config_json").write_text(
        json.dumps({"name": "stack", "services": {
            "app": {"image": "repo/app:latest"},
            "web": {
                "image": "repo/web:latest",
                "network_mode": "service:app",
                "depends_on": {"db": {"condition": "service_started"}},
            },
            "db": {
                "image": "repo/db:latest",
                "volumes": [{"type": "bind", "source": "/tmp/db", "target": "/data"}],
            },
        }}),
        encoding="utf-8",
    )
    (fake_root / "stacks" / "stack" / "cids.txt").write_text(
        "cid-app\ncid-db\n", encoding="utf-8"
    )
    (fake_root / "containers" / "cid-db.settings.json").write_text(
        json.dumps({
            "Service": "db",
            "Mounts": [{"Type": "bind", "Source": "/home/me/db", "Destination": "/data"}],
        }),
        encoding="utf-8",
    )

    plan = _create_plan(client)

    assert plan["can_apply"] is False
    assert "db: /data would move from /home/me/db to /tmp/db" in plan["issues"][0]["message"]


def test_apply_rechecks_after_the_plan_was_reviewed(
    plan_client: tuple[TestClient, Path],
) -> None:
    client, fake_root = plan_client
    _set_container(fake_root, "/tmp/appdata")
    plan = _create_plan(client)
    _set_container(fake_root)

    response = client.post(
        "/api/v1/plans/apply",
        json={
            "plan_id": plan["plan_id"],
            "line_numbers": [1],
            "confirmation": "apply",
        },
        headers=_csrf_headers(client),
    )

    assert response.status_code == 409, response.text
    _assert_not_mutated(fake_root)


def test_scheduled_update_does_not_start_until_the_data_stays_in_place(
    plan_client: tuple[TestClient, Path], monkeypatch: pytest.MonkeyPatch
) -> None:
    client, fake_root = plan_client
    scheduled = datetime(2026, 5, 30, 9, 30, tzinfo=UTC)
    client.app.state.web_auto_update_started_at = scheduled - timedelta(minutes=30)
    policy = {
        "kind": "upsert_service_policy",
        "service_key": "stack/app",
        "update_mode": "live",
        "auto_update": True,
        "auto_update_time": "09:30",
        "auto_update_days": ["sat"],
    }
    response = client.post(
        "/api/v1/state/operations", json=policy, headers=_csrf_headers(client)
    )
    assert response.status_code == 200, response.text
    submitted: list[object] = []

    def submit(_state, _settings, plan, **_kwargs):
        submitted.append(plan)
        return web_scheduler.ApplyJobResponse(
            job_id="job", status="queued",
            selected_line_numbers=list(plan.selected_line_numbers),
        )

    monkeypatch.setattr(web_jobs, "_submit_apply_job_state", submit)

    _set_container(fake_root)
    assert _auto_update_tick(client, scheduled) is None
    assert submitted == []

    _set_container(fake_root, "/tmp/appdata")
    assert _auto_update_tick(client, scheduled + timedelta(minutes=1)) is not None
    assert len(submitted) == 1


def test_retag_plan_blocks_a_recreate_that_would_move_app_data(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(tmp_path, env=_LIVE_ENV)
    headers = _csrf_headers(fixture.client)
    _set_compose_service(
        fixture.fake_root,
        image="repo/app@sha256:old",
        labels={"wud.tag.include": "^latest$$"},
    )
    _set_container(fixture.fake_root, "/tmp/appdata")
    safe = _create_retag_plan(fixture.client, headers)
    assert safe["can_apply"] is True, safe["issues"]

    _set_container(fixture.fake_root)
    blocked = _create_retag_plan(fixture.client, headers)

    assert blocked["can_apply"] is False
    assert [issue["code"] for issue in blocked["issues"]] == ["recreate-settings-changed"]
    assert _MOVED in blocked["issues"][0]["message"]
    # The plan reviewed while it was safe must not apply either.
    response = _apply_retag_plan(fixture.client, headers, safe)
    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    _assert_not_mutated(fixture.fake_root)


def test_tracking_repair_blocks_a_recreate_that_would_move_app_data(
    tmp_path: Path,
) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    client = _client(tmp_path, {"WUD_WEB_DEV_NO_AUTH": "true", **_LIVE_ENV, **fake_env})
    compose_dir = _make_fake_stack(
        tmp_path, fake_root, "stack", [("app", "repo/app:v1.2.3", "cid-app")]
    )
    compose_path = compose_dir / "docker-compose.yml"
    before = compose_path.read_text(encoding="utf-8")
    _set_compose_service(fake_root, image="repo/app:v1.2.3")
    image_id = "sha256:" + "a" * 64
    (fake_root / "containers" / "cid-app.image-id").write_text(image_id, encoding="utf-8")
    _fake_image_state_file(fake_root, "repo/app:v1.2.3", "id").write_text(
        image_id, encoding="utf-8"
    )
    target = client.get("/api/v1/retag-targets").json()["items"][0]["target_id"]
    headers = _csrf_headers(client)
    payload = {"target_id": target, "regex": r"^v\d+(?:\.\d+)+$"}
    _set_container(fake_root, "/tmp/appdata")
    safe = client.post("/api/v1/tracking-repairs", json=payload, headers=headers).json()
    assert safe["can_apply"] is True, safe["issues"]

    _set_container(fake_root)
    blocked = client.post("/api/v1/tracking-repairs", json=payload, headers=headers).json()

    assert blocked["can_apply"] is False
    assert _MOVED in blocked["issues"][0]
    response = client.post(
        "/api/v1/tracking-repairs/apply",
        json={
            **payload, "plan_id": safe["plan_id"], "confirmation": "apply-tracking-repair",
        },
        headers=headers,
    )
    assert response.status_code == 409
    assert compose_path.read_text(encoding="utf-8") == before
    _assert_not_mutated(fake_root)
