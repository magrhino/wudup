"""Official Docker Hub images stay one image however Compose spells them.

WUD reports ``nginx`` as ``library/nginx``; Compose files usually say ``nginx``.
"""

from __future__ import annotations

from itertools import permutations, product
from pathlib import Path
from unittest import mock

import pytest
from tests.db_helpers import db_connection
from tests.update_from_wud_helpers import UpdateFromWudRunnerTestCase
from tests.web_plan_test_helpers import _seed_known_digest_provenance
from tests.web_test_helpers import (
    _client,
    _csrf_headers,
    _fake_docker_env,
    _install_wud_api,
    _make_fake_stack,
    _manifest_index_digest,
    _wait_apply_job,
    _write_fake_image_after_pull,
    _write_fake_manifest,
    _wud_api_container,
)

from wudup import web_wud_transport
from wudup.compose import ComposeStack, ServiceImage
from wudup.db import init_db, upsert_tag_exclusion_rule
from wudup.digest_verifier import ManifestLookupError, RegistryHttpManifestResolver
from wudup.images import (
    docker_hub_official_name,
    image_matches_resolved_target,
    images_share_repo,
)
from wudup.updater_matching import _services_for_target_match
from wudup.updater_models import Match
from wudup.updater_tag_exclusions import tag_exclusion_repo_updates
from wudup.wud_file import parse_wud_text

HUB_URL = "https://registry-1.docker.io/v2"
OLD_TAG = "1.27.0-alpine"
NEW_TAG = "1.31.0-alpine"
NEW_DIGEST = f"sha256:{'b' * 64}"
HUB_SPELLINGS = (
    "nginx",
    "library/nginx",
    "docker.io/nginx",
    "docker.io/library/nginx",
    "index.docker.io/library/nginx",
)


@pytest.fixture(autouse=True)
def _offline_registry():
    with mock.patch.object(
        RegistryHttpManifestResolver,
        "fetch",
        side_effect=ManifestLookupError("registry unavailable in offline test"),
    ):
        yield


def _wud_client(tmp_path: Path, monkeypatch, containers, env=None):
    fake_env, fake_root = _fake_docker_env(tmp_path)
    _install_wud_api(monkeypatch, containers=containers)

    def fake_post_json(_url: str, _client_config=None, **_kwargs) -> object:
        containers.clear()
        return {"status": "ok"}

    monkeypatch.setattr(web_wud_transport, "_post_json", fake_post_json)
    client = _client(
        tmp_path,
        {
            "WUD_WEB_DEV_NO_AUTH": "true",
            "WUD_WEB_MUTATIONS_ENABLED": "true",
            "WUD_PENDING_SOURCE": "api",
            "WUD_API_BASE_URL": "https://wud.official-images.test:3000",
            **fake_env,
            **(env or {}),
        },
    )
    return client, fake_root


def _plan(client, headers):
    return client.post(
        "/api/v1/plans",
        json={"line_numbers": [1], "allow_tag_updates": True},
        headers=headers,
    ).json()


def _apply(client, headers, plan):
    response = client.post(
        "/api/v1/jobs",
        json={
            "plan_id": plan["plan_id"],
            "line_numbers": [1],
            "allow_tag_updates": True,
            "confirmation": "apply",
        },
        headers=headers,
    )
    assert response.status_code == 202, response.text
    return _wait_apply_job(client, response.json()["job_id"])


def _digest_container(tag: str) -> dict[str, object]:
    return _wud_api_container(
        name="web",
        image="library/nginx",
        tag=tag,
        remote_tag="",
        remote_digest=NEW_DIGEST,
        update_kind="digest",
        registry_url=HUB_URL,
    )


