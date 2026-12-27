from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from threading import Event
from types import SimpleNamespace

import pytest
from tests.web_retag_test_helpers import (
    _apply_retag_plan,
    _audit_settings,
    _create_retag_plan,
    _make_retag_fixture,
    _patch_digest_resolution_map,
    _seed_known_image,
    _set_retag_digest_pins,
    _switch_choice,
    _wait_run_status,
    _write_compose,
)
from tests.web_test_helpers import (
    _client,
    _csrf_headers,
    _fail_next_apply_worker_start,
    _fake_docker_calls,
    _fake_docker_env,
    _fill_finished_apply_jobs,
    _make_fake_stack,
    _wait_apply_job,
)

from wudup import (
    run_recovery,
    web_job_registry,
    web_retag_apply,
    web_retag_audit,
    web_retag_runtime,
)
from wudup import web_retags as web_retags_module
from wudup.command import CommandRunner
from wudup.compose import (
    ComposeCli,
    ComposeDiscoveryError,
    ComposeStack,
    ServiceImage,
)
from wudup.db import open_db
from wudup.digest_provenance import DigestTagProvenance
from wudup.docker_cli import DockerCli
from wudup.updater_digest_pin import digest_pin_update_from_values
from wudup.web_models import RetagPlanResponse, WebApplyJob
from wudup.web_retag_plans import RetagPlanBuild, RetagPlanUpdate


def test_retag_plan_and_apply_rewrites_pulls_recreates_and_audits(
    tmp_path: Path,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    client = fixture.client
    compose_dir = fixture.compose_dir
    headers = _csrf_headers(client)

    plan = _create_retag_plan(client, headers)

    assert plan["status"] == "ready"
    assert plan["can_apply"] is True
    assert plan["selected_count"] == 1
    assert plan["external_recreate_required"] is False
    assert plan["stacks"][0]["services"] == ["app"]
    assert plan["stacks"][0]["tag_updates"][0]["target_tag"] == "2.0"
    assert plan["stacks"][0]["digest_pin_updates"][0]["final_image"] == "repo/app:2.0"

    apply_response = _apply_retag_plan(client, headers, plan)

    assert apply_response.status_code == 202
    job = _wait_apply_job(client, apply_response.json()["job_id"])
    assert job["status"] == "success"
    content = (compose_dir / "docker-compose.yml").read_text(encoding="utf-8")
    assert "# wudup.resolved-tag=" not in content
    assert "image: repo/app:2.0" in content
    assert "wud.tag.include=^\\d+(?:\\.\\d+)+$$" in content
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" in calls
    assert "compose -f docker-compose.yml up -d --remove-orphans=false --pull never --no-build --force-recreate --no-deps app" in calls
    assert not re.search(r"--remove-orphans(?!=false)", calls)

    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        run = conn.execute(
            "SELECT mode, status FROM update_runs WHERE id = ?",
            (job["run_id"],),
        ).fetchone()
        event = conn.execute(
            "SELECT stack_name, service_name, status, target_image, digest_provenance_source "
            "FROM update_events WHERE run_id = ?",
            (job["run_id"],),
        ).fetchone()
        known = conn.execute(
            "SELECT image, digest_provenance_source, digest_watch_tag "
            "FROM known_images WHERE service_key = 'stack/app'",
        ).fetchone()
    assert run["mode"] == "web-retag"
    assert run["status"] == "success"
    assert event["stack_name"] == "stack"
    assert event["service_name"] == "app"
    assert event["status"] == "success"
    assert event["target_image"] == "repo/app:2.0"
    assert event["digest_provenance_source"] == ""
    assert known["image"] == "repo/app:2.0"
    assert known["digest_provenance_source"] == ""
    assert known["digest_watch_tag"] == ""


def test_retag_selected_tag_tracks_numeric_tag_shape(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
        resolved_tag="v1.2.3",
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)

    update = plan["stacks"][0]["tag_updates"][0]
    assert update["label_value"] == r"^v\d+(?:\.\d+)+$$"
    assert update["label_rewrites"][0]["proposed_label_regex"] == (
        r"^v\d+(?:\.\d+)+$"
    )

    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "success"
    content = (fixture.compose_dir / "docker-compose.yml").read_text(
        encoding="utf-8"
    )
    assert "image: repo/app:v1.2.3" in content
    assert r"wud.tag.include=^v\d+(?:\.\d+)+$$" in content


def test_retag_to_four_part_tag_previews_writes_and_audits_wud_tag_transform(
    tmp_path: Path,
) -> None:
    transform = r"^(\d+)\.(\d+)\.(\d+)\.(\d+)-ls(\d+)$ => $1.$2.$3-$4.$5"
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
        resolved_tag="4.0.19.2979-ls321",
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)

    update = plan["stacks"][0]["tag_updates"][0]
    assert update["label_value"] == r"^\d+\.\d+\.\d+\.\d+-ls\d+$$"
    assert update["transform_label_value"] == transform

    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "success"
    content = (fixture.compose_dir / "docker-compose.yml").read_text(encoding="utf-8")
    assert "wud.tag.transform=" + transform.replace("$", "$$") in content
    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        run = conn.execute(
            "SELECT metadata_json FROM update_runs WHERE id = ?", (job["run_id"],)
        ).fetchone()
        event = conn.execute(
            "SELECT metadata_json FROM update_events WHERE run_id = ?", (job["run_id"],)
        ).fetchone()
    assert json.loads(run["metadata_json"])["tag_updates"][0]["transform_label_value"] == transform
    assert json.loads(event["metadata_json"])["new_transform"] == transform


