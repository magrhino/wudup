"""Keep a stack's record for ``run_recovery`` in step with its update."""

from __future__ import annotations

import sqlite3
from collections.abc import Sequence

from . import run_recovery
from .command import CommandError
from .compose import ComposeStack
from .recreate_settings import services_with_dependencies
from .updater_lifecycle_state import _RunnerDelegatingMixin, _StackUpdateState
from .updater_models import Match, StackStatus, UpResult


class _LifecycleRecoveryMixin(_RunnerDelegatingMixin):
    def _record_running_containers(self, state: _StackUpdateState) -> UpResult:
        """Save which containers this run stops, so a later run can start them.

        Without the record, a run killed before ``compose up`` finished would
        leave services that look as if the operator had stopped them.
        """
        return self._record_services_to_recreate(
            state.stack,
            (*state.running_services, *state.running_stop_services),
            with_dependencies=bool(state.running_services)
            and not state.scope.up_no_deps,
            pausing=self.options.mode == "pause",
        )

    def _record_services_to_recreate(
        self,
        stack: ComposeStack,
        services: Sequence[str],
        *,
        with_dependencies: bool,
        pausing: bool = False,
    ) -> UpResult:
        if self.audit_conn is None or self.audit_run_id is None:
            return UpResult(True, False)
        try:
            if with_dependencies:
                # Compose then also recreates dependencies that changed.
                services = services_with_dependencies(self.compose, stack, services)
            run_recovery.record_running_containers(
                self.audit_conn,
                self.audit_run_id,
                stack,
                services,
                self.docker,
                pausing=pausing,
            )
        except (CommandError, ValueError, TypeError) as exc:
            self.log.error(
                f"[{stack.name}] Could not save which services are running "
                f"before stopping them, so none was stopped: {exc}"
            )
            return UpResult(
                False, False, exc if isinstance(exc, CommandError) else None,
            )
        return UpResult(True, False)

    def _finish_stack_record(self, stack: ComposeStack) -> None:
        """Keep only what this run stopped and could not bring back."""
        if self.audit_conn is None or self.audit_run_id is None:
            return
        try:
            down = run_recovery.finish_stack(
                self.audit_conn, self.audit_run_id, stack, self.docker
            )
        except (sqlite3.Error, CommandError, ValueError, TypeError) as exc:
            # A leftover record is harmless: it only covers containers that
            # are still exactly as this run stopped them.
            self.log.warning(
                f"[{stack.name}] Could not check which services are running or "
                f"update the run history after this stack finished: {exc}"
            )
            return
        if down:
            self.log.warning(
                f"[{stack.name}] Service(s) {' '.join(down)} are still down after "
                "the failed update. WUDup tries to start them at its next start "
                "or update."
            )

    def _refuse_services_awaiting_restart(
        self,
        stack: ComposeStack,
        matches: Sequence[Match],
        stopped: Sequence[str],
    ) -> StackStatus | None:
        """Refuse to keep a service stopped that an update stopped."""
        if self.audit_conn is None:
            return None
        awaiting = run_recovery.services_awaiting_restart(
            self.audit_conn, stack, stopped
        )
        if not awaiting:
            return None
        command = self.compose.display_command(
            stack.directory,
            stack.file,
            awaiting,
            "start",
            project_directory=stack.project_directory,
        )
        message = (
            f"Service(s) {' '.join(awaiting)} were stopped by a WUDup update that "
            "is still running, was cut off, or could not start them again, so this "
            "update was not applied. Wait for that update if it is still running, "
            f"or start them with: {command}. Then retry. To keep one stopped "
            "instead, remove its container with docker compose rm and rerun the "
            "update before you create the container again."
        )
        self.log.error(f"[{stack.name}] {message}")
        self._record_failure(
            stack,
            matches,
            phase="preflight",
            reason="service-awaiting-restart",
            services=awaiting,
            note=message,
        )
        self._progress(
            "preflight",
            "failure",
            f"[{stack.name}] {' '.join(awaiting)} stopped by a WUDup "
            "update that has not brought them back; the update was not applied.",
            stack=stack.name,
            services=awaiting,
            matches=matches,
        )
        return StackStatus("failure", "service-awaiting-restart")
