from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path

import pytest
from tests.web_test_helpers import (
    _client,
    _csrf_headers,
    _fake_docker_calls,
    _fake_docker_env,
    _fake_image_state_file,
    _self_update_payload,
    _write_fake_image_after_pull,
)

from wudup import web_self_update as self_update_module
from wudup.db import (
    open_db,
)
from wudup.web_models import SelfUpdateResponse


def test_self_update_endpoint_rejects_stale_confirmation(
    tmp_path: Path,
    monkeypatch,
) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    monkeypatch.setattr(self_update_module, "current_tag", lambda: "v0.24.2")
    monkeypatch.setattr(self_update_module, "fetch_latest_release_tag", lambda: "v0.25.0")
    monkeypatch.setattr(
        self_update_module,
        "current_container_image",
        lambda _env: "ghcr.io/magrhino/wudup:latest",
    )
    monkeypatch.setattr(
        self_update_module,
        "_fetch_self_update_release_notes",
        lambda *_args, **_kwargs: ([], False, []),
    )
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_WEB_RESTART_CONTAINER": "wudup",
            **fake_env,
        },
    )

    response = client.post(
        "/api/v1/self-update",
        json=_self_update_payload(latest_tag="v0.24.9"),
        headers=_csrf_headers(client),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "self-update target is stale"
    assert _fake_docker_calls(fake_root) == ""


def test_self_update_endpoint_pulls_image_and_audits(
    tmp_path: Path,
    monkeypatch,
) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    monkeypatch.setattr(self_update_module, "current_tag", lambda: "v0.24.2")
    monkeypatch.setattr(self_update_module, "fetch_latest_release_tag", lambda: "v0.25.0")
    monkeypatch.setattr(
        self_update_module,
        "current_container_image",
        lambda _env: "ghcr.io/magrhino/wudup:latest",
    )
    monkeypatch.setattr(
        self_update_module,
        "_fetch_self_update_release_notes",
        lambda *_args, **_kwargs: ([], False, []),
    )
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_WEB_RESTART_CONTAINER": "wudup",
            **fake_env,
        },
    )
    (fake_root / "containers" / "wudup.summary").write_text(
        "/wudup|running|healthy|0|0\n",
        encoding="utf-8",
    )
    (fake_root / "containers" / "wudup.image-id").write_text(
        "sha256:running-old\n",
        encoding="utf-8",
    )
    _write_fake_image_after_pull(
        fake_root,
        "ghcr.io/magrhino/wudup:latest",
        "sha256:prepared-new\n",
        "sha256:new-digest",
    )

    response = client.post(
        "/api/v1/self-update",
        json=_self_update_payload(),
        headers=_csrf_headers(client),
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "prepared_only"
    assert body["target_image"] == "ghcr.io/magrhino/wudup:latest"
    assert body["container"] == "wudup"
    assert body["running_image_id"] == "sha256:running-old"
    assert body["prepared_image_id"] == "sha256:prepared-new"
    assert body["external_recreate_required"] is True
    calls = _fake_docker_calls(fake_root)
    assert "pull ghcr.io/magrhino/wudup:latest" in calls
    assert "restart --time 10 wudup" not in calls
    assert client.app.state.web_self_update_running is False

    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        row = conn.execute(
            "SELECT mode, status, finished_at, metadata_json FROM update_runs WHERE id = ?",
            (body["audit_run_id"],),
        ).fetchone()
        event = conn.execute(
            "SELECT status, metadata_json FROM update_events WHERE run_id = ?",
            (body["audit_run_id"],),
        ).fetchone()
    assert row["mode"] == "web-self-update"
    assert row["status"] == "image_prepared"
    assert row["finished_at"]
    assert event["status"] == "image_prepared"
    metadata = json.loads(row["metadata_json"])
    assert metadata["operation"] == "self_update"
    assert metadata["current_tag"] == "v0.24.2"
    assert metadata["latest_tag"] == "v0.25.0"
    assert metadata["status"] == "image_prepared"
    assert metadata["running_image_id_before"] == "sha256:running-old"
    assert metadata["running_image_id_after"] == "sha256:running-old"
    assert metadata["prepared_image_id"] == "sha256:prepared-new"
    assert metadata["external_recreate_required"] is True
    assert metadata["target"] == {
        "container": "wudup",
        "image": "ghcr.io/magrhino/wudup:latest",
    }


def test_self_update_endpoint_inspects_restart_container_before_pull(
    tmp_path: Path,
    monkeypatch,
) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    monkeypatch.setattr(self_update_module, "current_tag", lambda: "v0.24.2")
    monkeypatch.setattr(self_update_module, "fetch_latest_release_tag", lambda: "v0.25.0")
    monkeypatch.setattr(
        self_update_module,
        "current_container_image",
        lambda _env: "ghcr.io/magrhino/wudup:latest",
    )
    monkeypatch.setattr(
        self_update_module,
        "_fetch_self_update_release_notes",
        lambda *_args, **_kwargs: ([], False, []),
    )
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_WEB_RESTART_CONTAINER": "missing-wudup",
            **fake_env,
        },
    )

    response = client.post(
        "/api/v1/self-update",
        json=_self_update_payload(restart_container="missing-wudup"),
        headers=_csrf_headers(client),
    )

    assert response.status_code == 500
    assert response.json()["detail"].startswith("could not inspect restart container")
    calls = _fake_docker_calls(fake_root)
    assert "inspect missing-wudup" in calls
    assert "pull ghcr.io/magrhino/wudup:latest" not in calls
    assert client.app.state.web_self_update_running is False
    try:
        with open_db(tmp_path / "state" / "wud.sqlite") as conn:
            row = conn.execute(
                "SELECT id FROM update_runs WHERE mode = 'web-self-update'",
            ).fetchone()
    except sqlite3.OperationalError as exc:
        if "no such table: update_runs" not in str(exc):
            raise
        row = None
    assert row is None