def test_retag_keeps_inherited_transform_and_binds_it_to_the_plan(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
        resolved_tag="4.0.19.2979-ls321",
    )
    headers = _csrf_headers(fixture.client)
    ready_plan = _create_retag_plan(fixture.client, headers)
    compose_file = fixture.compose_dir / "docker-compose.yml"
    original = compose_file.read_bytes()
    # Resolved Compose config shows an inherited (extends/.env) transform the raw file lacks.
    config = fixture.fake_root / "stacks" / "stack" / "config_json"
    config.write_text(
        json.dumps({
            "name": "stack",
            "services": {"app": {
                "image": "repo/app@sha256:old",
                "labels": {
                    "wud.tag.include": "^latest$$",
                    "wud.tag.transform": "^inherited$$ => $$0",
                },
            }},
        }),
        encoding="utf-8",
    )

    inherited_plan = _create_retag_plan(fixture.client, headers)

    assert ready_plan["stacks"][0]["tag_updates"][0]["transform_label_value"]
    assert inherited_plan["stacks"][0]["tag_updates"][0]["transform_label_value"] == ""
    assert inherited_plan["plan_id"] != ready_plan["plan_id"]
    stale = _apply_retag_plan(fixture.client, headers, ready_plan)
    assert stale.status_code == 202
    stale_job = _wait_apply_job(fixture.client, stale.json()["job_id"])
    assert stale_job["status"] == "failure"
    assert stale_job["error"] == "retag apply failed: retag plan is stale"
    assert compose_file.read_bytes() == original

    response = _apply_retag_plan(fixture.client, headers, inherited_plan)
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "success"
    assert "wud.tag.transform" not in compose_file.read_text(encoding="utf-8")


def test_retag_digest_pin_setting_preserves_digest_rewrites(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
        retag_digest_pins=True,
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)

    assert plan["stacks"][0]["tag_updates"] == []
    assert plan["stacks"][0]["digest_pin_updates"][0]["resolved_tag"] == "2.0"

    apply_response = _apply_retag_plan(fixture.client, headers, plan)
    assert apply_response.status_code == 202
    job = _wait_apply_job(fixture.client, apply_response.json()["job_id"])
    assert job["status"] == "success"
    content = (fixture.compose_dir / "docker-compose.yml").read_text(
        encoding="utf-8"
    )
    assert "# wudup.resolved-tag=2.0" in content
    assert "image: repo/app@sha256:old" in content
    assert "wud.tag.include=^2\\.0$$" in content


def test_retag_apply_rejects_stale_manual_target_change(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
        },
    )
    headers = _csrf_headers(fixture.client)
    _patch_digest_resolution_map(
        monkeypatch,
        {
            "repo/app:3.0": "sha256:" + "3" * 64,
            "repo/app:4.0": "sha256:" + "4" * 64,
        },
    )
    plan_choice = {
        "service_key": "stack/app",
        "choice": "switch-to-concrete",
        "target_tag": "3.0",
    }
    plan = _create_retag_plan(fixture.client, headers, choices=[plan_choice])

    response = fixture.client.post(
        "/api/v1/retag-plans/apply",
        json={
            "plan_id": plan["plan_id"],
            "choices": [
                {
                    "service_key": "stack/app",
                    "choice": "switch-to-concrete",
                    "target_tag": "4.0",
                }
            ],
            "confirmation": "apply-retags",
        },
        headers=headers,
    )

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert job["error"] == "retag apply failed: retag plan is stale"
    assert job["progress"][-1]["phase"] == "preflight"


