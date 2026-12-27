"""Guard that keeps a recreate from moving an app's data or blanking its settings.

WUDup runs Compose in its own environment, so ``~``, ``${HOME}`` and variables set
only in the operator's shell can resolve differently than when the operator started
the app. Compose would then recreate the app on another, usually empty, folder. The
guard compares each existing container with what Compose would create now, whatever
the cause. Plan review, the updater preflight, retags, and tracking repair share it.
"""

from __future__ import annotations

import json
import logging
import os
import posixpath
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from .command import CommandError, compose_home
from .compose import ComposeStack
from .compose_rewrite import compose_unescape_dollars

LOGGER = logging.getLogger(__name__)
RECREATE_SETTINGS_CHANGED = "recreate-settings-changed"


@dataclass(frozen=True)
class RecreateSettingsBlock:
    """Why recreating one stack's services is not safe."""

    services: tuple[str, ...]
    message: str


@dataclass(frozen=True)
class _MountMove:
    target: str
    old: str
    new: str
    # Set when the mount's path in the container changes too.
    old_target: str = ""

    def describe(self) -> str:
        if self.old_target:
            return (
                f"{self.old}:{self.old_target} would be replaced by "
                f"{self.new}:{self.target}"
            )
        return f"{self.target} would move from {self.old} to {self.new}"


@dataclass(frozen=True)
class _ServiceChange:
    service: str
    moves: tuple[_MountMove, ...]
    blanked: tuple[str, ...]

    def describe(self) -> str:
        changes = [move.describe() for move in self.moves]
        if self.blanked:
            changes.append(f"{_joined(self.blanked)} would become blank")
        return f"{self.service}: {'; '.join(changes)}"


def recreate_settings_block(
    docker: Any,
    compose: Any,
    stack: ComposeStack,
    services: Sequence[str] | None,
    environ: Mapping[str, str] | None,
    *,
    with_dependencies: bool = False,
) -> RecreateSettingsBlock | None:
    """Compare ``services`` (the whole stack when None) with their containers.

    Pass ``with_dependencies`` when ``up`` runs without ``--no-deps``, because
    Compose then also recreates dependencies that changed. Fails closed: a stack whose Compose file or containers cannot be read is
    blocked. Services without a container have nothing to compare.
    """

    try:
        changes = _service_changes(docker, compose, stack, services, with_dependencies)
    except (AttributeError, CommandError, TypeError, ValueError) as exc:
        # Compose's own error can quote secrets from a .env or Compose file, so
        # log only the command that failed.
        LOGGER.warning(
            "[%s] Could not compare the app's containers with its Compose file: %s",
            stack.name, exc,
        )
        names = tuple(services or ())
        return RecreateSettingsBlock(
            names,
            f"WUDup could not check whether recreating {_joined(names) or stack.name} "
            "would move its data or blank its settings, so the update was blocked. "
            "Check that `docker compose config` works for this stack and that WUDup "
            "can reach Docker, then retry.",
        )
    if not changes:
        return None
    return RecreateSettingsBlock(
        tuple(change.service for change in changes),
        " ".join((
            "This update would change the app's data folders or settings, so it was blocked.",
            *(f"{change.describe()}." for change in changes),
            *_fixes(changes, os.environ if environ is None else environ),
        )),
    )


def _service_changes(
    docker: Any,
    compose: Any,
    stack: ComposeStack,
    services: Sequence[str] | None,
    with_dependencies: bool,
) -> list[_ServiceChange]:
    config = _compose_config(compose, stack)
    configured = _mapping(config.get("services"))
    if not configured:
        raise ValueError("Compose config has no services")
    if services and with_dependencies:
        services = _with_dependencies(services, configured)
    container_ids = compose.ps_quiet_checked(
        stack.directory, stack.file, services,
        project_directory=stack.project_directory, all_containers=True,
    )
    moves: dict[str, set[_MountMove]] = {}
    blanked: dict[str, set[str]] = {}
    for container_id in container_ids:
        details = docker.container_settings(container_id)
        service = details.get("Service")
        if (
            not isinstance(service, str)
            or service not in configured
            or details.get("Oneoff") == "True"
        ):
            # Compose does not recreate removed services or `compose run` leftovers.
            continue
        wanted = _mapping(configured[service])
        moves.setdefault(service, set()).update(
            _mount_moves(details, _compose_mounts(config, wanted))
        )
        blanked.setdefault(service, set()).update(_blanked_names(details, wanted))
    return [
        _ServiceChange(
            service,
            tuple(sorted(moves[service], key=lambda move: (move.target, move.new))),
            tuple(sorted(blanked[service])),
        )
        for service in sorted(moves)
        if moves[service] or blanked[service]
    ]


