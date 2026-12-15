"""Docker Compose subprocess layer for the Python updater."""

from __future__ import annotations

import json
import logging
import os
import re
import shlex
import time
from collections.abc import Callable, Collection, Iterable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

from ruamel.yaml import YAML
from ruamel.yaml.error import YAMLError

from .command import CommandError, CommandResult, CommandRunner, display_command
from .config import DEFAULT_COMPOSE_IGNORE_PATHS, format_compose_ignore_paths
from .parallel_reads import COMPOSE_RENDER_WORKERS, map_in_order
from .platforms import ImagePlatform, parse_platform

COMPOSE_FILENAMES = frozenset(
    {
        "docker-compose.yml",
        "docker-compose.yaml",
        "compose.yml",
        "compose.yaml",
    }
)
_WAIT_FLAG_RE = re.compile(r"(^|\s)--wait([=,\s]|$)")
LOGGER = logging.getLogger(__name__)
_COMPOSE_CONFIG_JSON_OBJECT_ERROR = "Compose config JSON is not an object."
_COMPOSE_CONFIG_SERVICES_OBJECT_ERROR = "Compose config JSON has no services object."
COMPOSE_RUNTIME_FORMAT = (
    '{{.Label "com.docker.compose.project.working_dir"}}\t'
    '{{.Label "com.docker.compose.project.config_files"}}\t'
    '{{.Label "com.docker.compose.project"}}\t'
    '{{.Label "com.docker.compose.service"}}\t'
    '{{.Label "com.docker.compose.oneoff"}}'
)
COMPOSE_RUNTIME_STATE_FORMAT = f"{COMPOSE_RUNTIME_FORMAT}\t{{{{.State}}}}"
# GHCR throttles busy namespaces (LinuxServer images) in bursts lasting
# seconds, so a short wait usually lets the same pull succeed.
PULL_RATE_LIMIT_RETRY_DELAYS_SECONDS = (15.0, 30.0)
_REGISTRY_RATE_LIMIT_RE = re.compile(r"toomanyrequests", re.IGNORECASE)
# Docker Hub's quota resets over hours; waiting seconds cannot help.
_REGISTRY_PULL_QUOTA_RE = re.compile(r"pull rate limit", re.IGNORECASE)

ComposeRuntimeServiceKey = tuple[frozenset[Path], str, str]
ComposeRuntimeServiceState = tuple[ComposeRuntimeServiceKey, str]


@dataclass(frozen=True)
class ServiceImage:
    service: str
    image: str
    network_mode: str = ""
    labels: tuple[tuple[str, str], ...] = ()
    platform: ImagePlatform | None = None


@dataclass(frozen=True)
class ComposeBindMount:
    service: str
    source: str
    target: str = ""


@dataclass(frozen=True)
class ComposeRuntimePortIssue:
    service: str
    field: str
    value: str
    reason: str


@dataclass(frozen=True)
class ComposeStack:
    index: int
    directory: Path
    file: str
    name: str
    images: tuple[str, ...]
    service_images: tuple[ServiceImage, ...]
    project_directory: Path | None = None
    project_name: str = ""
    service_names: tuple[str, ...] = ()
    inspection_complete: bool = True


def compose_runtime_service_keys(
    rows: Iterable[str],
) -> set[ComposeRuntimeServiceKey]:
    keys: set[ComposeRuntimeServiceKey] = set()
    for row in rows:
        key = _compose_runtime_service_key_from_fields(row.split("\t", 4))
        if key is not None:
            keys.add(key)
    return keys


def compose_runtime_service_states(
    rows: Iterable[str],
) -> tuple[ComposeRuntimeServiceState, ...]:
    states: list[ComposeRuntimeServiceState] = []
    for row in rows:
        fields = row.split("\t", 5)
        if len(fields) != 6:
            continue
        key = _compose_runtime_service_key_from_fields(fields[:5])
        state = fields[5].strip().casefold()
        if key is not None and state:
            states.append((key, state))
    return tuple(states)


def compose_runtime_service_key(
    project_directory: str | Path,
    compose_file: str,
    project_name: str,
    service: str,
) -> ComposeRuntimeServiceKey:
    return (
        frozenset(
            {
                _normalized_compose_runtime_path(
                    Path(project_directory) / compose_file
                )
            }
        ),
        project_name,
        service,
    )


