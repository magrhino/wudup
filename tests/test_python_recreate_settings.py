from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from wudup.command import CommandError, CommandResult
from wudup.compose import ComposeStack
from wudup.recreate_settings import RecreateSettingsBlock, recreate_settings_block

_STACK = ComposeStack(
    index=1,
    directory=Path("/srv/docker/app"),
    file="docker-compose.yml",
    name="app",
    images=(),
    service_images=(),
)
_WUDUP_ENV = {"HOME": "/tmp"}


def _bind(source: str, target: str = "/data") -> dict[str, object]:
    return {"type": "bind", "source": source, "target": target}


def _container(
    *mounts: tuple[str, str, str], env: list[str] | None = None, **extra: object
) -> dict[str, object]:
    return {
        "Service": "web",
        "Env": env,
        "Mounts": [
            {"Type": kind, "Source" if kind == "bind" else "Name": source, "Destination": target}
            for kind, source, target in mounts
        ],
        "Binds": None,
        "RequestedMounts": None,
        **extra,
    }


def _check(
    service: dict[str, object],
    *containers: dict[str, object],
    environ: dict[str, str] | None = None,
    **config: object,
) -> RecreateSettingsBlock | None:
    by_id = {f"cid-{index}": item for index, item in enumerate(containers)}
    rendered = json.dumps({"name": "app", "services": {"web": service}, **config})
    compose = SimpleNamespace(
        config_json=lambda *_args, **_kwargs: SimpleNamespace(stdout=rendered),
        ps_quiet_checked=lambda *_args, **_kwargs: list(by_id),
    )
    docker = SimpleNamespace(container_settings=by_id.__getitem__)
    return recreate_settings_block(
        docker, compose, _STACK, ("web",), _WUDUP_ENV if environ is None else environ
    )


def _message(*args: object, **kwargs: object) -> str:
    block = _check(*args, **kwargs)  # type: ignore[arg-type]
    assert block is not None
    return block.message


@pytest.mark.parametrize(
    ("service", "container"),
    [
        # `docker compose config` writes a literal "$" as "$$".
        ({"volumes": [_bind("/srv/we$$ird")]}, _container(("bind", "/srv/we$ird", "/data"))),
        ({"volumes": [_bind("/srv/app/", "/data/")]}, _container(("bind", "/srv/app", "/data"))),
        # Compose keeps the previous container's anonymous volume.
        (
            {"volumes": [{"type": "volume", "target": "/data"}]},
            _container(("volume", "f" * 64, "/data")),
        ),
        # Docker Desktop reports a translated path beside the requested one.
        (
            {"volumes": [_bind("/Users/me/app")]},
            _container(
                ("bind", "/host_mnt/Users/me/app", "/data"),
                Binds=["/Users/me/app:/data:rw"],
            ),
        ),
        (
            {"volumes": [_bind("/Users/me/app")]},
            _container(
                ("bind", "/host_mnt/Users/me/app", "/data"),
                RequestedMounts=[
                    {"Type": "bind", "Source": "/Users/me/app", "Target": "/data"}
                ],
            ),
        ),
        # A mount the container does not have yet takes nothing away from it.
        ({"volumes": [_bind("/srv/new", "/new")]}, _container()),
        ({"environment": {"A": "", "B": None}}, _container(env=["A=", "B", "C=1"])),
        # Compose no longer mounts this one, and mounts nothing else instead.
        ({"volumes": []}, _container(Binds=["/srv/old:/old"])),
        # The same folder at another path in the app.
        ({"volumes": [_bind("/srv/app", "/new")]}, _container(Binds=["/srv/app:/old"])),
        # Inherited through volumes_from, so it is not in the service's own volumes.
        (
            {"volumes": [_bind("/srv/new", "/new")]},
            _container(("bind", "/srv/shared", "/shared")),
        ),
    ],
)
def test_unchanged_container_is_not_blocked(
    service: dict[str, object], container: dict[str, object]
) -> None:
    assert _check(service, container) is None


def test_service_without_a_container_has_nothing_to_compare() -> None:
    assert _check({"volumes": [_bind("/srv/app")]}) is None


def test_container_of_a_removed_service_is_ignored() -> None:
    orphan = _container(("bind", "/srv/old", "/data"), Service="old")

    assert _check({"volumes": [_bind("/srv/app")]}, orphan) is None


def test_one_off_run_container_is_ignored() -> None:
    # `docker compose run` containers stay behind and are never recreated.
    one_off = _container(
        ("bind", "/srv/old", "/data"), env=["MODE=migrate"], Oneoff="True"
    )

    assert _check(
        {"volumes": [_bind("/srv/app")], "environment": {"MODE": ""}}, one_off
    ) is None