def _compose_config(compose: Any, stack: ComposeStack) -> Mapping[str, Any]:
    return _mapping(json.loads(
        compose.config_json(
            stack.directory, stack.file, project_directory=stack.project_directory,
        ).stdout
    ))


def services_with_dependencies(
    compose: Any, stack: ComposeStack, services: Sequence[str]
) -> tuple[str, ...]:
    """Return ``services`` and what ``up`` without ``--no-deps`` can recreate."""
    return _with_dependencies(
        services, _mapping(_compose_config(compose, stack).get("services"))
    )


def _with_dependencies(
    services: Sequence[str],
    configured: Mapping[str, Any],
) -> tuple[str, ...]:
    """Return ``services`` and what Compose brings up with them.

    ``docker compose config`` also lists links, ``volumes_from``, and shared
    namespaces under ``depends_on``.
    """

    found = list(services)
    for service in found:
        dependencies = _mapping(_mapping(configured.get(service)).get("depends_on"))
        found.extend(
            name for name in dependencies if name in configured and name not in found
        )
    return tuple(found)


def _mount_moves(
    details: Mapping[str, Any],
    wanted: Mapping[str, str],
) -> Iterator[_MountMove]:
    current = _container_mounts(details)
    for target, source in wanted.items():
        sources = current.get(target)
        if sources and source not in sources:
            yield _MountMove(target, sources[0], source)

    # A variable on both sides of a mount changes its path in the container too,
    # so one host folder disappears and another appears.
    known = {source for sources in current.values() for source in sources}
    added = {
        target: source for target, source in wanted.items()
        if posixpath.isabs(source) and target not in current and source not in known
    }
    if not added:
        return
    kept = set(wanted.values())
    for old_target, old in _requested_mounts(details):
        if posixpath.isabs(old) and old_target not in wanted and old not in kept:
            target = max(added, key=lambda path: _common_suffix(added[path], old))
            yield _MountMove(target, old, added[target], old_target)


def _common_suffix(left: str, right: str) -> int:
    return len(os.path.commonprefix([left[::-1], right[::-1]]))


def _compose_mounts(config: Mapping[str, Any], service: Mapping[str, Any]) -> dict[str, str]:
    """Return the host path or volume Compose would mount at each container path.

    Anonymous volumes are left out: Compose keeps the previous container's volume.
    """

    mounts: dict[str, str] = {}
    volumes = _mapping(config.get("volumes"))
    for volume in _mappings(service.get("volumes")):
        source = volume.get("source")
        if volume.get("type") == "volume" and source:
            source = _mapping(volumes.get(source)).get("name") or source
        elif volume.get("type") != "bind":
            continue
        _add_mount(mounts, volume.get("target"), source)
    # Compose bind-mounts file-based secrets and configs.
    for key, base in (("secrets", "/run/secrets"), ("configs", "/")):
        definitions = _mapping(config.get(key))
        for item in _mappings(service.get(key)):
            name = str(item.get("source"))
            target = posixpath.join(base, str(item.get("target") or name))
            _add_mount(mounts, target, _mapping(definitions.get(name)).get("file"))
    return mounts


def _add_mount(mounts: dict[str, str], target: object, source: object) -> None:
    if isinstance(target, str) and target and isinstance(source, str) and source:
        # `docker compose config` writes a literal "$" as "$$".
        mounts[_path(compose_unescape_dollars(target))] = _path(
            compose_unescape_dollars(source)
        )


