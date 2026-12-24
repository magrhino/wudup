from __future__ import annotations

import json
from pathlib import Path

import pytest
from tests.web_test_helpers import (
    _client,
    _fake_docker_env,
    _install_wud_api,
    _make_fake_stack,
    _wud_api_container,
)

from wudup.container_identity import DockerEndpoint
from wudup.updater_self_scope import docker_endpoint_container_ids

OLD = f"sha256:{'a' * 64}"
NEW = f"sha256:{'b' * 64}"


def _container(
    stack: str, *, digest: str, container_id: str = "", tag: str = "latest",
    remote_tag: str = "latest",
) -> dict[str, object]:
    outdated = digest != NEW
    container = _wud_api_container(
        name=f"{stack}-proxy",
        image="repo/proxy",
        tag=tag,
        remote_tag=remote_tag,
        remote_digest=NEW,
        update_kind=(
            "unknown" if not outdated else "digest" if tag == remote_tag else "tag"
        ),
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
    *,
    env: dict[str, str] | None = None,
    fake_files: dict[str, str] | None = None,
) -> dict:
    fake_env, fake_root = _fake_docker_env(tmp_path)
    _install_wud_api(monkeypatch, containers=containers)
    for stack, image in images.items():
        _make_fake_stack(tmp_path, fake_root, stack, [("proxy", image, f"cid-{stack}")])
    for name, content in (fake_files or {}).items():
        (fake_root / name).write_text(content, encoding="utf-8")
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_PENDING_SOURCE": "api",
            "WUD_API_BASE_URL": "https://wud.pending-scope.test:3000",
            **fake_env,
            **(env or {}),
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


@pytest.mark.parametrize(
    ("tag", "remote_tag", "updated_image", "env"),
    [
        ("1.0", "2.0", "repo/proxy:1.0", {}),
        ("latest", "latest", f"repo/proxy:latest@{OLD}", {}),
        ("latest", "latest", "repo/proxy:latest", {"WUD_DIGEST_PIN_UPDATES": "true"}),
    ],
    ids=["tag-update", "pinned-compose-image", "digest-pinning-on"],
)
def test_pending_keeps_current_stack_whose_compose_file_needs_an_edit(
    tmp_path: Path, monkeypatch, tag, remote_tag, updated_image, env,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [
            _container("updated", digest=NEW, tag=tag, remote_tag=remote_tag),
            _container("outdated", digest=OLD, tag=tag, remote_tag=remote_tag),
        ],
        {"updated": updated_image, "outdated": f"repo/proxy:{tag}"},
        env=env,
    )

    assert _stacks(body) == ["outdated", "updated"]


def test_pending_keeps_current_stack_when_compose_cannot_confirm_it(
    tmp_path: Path, monkeypatch,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [_container("updated", digest=NEW), _container("outdated", digest=OLD)],
        SHARED,
        fake_files={"stacks/updated/ps_fail": ""},
    )

    assert _stacks(body) == ["outdated", "updated"]


# The fake Docker environment sets DOCKER_HOST=tcp://docker:2375.
SIDECAR_FILES = {
    "compose-containers.tsv": "cid-outdated\toutdated\tproxy\n",
    # The proxy shares another container's network, which owns the DOCKER_HOST name.
    "containers/cid-outdated.dns.json": json.dumps(
        {
            "Id": "cid-outdated",
            "Name": "/outdated-proxy-1",
            "Service": "proxy",
            "Networks": {},
            "NetworkMode": "container:cid-network",
        }
    ),
}
NETWORK_OWNER = json.dumps(
    {
        "Id": "cid-network",
        "Name": "/network",
        "Service": "network",
        "Networks": {"net": {"Aliases": ["docker"]}},
    }
)


@pytest.mark.parametrize(
    ("network_owner", "expected"),
    [(NETWORK_OWNER, ["proxy"]), ("not json", [])],
    ids=["shared-network", "lookup-fails"],
)
def test_pending_marks_docker_endpoint_and_survives_a_failed_lookup(
    tmp_path: Path, monkeypatch, caplog, network_owner, expected,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [_container("outdated", digest=OLD)],
        {"outdated": "repo/proxy:latest"},
        fake_files={**SIDECAR_FILES, "containers/cid-network.dns.json": network_owner},
    )

    item = body["grouping"]["groups"][0]["items"][0]
    assert item["docker_endpoint_services"] == expected
    assert ("plan review still blocks it" in caplog.text) is (not expected)


UNRELATED_DETAILS = json.dumps(
    {
        "Id": "cid-outdated",
        "Name": "/outdated-proxy-1",
        "Service": "proxy",
        "Networks": {"net": {"Aliases": ["proxy"]}},
    }
)


@pytest.mark.parametrize(
    "fake_files",
    [
        {"compose-containers.tsv": "cid-other\tother\tapp\n"},
        {
            "compose-containers.tsv": "cid-outdated\toutdated\tproxy\n",
            "containers/cid-outdated.dns.json": UNRELATED_DETAILS,
        },
    ],
    ids=["pending-service-not-running", "serves-another-name"],
)
def test_pending_leaves_updates_unmarked_when_none_serves_the_docker_endpoint(
    tmp_path: Path, monkeypatch, caplog, fake_files,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [_container("outdated", digest=OLD)],
        {"outdated": "repo/proxy:latest"},
        fake_files=fake_files,
    )

    item = body["grouping"]["groups"][0]["items"][0]
    assert item["docker_endpoint_services"] == []
    assert "plan review still blocks it" not in caplog.text


def test_pending_marks_docker_endpoint_and_the_pending_stack_whose_network_it_uses(
    tmp_path: Path, monkeypatch,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [_container("outdated", digest=OLD), _container("network", digest=OLD)],
        {"outdated": "repo/proxy:latest", "network": "repo/proxy:latest"},
        fake_files={
            **SIDECAR_FILES,
            "compose-containers.tsv": (
                "cid-outdated\toutdated\tproxy\ncid-network\tnetwork\tproxy\n"
            ),
            "containers/cid-network.dns.json": NETWORK_OWNER,
        },
    )

    assert {
        group["name"]: group["items"][0]["docker_endpoint_services"]
        for group in body["grouping"]["groups"]
    } == {"network": ["proxy"], "outdated": ["proxy"]}


def test_pending_marks_nothing_when_wudup_uses_a_local_docker_socket(
    tmp_path: Path, monkeypatch,
) -> None:
    body = _pending(
        tmp_path,
        monkeypatch,
        [_container("outdated", digest=OLD)],
        {"outdated": "repo/proxy:latest"},
        env={"DOCKER_HOST": "unix:///var/run/docker.sock"},
        # These containers would be marked for a network DOCKER_HOST.
        fake_files={**SIDECAR_FILES, "containers/cid-network.dns.json": NETWORK_OWNER},
    )

    item = body["grouping"]["groups"][0]["items"][0]
    assert item["docker_endpoint_services"] == []


def test_docker_endpoint_network_owner_lookup_is_time_limited() -> None:
    timeouts: list[float | None] = []

    class Docker:
        def container_dns_details(
            self, container: str, *, timeout_seconds: float | None = None,
        ) -> dict[str, object]:
            assert container == "cid-network"
            timeouts.append(timeout_seconds)
            return json.loads(NETWORK_OWNER)

    sidecar = json.loads(SIDECAR_FILES["containers/cid-outdated.dns.json"])
    serving = docker_endpoint_container_ids(
        Docker(), [sidecar], DockerEndpoint(host="docker", port=2375), timeout_seconds=7.0,
    )

    assert serving == {"cid-outdated"}
    assert timeouts == [7.0]
