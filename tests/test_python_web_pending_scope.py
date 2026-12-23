from __future__ import annotations

from pathlib import Path

import pytest
from tests.web_test_helpers import (
    _client,
    _fake_docker_env,
    _install_wud_api,
    _make_fake_stack,
    _wud_api_container,
)

OLD = f"sha256:{'a' * 64}"
NEW = f"sha256:{'b' * 64}"


def _container(stack: str, *, digest: str, container_id: str = "") -> dict[str, object]:
    outdated = digest != NEW
    container = _wud_api_container(
        name=f"{stack}-proxy",
        image="repo/proxy",
        tag="latest",
        remote_tag="latest",
        remote_digest=NEW,
        update_kind="digest" if outdated else "unknown",
        update_available=outdated,
    )
    container["id"] = container_id or f"cid-{stack}"
    container["image"]["digest"] = {"watch": True, "value": digest}  # type: ignore[index]
    container["labels"] = {
        "com.docker.compose.project": stack,
        "com.docker.compose.service": "proxy",
    }
    return container


def _pending(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    containers: list[dict[str, object]],
    images: dict[str, str],
) -> dict:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    _install_wud_api(monkeypatch, containers=containers)
    for stack, image in images.items():
        _make_fake_stack(tmp_path, fake_root, stack, [("proxy", image, f"cid-{stack}")])
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_PENDING_SOURCE": "api",
            "WUD_API_BASE_URL": "https://wud.pending-scope.test:3000",
            **fake_env,
        },
    )
    response = client.get("/api/v1/pending")
    assert response.status_code == 200
    return response.json()


def _stacks(body: dict) -> list[str]:
    return sorted(group["name"] for group in body["grouping"]["groups"])


SHARED = {"updated": "repo/proxy:latest", "outdated": "repo/proxy:latest"}


def test_pending_hides_stack_already_running_the_shared_image(
    tmp_path: Path, monkeypatch,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [_container("updated", digest=NEW), _container("outdated", digest=OLD)],
        SHARED,
    )

    assert body["count"] == 1
    assert _stacks(body) == ["outdated"]


def test_pending_keeps_stack_when_wud_has_not_seen_its_current_container(
    tmp_path: Path, monkeypatch,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [
            _container("updated", digest=NEW, container_id="cid-replaced"),
            _container("outdated", digest=OLD),
        ],
        SHARED,
    )

    assert _stacks(body) == ["outdated", "updated"]


def test_pending_keeps_update_that_no_other_stack_lists(
    tmp_path: Path, monkeypatch,
) -> None:
    # The outdated container is not in a discovered Compose stack.
    body = _pending(
        tmp_path,
        monkeypatch,
        [_container("updated", digest=NEW), _container("standalone", digest=OLD)],
        {"updated": "repo/proxy:latest"},
    )

    assert _stacks(body) == ["updated"]