def compose_runtime_service_key_matches(
    expected: ComposeRuntimeServiceKey,
    actual: ComposeRuntimeServiceKey,
) -> bool:
    expected_paths, expected_project, expected_service = expected
    runtime_paths, runtime_project, runtime_service = actual
    return (
        expected_paths.issubset(runtime_paths)
        and expected_project == runtime_project
        and expected_service == runtime_service
    )


def compose_runtime_extra_config_files(
    project_directory: str | Path,
    compose_file: str,
    project_name: str,
    runtime_keys: Iterable[ComposeRuntimeServiceKey],
    known_file_sets: Iterable[frozenset[Path]] = (),
) -> tuple[Path, ...]:
    """Return Compose files the project was started with besides ``compose_file``.

    WUDup runs Compose with only the discovered file, so recreating a project
    started with override or extra ``-f`` files would drop their settings and
    let ``--remove-orphans`` delete the services they define. A project whose
    containers all came from other files (for example ``compose.prod.yml``, or
    the same file reached through another path) would also be treated as
    stopped and recreated from the wrong file. Containers from a different
    file set are tolerated only while some container still runs from exactly
    the discovered file and the file set belongs to another discovered stack
    (``known_file_sets``, see ``compose_project_file_sets``); any other file
    set, such as leftovers from a file no longer in use, is reported.
    """
    started_from_discovered_file, superset_extra, other_file_sets = (
        _compose_runtime_file_sets(
            project_directory, compose_file, project_name, runtime_keys
        )
    )
    known = tuple(known_file_sets)
    for paths in other_file_sets:
        if not started_from_discovered_file or not any(
            known_paths <= paths for known_paths in known
        ):
            superset_extra |= paths
    return tuple(sorted(superset_extra))


def compose_project_file_sets(
    stacks: Iterable[ComposeStack],
    project_name: str,
) -> tuple[frozenset[Path], ...]:
    """Return the Compose file sets of discovered stacks named ``project_name``."""
    return tuple(
        compose_runtime_service_key(
            stack.project_directory or stack.directory,
            stack.file,
            stack.project_name,
            "",
        )[0]
        for stack in stacks
        if stack.project_name == project_name
    )


def compose_runtime_project_shared(
    project_directory: str | Path,
    compose_file: str,
    project_name: str,
    runtime_keys: Iterable[ComposeRuntimeServiceKey],
) -> bool:
    """Return whether another Compose file set runs under the same project name.

    ``--remove-orphans`` would delete that file set's containers, so callers
    recreate such a project without it.
    """
    _started, _superset_extra, other_file_sets = _compose_runtime_file_sets(
        project_directory, compose_file, project_name, runtime_keys
    )
    return bool(other_file_sets)


def _compose_runtime_file_sets(
    project_directory: str | Path,
    compose_file: str,
    project_name: str,
    runtime_keys: Iterable[ComposeRuntimeServiceKey],
) -> tuple[bool, set[Path], set[frozenset[Path]]]:
    expected_paths, _project, _service = compose_runtime_service_key(
        project_directory, compose_file, project_name, ""
    )
    superset_extra: set[Path] = set()
    other_file_sets: set[frozenset[Path]] = set()
    started_from_discovered_file = False
    for runtime_paths, runtime_project, _runtime_service in runtime_keys:
        if runtime_project != project_name:
            continue
        if runtime_paths == expected_paths:
            started_from_discovered_file = True
        elif expected_paths < runtime_paths:
            superset_extra.update(runtime_paths - expected_paths)
        else:
            other_file_sets.add(runtime_paths)
    return started_from_discovered_file, superset_extra, other_file_sets


def compose_override_files_message(
    compose_file: str,
    extra_files: Sequence[Path],
) -> str:
    files = ", ".join(str(path) for path in extra_files)
    compose_name = Path(compose_file).name
    message = (
        "This Compose project has containers that were started with Compose "
        f"file(s) WUDup does not load: {files}. Recreating it from "
        f"{compose_file} alone would drop their settings and could remove the "
        "containers they define."
    )
    if any(path.name != compose_name for path in extra_files):
        message += (
            f" If those are override or extra files, merge their settings into "
            f"{compose_file} and recreate the stack from that file. If they are "
            "left over from a Compose file you no longer use, remove those "
            "containers."
        )
    if any(path.name == compose_name for path in extra_files):
        message += (
            f" A {compose_name} at another path usually means another stack uses "
            "the same Compose project name, or this stack was started through a "
            "different path (for example a symlinked or moved DOCKER_BASE, or "
            "a wrong HOST_DOCKER_BASE). Give each stack a unique project name, "
            "or fix the path setting and recreate the stack once by hand."
        )
    return message + " Otherwise update this stack manually."


