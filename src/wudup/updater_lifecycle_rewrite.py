"""Compose rewrite helpers for updater lifecycle execution."""

from __future__ import annotations

from collections.abc import Sequence

from . import compose_rewrite, run_recovery
from .compose import ComposeStack, ServiceImage
from .updater_lifecycle_state import _RunnerDelegatingMixin, _StackUpdateState
from .updater_models import (
    AppliedDigestPinUpdate,
    AppliedDigestUnpinUpdate,
    AppliedTagUpdate,
    ComposeTagRewriteError,
    StackStatus,
)


class _LifecycleRewriteMixin(_RunnerDelegatingMixin):
    def _apply_compose_tag_updates(
        self,
        state: _StackUpdateState,
    ) -> StackStatus | None:
        if not state.compose_tag_updates:
            return None

        stack = state.stack
        self.log.info(f"[{stack.name}] Applying compose tag update(s)")
        status = self._ensure_compose_backup(state, "tag update")
        if status is not None:
            return status

        compose_path = stack.directory / stack.file
        try:
            state.applied_tags = compose_rewrite.apply_compose_tag_updates(
                compose_path,
                state.compose_tag_updates,
                tag_stream_updates=state.tag_stream_updates,
                stack_name=stack.name,
                written_hashes=state.compose_written_hashes,
                expected_source_hash=self._expected_compose_hash(state),
            )
        except ComposeTagRewriteError as exc:
            self.log.error(
                f"[{stack.name}] Could not safely rewrite compose image tag(s): {exc}"
            )
            if state.compose_rewrite_applied:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-tag-rewrite-failed",
                    phase="compose-tag-rewrite",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-tag-rewrite",
                reason="compose-tag-rewrite-failed",
                services=state.pull_services,
                note=str(exc),
            )
            return StackStatus("failure", "compose-tag-rewrite-failed")
        except OSError as exc:
            self.log.error(f"[{stack.name}] Could not rewrite compose image tag(s): {exc}")
            if state.compose_rewrite_applied:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-tag-rewrite-failed",
                    phase="compose-tag-rewrite",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-tag-rewrite",
                reason="compose-tag-rewrite-failed",
                services=state.pull_services,
                note=str(exc),
            )
            return StackStatus("failure", "compose-tag-rewrite-failed")

        if not state.applied_tags:
            self.log.error(
                f"[{stack.name}] Could not rewrite compose image tag(s); leaving WUD entry pending for manual review."
            )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-tag-rewrite",
                reason="compose-tag-rewrite-failed",
                services=state.pull_services,
                note="No compose image lines were rewritten.",
            )
            return StackStatus("failure", "compose-tag-rewrite-failed")

        for applied in state.applied_tags:
            self.log.info(
                f"[{stack.name}] Compose tag updated: {applied.old_image} -> {applied.new_image}"
            )

        refreshed = self.runner._refresh_stack_images(state.current_stack)
        if refreshed is None:
            return self._handle_compose_rewrite_failure(
                state,
                "compose-refresh-failed",
                phase="compose-refresh",
            )
        if not self._validate_applied_tag_updates(
            stack,
            state.applied_tags,
            refreshed.service_images,
        ):
            return self._handle_compose_rewrite_failure(
                state,
                "compose-tag-validation-failed",
                phase="compose-tag-validation",
            )

        self._set_current_stack(state, refreshed)
        return None

    def _apply_compose_digest_pin_updates(
        self,
        state: _StackUpdateState,
    ) -> StackStatus | None:
        if not state.digest_pin_updates:
            return None

        stack = state.stack
        status = self._ensure_compose_backup(state, "digest-pin rewrite")
        if status is not None:
            return status

        compose_path = stack.directory / stack.file
        try:
            state.applied_digest_pins = compose_rewrite.apply_compose_digest_pins(
                compose_path,
                state.digest_pin_updates,
                label_rewrite_approvals=(
                    self.options.digest_pin_label_rewrite_approvals
                ),
                written_hashes=state.compose_written_hashes,
                tag_stream_updates=state.tag_stream_updates,
                stack_name=stack.name,
                expected_source_hash=self._expected_compose_hash(state),
            )
        except ComposeTagRewriteError as exc:
            self.log.error(
                f"[{stack.name}] Could not safely write digest-pinned compose image(s): {exc}"
            )
            if state.compose_rewrite_applied and state.compose_backup is not None:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-digest-pin-failed",
                    phase="compose-digest-pin",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-digest-pin",
                reason="compose-digest-pin-failed",
                services=state.pull_services,
                note=str(exc),
            )
            return StackStatus("failure", "compose-digest-pin-failed")
        except OSError as exc:
            self.log.error(
                f"[{stack.name}] Could not write digest-pinned compose image(s): {exc}"
            )
            if state.compose_rewrite_applied and state.compose_backup is not None:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-digest-pin-failed",
                    phase="compose-digest-pin",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-digest-pin",
                reason="compose-digest-pin-failed",
                services=state.pull_services,
                note=str(exc),
            )
            return StackStatus("failure", "compose-digest-pin-failed")

        if not state.applied_digest_pins:
            self.log.error(
                f"[{stack.name}] Could not write digest-pinned compose image(s); leaving WUD entry pending for manual review."
            )
            if state.compose_rewrite_applied and state.compose_backup is not None:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-digest-pin-failed",
                    phase="compose-digest-pin",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-digest-pin",
                reason="compose-digest-pin-failed",
                services=state.pull_services,
                note="No compose image lines were digest pinned.",
            )
            return StackStatus("failure", "compose-digest-pin-failed")

        for applied in state.applied_digest_pins:
            self.log.info(
                f"[{stack.name}] Compose digest pinned: "
                f"{applied.old_image} -> {applied.final_image} "
                f"(resolved-tag={applied.resolved_tag})"
            )

        refreshed = self.runner._refresh_stack_images(state.current_stack)
        if refreshed is None:
            return self._handle_compose_rewrite_failure(
                state,
                "compose-digest-pin-refresh-failed",
                phase="compose-digest-pin",
            )
        if not self._validate_applied_digest_pins(
            stack,
            state.applied_digest_pins,
            refreshed.service_images,
        ):
            return self._handle_compose_rewrite_failure(
                state,
                "compose-digest-pin-validation-failed",
                phase="compose-digest-pin",
            )

        self._set_current_stack(state, refreshed)
        state.after = self._image_state(state.images)
        return None

    def _apply_compose_digest_unpin_updates(
        self,
        state: _StackUpdateState,
    ) -> StackStatus | None:
        if not state.digest_unpin_updates:
            return None

        stack = state.stack
        status = self._ensure_compose_backup(state, "digest-unpin rewrite")
        if status is not None:
            return status

        compose_path = stack.directory / stack.file
        try:
            state.applied_digest_unpins = compose_rewrite.apply_compose_digest_unpins(
                compose_path,
                state.digest_unpin_updates,
                stack_name=stack.name,
                config_transforms=compose_rewrite.compose_config_wud_tag_transforms(
                    stack.service_images
                ),
                written_hashes=state.compose_written_hashes,
                expected_source_hash=self._expected_compose_hash(state),
            )
        except ComposeTagRewriteError as exc:
            self.log.error(
                f"[{stack.name}] Could not safely unpin digest-pinned compose image(s): {exc}"
            )
            if state.compose_rewrite_applied and state.compose_backup is not None:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-digest-unpin-failed",
                    phase="compose-digest-unpin",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-digest-unpin",
                reason="compose-digest-unpin-failed",
                services=state.pull_services,
                note=str(exc),
            )
            return StackStatus("failure", "compose-digest-unpin-failed")
        except OSError as exc:
            self.log.error(
                f"[{stack.name}] Could not unpin digest-pinned compose image(s): {exc}"
            )
            if state.compose_rewrite_applied and state.compose_backup is not None:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-digest-unpin-failed",
                    phase="compose-digest-unpin",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-digest-unpin",
                reason="compose-digest-unpin-failed",
                services=state.pull_services,
                note=str(exc),
            )
            return StackStatus("failure", "compose-digest-unpin-failed")

        if not state.applied_digest_unpins:
            self.log.error(
                f"[{stack.name}] Could not unpin digest-pinned compose image(s); "
                "leaving WUD entry pending for manual review."
            )
            if state.compose_rewrite_applied and state.compose_backup is not None:
                return self._handle_compose_rewrite_failure(
                    state,
                    "compose-digest-unpin-failed",
                    phase="compose-digest-unpin",
                )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-digest-unpin",
                reason="compose-digest-unpin-failed",
                services=state.pull_services,
                note="No compose image lines were digest unpinned.",
            )
            return StackStatus("failure", "compose-digest-unpin-failed")

        for applied in state.applied_digest_unpins:
            self.log.info(
                f"[{stack.name}] Compose digest unpinned: "
                f"{applied.old_image} -> {applied.tag_image} "
                f"(resolved-tag={applied.resolved_tag})"
            )

        refreshed = self.runner._refresh_stack_images(state.current_stack)
        if refreshed is None:
            return self._handle_compose_rewrite_failure(
                state,
                "compose-digest-unpin-refresh-failed",
                phase="compose-digest-unpin",
            )
        if not self._validate_applied_digest_unpins(
            stack,
            state.applied_digest_unpins,
            refreshed.service_images,
        ):
            return self._handle_compose_rewrite_failure(
                state,
                "compose-digest-unpin-validation-failed",
                phase="compose-digest-unpin",
            )

        self._set_current_stack(state, refreshed)
        return None

    def _ensure_compose_backup(
        self,
        state: _StackUpdateState,
        action: str,
    ) -> StackStatus | None:
        if state.compose_backup is not None:
            return None

        stack = state.stack
        compose_path = stack.directory / stack.file
        try:
            state.compose_backup = compose_rewrite._backup_compose(compose_path)
        except OSError as exc:
            self.log.error(
                f"[{stack.name}] Could not back up compose file before {action}: {exc}"
            )
            self._record_failure(
                stack,
                state.matches,
                phase="compose-backup",
                reason="compose-backup-failed",
                services=state.pull_services,
                note=str(exc),
            )
            return StackStatus("failure", "compose-backup-failed")
        if self.audit_conn is not None and self.audit_run_id is not None:
            run_recovery.record_compose_backup(
                self.audit_conn, self.audit_run_id, stack, state.compose_backup
            )
        return None

    def _discard_compose_backup(
        self,
        state: _StackUpdateState,
        status: StackStatus,
    ) -> None:
        """Remove the backup unless it holds the only copy of the old Compose file."""

        backup = state.compose_backup
        if backup is None:
            return
        stack = state.stack
        if (
            status.status != "success"
            and state.compose_written_hashes
            and not state.compose_restored
            and not state.health_verified
        ):
            self.log.error(
                f"[{stack.name}] Kept the previous Compose file at {backup} because "
                f"{stack.file} could not be restored automatically, or the restored "
                "file may not survive a crash; compare the two and restore the "
                "backup by hand if needed."
            )
            return
        try:
            backup.unlink(missing_ok=True)
        except OSError as exc:
            self.log.warning(
                f"[{stack.name}] Could not remove the Compose backup {backup}: {exc}. "
                "It is no longer needed and can be deleted."
            )
            return
        state.compose_backup = None

    def _restore_compose_after_abort(self, state: _StackUpdateState) -> None:
        """Put the old Compose file back when the update stops unexpectedly.

        Containers are left alone: the run is being interrupted, so only the
        file is restored and the operator is told to check the services.
        """

        backup = state.compose_backup
        if (
            backup is None
            or not state.compose_written_hashes
            or state.compose_restored
            or state.health_verified
        ):
            return
        stack = state.stack
        compose_path = stack.directory / stack.file
        try:
            state.compose_restored = compose_rewrite.restore_compose_backup(
                backup,
                compose_path,
                expected_source_hash=state.compose_written_hashes[-1],
            )
        except (OSError, ComposeTagRewriteError) as exc:
            self.log.error(
                f"[{stack.name}] The update stopped before the health check, and "
                f"{stack.file} could not be restored: {exc}"
            )
            return
        self.log.error(
            f"[{stack.name}] The update stopped before the health check; restored "
            f"the previous {stack.file}. Check that the stack's containers run the "
            "expected image before retrying."
        )

    @staticmethod
    def _expected_compose_hash(state: _StackUpdateState) -> str:
        if state.compose_written_hashes:
            return state.compose_written_hashes[-1]
        assert state.compose_backup is not None
        return compose_rewrite._compose_source_hash(state.compose_backup)

    @staticmethod
    def _set_current_stack(
        state: _StackUpdateState,
        stack: ComposeStack,
    ) -> None:
        state.current_stack = stack
        state.images = tuple(stack.images)

    def _validate_applied_tag_updates(
        self,
        stack: ComposeStack,
        applied_tags: Sequence[AppliedTagUpdate],
        service_images: Sequence[ServiceImage],
    ) -> bool:
        ok = True
        image_by_service = {
            (item.service, item.image)
            for item in service_images
        }
        for applied in applied_tags:
            if not applied.services:
                continue
            expected_replacements = len(applied.services)
            if applied.replacements != expected_replacements:
                ok = False
                self.log.error(
                    f"[{stack.name}] Compose tag rewrite touched "
                    f"{applied.replacements} image line(s) for {applied.old_image}, "
                    f"expected {expected_replacements}."
                )
            for service in applied.services:
                if (service, applied.new_image) in image_by_service:
                    continue
                ok = False
                self.log.error(
                    f"[{stack.name}] Compose service {service} did not resolve "
                    f"to rewritten image {applied.new_image} after tag rewrite."
                )
        return ok

    def _validate_applied_digest_pins(
        self,
        stack: ComposeStack,
        applied_pins: Sequence[AppliedDigestPinUpdate],
        service_images: Sequence[ServiceImage],
    ) -> bool:
        ok = True
        image_by_service = {(item.service, item.image) for item in service_images}
        for applied in applied_pins:
            if not applied.services:
                continue
            expected_replacements = len(applied.services)
            if applied.replacements != expected_replacements:
                ok = False
                self.log.error(
                    f"[{stack.name}] Compose digest-pin rewrite touched "
                    f"{applied.replacements} image line(s) for {applied.old_image}, "
                    f"expected {expected_replacements}."
                )
            for service in applied.services:
                if (service, applied.final_image) in image_by_service:
                    continue
                ok = False
                self.log.error(
                    f"[{stack.name}] Compose service {service} did not resolve "
                    f"to digest-pinned image {applied.final_image}."
                )
        return ok

    def _validate_applied_digest_unpins(
        self,
        stack: ComposeStack,
        applied_unpins: Sequence[AppliedDigestUnpinUpdate],
        service_images: Sequence[ServiceImage],
    ) -> bool:
        ok = True
        image_by_service = {(item.service, item.image) for item in service_images}
        for applied in applied_unpins:
            if not applied.services:
                continue
            expected_replacements = len(applied.services)
            if applied.replacements != expected_replacements:
                ok = False
                self.log.error(
                    f"[{stack.name}] Compose digest-unpin rewrite touched "
                    f"{applied.replacements} image line(s) for {applied.old_image}, "
                    f"expected {expected_replacements}."
                )
            for service in applied.services:
                if (service, applied.tag_image) in image_by_service:
                    continue
                ok = False
                self.log.error(
                    f"[{stack.name}] Compose service {service} did not resolve "
                    f"to unpinned image {applied.tag_image}."
                )
        return ok