def test_every_container_of_a_scaled_service_is_compared() -> None:
    message = _message(
        {"volumes": [_bind("/srv/app")]},
        _container(("bind", "/srv/app", "/data")),
        _container(("bind", "/mnt/pool/app", "/data")),
    )

    assert "web: /data would move from /mnt/pool/app to /srv/app" in message


@pytest.mark.parametrize(
    "requested",
    [
        {"Binds": ["/home/me/media:/home/me/media:rw", "/srv/app:/data"]},
        {"RequestedMounts": [
            {"Type": "bind", "Source": "/srv/app", "Target": "/data"},
            {"Type": "bind", "Source": "/home/me/media", "Target": "/home/me/media"},
        ]},
    ],
)
def test_variable_on_both_sides_of_a_mount_is_compared(requested: dict[str, object]) -> None:
    # ${HOME}/media:${HOME}/media also changes the path inside the app.
    service = {"volumes": [_bind("/srv/app"), _bind("/tmp/media", "/tmp/media")]}

    message = _message(service, _container(**requested))

    assert (
        "web: /home/me/media:/home/me/media would be replaced by /tmp/media:/tmp/media."
        in message
    )
    assert "/data" not in message
    assert "set HOST_HOME=/home/me in WUDup's .env file" in message


def test_each_replaced_mount_is_paired_with_the_closest_new_one() -> None:
    message = _message(
        {"volumes": [_bind("/tmp/tv", "/tmp/tv"), _bind("/tmp/movies", "/tmp/movies")]},
        _container(Binds=["/home/me/movies:/home/me/movies", "/home/me/tv:/home/me/tv"]),
    )

    assert "/home/me/movies:/home/me/movies would be replaced by /tmp/movies:/tmp/movies" in message
    assert "/home/me/tv:/home/me/tv would be replaced by /tmp/tv:/tmp/tv" in message


def test_bind_mount_replaced_by_a_named_volume_is_blocked() -> None:
    message = _message(
        {"volumes": [{"type": "volume", "source": "data", "target": "/data"}]},
        _container(("bind", "/mnt/pool/app", "/data")),
        volumes={"data": {"name": "app_data"}},
    )

    assert "/data would move from /mnt/pool/app to app_data" in message


def test_renamed_named_volume_is_blocked() -> None:
    service = {"volumes": [{"type": "volume", "source": "data", "target": "/data"}]}
    container = _container(("volume", "prod_data", "/data"))

    assert _check(service, container, volumes={"data": {"name": "prod_data"}}) is None
    assert "/data would move from prod_data to app_data" in _message(
        service, container, volumes={"data": {"name": "app_data"}}
    )


@pytest.mark.parametrize(
    ("key", "item", "target"),
    [
        ("secrets", {"source": "key", "target": "/run/secrets/key"}, "/run/secrets/key"),
        ("secrets", {"source": "key"}, "/run/secrets/key"),
        ("configs", {"source": "key"}, "/key"),
        ("configs", {"source": "key", "target": "/etc/key"}, "/etc/key"),
    ],
)
def test_file_secrets_and_configs_are_compared(
    key: str, item: dict[str, str], target: str
) -> None:
    message = _message(
        {key: [item]},
        _container(("bind", "/home/me/key", target)),
        **{key: {"key": {"name": "app_key", "file": "/tmp/key"}}},
    )

    assert f"{target} would move from /home/me/key to /tmp/key" in message


def test_home_move_names_the_home_folder_to_set() -> None:
    message = _message(
        {"volumes": [_bind("/tmp/app/data")]},
        _container(("bind", "/home/me/app/data", "/data")),
    )

    assert message == (
        "This update would change the app's data folders or settings, so it was blocked. "
        "web: /data would move from /home/me/app/data to /tmp/app/data. "
        "WUDup reads ~ and ${HOME} as /tmp. If your home folder is /home/me, set "
        "HOST_HOME=/home/me in WUDup's .env file and recreate WUDup. "
        "If you edited this app's Compose file or .env, run `docker compose up -d web` "
        "on the host. Then retry."
    )


def test_wrong_host_home_is_reported() -> None:
    message = _message(
        {"volumes": [_bind("/root/data")]},
        _container(("bind", "/home/me/data", "/data")),
        environ={"HOME": "/tmp", "HOST_HOME": "/root"},
    )

    assert "WUDup reads ~ and ${HOME} as /root." in message
    assert "set HOST_HOME=/home/me" in message