def test_self_update_endpoint_marks_audit_failed_when_pull_fails(
    tmp_path: Path,
    monkeypatch,
) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    (fake_root / "pull_fail").write_text(
        "Error response from daemon: denied: requested access to the resource is denied"
        " (config /root/.docker/config.json)\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(self_update_module, "current_tag", lambda: "v0.24.2")
    monkeypatch.setattr(self_update_module, "fetch_latest_release_tag", lambda: "v0.25.0")
    monkeypatch.setattr(
        self_update_module,
        "current_container_image",
        lambda _env: "ghcr.io/magrhino/wudup:latest",
    )
    monkeypatch.setattr(
        self_update_module,
        "_fetch_self_update_release_notes",
        lambda *_args, **_kwargs: ([], False, []),
    )
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_WEB_RESTART_CONTAINER": "wudup",
            **fake_env,
        },
    )
    (fake_root / "containers" / "wudup.summary").write_text(
        "/wudup|running|healthy|0|0\n",
        encoding="utf-8",
    )
    (fake_root / "containers" / "wudup.image-id").write_text(
        "sha256:running-old\n",
        encoding="utf-8",
    )

    response = client.post(
        "/api/v1/self-update",
        json=_self_update_payload(),
        headers=_csrf_headers(client),
    )

    assert response.status_code == 500
    assert response.json()["detail"] == (
        "could not pull self-update image: Error response from daemon: denied: "
        "requested access to the resource is denied (config [REDACTED_PATH])"
    )
    calls = _fake_docker_calls(fake_root)
    assert "pull ghcr.io/magrhino/wudup:latest" in calls
    assert "restart --time 10 wudup" not in calls
    assert client.app.state.web_self_update_running is False

    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        row = conn.execute(
            "SELECT status, finished_at, metadata_json FROM update_runs WHERE mode = 'web-self-update'",
        ).fetchone()
    assert row["status"] == "failure"
    assert row["finished_at"]
    metadata = json.loads(row["metadata_json"])
    assert metadata["status"] == "failure"
    assert "requested access to the resource is denied" in metadata["error"]
    assert "/root/.docker" not in metadata["error"]
    assert "Command failed with exit code" not in metadata["error"]


