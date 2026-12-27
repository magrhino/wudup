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
        if self.audit_conn is None or self.audit_run_id is None:
            return UpResult(True, False)
        services = (*state.running_services, *state.running_stop_services)
        try:
            if state.running_services and not state.scope.up_no_deps:
                # Compose then also recreates dependencies that changed.
                services = services_with_dependencies(
                    self.compose, state.stack, services
                )
            run_recovery.record_running_containers(
                self.audit_conn,
                self.audit_run_id,
                state.stack,
                services,
                self.docker,
                pausing=self.options.mode == "pause",
            )
        except (CommandError, ValueError, TypeError) as exc:
            self.log.error(
                f"[{state.stack.name}] Could not save which services are running "
                f"before stopping them, so none was stopped: {exc}"
            )
            return UpResult(
                False, False, exc if isinstance(exc, CommandError) else None,
            )
        return UpResult(True, False)

    def _forget_finished_stack(self, stack: ComposeStack) -> None:
        if self.audit_conn is None or self.audit_run_id is None:
            return
        try:
            run_recovery.clear_stack(self.audit_conn, self.audit_run_id, stack)
        except sqlite3.Error as exc:
            # A leftover record is harmless: it only covers containers that
            # are still exactly as this run stopped them.
            self.log.warning(
                f"[{stack.name}] Could not update the run history after this "
                f"stack finished: {exc}"
            )

    def _refuse_services_awaiting_restart(
        self,
        stack: ComposeStack,
        matches: Sequence[Match],
        stopped: Sequence[str],
    ) -> StackStatus | None:
        """Refuse to keep a service stopped that another update stopped."""
        if self.audit_conn is None:
            return None
        awaiting = run_recovery.services_awaiting_restart(
            self.audit_conn, self.audit_run_id, stack, stopped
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
            f"Service(s) {' '.join(awaiting)} were stopped by another WUDup update "
            "that is still running or was cut off, so this update was not applied. "
            f"Wait for that update, or start them with: {command}. Then retry."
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
            f"[{stack.name}] {' '.join(awaiting)} stopped by another WUDup "
            "update that is still running or was cut off; the update was not applied.",
            stack=stack.name,
            services=awaiting,
            matches=matches,
        )
        return StackStatus("failure", "service-awaiting-restart")
