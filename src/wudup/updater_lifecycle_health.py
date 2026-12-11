"""Container health and image-state helpers for updater lifecycle execution."""

from __future__ import annotations

import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass

from . import updater_logging
from .command import CommandError, CommandResult
from .compose import ComposeCli, ComposeStack
from .images import image_repo_ref
from .updater_lifecycle_state import _RunnerDelegatingMixin
from .updater_models import ImageState, Match, UpResult

CONTAINER_SUMMARY_FORMAT = "{{.Name}}|{{.State.Status}}|{{if .State.Health}}{{.State.Health.Status}}{{else}}none{{end}}|{{.RestartCount}}|{{.State.ExitCode}}"
HEALTH_LOG_FORMAT = "{{if .State.Health}}{{range .State.Health.Log}}{{println .Output}}{{end}}{{end}}"
# Names a failed whole-stack container lookup, where no service was selected.
ALL_SERVICES_LOOKUP = "(all services)"


@dataclass(frozen=True)
class _ContainerImageCheck:
    """Result of comparing service containers with the pulled images."""

    behind: dict[str, tuple[str, str]]
    """Service -> (Compose image, image ID the container still uses)."""
    unverified: tuple[str, ...]
    error: CommandError | None = None
    missing: tuple[str, ...] = ()
    """Selected services with no container, as a failed recreate can leave."""

    def failure_message(self) -> str:
        """Explain why the retry could not confirm the pulled image is in use."""
        parts: list[str] = []
        if self.unverified:
            parts.append(
                "Could not confirm which image service(s) "
                f"{' '.join(self.unverified)} are using."
            )
        if self.missing:
            parts.append(
                f"Service(s) {' '.join(self.missing)} have no container, which "
                "an earlier failed recreate can leave behind."
            )
        parts.append(
            "The update was not marked as applied and the WUD entry was kept."
        )
        if self.unverified:
            parts.append("Check that Docker is responding, then rerun the update.")
        if self.missing:
            parts.append(
                "Create the missing container(s) with docker compose up -d (or "
                "up --no-start for a service you keep stopped), then rerun the "
                "update."
            )
        return " ".join(parts)