def _compose_runtime_service_key_from_fields(
    fields: Sequence[str],
) -> ComposeRuntimeServiceKey | None:
    if len(fields) != 5:
        return None
    working_dir, config_files, project, service, oneoff = fields
    if oneoff.strip().casefold() == "true":
        return None
    service = service.strip()
    config_paths = _compose_runtime_config_paths(working_dir, config_files)
    if not service or config_paths is None:
        return None
    return config_paths, project.strip(), service


def _compose_runtime_config_paths(
    working_dir: str,
    config_files: str,
) -> frozenset[Path] | None:
    paths: set[Path] = set()
    for value in config_files.split(","):
        value = value.strip()
        if not value:
            continue
        path = Path(value)
        if not path.is_absolute():
            if not working_dir:
                return None
            path = Path(working_dir) / path
        paths.add(_normalized_compose_runtime_path(path))
    return frozenset(paths) if paths else None


def _normalized_compose_runtime_path(path: Path) -> Path:
    return Path(os.path.normpath(path))


class ComposeCli:
    """Thin Compose command wrapper matching the shell updater's call shapes."""

    def __init__(
        self,
        *,
        runner: CommandRunner | None = None,
        docker_executable: str = "docker",
        pull_rate_limit_retry_delays: Sequence[float] = PULL_RATE_LIMIT_RETRY_DELAYS_SECONDS,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.runner = runner or CommandRunner()
        self.docker_executable = docker_executable
        self.pull_rate_limit_retry_delays = tuple(pull_rate_limit_retry_delays)
        self._sleep = sleep

    def config_images(
        self,
        directory: str | Path,
        file: str,
        service: str | None = None,
        *,
        project_directory: str | Path | None = None,
    ) -> list[str]:
        args = self._compose_args(
            file,
            "config",
            "--images",
            project_directory=project_directory,
        )
        if service:
            args.append(service)
        return _sorted_unique_nonblank(
            self.runner.capture_lines(args, cwd=directory, check=True)
        )

    def config_services(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> list[str]:
        """Return the stack's services in a stable dependency order.

        ``config --services`` lists dependencies first but orders independent
        services differently from run to run, which made plans for the same
        stack differ. Keep Compose's service set and rebuild the order with a
        name tie-break; fall back to Compose's own order when the dependency
        graph cannot be read.
        """

        services = self._config_service_names(
            directory,
            file,
            project_directory=project_directory,
        )
        if len(services) < 2:
            return services
        try:
            result = self.config_json(
                directory,
                file,
                project_directory=project_directory,
            )
            return _dependency_ordered_services(services, result.stdout)
        except (CommandError, ValueError) as exc:
            LOGGER.warning(
                "Could not read Compose service dependencies for %s, so WUDup is "
                "using Compose's own service order. That order can change between "
                "runs and make a reviewed plan look stale. Check that "
                "`docker compose config --format json` works for this stack. "
                "Details: %s",
                Path(directory) / file,
                exc,
            )
            return services

    def _config_service_names(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> list[str]:
        return _nonblank_lines(
            self.runner.capture_lines(
                self._compose_args(
                    file,
                    "config",
                    "--services",
                    project_directory=project_directory,
                ),
                cwd=directory,
                check=True,
            )
        )

    def service_image_pairs(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> tuple[ServiceImage, ...]:
        result = self.config_json(
            directory,
            file,
            project_directory=project_directory,
        )
        return _service_image_pairs_from_config_json(result.stdout)

    def try_service_image_pairs(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> tuple[ServiceImage, ...]:
        try:
            return self.service_image_pairs(
                directory,
                file,
                project_directory=project_directory,
            )
        except (CommandError, ValueError):
            return ()

    def service_bind_mounts(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> tuple[ComposeBindMount, ...]:
        result = self.config_json(
            directory,
            file,
            project_directory=project_directory,
        )
        return _service_bind_mounts_from_config_json(result.stdout)

    def try_service_bind_mounts(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> tuple[ComposeBindMount, ...]:
        try:
            return self.service_bind_mounts(
                directory,
                file,
                project_directory=project_directory,
            )
        except (CommandError, ValueError):
            return ()

    def service_runtime_port_issues(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> tuple[ComposeRuntimePortIssue, ...]:
        result = self.config_json(
            directory,
            file,
            project_directory=project_directory,
        )
        return _service_runtime_port_issues_from_config_json(result.stdout)

    def try_service_runtime_port_issues(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> tuple[ComposeRuntimePortIssue, ...]:
        try:
            return self.service_runtime_port_issues(
                directory,
                file,
                project_directory=project_directory,
            )
        except (CommandError, ValueError):
            return ()

    def config_json(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> CommandResult:
        return self.runner.capture(
            self._compose_args(
                file,
                "config",
                "--format",
                "json",
                project_directory=project_directory,
            ),
            cwd=directory,
            check=True,
        )

    def try_config_project_name(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> str:
        try:
            result = self.config_json(
                directory,
                file,
                project_directory=project_directory,
            )
            return _project_name_from_config_json(result.stdout)
        except (CommandError, ValueError):
            return ""

    def discover_stacks(
        self,
        docker_base: str | Path,
        *,
        project_base: str | Path | None = None,
        ignore_paths: Sequence[str | Path] | None = None,
        required_stack_names: Collection[str] = (),
    ) -> tuple[ComposeStack, ...]:
        docker_base_path = Path(docker_base)
        project_base_path = Path(project_base) if project_base is not None else None
        normalized_ignore_paths = normalize_compose_ignore_paths(ignore_paths)
        required_names = set(required_stack_names)
        compose_files = _compose_files_under(
            docker_base_path,
            ignore_paths=normalized_ignore_paths,
        )
        # Renders only read, so run a few at once; stack order stays the same.
        inspected = map_in_order(
            lambda compose_file: self._inspect_stack(
                compose_file,
                docker_base_path,
                project_base_path,
                required=compose_file.parent.name in required_names,
            ),
            compose_files,
            max_workers=COMPOSE_RENDER_WORKERS,
        )
        stacks: list[ComposeStack] = []
        for stack in inspected:
            if stack is not None:
                stacks.append(replace(stack, index=len(stacks) + 1))
        if not stacks:
            raise ComposeDiscoveryError(
                compose_discovery_message(
                    docker_base_path,
                    ignore_paths=normalized_ignore_paths,
                )
            )
        return tuple(stacks)

    def _inspect_stack(
        self,
        compose_file: Path,
        docker_base_path: Path,
        project_base_path: Path | None,
        *,
        required: bool,
    ) -> ComposeStack | None:
        """Read one Compose file; ``None`` when its images cannot be listed."""

        directory = compose_file.parent
        file_name = compose_file.name
        project_directory = _validated_project_directory_for_stack(
            directory,
            file_name,
            docker_base_path,
            project_base_path,
        )
        project_name = ""
        inspection_complete = True
        try:
            config = self.config_json(
                directory,
                file_name,
                project_directory=project_directory,
            )
            service_images = _service_image_pairs_from_config_json(config.stdout)
            service_names = tuple(sorted(
                service for service in _services_from_config_json(config.stdout)
                if isinstance(service, str)
            ))
            project_name = _project_name_from_config_json(config.stdout)
            images = tuple(sorted({item.image for item in service_images}))
        except (CommandError, ValueError) as exc:
            inspection_complete = False
            if required:
                raise ComposeDiscoveryError(
                    f"Could not read the Compose stack {directory.name}. Run "
                    f"docker compose -f {file_name} config in its folder to see why."
                ) from exc
            try:
                images = tuple(
                    self.config_images(
                        directory,
                        file_name,
                        project_directory=project_directory,
                    )
                )
            except CommandError:
                return None
            service_images = ()
            try:
                service_names = tuple(sorted(set(self._config_service_names(
                    directory, file_name, project_directory=project_directory,
                ))))
            except CommandError:
                service_names = _service_names_from_compose_yaml(compose_file)
        return ComposeStack(
            index=0,
            directory=directory,
            file=file_name,
            name=directory.name,
            images=images,
            service_images=service_images,
            project_directory=project_directory,
            project_name=project_name,
            service_names=service_names,
            inspection_complete=inspection_complete,
        )

    def pull(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        project_directory: str | Path | None = None,
        on_rate_limit_retry: Callable[[str], None] | None = None,
    ) -> CommandResult:
        """Pull images, retrying briefly when the registry rate-limits the pull.

        Pulling is safe to repeat. Only short registry throttling is retried;
        Docker Hub's hourly pull quota and every other failure raise at once.
        """
        delays = tuple(self.pull_rate_limit_retry_delays)
        for attempt in range(len(delays) + 1):
            try:
                return self.run_with_services(
                    directory,
                    file,
                    services,
                    "pull",
                    project_directory=project_directory,
                )
            except CommandError as exc:
                if attempt >= len(delays) or not is_short_registry_rate_limit(exc.result):
                    raise
                delay = delays[attempt]
                message = (
                    "The image registry is rate-limiting pulls (too many requests). "
                    f"Waiting {delay:g}s before pull retry {attempt + 1} of {len(delays)}."
                )
                if on_rate_limit_retry is not None:
                    on_rate_limit_retry(message)
                else:
                    LOGGER.warning("%s: %s", Path(directory) / file, message)
                self._sleep(delay)
        raise AssertionError("unreachable")  # pragma: no cover

    def stop(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        project_directory: str | Path | None = None,
    ) -> CommandResult:
        return self.run_with_services(
            directory,
            file,
            services,
            "stop",
            project_directory=project_directory,
        )

    def start(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        project_directory: str | Path | None = None,
    ) -> CommandResult:
        return self.run_with_services(
            directory,
            file,
            services,
            "start",
            project_directory=project_directory,
        )

    def pause(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        project_directory: str | Path | None = None,
    ) -> CommandResult:
        return self.run_with_services(
            directory,
            file,
            services,
            "pause",
            project_directory=project_directory,
        )

    def unpause(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        project_directory: str | Path | None = None,
    ) -> CommandResult:
        return self.run_with_services(
            directory,
            file,
            services,
            "unpause",
            project_directory=project_directory,
        )

    def up(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        wait: bool = False,
        wait_timeout: int | None = None,
        force_recreate: bool = False,
        no_deps: bool = True,
        no_start: bool = False,
        remove_orphans: bool = True,
        project_directory: str | Path | None = None,
    ) -> CommandResult:
        # Pulling and verification happen before recreation. Do not let Compose
        # replace that local image via pull_policy (including latest) or a build.
        # Missing images/unsupported flags must fail, never retry without guards.
        # Compose reads COMPOSE_REMOVE_ORPHANS whenever the flag is absent, so
        # keeping orphans must be explicit.
        args = ["up", "-d", "--remove-orphans" if remove_orphans else "--remove-orphans=false"]
        args.extend(["--pull", "never", "--no-build"])
        if force_recreate:
            args.append("--force-recreate")
        if services and no_deps:
            args.append("--no-deps")
        if no_start:
            args.append("--no-start")
        if wait:
            args.append("--wait")
            if wait_timeout is not None:
                args.extend(["--wait-timeout", str(wait_timeout)])
        return self.run_with_services(
            directory,
            file,
            services,
            *args,
            project_directory=project_directory,
        )

    def ps_quiet(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        project_directory: str | Path | None = None,
    ) -> list[str]:
        try:
            return self.ps_quiet_checked(
                directory,
                file,
                services,
                project_directory=project_directory,
            )
        except CommandError:
            return []

    def ps_quiet_checked(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None = None,
        *,
        project_directory: str | Path | None = None,
        all_containers: bool = False,
    ) -> list[str]:
        return _nonblank_lines(
            self.runner.capture_lines(
                self._compose_args(
                    file,
                    "ps",
                    *(("-a",) if all_containers else ()),
                    "-q",
                    *_service_args(services),
                    project_directory=project_directory,
                ),
                cwd=directory,
                check=True,
            )
        )

    def up_wait_supported(
        self,
        directory: str | Path,
        file: str,
        *,
        project_directory: str | Path | None = None,
    ) -> bool:
        result = self.runner.capture(
            self._compose_args(
                file,
                "up",
                "--help",
                project_directory=project_directory,
            ),
            cwd=directory,
            check=False,
        )
        if not result.ok:
            return False
        return (
            bool(_WAIT_FLAG_RE.search(result.stdout))
            and "--wait-timeout" in result.stdout
        )

    def run_with_services(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None,
        *compose_args: str,
        project_directory: str | Path | None = None,
    ) -> CommandResult:
        return self.runner.run_in_pty(
            self._compose_args(
                file,
                *compose_args,
                *_service_args(services),
                project_directory=project_directory,
            ),
            cwd=directory,
            check=True,
        )

    def display_command(
        self,
        directory: str | Path,
        file: str,
        services: Sequence[str] | None,
        *compose_args: str,
        project_directory: str | Path | None = None,
    ) -> str:
        """Return the shell command an operator can run to repeat a Compose call."""
        args = self._compose_args(
            file,
            *compose_args,
            *_service_args(services),
            project_directory=project_directory,
        )
        return f"cd {shlex.quote(str(directory))} && {display_command(args)}"

    def _compose_args(
        self,
        file: str,
        *args: str,
        project_directory: str | Path | None = None,
    ) -> list[str]:
        command = [self.docker_executable, "compose"]
        if project_directory is not None:
            command.extend(["--project-directory", str(project_directory)])
        command.extend(["-f", file, *args])
        return command


class ComposeDiscoveryError(RuntimeError):
    """Raised when no usable compose stacks are found."""


def normalize_compose_ignore_paths(
    ignore_paths: Sequence[str | Path] | None = None,
) -> tuple[Path, ...]:
    if ignore_paths is None:
        return DEFAULT_COMPOSE_IGNORE_PATHS

    normalized: list[Path] = []
    seen: set[tuple[str, ...]] = set()
    for ignore_path in ignore_paths:
        path = Path(ignore_path)
        parts = path.parts
        if (
            path.is_absolute()
            or not parts
            or any(part in {"", ".", ".."} for part in parts)
        ):
            raise ValueError("compose ignore paths must be relative paths")
        if parts not in seen:
            seen.add(parts)
            normalized.append(path)
    return tuple(normalized)


def compose_discovery_message(
    docker_base: str | Path,
    *,
    ignore_paths: Sequence[str | Path] | None = None,
) -> str:
    normalized_ignore_paths = normalize_compose_ignore_paths(ignore_paths)
    message = f"No compose stacks found under {Path(docker_base)}."
    if normalized_ignore_paths:
        message = (
            f"{message} Ignored paths: "
            f"{format_compose_ignore_paths(normalized_ignore_paths)}."
        )
    return message


def _compose_files_under(
    docker_base: str | Path,
    *,
    ignore_paths: Sequence[str | Path] | None = None,
) -> list[Path]:
    base = Path(docker_base)
    normalized_ignore_paths = normalize_compose_ignore_paths(ignore_paths)
    ignore_path_parts = tuple(path.parts for path in normalized_ignore_paths)
    files: list[Path] = []
    pending = [base]
    while pending:
        directory = pending.pop()
        try:
            entries = list(directory.iterdir())
        except OSError:
            continue
        for path in entries:
            relative = path.relative_to(base)
            if path.is_symlink():
                continue
            if path.is_file() and path.name in COMPOSE_FILENAMES:
                files.append(path)
            if len(relative.parts) >= 3 or _ignored_compose_path(
                path,
                relative,
                ignore_path_parts,
            ):
                continue
            if path.is_dir():
                pending.append(path)
    return sorted(files)


def compose_files_under(
    docker_base: str | Path,
    *,
    ignore_paths: Sequence[str | Path] | None = None,
) -> tuple[Path, ...]:
    """Return compose files discovered with the updater's stack search rules."""

    return tuple(_compose_files_under(docker_base, ignore_paths=ignore_paths))


def _ignored_compose_path(
    path: Path,
    relative: Path,
    ignore_path_parts: tuple[tuple[str, ...], ...],
) -> bool:
    relative_parts = relative.parts
    for ignored_parts in ignore_path_parts:
        if len(ignored_parts) == 1 and path.name == ignored_parts[0]:
            return True
        if len(ignored_parts) > 1 and relative_parts[: len(ignored_parts)] == ignored_parts:
            return True
    return False


def is_short_registry_rate_limit(result: CommandResult) -> bool:
    """Return whether a failed pull was briefly throttled by the registry."""
    output = f"{result.stdout}\n{result.stderr}"
    return bool(_REGISTRY_RATE_LIMIT_RE.search(output)) and not _REGISTRY_PULL_QUOTA_RE.search(output)


def _service_args(services: Sequence[str] | None) -> tuple[str, ...]:
    if services is None:
        return ()
    return tuple(service for service in services if service)


def _project_directory_for_stack(
    directory: Path,
    docker_base: Path,
    project_base: Path | None,
) -> Path | None:
    if project_base is None:
        return None
    try:
        relative = directory.relative_to(docker_base)
    except ValueError as exc:
        raise ComposeDiscoveryError(
            f"Compose stack {directory} is not under DOCKER_BASE {docker_base}; "
            f"cannot map HOST_DOCKER_BASE {project_base}."
        ) from exc
    return project_base / relative


def _validated_project_directory_for_stack(
    directory: Path,
    file: str,
    docker_base: Path,
    project_base: Path | None,
) -> Path | None:
    project_directory = _project_directory_for_stack(
        directory,
        docker_base,
        project_base,
    )
    if project_directory is None:
        return None

    compose_path = project_directory / file
    if compose_path.is_file() and os.access(compose_path, os.R_OK):
        return project_directory

    raise ComposeDiscoveryError(
        f"HOST_DOCKER_BASE maps Compose stack {directory} to "
        f"{project_directory}, but {compose_path} is not a readable compose "
        "file. Mount the host Compose root into the helper at HOST_DOCKER_BASE "
        "(for example /srv/docker:/srv/docker), or set DOCKER_BASE to a "
        "same-absolute-path mount."
    )


def _nonblank_lines(lines: Iterable[str]) -> list[str]:
    return [line for line in lines if line]


def _dependency_ordered_services(services: Sequence[str], config_json: str) -> list[str]:
    """Order services dependencies-first, breaking ties by name.

    Raises ``ValueError`` for unreadable config or a dependency cycle so the
    caller keeps Compose's own order.
    """

    configs = _services_from_config_json(config_json)
    names = set(services)
    dependencies = {
        service: _service_dependencies(configs.get(service)) & (names - {service})
        for service in names
    }
    ordered: list[str] = []
    ready = sorted(service for service in names if not dependencies[service])
    while ready:
        service = ready.pop(0)
        ordered.append(service)
        for dependent in names:
            if service in dependencies[dependent]:
                dependencies[dependent].discard(service)
                if not dependencies[dependent]:
                    ready.append(dependent)
        ready.sort()
    if len(ordered) != len(names):
        raise ValueError("Compose service dependencies contain a cycle")
    return ordered


def _service_dependencies(config: object) -> set[str]:
    """Services this one must start after, as Compose orders them."""

    if not isinstance(config, dict):
        return set()
    dependencies: set[str] = set()
    depends_on = config.get("depends_on")
    if isinstance(depends_on, (dict, list)):
        dependencies.update(name for name in depends_on if isinstance(name, str))
    links = config.get("links")
    if isinstance(links, list):
        dependencies.update(
            link.split(":", 1)[0] for link in links if isinstance(link, str)
        )
    volumes_from = config.get("volumes_from")
    if isinstance(volumes_from, list):
        dependencies.update(
            source.split(":", 1)[0]
            for source in volumes_from
            if isinstance(source, str) and not source.startswith("container:")
        )
    for key in ("network_mode", "ipc", "pid"):
        value = config.get(key)
        if isinstance(value, str) and value.startswith("service:"):
            dependencies.add(value.removeprefix("service:"))
    return dependencies


def _sorted_unique_nonblank(lines: Iterable[str]) -> list[str]:
    return sorted(set(_nonblank_lines(lines)))


def _service_image_pairs_from_config_json(config_json: str) -> tuple[ServiceImage, ...]:
    services = _services_from_config_json(config_json)
    pairs: set[ServiceImage] = set()
    for service, config in services.items():
        if not isinstance(service, str) or not isinstance(config, dict):
            continue
        image = config.get("image")
        network_mode = config.get("network_mode")
        network_mode_text = network_mode if isinstance(network_mode, str) else ""
        if isinstance(image, str) and image:
            pairs.add(
                ServiceImage(
                    service=service,
                    image=image,
                    network_mode=network_mode_text,
                    labels=_service_labels(config.get("labels")),
                    platform=_service_platform(config.get("platform")),
                )
            )
    return tuple(sorted(pairs, key=lambda pair: (pair.service, pair.image)))


def _service_names_from_compose_yaml(compose_file: Path) -> tuple[str, ...]:
    try:
        parsed = YAML(typ="safe").load(compose_file.read_text(encoding="utf-8"))
    except (OSError, YAMLError):
        return ()
    services = parsed.get("services") if isinstance(parsed, dict) else None
    if not isinstance(services, dict):
        return ()
    return tuple(sorted(service for service in services if isinstance(service, str)))


def _project_name_from_config_json(config_json: str) -> str:
    parsed = json.loads(config_json)
    name = parsed.get("name") if isinstance(parsed, dict) else None
    return name.strip() if isinstance(name, str) else ""


def _service_platform(value: object) -> ImagePlatform | None:
    if not isinstance(value, str):
        return None
    return parse_platform(value)


def _service_labels(labels: object) -> tuple[tuple[str, str], ...]:
    values: dict[str, str] = {}
    if isinstance(labels, dict):
        for key, value in labels.items():
            if isinstance(key, str) and isinstance(value, str):
                values[key] = value
    elif isinstance(labels, list):
        for item in labels:
            if not isinstance(item, str):
                continue
            key, sep, value = item.partition("=")
            if key:
                values[key] = value if sep else ""
    return tuple(sorted(values.items()))


def _service_bind_mounts_from_config_json(config_json: str) -> tuple[ComposeBindMount, ...]:
    services = _services_from_config_json(config_json)
    mounts: set[ComposeBindMount] = set()
    for service, config in services.items():
        if not isinstance(service, str) or not isinstance(config, dict):
            continue
        volumes = config.get("volumes")
        if not isinstance(volumes, list):
            continue
        for volume in volumes:
            if not isinstance(volume, dict) or volume.get("type") != "bind":
                continue
            source = volume.get("source")
            target = volume.get("target")
            if isinstance(source, str) and source:
                mounts.add(
                    ComposeBindMount(
                        service=service,
                        source=source,
                        target=target if isinstance(target, str) else "",
                    )
                )
    return tuple(sorted(mounts, key=lambda item: (item.service, item.source, item.target)))


def _service_runtime_port_issues_from_config_json(
    config_json: str,
) -> tuple[ComposeRuntimePortIssue, ...]:
    services = _services_from_config_json(config_json)
    issues: list[ComposeRuntimePortIssue] = []
    for service, config in services.items():
        if not isinstance(service, str) or not isinstance(config, dict):
            continue
        expose = config.get("expose")
        if isinstance(expose, list):
            for item in expose:
                value = _display_runtime_port_value(item)
                reason = _runtime_expose_issue(item)
                if reason:
                    issues.append(
                        ComposeRuntimePortIssue(
                            service=service,
                            field="expose",
                            value=value,
                            reason=reason,
                        )
                    )
        ports = config.get("ports")
        if isinstance(ports, list):
            for item in ports:
                issues.extend(_runtime_port_issues(service, item))
    return tuple(issues)


def _services_from_config_json(config_json: str) -> dict[object, object]:
    parsed = json.loads(config_json)
    # ValueError is part of the existing Compose parsing contract.
    if not isinstance(parsed, dict):
        raise ValueError(_COMPOSE_CONFIG_JSON_OBJECT_ERROR)  # noqa: TRY004
    services = parsed.get("services")
    if not isinstance(services, dict):
        raise ValueError(_COMPOSE_CONFIG_SERVICES_OBJECT_ERROR)  # noqa: TRY004
    return services


def _runtime_expose_issue(value: object) -> str:
    if not isinstance(value, (str, int)):
        return "expected numeric port or port range with optional protocol"
    text = str(value).strip()
    if not text:
        return "expected numeric port or port range with optional protocol"
    return _port_range_issue(text)


def _runtime_port_issues(
    service: str,
    value: object,
) -> tuple[ComposeRuntimePortIssue, ...]:
    if not isinstance(value, dict):
        reason = "expected normalized Compose port mapping object"
        return (
            ComposeRuntimePortIssue(
                service=service,
                field="ports",
                value=_display_runtime_port_value(value),
                reason=reason,
            ),
        )

    issues: list[ComposeRuntimePortIssue] = []
    target = value.get("target")
    target_issue = _port_number_issue(target)
    if target_issue:
        issues.append(
            ComposeRuntimePortIssue(
                service=service,
                field="ports.target",
                value=_display_runtime_port_value(target),
                reason=target_issue,
            )
        )

    published = value.get("published")
    if published not in (None, ""):
        published_issue = _port_range_issue(str(published).strip())
        if published_issue:
            issues.append(
                ComposeRuntimePortIssue(
                    service=service,
                    field="ports.published",
                    value=_display_runtime_port_value(published),
                    reason=published_issue,
                )
            )
    return tuple(issues)


def _port_range_issue(value: str) -> str:
    port_text, sep, protocol = value.partition("/")
    if sep and protocol not in {"tcp", "udp", "sctp"}:
        return "expected protocol tcp, udp, or sctp"
    parts = port_text.split("-")
    if len(parts) > 2 or any(_port_number_issue(part) for part in parts):
        return "expected numeric port or port range from 1 to 65535"
    if len(parts) == 2 and int(parts[0]) > int(parts[1]):
        return "expected port range start to be less than or equal to end"
    return ""


def _port_number_issue(value: object) -> str:
    text = str(value).strip()
    if not text.isascii() or not text.isdigit():
        return "expected numeric port from 1 to 65535"
    port = int(text)
    if port < 1 or port > 65535:
        return "expected numeric port from 1 to 65535"
    return ""


def _display_runtime_port_value(value: object) -> str:
    if isinstance(value, str):
        return value
    return json.dumps(value, sort_keys=True)