def test_self_update_endpoint_rejects_active_self_update(
    tmp_path: Path,
    monkeypatch,
) -> None:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    monkeypatch.setattr(self_update_module, "current_tag", lambda: "v0.24.2")
    monkeypatch.setattr(self_update_module, "fetch_latest_release_tag", lambda: "v0.25.0")
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_WEB_RESTART_CONTAINER": "wudup",
            **fake_env,
        },
    )
    client.app.state.web_self_update_running = True

    response = client.post(
        "/api/v1/self-update",
        json=_self_update_payload(),
        headers=_csrf_headers(client),
    )

    assert response.status_code == 409
    assert response.json()["detail"] == "self-update is already running"
    assert _fake_docker_calls(fake_root) == ""


@pytest.mark.parametrize(
    ("pulled_image_id", "pulled_version", "expected_status"),
    [
        # The pull fetched the image that is already running.
        ("sha256:running-old", "v0.24.2", 409),
        ("sha256:running-old", "", 409),
        # A newer image, but not the release being installed (for example ":0.24").
        ("sha256:pulled", "v0.24.9", 409),
        ("sha256:pulled", " v0.24.9 ", 409),
        # Release labels are always vX.Y.Z, so any other label is unconfirmed.
        ("sha256:running-old", "v0.25.0-rc.1", 409),
        ("sha256:pulled", "v0.25.0-rc.1", 200),
        ("sha256:running-old", "0.25.0", 409),
        ("sha256:pulled", "0.25.0", 200),
        ("sha256:running-old", "v0.25.0", 200),
        ("sha256:pulled", "v0.25.0", 200),
        ("sha256:pulled", "v0.26.0", 200),
        ("sha256:pulled", "", 200),
    ],
)
def test_self_update_only_succeeds_when_the_pulled_image_is_the_release(
    tmp_path: Path,
    monkeypatch,
    pulled_image_id: str,
    pulled_version: str,
    expected_status: int,
) -> None:
    image = "ghcr.io/magrhino/wudup:latest"
    fake_env, fake_root = _fake_docker_env(tmp_path)
    monkeypatch.setattr(self_update_module, "current_tag", lambda: "v0.24.2")
    monkeypatch.setattr(self_update_module, "fetch_latest_release_tag", lambda: "v0.25.0")
    monkeypatch.setattr(self_update_module, "current_container_image", lambda _env: image)
    monkeypatch.setattr(
        self_update_module,
        "_fetch_self_update_release_notes",
        lambda *_args, **_kwargs: ([], False, []),
    )
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_WEB_RESTART_CONTAINER": "wudup",
            **fake_env,
        },
    )
    (fake_root / "containers" / "wudup.summary").write_text(
        "/wudup|running|healthy|0|0\n",
        encoding="utf-8",
    )
    (fake_root / "containers" / "wudup.image-id").write_text(
        "sha256:running-old\n",
        encoding="utf-8",
    )
    _write_fake_image_after_pull(
        fake_root, image, f"{pulled_image_id}\n", "sha256:new-digest"
    )
    # The tag now points at another image: the check must read the pulled ID.
    _fake_image_state_file(fake_root, image, "labels").write_text(
        "org.opencontainers.image.version=v0.25.0\n",
        encoding="utf-8",
    )
    if pulled_version:
        _fake_image_state_file(fake_root, pulled_image_id, "labels").write_text(
            f"org.opencontainers.image.version={pulled_version}\n",
            encoding="utf-8",
        )
    release_version = re.fullmatch(r"v\d+\.\d+\.\d+", pulled_version.strip())

    response = client.post(
        "/api/v1/self-update",
        json=_self_update_payload(),
        headers=_csrf_headers(client),
    )

    with open_db(tmp_path / "state" / "wud.sqlite") as conn:
        row = conn.execute(
            "SELECT status, metadata_json FROM update_runs WHERE mode = 'web-self-update'",
        ).fetchone()
    metadata = json.loads(row["metadata_json"])
    assert response.status_code == expected_status
    assert metadata["prepared_image_id"] == pulled_image_id
    assert metadata["prepared_version"] == pulled_version.strip()
    assert client.app.state.web_self_update_running is False
    if expected_status == 200:
        already_running = pulled_image_id == "sha256:running-old"
        assert response.json()["status"] == (
            "running_image_verified" if already_running else "prepared_only"
        )
        assert response.json()["external_recreate_required"] is not already_running
        assert response.json()["prepared_version_confirmed"] is bool(release_version)
        return
    detail = response.json()["detail"]
    assert detail.startswith("WUDup was not updated")
    assert (
        pulled_version.strip() if release_version else "does not say which release it is"
    ) in detail
    assert "v0.25.0" in detail
    assert "try again" in detail
    assert row["status"] == "failure"
    assert metadata["error"] == detail