class _LifecycleHealthMixin(_RunnerDelegatingMixin):
    def _remove_orphans(self, stack: ComposeStack) -> bool:
        return stack.index not in self.runner.stacks_keeping_orphans

    def _run_compose_up_no_start(
        self,
        stack: ComposeStack,
        services: Sequence[str],
        *,
        force_recreate: bool = False,
    ) -> UpResult:
        try:
            self.compose.up(
                stack.directory,
                stack.file,
                services,
                force_recreate=force_recreate,
                no_deps=True,
                no_start=True,
                remove_orphans=self._remove_orphans(stack),
                project_directory=stack.project_directory,
            )
        except CommandError as exc:
            self.log.error(
                f"[{stack.name}] Could not recreate stopped service(s) without "
                "starting them"
            )
            return UpResult(False, False, exc)

        return self._verify_services_stopped(stack, services)

    def _verify_services_stopped(
        self,
        stack: ComposeStack,
        services: Sequence[str],
    ) -> UpResult:
        try:
            running_cids = self.compose.ps_quiet_checked(
                stack.directory,
                stack.file,
                services,
                project_directory=stack.project_directory,
            )
        except CommandError as exc:
            self.log.error(
                f"[{stack.name}] Could not verify that recreated service(s) remained stopped"
            )
            self._restore_services_stopped(stack, services)
            return UpResult(False, False, exc)
        if running_cids:
            self.log.error(
                f"[{stack.name}] Recreated service(s) unexpectedly started: "
                f"{' '.join(services)}"
            )
            self._restore_services_stopped(stack, services)
            return UpResult(False, False)
        return UpResult(True, False)

    def _restore_services_stopped(
        self,
        stack: ComposeStack,
        services: Sequence[str],
    ) -> None:
        try:
            self.compose.stop(
                stack.directory,
                stack.file,
                services,
                project_directory=stack.project_directory,
            )
        except CommandError as exc:
            self.log.error(
                f"[{stack.name}] Could not restore unexpectedly started service(s) "
                f"to stopped: {' '.join(services)} ({exc})"
            )

    def _run_compose_up(
        self,
        stack: ComposeStack,
        services: Sequence[str] | None,
        *,
        force_recreate: bool = False,
        no_deps: bool = True,
    ) -> UpResult:
        if self.options.mode != "pause" and self.compose.up_wait_supported(
            stack.directory,
            stack.file,
            project_directory=stack.project_directory,
        ):
            self.log.info(
                f"[{stack.name}] docker compose up --wait is supported; using native wait"
            )
            try:
                self.compose.up(
                    stack.directory,
                    stack.file,
                    services,
                    wait=True,
                    wait_timeout=self.options.max_wait,
                    force_recreate=force_recreate,
                    no_deps=no_deps,
                    remove_orphans=self._remove_orphans(stack),
                    project_directory=stack.project_directory,
                )
                return UpResult(True, True)
            except CommandError as exc:
                self.log.error(f"[{stack.name}] docker compose up --wait failed")
                health_details = self._capture_health_details(stack, services)
                self._log_health_details(stack, services, health_details)
                return UpResult(False, True, exc, health_details)

        try:
            self.compose.up(
                stack.directory,
                stack.file,
                services,
                force_recreate=force_recreate,
                no_deps=no_deps,
                remove_orphans=self._remove_orphans(stack),
                project_directory=stack.project_directory,
            )
            return UpResult(True, False)
        except CommandError as exc:
            self.log.error(f"[{stack.name}] docker compose up failed")
            health_details = self._capture_health_details(stack, services)
            self._log_health_details(stack, services, health_details)
            return UpResult(False, False, exc, health_details)

    def _wait_for_health(
        self,
        stack: ComposeStack,
        services: Sequence[str] | None,
        matches: Sequence[Match] = (),
    ) -> bool:
        start = time.monotonic()
        self._progress(
            "health",
            "running",
            f"[{stack.name}] Waiting up to {self.options.max_wait}s for health.",
            stack=stack.name,
            services=services,
            matches=matches,
        )
        if self.options.max_wait > 0:
            time.sleep(2)

        while True:
            cids, missing, failed = running_service_containers(
                self.compose, stack, services
            )
            ok = health_gate_passed(cids, missing, failed, self._cid_summary)

            elapsed = int(time.monotonic() - start)
            if ok:
                self.log.plain("INFO", f"[{stack.name}] Health wait succeeded in {elapsed}s")
                self._progress(
                    "health",
                    "success",
                    f"[{stack.name}] Health wait succeeded in {elapsed}s.",
                    stack=stack.name,
                    services=services,
                    matches=matches,
                )
                return True
            if elapsed >= self.options.max_wait:
                self.log.error(f"[{stack.name}] Failed health gate after {elapsed}s")
                self._log_health_blockers(stack, cids, missing, failed)
                self._log_health_details(
                    stack,
                    services,
                    self._capture_health_details(
                        stack, services, report_missing_services=True
                    ),
                )
                self._progress(
                    "health",
                    "failure",
                    f"[{stack.name}] Failed health gate after {elapsed}s.",
                    stack=stack.name,
                    services=services,
                    matches=matches,
                )
                return False
            time.sleep(2)

    def _log_health_blockers(
        self,
        stack: ComposeStack,
        cids: Sequence[str],
        missing: Sequence[str],
        failed: Sequence[str],
    ) -> None:
        if not cids and not failed and not missing:
            self.log.plain(
                "ERROR",
                f"[{stack.name}] Health blocker: docker compose ps -q returned no containers",
            )
        if failed:
            self.log.error(
                f"[{stack.name}] Health blocker: could not list containers for "
                f"service(s): {', '.join(failed)} because `docker compose ps` "
                "failed. Check that the Compose file is valid and Docker is "
                "reachable.",
            )
        if missing:
            self.log.error(
                f"[{stack.name}] Health blocker: no running container for "
                f"service(s): {', '.join(missing)}. The container exited or "
                "never started; check `docker compose logs` for that service.",
            )

    def _capture_health_details(
        self,
        stack: ComposeStack,
        services: Sequence[str] | None,
        *,
        report_missing_services: bool = False,
    ) -> str:
        """Describe container health for a failure report.

        Only a health-gate failure passes ``report_missing_services``: the
        other failure paths may include services that are stopped on purpose.
        """
        missing: list[str] = []
        failed: list[str] = []
        if report_missing_services:
            cids, missing, failed = running_service_containers(
                self.compose, stack, services
            )
        else:
            cids = self.compose.ps_quiet(
                stack.directory,
                stack.file,
                services,
                project_directory=stack.project_directory,
            )
        if not cids and not missing and not failed:
            return "health: docker compose ps -q returned no containers\n"

        lines = [
            f"health: service={service} container lookup failed "
            "(docker compose ps returned an error)"
            for service in failed
        ]
        lines.extend(
            f"health: service={service} has no running container"
            for service in missing
        )
        for cid in cids:
            summary = self._cid_summary(cid)
            if not summary:
                lines.append(f"health: container={cid} inspect returned no state")
                continue
            name, status, health, restarts, exit_code = _split_summary(summary)
            lines.append(
                f"health: container={name.lstrip('/')} status={status} "
                f"health={health} restarts={restarts} exit_code={exit_code}"
            )
            for output in self.docker.try_inspect(cid, HEALTH_LOG_FORMAT):
                output = updater_logging.sanitize_stream(output)
                if output:
                    lines.append(f"health_output[{name.lstrip('/')}]: {output}")
        return "\n".join(lines) + "\n"

    def _log_health_details(
        self,
        stack: ComposeStack,
        services: Sequence[str] | None,
        health_details: str | None = None,
    ) -> None:
        details = health_details
        if details is None:
            details = self._capture_health_details(stack, services)
        for line in details.splitlines():
            self.log.plain("ERROR", f"[{stack.name}] {line}")

    def _log_command_result(self, result: CommandResult) -> None:
        for line in updater_logging._render_command_result(result):
            self.log.plain("ERROR", line.rstrip("\n"))

    def _services_without_healthcheck(
        self,
        stack: ComposeStack,
        services: Sequence[str],
    ) -> tuple[str, ...]:
        """Return services that were only confirmed to be running."""
        return tuple(
            service
            for service in services
            if any(
                _split_summary(self._cid_summary(cid))[2] == "none"
                for cid in self.compose.ps_quiet(
                    stack.directory,
                    stack.file,
                    (service,),
                    project_directory=stack.project_directory,
                )
            )
        )

    def _container_image_ids(
        self,
        stack: ComposeStack,
        services: Iterable[str],
    ) -> dict[str, frozenset[str]]:
        """Return the image IDs of each service's containers, leaving out unknowns."""
        found: dict[str, frozenset[str]] = {}
        for service in services:
            try:
                image_ids = frozenset(
                    self.docker.container_image_id(cid)
                    for cid in self.compose.ps_quiet_checked(
                        stack.directory,
                        stack.file,
                        (service,),
                        project_directory=stack.project_directory,
                        all_containers=True,
                    )
                )
            except CommandError:
                continue
            if image_ids and all(image_ids):
                found[service] = image_ids
        return found

    def _cid_summary(self, cid: str) -> str:
        lines = self.docker.try_inspect(cid, CONTAINER_SUMMARY_FORMAT)
        return lines[0] if lines else ""

    def _image_state(self, images: Iterable[str]) -> dict[str, ImageState]:
        return {
            image: ImageState(
                image_id=self.docker.image_id(image),
                digest=self.docker.image_digest(image),
            )
            for image in images
            if image
        }

    def _check_container_images(
        self,
        stack: ComposeStack,
        services: Sequence[str],
        after: Mapping[str, ImageState],
    ) -> _ContainerImageCheck:
        """Compare each service's containers with the image just pulled.

        An earlier run can pull a same-tag image and then fail to recreate or
        start the container, so the local tag alone cannot show that the
        update applied. Anything that cannot be read is reported as unverified
        instead of being treated as current.
        """
        pulled_ids = {
            item.service: (item.image, after[item.image].image_id)
            for item in stack.service_images
            if item.image in after and after[item.image].image_id
        }
        behind: dict[str, tuple[str, str]] = {}
        unverified: list[str] = []
        missing: list[str] = []
        error: CommandError | None = None
        for service in services:
            image, pulled_id = pulled_ids.get(service, ("", ""))
            if not pulled_id:
                continue
            try:
                container_ids = self.compose.ps_quiet_checked(
                    stack.directory,
                    stack.file,
                    (service,),
                    project_directory=stack.project_directory,
                    all_containers=True,
                )
                if not container_ids:
                    missing.append(service)
                    continue
                lagging_id, unreadable = _compare_container_images(
                    (self.docker.container_image_id(cid) for cid in container_ids),
                    pulled_id,
                )
            except CommandError as exc:
                unverified.append(service)
                error = error or exc
                continue
            if lagging_id:
                behind[service] = (image, lagging_id)
            if unreadable:
                unverified.append(service)
        return _ContainerImageCheck(
            behind=behind,
            unverified=tuple(unverified),
            error=error,
            missing=tuple(missing),
        )