@pytest.mark.parametrize(
    ("old", "new", "environ"),
    [
        ("/srv/one", "/srv/two", _WUDUP_ENV),
        ("/srv/one", "/tmp/two", _WUDUP_ENV),
        # A path that merely starts with the same letters is not under HOME.
        ("/home/me/data", "/tmpfiles/data", _WUDUP_ENV),
    ],
)
def test_other_moves_explain_how_to_accept_or_fix_them(
    old: str, new: str, environ: dict[str, str]
) -> None:
    message = _message(
        {"volumes": [_bind(new)]}, _container(("bind", old, "/data")), environ=environ
    )

    assert "HOST_HOME" not in message
    assert "run `docker compose up -d web` on the host" in message


def test_app_an_earlier_update_moved_is_not_sent_back_without_a_warning() -> None:
    message = _message(
        {"volumes": [_bind("/home/me/data")]},
        _container(("bind", "/tmp/data", "/data")),
        environ={"HOME": "/tmp", "HOST_HOME": "/home/me"},
    )

    assert "HOST_HOME" not in message
    assert (
        "An earlier update may have moved this app to WUDup's own home folder, so /tmp/data on "
        "the host may hold newer data than /home/me/data. Keep what you need before you "
        "recreate it."
    ) in message


def test_blanked_settings_are_named_without_their_values() -> None:
    message = _message(
        {"environment": {"B": None, "A": "", "C": "new"}},
        _container(env=["A=example-secret", "B=example-secret", "C=old"]),
    )

    assert "web: A and B would become blank." in message
    assert "example-secret" not in message


def _command_error(*_args: object, **_kwargs: object) -> None:
    raise CommandError(CommandResult(("docker",), None, 1))


def _answer(value: object):
    return lambda *_args, **_kwargs: value


_VALID_CONFIG = _answer(SimpleNamespace(stdout='{"services": {"web": {}}}'))


@pytest.mark.parametrize(
    ("config_json", "ps", "settings"),
    [
        (_command_error, _answer([]), _answer({})),
        (_answer(SimpleNamespace(stdout="not json")), _answer([]), _answer({})),
        (_answer(SimpleNamespace(stdout='{"services": {}}')), _answer([]), _answer({})),
        (_answer(SimpleNamespace(stdout='{"services": []}')), _answer([]), _answer({})),
        (_VALID_CONFIG, _command_error, _answer({})),
        (_VALID_CONFIG, _answer(["cid"]), _command_error),
        (_VALID_CONFIG, _answer(["cid"]), _answer({"Service": "web", "Mounts": "?"})),
        (_VALID_CONFIG, _answer(["cid"]), _answer({"Service": "web", "Binds": [1]})),
    ],
)
def test_failed_lookups_block(config_json, ps, settings) -> None:
    block = recreate_settings_block(
        SimpleNamespace(container_settings=settings),
        SimpleNamespace(config_json=config_json, ps_quiet_checked=ps),
        _STACK,
        ("web",),
        _WUDUP_ENV,
    )

    assert block is not None
    assert block.services == ("web",)
    assert "could not check whether recreating web" in block.message


@pytest.mark.parametrize(
    ("with_dependencies", "expected"),
    [(False, ("vpn",)), (True, ("vpn", "db", "volume"))],
)
def test_only_services_compose_recreates_are_compared(
    with_dependencies: bool, expected: tuple[str, ...]
) -> None:
    # Compose lists links, volumes_from, and shared networks under depends_on too.
    needs = {"condition": "service_started"}
    rendered = json.dumps({"services": {
        "vpn": {"depends_on": {"db": needs, "optional": needs}},
        "db": {"depends_on": {"volume": needs}},
        "volume": {"depends_on": {"vpn": needs}},
        "unrelated": {"depends_on": {"vpn": needs}},
    }})
    looked_up: list[object] = []

    block = recreate_settings_block(
        SimpleNamespace(),
        SimpleNamespace(
            config_json=_answer(SimpleNamespace(stdout=rendered)),
            ps_quiet_checked=lambda _dir, _file, services, **_kwargs: (
                looked_up.append(tuple(services)) or []
            ),
        ),
        _STACK,
        ("vpn",),
        _WUDUP_ENV,
        with_dependencies=with_dependencies,
    )

    assert block is None
    assert looked_up == [expected]


def test_compose_output_is_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    # Compose quotes what it cannot parse in a .env or Compose file.
    def fail(*_args: object, **_kwargs: object) -> None:
        raise CommandError(CommandResult(
            ("docker", "compose", "config"), None, 15,
            stderr="failed to read .env: line 1\nexample-secret\n",
        ))

    block = recreate_settings_block(
        SimpleNamespace(), SimpleNamespace(config_json=fail), _STACK, ("web",), _WUDUP_ENV
    )

    assert block is not None
    assert "example-secret" not in block.message + caplog.text
    assert "exit code 15: docker compose config" in caplog.text