def test_retag_apply_rejects_stale_plan(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
        },
    )
    client = fixture.client
    compose_dir = fixture.compose_dir
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)
    _write_compose(
        compose_dir,
        "app",
        "repo/app@sha256:old",
        label_value="^2\\.0$$",
    )

    response = client.post(
        "/api/v1/retag-plans/apply",
        json={
            "plan_id": plan["plan_id"],
            "choices": [_switch_choice()],
            "confirmation": "apply-retags",
        },
        headers=headers,
    )

    assert response.status_code == 202
    job = _wait_apply_job(client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert job["error"] == "retag apply failed: retag plan is stale"
    assert job["progress"][-1]["phase"] == "preflight"


def test_retag_apply_returns_job_before_slow_revalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={"WUD_WEB_MUTATIONS_ENABLED": "true"},
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    original_build = web_retags_module._build_current_retag_plan
    started = Event()
    release = Event()

    def slow_build(*args: object, **kwargs: object) -> RetagPlanBuild:
        started.set()
        assert release.wait(timeout=2)
        return original_build(*args, **kwargs)

    monkeypatch.setattr(
        web_retags_module,
        "_build_current_retag_plan",
        slow_build,
    )
    response = fixture.client.post(
        "/api/v1/retag-plans/apply",
        json={
            "plan_id": plan["plan_id"],
            "choices": [_switch_choice()],
            "confirmation": "apply-retags",
        },
        headers=headers,
    )

    try:
        assert response.status_code == 202
        assert started.wait(timeout=1)
        visible = fixture.client.get(
            f"/api/v1/jobs/{response.json()['job_id']}"
        ).json()
        assert visible["status"] == "running"
        progress = visible["progress"][-1]
        assert progress["phase"] == "preflight"
        assert progress["status"] == "running"
        assert progress["message"] == "Revalidating the selected retag plan."
    finally:
        release.set()

    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "success"


@pytest.mark.parametrize("runtime_state", ["not-running", "unknown"])
def test_retag_apply_rejects_runtime_drift_without_start_approval(
    tmp_path: Path,
    runtime_state: str,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
        },
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    if runtime_state == "not-running":
        (fixture.fake_root / "compose-runtime.tsv").write_text("", encoding="utf-8")
    else:
        (fixture.fake_root / "ps_fail").touch()

    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert job["error"] == "retag apply failed: retag plan is stale"
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" not in calls
    assert "compose -f docker-compose.yml up" not in calls


def test_retag_apply_allows_explicit_inactive_start_approval(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    (fixture.fake_root / "compose-runtime.tsv").write_text("", encoding="utf-8")
    headers = _csrf_headers(fixture.client)
    choice = {**_switch_choice(), "allow_start": True}
    plan = _create_retag_plan(fixture.client, headers, choices=[choice])

    response = _apply_retag_plan(
        fixture.client,
        headers,
        plan,
        choices=[choice],
    )

    assert plan["status"] == "ready"
    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "success"
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" in calls
    assert (
        "compose -f docker-compose.yml up -d --remove-orphans=false --pull never --no-build "
        "--force-recreate --no-deps app"
    ) in calls
    assert not re.search(r"--remove-orphans(?!=false)", calls)


def test_retag_apply_refuses_project_started_with_override_file(
    tmp_path: Path,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    stack_dir = fixture.compose_dir
    config_files = (
        f"{stack_dir / 'docker-compose.yml'},"
        f"{stack_dir / 'docker-compose.override.yml'}"
    )
    (fixture.fake_root / "compose-runtime.tsv").write_text(
        "".join(
            f"{stack_dir}\t{config_files}\t{stack_dir.name}\t{service}\tFalse\n"
            for service in ("app", "sidecar")
        ),
        encoding="utf-8",
    )
    compose_file = stack_dir / "docker-compose.yml"
    before = compose_file.read_text(encoding="utf-8")
    headers = _csrf_headers(fixture.client)
    choice = {**_switch_choice(), "allow_start": True}
    plan = _create_retag_plan(fixture.client, headers, choices=[choice])

    response = _apply_retag_plan(
        fixture.client,
        headers,
        plan,
        choices=[choice],
    )

    assert plan["status"] == "ready"
    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert "docker-compose.override.yml" in job["error"]
    assert "retag was not applied" in job["error"]
    assert compose_file.read_text(encoding="utf-8") == before
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull" not in calls
    assert "compose -f docker-compose.yml up" not in calls


def test_retag_apply_refuses_leftover_container_from_unused_compose_file(
    tmp_path: Path,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    stack_dir = fixture.compose_dir
    (fixture.fake_root / "compose-runtime.tsv").write_text(
        f"{stack_dir}\t{stack_dir / 'docker-compose.yml'}\t{stack_dir.name}\tapp\tFalse\n"
        f"{stack_dir}\t{stack_dir / 'compose.old.yml'}\t{stack_dir.name}\tworker\tFalse\n",
        encoding="utf-8",
    )
    compose_file = stack_dir / "docker-compose.yml"
    before = compose_file.read_text(encoding="utf-8")
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)

    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    # No discovered stack uses compose.old.yml, so it is not a shared project.
    assert "compose.old.yml" in job["error"]
    assert compose_file.read_text(encoding="utf-8") == before
    assert "compose -f docker-compose.yml up" not in _fake_docker_calls(fixture.fake_root)


def test_retag_project_config_files_fails_closed_when_discovery_fails(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stack = ComposeStack(
        index=0,
        directory=tmp_path,
        file="docker-compose.yml",
        name="app",
        images=(),
        service_images=(),
        project_name="app",
    )
    rows = [
        f"{tmp_path}\t{tmp_path / 'docker-compose.yml'}\tapp\tapp\tFalse",
        f"{tmp_path}\t{tmp_path / 'compose.old.yml'}\tapp\tworker\tFalse",
    ]
    monkeypatch.setattr(
        web_retag_runtime,
        "DockerCli",
        lambda **_kwargs: SimpleNamespace(ps_format=lambda *_a, **_k: rows),
    )
    monkeypatch.setattr(web_retag_runtime, "_command_runner", lambda _settings: None)

    def discovery_fails() -> tuple[ComposeStack, ...]:
        raise ComposeDiscoveryError("discovery failed")

    assert (
        web_retag_runtime._retag_project_config_files(
            None,  # type: ignore[arg-type]
            stack,
            "app",
            discovery_fails,
        )
        is None
    )


def test_retag_apply_worker_rechecks_runtime_before_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    before = (fixture.compose_dir / "docker-compose.yml").read_text(encoding="utf-8")
    original_apply = web_retag_apply._apply_retag_updates

    def apply_after_runtime_stops(
        *args: object,
        **kwargs: object,
    ) -> tuple[RetagPlanUpdate, ...]:
        (fixture.fake_root / "compose-runtime.tsv").write_text("", encoding="utf-8")
        return original_apply(*args, **kwargs)

    monkeypatch.setattr(
        web_retag_apply,
        "_apply_retag_updates",
        apply_after_runtime_stops,
    )
    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert "no longer running" in job["error"]
    assert (fixture.compose_dir / "docker-compose.yml").read_text(
        encoding="utf-8"
    ) == before
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" not in calls


def test_retag_apply_worker_fails_closed_when_compose_files_unreadable(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    compose_file = fixture.compose_dir / "docker-compose.yml"
    before = compose_file.read_text(encoding="utf-8")
    original_apply = web_retag_apply._apply_retag_updates

    def apply_after_docker_ps_fails(
        *args: object,
        **kwargs: object,
    ) -> tuple[RetagPlanUpdate, ...]:
        (fixture.fake_root / "ps_fail").touch()
        return original_apply(*args, **kwargs)

    monkeypatch.setattr(
        web_retag_apply,
        "_apply_retag_updates",
        apply_after_docker_ps_fails,
    )
    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert "could not be revalidated" in job["error"]
    assert compose_file.read_text(encoding="utf-8") == before
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" not in calls


def test_retag_apply_worker_rechecks_effective_project_before_mutation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    compose_file = fixture.compose_dir / "docker-compose.yml"
    changed_content = (
        f"name: replacement\n{compose_file.read_text(encoding='utf-8')}"
    )
    original_apply = web_retag_apply._apply_retag_updates

    def apply_after_project_changes(
        *args: object,
        **kwargs: object,
    ) -> tuple[RetagPlanUpdate, ...]:
        compose_file.write_text(changed_content, encoding="utf-8")
        return original_apply(*args, **kwargs)

    monkeypatch.setattr(
        web_retag_apply,
        "_apply_retag_updates",
        apply_after_project_changes,
    )
    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert "Compose project changed" in job["error"]
    assert compose_file.read_text(encoding="utf-8") == changed_content
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" not in calls


def test_retag_apply_start_approval_does_not_bypass_project_revalidation(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    (fixture.fake_root / "compose-runtime.tsv").write_text("", encoding="utf-8")
    choice = {**_switch_choice(), "allow_start": True}
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers, choices=[choice])
    compose_file = fixture.compose_dir / "docker-compose.yml"
    changed_content = (
        f"name: replacement\n{compose_file.read_text(encoding='utf-8')}"
    )
    original_apply = web_retag_apply._apply_retag_updates

    def apply_after_project_changes(
        *args: object,
        **kwargs: object,
    ) -> tuple[RetagPlanUpdate, ...]:
        compose_file.write_text(changed_content, encoding="utf-8")
        return original_apply(*args, **kwargs)

    monkeypatch.setattr(
        web_retag_apply,
        "_apply_retag_updates",
        apply_after_project_changes,
    )
    response = _apply_retag_plan(
        fixture.client,
        headers,
        plan,
        choices=[choice],
    )

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert "Compose project changed" in job["error"]
    assert compose_file.read_text(encoding="utf-8") == changed_content
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" not in calls


def test_retag_apply_evicts_oldest_finished_job(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
        },
    )
    client = fixture.client
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)
    finished = _fill_finished_apply_jobs(client)

    response = _apply_retag_plan(client, headers, plan, choices=[_switch_choice()])

    assert response.status_code == 202
    job_id = response.json()["job_id"]
    job = _wait_apply_job(client, job_id)
    assert job["status"] == "success", job["error"]
    assert list(client.app.state.web_apply_jobs) == [*finished[1:], job_id]


def test_retag_apply_cleans_up_job_when_executor_submit_fails(
    tmp_path: Path,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
        },
    )
    client = fixture.client
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)

    class FailingExecutor:
        def submit(self, *_args: object, **_kwargs: object) -> None:
            raise RuntimeError("queue failed")

        def shutdown(self, **_kwargs: object) -> None:
            pass

    client.app.state.web_apply_executor = FailingExecutor()

    with pytest.raises(RuntimeError, match="queue failed"):
        client.post(
            "/api/v1/retag-plans/apply",
            json={
                "plan_id": plan["plan_id"],
                "choices": [_switch_choice()],
                "confirmation": "apply-retags",
            },
            headers=headers,
        )

    assert client.app.state.web_apply_jobs == {}


def test_retag_rejected_by_worker_start_failure_never_runs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    client = fixture.client
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)
    _fail_next_apply_worker_start(client, monkeypatch)

    with pytest.raises(RuntimeError, match="can't start new thread"):
        _apply_retag_plan(client, headers, plan)
    assert client.app.state.web_apply_jobs == {}

    # Had the rejected job stayed queued, it would apply first and make this one stale.
    retry = _apply_retag_plan(client, headers, plan)

    assert retry.status_code == 202, retry.text
    job = _wait_apply_job(client, retry.json()["job_id"])
    assert job["status"] == "success", job["error"]