@pytest.mark.parametrize("spelling", HUB_SPELLINGS)
def test_wud_tag_update_reaches_compose_service(
    tmp_path: Path, monkeypatch, spelling: str
) -> None:
    client, fake_root = _wud_client(
        tmp_path,
        monkeypatch,
        [
            _wud_api_container(
                name="web",
                image="library/nginx",
                tag=OLD_TAG,
                remote_tag=NEW_TAG,
                registry_url=HUB_URL,
            )
        ],
    )
    image = f"{spelling}:{OLD_TAG}"
    target = f"{spelling}:{NEW_TAG}"
    directory = _make_fake_stack(tmp_path, fake_root, "site", [("web", image, "cid-web")])
    _write_fake_image_after_pull(fake_root, target, "new", "sha256:new")
    headers = _csrf_headers(client)

    grouping = client.get("/api/v1/pending").json()["grouping"]
    plan = _plan(client, headers)

    assert grouping["unmatched"] == []
    assert grouping["groups"][0]["items"][0]["services"] == ["web"]
    assert plan["status"] == "ready", plan["issues"]
    line = plan["stacks"][0]["lines"][0]
    assert (line["compose_image"], line["target_image"]) == (image, target)

    job = _apply(client, headers, plan)

    assert job["status"] == "success", job
    assert (directory / "docker-compose.yml").read_text(encoding="utf-8") == (
        f"services:\n  web:\n    image: {target}\n"
    )


@pytest.mark.parametrize("spelling", ["nginx", "docker.io/library/nginx"])
def test_wud_digest_update_reaches_compose_service(
    tmp_path: Path, monkeypatch, spelling: str
) -> None:
    client, fake_root = _wud_client(tmp_path, monkeypatch, [_digest_container("latest")])
    image = f"{spelling}:latest"
    directory = _make_fake_stack(tmp_path, fake_root, "site", [("web", image, "cid-web")])
    _write_fake_image_after_pull(fake_root, image, "new", NEW_DIGEST)
    headers = _csrf_headers(client)

    plan = _plan(client, headers)

    assert plan["status"] == "ready", plan["issues"]
    line = plan["stacks"][0]["lines"][0]
    assert (line["compose_image"], line["target_image"]) == (image, image)

    job = _apply(client, headers, plan)

    assert job["status"] == "success", job
    assert (directory / "docker-compose.yml").read_text(encoding="utf-8") == (
        f"services:\n  web:\n    image: {image}\n"
    )


@pytest.mark.parametrize("spelling", HUB_SPELLINGS)
def test_digest_pinning_keeps_compose_spelling(
    tmp_path: Path, monkeypatch, spelling: str
) -> None:
    client, fake_root = _wud_client(
        tmp_path,
        monkeypatch,
        [_digest_container("latest")],
        {"WUD_DIGEST_PIN_UPDATES": "true"},
    )
    image = f"{spelling}:latest"
    _make_fake_stack(tmp_path, fake_root, "site", [("web", image, "cid-web")])
    _write_fake_manifest(
        fake_root, image, _manifest_index_digest(NEW_DIGEST, f"sha256:{'c' * 64}")
    )

    plan = _plan(client, _csrf_headers(client))

    assert plan["status"] == "ready", plan["issues"]
    line = plan["stacks"][0]["lines"][0]
    assert line["action"] == "digest-pin"
    assert line["target_image"] == f"{spelling}@{NEW_DIGEST}"


@pytest.mark.parametrize("spelling", ["nginx", "docker.io/library/nginx"])
def test_digest_unpin_keeps_compose_spelling(
    tmp_path: Path, monkeypatch, spelling: str
) -> None:
    client, fake_root = _wud_client(tmp_path, monkeypatch, [_digest_container("latest")])
    pinned = f"{spelling}@sha256:old"
    _seed_known_digest_provenance(
        tmp_path,
        service_key="site/web",
        image=pinned,
    )
    directory = _make_fake_stack(tmp_path, fake_root, "site", [("web", pinned, "cid-web")])
    target = f"{spelling}:latest"
    _write_fake_image_after_pull(fake_root, target, "new", NEW_DIGEST)
    headers = _csrf_headers(client)

    plan = _plan(client, headers)

    assert plan["status"] == "ready", plan["issues"]
    line = plan["stacks"][0]["lines"][0]
    assert line["action"] == "digest-unpin"
    assert line["target_image"] == target

    job = _apply(client, headers, plan)

    assert job["status"] == "success", job
    content = (directory / "docker-compose.yml").read_text(encoding="utf-8")
    assert f"image: {target}\n" in content


