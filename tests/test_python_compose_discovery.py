"""Tests for Compose stack discovery rendering several stacks at once."""

from __future__ import annotations

import json
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from types import SimpleNamespace

import pytest

from wudup.command import CommandError, CommandResult
from wudup.compose import ComposeCli, ComposeDiscoveryError, ComposeStack


def _discover_off_main_thread(
    compose: ComposeCli,
    base: Path,
    **options: object,
) -> tuple[ComposeStack, ...]:
    """Discover as a WebUI request does; only then do renders overlap."""

    with ThreadPoolExecutor(max_workers=1) as executor:
        return executor.submit(compose.discover_stacks, base, **options).result()  # type: ignore[arg-type]


def _command_error(name: str) -> CommandError:
    return CommandError(
        CommandResult(
            args=("docker", "compose", "config"),
            cwd=None,
            returncode=1,
            stderr=f"compose config failed for {name}",
        )
    )


class _ScriptedCompose(ComposeCli):
    """Renders stacks from a table; later stacks answer first."""

    def __init__(self, unreadable: set[str]) -> None:
        super().__init__()
        self.unreadable = unreadable

    def config_json(self, directory, file, *, project_directory=None):  # type: ignore[no-untyped-def]
        name = Path(directory).name
        # Reverse the finishing order so input order is not kept by accident.
        time.sleep(0.05 if name == "a" else 0.0)
        if name in self.unreadable:
            raise _command_error(name)
        return SimpleNamespace(
            stdout=json.dumps(
                {"name": name, "services": {"app": {"image": f"repo/{name}:1"}}}
            )
        )

    def config_images(self, directory, file, service=None, *, project_directory=None):  # type: ignore[no-untyped-def]
        raise _command_error(Path(directory).name)


def _stack_base(tmp_path: Path) -> Path:
    for name in ("a", "b", "c", "d"):
        (tmp_path / name).mkdir()
        (tmp_path / name / "docker-compose.yml").write_text(
            "services: {}\n", encoding="utf-8"
        )
    return tmp_path


def test_discovery_numbers_stacks_in_order_and_skips_an_unreadable_one(
    tmp_path: Path,
) -> None:
    compose = _ScriptedCompose(unreadable={"b"})

    stacks = _discover_off_main_thread(compose, _stack_base(tmp_path))

    assert [(stack.index, stack.name, stack.images) for stack in stacks] == [
        (1, "a", ("repo/a:1",)),
        (2, "c", ("repo/c:1",)),
        (3, "d", ("repo/d:1",)),
    ]


def test_discovery_still_fails_for_an_unreadable_required_stack(
    tmp_path: Path,
) -> None:
    compose = _ScriptedCompose(unreadable={"c"})
    base = _stack_base(tmp_path)

    with pytest.raises(ComposeDiscoveryError) as failure:
        _discover_off_main_thread(compose, base, required_stack_names={"c"})

    # A folder can hold several Compose files, so the command names the bad one.
    [compose_file] = (base / "c").iterdir()
    assert str(failure.value) == (
        "Could not read the Compose stack c. Run "
        f"docker compose -f {compose_file.name} config in its folder to see why."
    )