def test_retag_apply_enforces_csrf_read_only_and_active_job(tmp_path: Path) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    read_only = _client(
        tmp_path,
        {"WUD_WEB_DEV_NO_AUTH": "true", **fake_env},
    )
    mutating = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            **fake_env,
        },
    )
    _make_fake_stack(
        tmp_path,
        fake_root,
        "stack",
        [("app", "repo/app:latest", "cid-app")],
    )
    payload = {
        "plan_id": "plan",
        "choices": [{"service_key": "stack/app", "choice": "keep-current"}],
        "confirmation": "apply-retags",
    }
    read_only_response = read_only.post(
        "/api/v1/retag-plans/apply",
        json=payload,
        headers=_csrf_headers(read_only),
    )
    missing_csrf = mutating.post("/api/v1/retag-plans/apply", json=payload)
    mutating.app.state.web_apply_jobs["active"] = WebApplyJob(
        id="active",
        status="running",
        selected_line_numbers=(),
    )
    active_job = mutating.post(
        "/api/v1/retag-plans/apply",
        json=payload,
        headers=_csrf_headers(mutating),
    )

    assert read_only_response.status_code == 403
    assert read_only_response.json()["detail"] == "mutations are disabled"
    assert missing_csrf.status_code == 403
    assert missing_csrf.json()["detail"] == "origin header is required"
    assert active_job.status_code == 409
    assert active_job.json()["detail"] == "an apply job is already running"