@pytest.mark.parametrize(
    ("compose_image", "registry_url", "wud_image"),
    [
        ("registry.local:5000/nginx", HUB_URL, "library/nginx"),
        ("nginx", "https://ghcr.io/v2", "library/nginx"),
        ("team/nginx", HUB_URL, "library/nginx"),
    ],
)
def test_other_images_named_nginx_stay_separate(
    tmp_path: Path, monkeypatch, compose_image: str, registry_url: str, wud_image: str
) -> None:
    client, fake_root = _wud_client(
        tmp_path,
        monkeypatch,
        [
            _wud_api_container(
                name="other",
                image=wud_image,
                tag=OLD_TAG,
                remote_tag=NEW_TAG,
                registry_url=registry_url,
            )
        ],
    )
    _make_fake_stack(
        tmp_path, fake_root, "site", [("web", f"{compose_image}:{OLD_TAG}", "cid-web")]
    )

    grouping = client.get("/api/v1/pending").json()["grouping"]

    assert grouping["groups"] == []
    assert len(grouping["unmatched"]) == 1


@pytest.mark.parametrize("spelling", HUB_SPELLINGS)
@pytest.mark.parametrize(
    ("compose_tag", "state"), [(OLD_TAG, "watching"), (NEW_TAG, "unknown")]
)
def test_containers_page_verifies_official_image(
    tmp_path: Path, monkeypatch, spelling: str, compose_tag: str, state: str
) -> None:
    container = _wud_api_container(
        name="web",
        image="library/nginx",
        tag=OLD_TAG,
        remote_tag=NEW_TAG,
        registry_url=HUB_URL,
    )
    client, fake_root = _wud_client(tmp_path, monkeypatch, [container])
    directory = _make_fake_stack(
        tmp_path, fake_root, "site", [("web", f"{spelling}:{compose_tag}", "cid-web")]
    )
    container["labels"] = {
        "com.docker.compose.project": "site",
        "com.docker.compose.service": "web",
        "com.docker.compose.project.working_dir": str(directory),
        "com.docker.compose.project.config_files": str(directory / "docker-compose.yml"),
    }

    item = client.get("/api/v1/tracked-containers").json()["items"][0]

    assert item["wud_match_state"] == state


@pytest.mark.parametrize("saved_image", ["nginx:1.27.0", "library/nginx:1.27.0"])
def test_saved_release_skip_applies_under_either_spelling(
    tmp_path: Path, monkeypatch, saved_image: str
) -> None:
    client, fake_root = _wud_client(
        tmp_path,
        monkeypatch,
        [
            _wud_api_container(
                name="web",
                image="library/nginx",
                tag="1.27.0",
                remote_tag="1.31.0",
                registry_url=HUB_URL,
            )
        ],
    )
    _make_fake_stack(
        tmp_path, fake_root, "site", [("web", "nginx:1.27.0", "cid-web")]
    )
    created = client.post(
        "/api/v1/state/operations",
        json={
            "kind": "create_release_skip",
            "service_keys": ["site/web"],
            "image": saved_image,
            "target_tag": "1.31.0",
            "digest": "",
            "scope": "release",
            "reason": "",
        },
        headers=_csrf_headers(client),
    )

    pending = client.get("/api/v1/pending").json()

    assert created.status_code == 200, created.text
    item = pending["grouping"]["groups"][0]["items"][0]
    assert item["release_skip"]["matches"] is True