def _container_mounts(details: Mapping[str, Any]) -> dict[str, list[str]]:
    """Return the sources mounted at each container path, as Docker reports them.

    Docker Desktop can report a translated path for a bind mount, so the path the
    container was created with counts as the same source.
    """

    mounts: dict[str, list[str]] = {}
    for target, source in _requested_mounts(details):
        mounts.setdefault(target, []).append(source)
    for mount in _mappings(details.get("Mounts")):
        kind = mount.get("Type")
        if kind in {"bind", "volume"}:
            origin = mount.get("Source" if kind == "bind" else "Name")
            for target, source in _mount(mount.get("Destination"), origin):
                mounts.setdefault(target, []).append(source)
    return mounts


def _requested_mounts(details: Mapping[str, Any]) -> Iterator[tuple[str, str]]:
    """Yield the container path and source of each mount the container asked for."""

    for bind in details.get("Binds") or ():
        source, _sep, target = bind.rpartition(":")
        if not target.startswith("/"):
            # "source:target:options"
            source, _sep, target = source.rpartition(":")
        yield from _mount(target, source)
    for mount in _mappings(details.get("RequestedMounts")):
        yield from _mount(mount.get("Target"), mount.get("Source"))


def _mount(target: object, source: object) -> Iterator[tuple[str, str]]:
    if isinstance(target, str) and target and isinstance(source, str) and source:
        yield _path(target), _path(source)


def _blanked_names(details: Mapping[str, Any], service: Mapping[str, Any]) -> Iterator[str]:
    current = {
        name: value
        for name, _sep, value in (item.partition("=") for item in details.get("Env") or ())
    }
    for name, value in _mapping(service.get("environment")).items():
        # None is a variable passed through from an environment that lacks it.
        if value in (None, "") and current.get(name):
            yield name


def _fixes(changes: Sequence[_ServiceChange], environ: Mapping[str, str]) -> list[str]:
    home = _path(compose_home(environ))
    wudup_home = _path(environ.get("HOME") or home)
    homes: set[str] = set()
    fixes: list[str] = []
    other = False
    for change in changes:
        for move in change.moves:
            old_home = _old_home(move, home)
            if old_home and old_home == wudup_home:
                fixes.append(
                    "An earlier update may have moved this app to WUDup's own home folder, so "
                    f"{move.old} on the host may hold newer data than {move.new}. Keep "
                    "what you need before you recreate it."
                )
            elif old_home:
                homes.add(old_home)
            else:
                other = True
        other = other or bool(change.blanked)
    if len(homes) == 1:
        old_home = homes.pop()
        fixes.append(
            f"WUDup reads ~ and ${{HOME}} as {home}. If your home folder is {old_home}, "
            f"set HOST_HOME={old_home} in WUDup's .env file and recreate WUDup."
        )
    elif homes:
        other = True
    services = " ".join(change.service for change in changes)
    fixes.append(
        "If you edited this app's Compose file or .env, run "
        f"`docker compose up -d {services}` on the host."
    )
    if other:
        fixes.append(
            "Otherwise add the variables that only your shell sets to the app's .env file."
        )
    fixes.append("Then retry.")
    return fixes


def _old_home(move: _MountMove, home: str) -> str:
    """Return the home folder the container was started with, if that explains ``move``."""

    if not posixpath.isabs(move.old) or home == "/":
        return ""
    if move.new == home:
        return move.old
    if not move.new.startswith(f"{home}/"):
        return ""
    suffix = move.new[len(home):]
    return move.old[: -len(suffix)] if move.old.endswith(suffix) else ""


def _path(value: str) -> str:
    return posixpath.normpath(value)


def _joined(values: Sequence[str]) -> str:
    if len(values) < 2:
        return "".join(values)
    return f"{', '.join(values[:-1])} and {values[-1]}"


def _mapping(value: object) -> Mapping[str, Any]:
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise TypeError("expected a JSON object")
    return value


def _mappings(value: object) -> list[Mapping[str, Any]]:
    if value is None:
        return []
    if not isinstance(value, list):
        raise TypeError("expected a JSON list")
    return [_mapping(item) for item in value]