def test_retag_apply_restores_compose_when_pull_fails(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    client = fixture.client
    compose_dir = fixture.compose_dir
    (fixture.fake_root / "stacks" / "stack" / "pull_fail").write_text(
        "pull failed\n",
        encoding="utf-8",
    )
    before = (compose_dir / "docker-compose.yml").read_text(encoding="utf-8")
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)

    response = _apply_retag_plan(client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert (compose_dir / "docker-compose.yml").read_text(encoding="utf-8") == before
    calls = _fake_docker_calls(fixture.fake_root)
    assert "compose -f docker-compose.yml pull app" in calls
    # The pull failed before any service was recreated, so rollback leaves services alone.
    assert "compose -f docker-compose.yml up" not in calls
    assert job["error"].endswith(
        "rollback restored the Compose file for stack; "
        "no services were recreated or started"
    )
    run = _wait_run_status(
        tmp_path / "state" / "wud.sqlite",
        job["run_id"],
        "failure",
    )
    assert run["status"] == "failure"


@pytest.mark.parametrize("status", ["success", "failure"])
def test_retag_apply_finishes_audit_before_job_is_terminal(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    client = fixture.client
    if status == "failure":
        (fixture.fake_root / "stacks" / "stack" / "pull_fail").write_text(
            "pull failed\n",
            encoding="utf-8",
        )
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)
    original_finish = web_retag_audit._finish_retag_audit_run
    during_audit: list[tuple[object, str]] = []

    def finish(*args: object, **kwargs: object) -> None:
        during_audit.append(
            (
                kwargs["status"],
                web_job_registry._active_mutation_error_in_state(client.app.state),
            )
        )
        original_finish(*args, **kwargs)

    monkeypatch.setattr(web_retag_audit, "_finish_retag_audit_run", finish)

    response = _apply_retag_plan(client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(client, response.json()["job_id"])
    assert job["status"] == status
    assert during_audit == [(status, "an apply job is already running")]


@pytest.mark.parametrize("status", ["success", "failure"])
def test_retag_apply_reports_its_outcome_when_audit_cannot_be_finished(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    if status == "failure":
        (fixture.fake_root / "stacks" / "stack" / "pull_fail").write_text(
            "pull failed\n",
            encoding="utf-8",
        )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    finished: list[object] = []

    def fail_finish(*_args: object, **kwargs: object) -> None:
        finished.append(kwargs["status"])
        raise sqlite3.OperationalError("database is locked")

    monkeypatch.setattr(web_retag_audit, "_finish_retag_audit_run", fail_finish)

    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == status
    assert finished == [status, status]
    assert (
        "run history could not be updated and may still show this retag as running: "
        "database is locked"
    ) in job["error"]
    if status == "success":
        assert job["error"].startswith("retag changes were applied, but ")
        assert job["error"].endswith("No need to retry the retag.")
    else:
        assert job["error"].startswith("retag apply failed: ")


@pytest.mark.parametrize("status", ["success", "failure"])
def test_retag_apply_retries_audit_after_a_partial_write(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    status: str,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    if status == "failure":
        (fixture.fake_root / "stacks" / "stack" / "pull_fail").write_text(
            "pull failed\n",
            encoding="utf-8",
        )
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    original_insert = web_retag_audit.insert_update_event
    inserts: list[object] = []

    def insert_then_fail_once(*args: object, **kwargs: object) -> int:
        event_id = original_insert(*args, **kwargs)
        inserts.append(event_id)
        if len(inserts) == 1:
            raise sqlite3.OperationalError("database is locked")
        return event_id

    monkeypatch.setattr(web_retag_audit, "insert_update_event", insert_then_fail_once)

    response = _apply_retag_plan(fixture.client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(fixture.client, response.json()["job_id"])
    assert job["status"] == status
    assert "run history" not in job["error"]
    assert len(inserts) == 2
    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        run = conn.execute(
            "SELECT status, finished_at FROM update_runs WHERE id = ?",
            (job["run_id"],),
        ).fetchone()
        events = conn.execute(
            "SELECT status FROM update_events WHERE run_id = ?",
            (job["run_id"],),
        ).fetchall()
    assert run["status"] == status
    assert run["finished_at"]
    assert [event["status"] for event in events] == [status]


def test_retag_apply_records_partial_stack_success_when_later_stack_fails(
    tmp_path: Path,
) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
            **fake_env,
        },
    )
    alpha_dir = _make_fake_stack(
        tmp_path,
        fake_root,
        "alpha",
        [("app", "repo/alpha@sha256:old", "cid-alpha")],
    )
    bravo_dir = _make_fake_stack(
        tmp_path,
        fake_root,
        "bravo",
        [("app", "repo/bravo@sha256:old", "cid-bravo")],
    )
    _write_compose(
        alpha_dir,
        "app",
        "repo/alpha@sha256:old",
        label_value="^latest$$",
    )
    _write_compose(
        bravo_dir,
        "app",
        "repo/bravo@sha256:old",
        label_value="^latest$$",
    )
    _seed_known_image(
        tmp_path,
        service_key="alpha/app",
        image="repo/alpha@sha256:old",
        source_image="repo/alpha:latest",
        resolved_tag="2.0",
        watch_tag="latest",
        target_digest="sha256:old",
        final_image="repo/alpha@sha256:old",
    )
    _seed_known_image(
        tmp_path,
        service_key="bravo/app",
        image="repo/bravo@sha256:old",
        source_image="repo/bravo:latest",
        resolved_tag="3.0",
        watch_tag="latest",
        target_digest="sha256:old",
        final_image="repo/bravo@sha256:old",
    )
    _set_retag_digest_pins(tmp_path)
    (fake_root / "stacks" / "bravo" / "pull_fail").write_text(
        "pull failed\n",
        encoding="utf-8",
    )
    bravo_before = (bravo_dir / "docker-compose.yml").read_text(encoding="utf-8")
    headers = _csrf_headers(client)
    choices = [
        {"service_key": "alpha/app", "choice": "switch-to-concrete"},
        {"service_key": "bravo/app", "choice": "switch-to-concrete"},
    ]
    plan = client.post(
        "/api/v1/retag-plans",
        json={"choices": choices},
        headers=headers,
    ).json()

    response = client.post(
        "/api/v1/retag-plans/apply",
        json={
            "plan_id": plan["plan_id"],
            "choices": choices,
            "confirmation": "apply-retags",
        },
        headers=headers,
    )

    assert response.status_code == 202
    job = _wait_apply_job(client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert "wud.tag.include=^2\\.0$$" in (
        alpha_dir / "docker-compose.yml"
    ).read_text(encoding="utf-8")
    assert (bravo_dir / "docker-compose.yml").read_text(
        encoding="utf-8"
    ) == bravo_before
    db_path = tmp_path / "state" / "wud.sqlite"
    run = _wait_run_status(db_path, job["run_id"], "failure")
    with open_db(db_path) as conn:
        events = conn.execute(
            """
            SELECT stack_name, service_name, status, digest_provenance_confidence
            FROM update_events
            WHERE run_id = ?
            ORDER BY stack_name, service_name
            """,
            (job["run_id"],),
        ).fetchall()
        known = conn.execute(
            """
            SELECT service_key, digest_provenance_source, digest_watch_tag
            FROM known_images
            WHERE service_key IN ('alpha/app', 'bravo/app')
            ORDER BY service_key
            """
        ).fetchall()
    assert run["status"] == "failure"
    assert [
        (
            row["stack_name"],
            row["service_name"],
            row["status"],
            row["digest_provenance_confidence"],
        )
        for row in events
    ] == [
        ("alpha", "app", "success", "verified"),
        ("bravo", "app", "failure", "planned"),
    ]
    assert [
        (
            row["service_key"],
            row["digest_provenance_source"],
            row["digest_watch_tag"],
        )
        for row in known
    ] == [
        ("alpha/app", "retag", "2.0"),
        ("bravo/app", "apply", "latest"),
    ]


def test_retag_failure_audit_keeps_ambiguous_known_image_skip_reason_off_failures(
    tmp_path: Path,
) -> None:
    settings = _audit_settings(tmp_path)
    stack = ComposeStack(
        index=1,
        directory=tmp_path / "docker" / "stack",
        file="docker-compose.yml",
        name="stack",
        images=("repo/app@sha256:old",),
        service_images=(
            ServiceImage("app", "repo/app@sha256:old"),
        ),
    )
    provenance = DigestTagProvenance(
        source_image="repo/app:latest",
        resolved_tag="2.0",
        watch_tag="latest",
        target_digest="sha256:old",
        final_image="repo/app@sha256:old",
        provenance_source="apply",
        provenance_confidence="verified",
    )
    update = RetagPlanUpdate(
        target_id="target-one",
        service_key="stack/app",
        stack=stack,
        update=digest_pin_update_from_values(
            old_image="repo/app@sha256:old",
            resolved_tag="2.0",
            planned_digest="sha256:old",
            services=("app",),
        ),
        provenance=provenance,
        known_image_service_key_ambiguous=True,
    )
    build = RetagPlanBuild(
        response=RetagPlanResponse(
            plan_id="plan-one",
            status="ready",
            can_apply=True,
            selected_count=1,
        ),
        updates=(update,),
    )
    run_id = web_retag_audit._insert_retag_audit_run(
        settings,
        build,
        status="running",
    )

    web_retag_audit._finish_retag_audit_run(
        settings,
        run_id,
        build,
        status="failure",
        error="pull failed",
    )

    with open_db(settings.config.db_path) as conn:
        event = conn.execute(
            """
            SELECT status, metadata_json
            FROM update_events
            WHERE run_id = ?
            """,
            (run_id,),
        ).fetchone()

    assert event["status"] == "failure"
    metadata = json.loads(event["metadata_json"])
    assert metadata["known_image_recorded"] is False
    assert "known_image_skip_reason" not in metadata


def test_retag_apply_redacts_rollback_failure_paths(tmp_path: Path) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "live",
            "WUD_MAX_WAIT": "0",
        },
    )
    client = fixture.client
    (fixture.fake_root / "stacks" / "stack" / "up_fail").write_text(
        "up failed\n",
        encoding="utf-8",
    )
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)

    response = _apply_retag_plan(client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(client, response.json()["job_id"])
    assert job["status"] == "failure"
    visible_error = " ".join(
        [
            job["error"],
            *[item["message"] for item in job["progress"]],
        ]
    )
    assert "backup retained at" in visible_error
    assert "[REDACTED_PATH]" in visible_error
    assert str(tmp_path) not in visible_error


def test_retag_apply_unpauses_before_rollback_when_pause_mode_up_fails(
    tmp_path: Path,
) -> None:
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "pause",
            "WUD_MAX_WAIT": "0",
        },
    )
    client = fixture.client
    compose_dir = fixture.compose_dir
    (fixture.fake_root / "stacks" / "stack" / "up_fail").write_text(
        "up failed\n",
        encoding="utf-8",
    )
    before = (compose_dir / "docker-compose.yml").read_text(encoding="utf-8")
    headers = _csrf_headers(client)
    plan = _create_retag_plan(client, headers)

    response = _apply_retag_plan(client, headers, plan)

    assert response.status_code == 202
    job = _wait_apply_job(client, response.json()["job_id"])
    assert job["status"] == "failure"
    assert (compose_dir / "docker-compose.yml").read_text(encoding="utf-8") == before
    calls = _fake_docker_calls(fixture.fake_root).splitlines()
    up_call = "compose -f docker-compose.yml up -d --remove-orphans=false --pull never --no-build --force-recreate --no-deps app"

    def call_index(needle: str, *, start: int = 0) -> int:
        return next(
            index for index, call in enumerate(calls[start:], start) if needle in call
        )

    pause = call_index("compose -f docker-compose.yml pause app")
    first_up = call_index(up_call)
    unpause = call_index("compose -f docker-compose.yml unpause app")
    rollback_up = call_index(up_call, start=first_up + 1)
    assert pause < first_up < unpause < rollback_up