class OfficialImageUpdaterTests(UpdateFromWudRunnerTestCase):
    def test_saved_tag_exclusions_apply_under_either_spelling(self) -> None:
        self.wud_file.write_text("library/nginx:1.27.0 tag=1.31.0\n", encoding="utf-8")
        stacks: list[tuple[str, Path]] = []
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with db_connection(self.db_path) as conn:
            init_db(conn)
            for index, (saved, spelling) in enumerate(
                product(("nginx", "library/nginx"), HUB_SPELLINGS)
            ):
                directory = self.make_stack(
                    f"site{index}", [("web", f"{spelling}:1.27.0", f"cid-{index}")]
                )
                stacks.append((spelling, directory / "docker-compose.yml"))
                upsert_tag_exclusion_rule(
                    conn,
                    scope="service",
                    image_repo=saved,
                    service_key=f"site{index}/web",
                    tag="1.29.0",
                    regex_fragment=r"1\.29\.0",
                )

        result = self.run_python("--yes", "--exclude-tag-lines", "1")

        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        for spelling, compose_file in stacks:
            content = compose_file.read_text(encoding="utf-8")
            self.assertIn(r"1\.29\.0", content, compose_file)
            self.assertIn(r"1\.31\.0", content, compose_file)
            self.assertIn(f"image: {spelling}:1.27.0\n", content)

    def test_saved_exclusion_for_another_registry_is_not_shared(self) -> None:
        self.wud_file.write_text("foo:1.0 tag=3.0\n", encoding="utf-8")
        directory = self.make_stack("site", [("web", "ghcr.io/foo:1.0", "cid-web")])
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with db_connection(self.db_path) as conn:
            init_db(conn)
            upsert_tag_exclusion_rule(
                conn,
                scope="image_repo",
                image_repo="library/foo",
                tag="2.0",
                regex_fragment=r"2\.0",
            )

        result = self.run_python("--yes", "--exclude-tag-lines", "1")

        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        content = (directory / "docker-compose.yml").read_text(encoding="utf-8")
        self.assertIn(r"^3\.0$$", content)

    def test_tag_exclusion_reaches_every_spelling_but_no_other_registry(self) -> None:
        self.wud_file.write_text("library/nginx:1.27.0 tag=1.31.0\n", encoding="utf-8")
        hub = [
            self.make_stack(f"hub{index}", [("web", f"{spelling}:1.20.0", f"cid-{index}")])
            for index, spelling in enumerate(HUB_SPELLINGS)
        ]
        self.make_stack("site", [("web", "nginx:1.27.0", "cid-site")])
        mirror = self.make_stack(
            "mirror", [("web", "ghcr.io/library/nginx:1.20.0", "cid-mirror")]
        )

        result = self.run_python("--yes", "--exclude-tag-lines", "1")

        self.assertEqual(result.returncode, 0, result.stderr + result.stdout)
        for directory in hub:
            self.assertIn(
                "wud.tag.exclude",
                (directory / "docker-compose.yml").read_text(encoding="utf-8"),
            )
        self.assertNotIn(
            "wud.tag.exclude",
            (mirror / "docker-compose.yml").read_text(encoding="utf-8"),
        )


PRIVATE_IMAGES = ("harbor.local/library/nginx", "registry.local:5000/nginx")


def _exclusion_updates(line: str, images: tuple[str, ...]):
    stacks = [
        ComposeStack(
            index=index,
            directory=Path(f"/stacks/site{index}"),
            file="docker-compose.yml",
            name=f"site{index}",
            images=(image,),
            service_images=(ServiceImage("web", image),),
        )
        for index, image in enumerate(images)
    ]
    target = parse_wud_text(f"{line} tag=1.31.0\n").targets[0]
    matches = [
        Match(stack, target, target.first, stack.images[0], "web")
        for stack in stacks
        if image_matches_resolved_target(stack.images[0], target.first, False)
    ]
    return tag_exclusion_repo_updates(stacks, line_matches=matches)


