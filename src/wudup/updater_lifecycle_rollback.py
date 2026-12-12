"""Rollback and incident reports for updates that fail after a Compose rewrite."""

from __future__ import annotations

from collections.abc import Sequence

from . import compose_rewrite, updater_logging
from .command import CommandError
from .compose import ComposeStack
from .updater_lifecycle_state import _RunnerDelegatingMixin, _StackUpdateState
from .updater_matching import _update_services
from .updater_models import (
    STALE_PENDING_DIGEST_REASON,
    AppliedTagUpdate,
    ComposeTagRewriteError,
    Match,
    StackStatus,
    UpResult,
)

ROLLBACK_HEALTHY = "restored-and-healthy"
ROLLBACK_STOPPED = "restored-and-stopped"
ROLLBACK_NEW_IMAGE = "new-image-still-in-use"
"""For one service: the rollback worked, but did not bring its old image back."""
ROLLBACK_NOT_NEEDED = "no-container-changed"
ROLLBACK_FAILED = "rollback-failed-manual-review-required"


class _LifecycleRollbackMixin(_RunnerDelegatingMixin):
    def _handle_compose_rewrite_failure(
        self,
        state: _StackUpdateState,
        reason: str,
        *,
        phase: str,
        command_error: CommandError | None = None,
        failure_health: str | None = None,
        failure_matches: Sequence[Match] | None = None,
    ) -> StackStatus:
        if state.compose_backup is None:
            return StackStatus("failure", reason)
        return self._handle_tag_update_failure(
            state,
            reason,
            phase=phase,
            command_error=command_error,
            failure_health=failure_health,
            failure_matches=failure_matches,
        )

    def _handle_tag_update_failure(
        self,
        state: _StackUpdateState,
        reason: str,
        *,
        phase: str,
        command_error: CommandError | None = None,
        failure_health: str | None = None,
        failure_matches: Sequence[Match] | None = None,
    ) -> StackStatus:
        stack = state.stack
        matches = state.matches
        services = state.services
        compose_backup = state.compose_backup
        if compose_backup is None:
            return StackStatus("failure", reason)
        report_matches = matches if failure_matches is None else failure_matches
        report_services = (
            services
            if failure_matches is None
            else _update_services(failure_matches)
        )
        self._progress(
            _tag_update_failure_progress_phase(phase),
            "failure",
            _tag_update_failure_progress_message(stack.name, phase, reason),
            stack=stack.name,
            services=report_services,
            matches=report_matches,
        )
        if failure_health is None:
            failure_health = self._capture_health_details(stack, report_services)
        if state.compose_written_hashes:
            self.log.warning(f"[{stack.name}] Restoring compose file after failed tag update.")
        rollback_result = ROLLBACK_FAILED
        rollback_error: CommandError | None = None
        image_restored: dict[str, bool] = {}
        try:
            if state.compose_written_hashes:
                # An unsynced restore keeps the backup until it is on disk.
                state.compose_restored = compose_rewrite.restore_compose_backup(
                    compose_backup, stack.directory / stack.file,
                    expected_source_hash=state.compose_written_hashes[-1],
                )
            if state.recreate_started:
                rollback_result, rollback_error = self._roll_back_services(state)
                image_restored = self._check_restored_images(state)
            else:
                # No container changed yet. Running compose up here could
                # recreate services that this update never touched.
                rollback_result = ROLLBACK_NOT_NEEDED
                self.log.warning(
                    f"[{stack.name}] Stopped before changing any container; the "
                    f"previous {stack.file} is in place and services were left as "
                    "they were."
                )
                if reason == STALE_PENDING_DIGEST_REASON:
                    self.log.warning(
                        f"[{stack.name}] A stale WUD digest was detected; "
                        "refresh WUD before retrying."
                    )
        except (OSError, ComposeTagRewriteError) as exc:
            self.log.error(f"[{stack.name}] Could not safely restore Compose: {exc}")
            self.log.error(f"[{stack.name}] Rollback failed; manual review required.")

        report_error = rollback_error or command_error
        note = f"tag rollback={rollback_result}"
        if reason == STALE_PENDING_DIGEST_REASON:
            note += "; stale pending digest detected"
        self._record_failure(
            stack,
            report_matches,
            phase=phase,
            reason=reason,
            services=report_services,
            command_error=report_error,
            health_details=failure_health,
            note=note,
            rollback=rollback_result,
            image_restored=image_restored,
        )
        self._write_tag_incident_log(
            stack,
            services,
            state.applied_tags,
            reason,
            rollback_result,
            failure_health,
        )
        return StackStatus("failure", reason)

    def _roll_back_services(
        self,
        state: _StackUpdateState,
    ) -> tuple[str, CommandError | None]:
        """Bring services back on the restored Compose file after a recreate."""
        stack = state.stack
        active_services = tuple(state.running_services)
        self.runner.stack_runtime_states_after.pop(stack.index, None)
        rollback_ok, rollback_error = self._restore_tag_update_services(
            stack,
            active_services,
            state.stopped_services,
            force_recreate=state.scope.force_recreate,
            no_deps=state.scope.up_no_deps,
        )
        if not rollback_ok:
            self.log.error(f"[{stack.name}] Rollback failed; manual review required.")
            return ROLLBACK_FAILED, rollback_error
        self.runner.stack_runtime_states_after[stack.index] = (
            active_services,
            tuple(state.stopped_services),
        )
        self.log.warning(
            f"[{stack.name}] Rolled back to previous tag; leaving "
            "WUD entry pending for manual review."
        )
        return (
            ROLLBACK_HEALTHY if active_services else ROLLBACK_STOPPED
        ), rollback_error

    def _check_restored_images(self, state: _StackUpdateState) -> dict[str, bool]:
        """Return whether each service is back on the image it ran before.

        Restoring the Compose file does not bring back an image whose tag did
        not change there, such as a moving ``latest``.
        """
        stack = state.stack
        current = self._container_image_ids(stack, state.previous_container_images)
        restored = {
            service: current[service] == previous
            for service, previous in state.previous_container_images.items()
            if service in current
        }
        kept = [service for service, is_restored in restored.items() if not is_restored]
        if kept:
            self.log.warning(
                f"[{stack.name}] Restoring {stack.file} did not bring back the old "
                f"image for: {' '.join(kept)}. The Compose file names the same image "
                "as before, so a newer download of it is still in use."
            )
        return restored

    def _restore_tag_update_services(
        self,
        stack: ComposeStack,
        active_services: Sequence[str],
        stopped_services: Sequence[str],
        *,
        force_recreate: bool,
        no_deps: bool,
    ) -> tuple[bool, CommandError | None]:
        stopped_result = UpResult(True, False)
        if stopped_services:
            stopped_result = self._run_compose_up_no_start(
                stack,
                stopped_services,
                force_recreate=force_recreate,
            )
        rollback_up = UpResult(True, False)
        if active_services:
            rollback_up = self._run_compose_up(
                stack,
                active_services,
                force_recreate=force_recreate,
                no_deps=no_deps or bool(stopped_services),
            )
        if stopped_result.ok and rollback_up.ok and stopped_services:
            stopped_result = self._verify_services_stopped(
                stack,
                stopped_services,
            )
        rollback_ok = stopped_result.ok and rollback_up.ok
        if rollback_ok and active_services:
            rollback_ok = rollback_up.wait_handled or self._wait_for_health(
                stack,
                active_services,
            )
        return rollback_ok, stopped_result.command_error or rollback_up.command_error

    def _write_tag_incident_log(
        self,
        stack: ComposeStack,
        services: Sequence[str] | None,
        applied_tags: Sequence[AppliedTagUpdate],
        reason: str,
        rollback_result: str,
        failure_health: str,
    ) -> None:
        first_tag = applied_tags[0].desired_tag if applied_tags else "tag"
        incident = (
            stack.directory
            / f"error-{updater_logging.safe_component(first_tag)}-{updater_logging.file_timestamp()}.logs"
        )
        services_label = " ".join(services or ()) or "stack-level"
        content = [
            "WUDup tag update incident\n",
            f"timestamp={updater_logging.timestamp()}\n",
            f"stack={stack.name}\n",
            f"compose_file={stack.file}\n",
            f"services={services_label}\n",
            f"reason={reason}\n",
            f"rollback={rollback_result}\n",
            f"central_log={self.log_file}\n",
            "\ntag_updates:\n",
        ]
        for applied in applied_tags:
            content.append(
                f"  {applied.old_image} -> {applied.new_image} "
                f"(tag={applied.desired_tag} replacements={applied.replacements})\n"
            )
        content.append("\nfailure_health:\n")
        content.append(
            failure_health
            if failure_health
            else "health: no failure health details captured\n"
        )
        content.append(
            "\nmanual_review_required="
            + (
                "no\n"
                if rollback_result != ROLLBACK_FAILED
                else "yes\n"
            )
        )
        try:
            incident = updater_logging._create_unique_text_file_exclusive(
                incident,
                "".join(content),
                owner=self.owner,
            )
        except OSError as exc:
            self.log.warning(
                f"[{stack.name}] Could not create tag update incident log "
                f"{incident} with owner={self.owner}: {exc}"
            )
            return
        self.log.warning(f"[{stack.name}] Wrote tag update incident log: {incident}")


def _tag_update_failure_progress_phase(phase: str) -> str:
    if phase in {"pull", "digest", "compose-digest-pin", "compose-digest-unpin"}:
        return "pull"
    if phase in {"up", "stop", "down", "unpause"}:
        return "recreate"
    if phase == "health":
        return "health"
    return "preflight"


def _tag_update_failure_progress_message(stack_name: str, phase: str, reason: str) -> str:
    if phase == "pull":
        return f"[{stack_name}] Pull failed after tag rewrite."
    if phase == "digest":
        return (
            f"[{stack_name}] Pulled image did not reach the expected digest after tag rewrite."
        )
    if phase == "compose-digest-pin":
        return f"[{stack_name}] Compose digest-pin rewrite failed after pull."
    if phase == "compose-digest-unpin":
        return f"[{stack_name}] Compose digest-unpin rewrite failed before pull."
    if phase in {"up", "stop", "down", "unpause"}:
        return f"[{stack_name}] Compose {phase} failed after tag rewrite."
    if phase == "health":
        return f"[{stack_name}] Health wait failed after tag rewrite."
    return f"[{stack_name}] Tag update failed before pull: {reason}."