def test_retag_cut_off_after_its_stop_is_recovered(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A finished retag keeps no record; one killed after its stop is recovered."""
    fixture = _make_retag_fixture(
        tmp_path,
        env={
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_UPDATE_MODE": "stop",
            "WUD_MAX_WAIT": "0",
        },
    )
    (fixture.fake_root / "track-state").touch()
    runtime = fixture.fake_root / "compose-runtime.tsv"
    db_path = tmp_path / "state" / "wud.sqlite"
    settings = fixture.client.app.state.web_settings
    docker = DockerCli(runner=CommandRunner(env=settings.command_env))
    metadata_at_up: list[str] = []
    runtime_at_up: list[str] = []
    real_up = ComposeCli.up

    def up(compose: ComposeCli, *args: object, **kwargs: object) -> object:
        # While the retag is alive, recovery must leave it alone.
        run_recovery.recover_cut_off_runs(
            db_path, docker=docker, log=web_retag_apply.LOGGER
        )
        with open_db(db_path) as conn:
            run = conn.execute(
                "SELECT * FROM update_runs WHERE mode = 'web-retag'"
            ).fetchone()
        assert run["finished_at"] is None
        metadata_at_up.append(run["metadata_json"])
        runtime_at_up.append(runtime.read_text(encoding="utf-8"))
        return real_up(compose, *args, **kwargs)

    monkeypatch.setattr(ComposeCli, "up", up)
    headers = _csrf_headers(fixture.client)
    plan = _create_retag_plan(fixture.client, headers)
    response = _apply_retag_plan(fixture.client, headers, plan)
    job = _wait_apply_job(fixture.client, response.json()["job_id"])

    assert job["status"] == "success", job["error"]
    assert "exited" in runtime_at_up[0]
    with open_db(db_path) as conn:
        finished = conn.execute(
            "SELECT metadata_json FROM update_runs WHERE id = ?", (job["run_id"],)
        ).fetchone()["metadata_json"]
        assert "unfinished_stacks" not in finished
        assert "run_lock" not in finished
        # Put back what a kill at that point would have left behind.
        conn.execute(
            "UPDATE update_runs SET status = 'running', finished_at = NULL, "
            "metadata_json = ? WHERE id = ?",
            (metadata_at_up[0], job["run_id"]),
        )
        conn.commit()
    runtime.write_text(runtime_at_up[0], encoding="utf-8")
    (fixture.fake_root / "containers" / "cid-app.started-at").unlink()

    run_recovery.recover_cut_off_runs(
        db_path, docker=docker, log=web_retag_apply.LOGGER
    )

    assert "\tstart cid-app\n" in _fake_docker_calls(fixture.fake_root)
    with open_db(db_path) as conn:
        run = conn.execute(
            "SELECT * FROM update_runs WHERE id = ?", (job["run_id"],)
        ).fetchone()
    assert run["status"] == "failure"
    assert "stack/app" in json.loads(run["metadata_json"])["error"]