def test_self_update_reports_digest_pinned_floating_tag_as_unable_to_update(
    tmp_path: Path,
    monkeypatch,
) -> None:
    image = f"ghcr.io/magrhino/wudup:latest@sha256:{'a' * 64}"
    fake_env, fake_root = _fake_docker_env(tmp_path)
    monkeypatch.setattr(self_update_module, "current_tag", lambda: "v0.24.2")
    monkeypatch.setattr(self_update_module, "fetch_latest_release_tag", lambda: "v0.25.0")
    monkeypatch.setattr(self_update_module, "current_container_image", lambda _env: image)
    monkeypatch.setattr(
        self_update_module,
        "_fetch_self_update_release_notes",
        lambda *_args, **_kwargs: ([], False, []),
    )
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_WEB_RESTART_CONTAINER": "wudup",
            **fake_env,
        },
    )

    status = client.get("/api/v1/self-update").json()
    response = client.post(
        "/api/v1/self-update",
        json=_self_update_payload(target_image=image),
        headers=_csrf_headers(client),
    )

    assert status["status"] == "available"
    assert status["can_update"] is False
    assert "pinned to a digest" in status["disabled_reason"]
    assert "Compose file" in status["disabled_reason"]
    assert response.status_code == 409
    assert response.json()["detail"] == status["disabled_reason"]
    assert "pull " not in _fake_docker_calls(fake_root)

    # A digest-pinned release tag still updates through the Compose tag rewrite.
    monkeypatch.setattr(
        self_update_module,
        "current_container_image",
        lambda _env: f"ghcr.io/magrhino/wudup:v0.24.2@sha256:{'a' * 64}",
    )
    tagged = client.get("/api/v1/self-update").json()
    assert tagged["strategy"] == "prepare_tag_update"
    assert tagged["can_update"] is True


@pytest.mark.parametrize(
    ("tag", "advice"),
    [
        ("latest", "wait a few minutes and try again"),
        ("latest-trivy", "wait a few minutes and try again"),
        ("v0.25.0-trivy", "wait a few minutes and try again"),
        ("0.24", "to latest or v0.25.0, then recreate"),
        ("0.24-trivy", "to latest-trivy or v0.25.0-trivy, then recreate"),
    ],
)
def test_self_update_advice_matches_the_compose_tag(tag: str, advice: str) -> None:
    status = SelfUpdateResponse(
        status="available",
        current_tag="v0.24.2",
        latest_tag="v0.25.0",
        current_image="",
        target_image=f"ghcr.io/magrhino/wudup:{tag}",
        restart_container="wudup",
    )

    assert advice in self_update_module._self_update_not_released_advice(status)