def _compare_container_images(
    image_ids: Iterable[str],
    pulled_id: str,
) -> tuple[str, bool]:
    """Return the first older image ID and whether a container image was unreadable.

    Stops at the first unreadable container, like the lookup it replaces.
    """
    lagging_id = ""
    for image_id in image_ids:
        if not image_id:
            return lagging_id, True
        if image_id != pulled_id and not lagging_id:
            lagging_id = image_id
    return lagging_id, False


def running_service_containers(
    compose: ComposeCli,
    stack: ComposeStack,
    services: Sequence[str] | None,
) -> tuple[list[str], list[str], list[str]]:
    """Return running container IDs, services with none, and failed lookups.

    ``docker compose ps -q`` lists only running containers, so a combined
    lookup lets a service whose container exited or never started hide behind
    a running sibling. Look up each selected service on its own instead, and
    keep a failed lookup apart from a missing container so the operator sees
    the real cause. A failed whole-stack lookup is reported as
    ``ALL_SERVICES_LOOKUP``.
    """
    if not services:
        try:
            stack_cids = compose.ps_quiet_checked(
                stack.directory,
                stack.file,
                services,
                project_directory=stack.project_directory,
            )
        except CommandError:
            return [], [], [ALL_SERVICES_LOOKUP]
        return stack_cids, [], []

    cids: list[str] = []
    missing: list[str] = []
    failed: list[str] = []
    for service in dict.fromkeys(services):
        try:
            service_cids = compose.ps_quiet_checked(
                stack.directory,
                stack.file,
                [service],
                project_directory=stack.project_directory,
            )
        except CommandError:
            failed.append(service)
            continue
        if not service_cids:
            missing.append(service)
        cids.extend(cid for cid in service_cids if cid not in cids)
    return cids, missing, failed