@pytest.mark.parametrize("line", ["library/nginx", "nginx", "docker.io/library/nginx"])
@pytest.mark.parametrize("spelling", HUB_SPELLINGS)
@pytest.mark.parametrize("private", PRIVATE_IMAGES)
def test_official_exclusion_reach_ignores_spelling_and_order(
    line: str, spelling: str, private: str
) -> None:
    hub = {f"{spelling}:1.27.0", "nginx:1.20.0", "docker.io/library/nginx:1.20.0"}
    images = (*hub, f"{private}:1.20.0")

    for order in permutations(images):
        updates = _exclusion_updates(f"{line}:1.27.0", order)

        assert {update.image for update in updates} == hub
        assert {update.image_repo for update in updates} == {
            line.removeprefix("docker.io/")
        }


@pytest.mark.parametrize("private", PRIVATE_IMAGES)
def test_private_exclusion_reach_ignores_order(private: str) -> None:
    # The same-tag Docker Hub image matches a private line because matching drops
    # the registry; its other spellings must not follow it in.
    same_key = private.partition("/")[2]
    official = f"docker.io/{same_key}:1.27.0"
    other = "nginx" if same_key.startswith("library/") else "library/nginx"
    images = (official, f"{private}:1.27.0", f"{private}:1.20.0", f"{other}:1.20.0")

    for order in permutations(images):
        updates = _exclusion_updates(f"{private}:1.27.0", order)

        assert {update.image for update in updates} == set(images[:3])


def test_private_service_on_an_official_line_is_never_dropped() -> None:
    images = ("harbor.local/library/nginx:1.27.0", "nginx:1.27.0")

    for order in permutations(images):
        updates = _exclusion_updates("library/nginx:1.27.0", order)

        assert {update.image for update in updates} == set(images)


@pytest.mark.parametrize("spelling", HUB_SPELLINGS)
def test_digest_pin_rematch_accepts_every_spelling(spelling: str) -> None:
    image = f"{spelling}@sha256:old"
    target = parse_wud_text("library/nginx:1.27@sha256:new\n").targets[0]
    service_image = ServiceImage(
        "web", image, labels=(("wud.tag.include", r"^1\.27$"),)
    )

    services = _services_for_target_match(
        (service_image,), image, target, target.first, False, allow_digest_pin_rematch=True
    )

    assert services == ("web",)


@pytest.mark.parametrize("left", HUB_SPELLINGS)
@pytest.mark.parametrize("right", HUB_SPELLINGS)
def test_official_spellings_are_one_image(left: str, right: str) -> None:
    assert image_matches_resolved_target(f"{left}:1.27", f"{right}:1.27", False)
    assert image_matches_resolved_target(
        f"{left}:1.27@sha256:old", f"{right}:1.27@sha256:new", False
    )
    assert not image_matches_resolved_target(f"{left}:1.26", f"{right}:1.27", False)
    assert image_matches_resolved_target(f"{left}:1.26", f"{right}", True)
    assert images_share_repo(f"{left}@sha256:old", f"{right}:1.27")


@pytest.mark.parametrize(
    ("image", "name"),
    [
        ("nginx:1.27", "nginx:1.27"),
        ("registry-1.docker.io/library/nginx@sha256:abc", "nginx@sha256:abc"),
        ("DOCKER.IO/nginx", "nginx"),
        ("ghcr.io/library/nginx", ""),
        ("localhost/nginx", ""),
        ("registry.local:5000/nginx:1.27", ""),
        ("docker.io/traefik/whoami", ""),
        ("docker.io/library/team/nginx", ""),
        ("", ""),
    ],
)
def test_only_docker_hub_library_images_are_official(image: str, name: str) -> None:
    assert docker_hub_official_name(image) == name