def health_gate_passed(
    cids: Sequence[str],
    missing: Sequence[str],
    failed: Sequence[str],
    summary: Callable[[str], str],
) -> bool:
    """Return whether every selected service has a running, healthy container."""
    summaries = [summary(cid) for cid in cids]
    return (
        bool(cids)
        and not missing
        and not failed
        and all(text and _cid_is_ok(text) for text in summaries)
    )


def _updated_images(
    before: Mapping[str, ImageState],
    after: Mapping[str, ImageState],
) -> list[tuple[str, ImageState]]:
    changes: list[tuple[str, ImageState]] = []
    after_by_image_id: dict[str, tuple[str, ImageState] | None] = {}
    after_by_repository: dict[str, tuple[str, ImageState] | None] = {}
    for image, state in after.items():
        if state.image_id:
            after_by_image_id[state.image_id] = (
                None
                if state.image_id in after_by_image_id
                else (image, state)
            )
        repository = image_repo_ref(image)
        after_by_repository[repository] = (
            None
            if repository in after_by_repository
            else (image, state)
        )

    for image, old in before.items():
        new_image = image
        new = after.get(image)
        if new is None and old.image_id:
            image_id_match = after_by_image_id.get(old.image_id)
            if image_id_match is not None:
                new_image, new = image_id_match
        if new is None:
            repository_match = after_by_repository.get(image_repo_ref(image))
            if repository_match is not None:
                new_image, new = repository_match
        if (
            new is not None
            and new.image_id
            and (old.image_id != new.image_id or image != new_image)
        ):
            changes.append((image, new))
    return changes


def _cid_is_ok(summary: str) -> bool:
    _name, status, health, _restarts, _exit_code = _split_summary(summary)
    if health != "none":
        return health == "healthy"
    return status == "running"


def _split_summary(summary: str) -> tuple[str, str, str, str, str]:
    parts = summary.split("|", 4)
    while len(parts) < 5:
        parts.append("")
    return tuple(parts[:5])  # type: ignore[return-value]
