"""Python implementation of ``bin/docker-update-from-wud``."""

from __future__ import annotations

import contextlib
import os
import sqlite3
import sys
from typing import TYPE_CHECKING

from . import db, updater_audit, updater_logging, updater_preflight, wud_file
from .command import CommandError, CommandRunner
from .compose import ComposeCli, ComposeDiscoveryError, ComposeStack
from .digest_verifier import DigestVerifier
from .docker_cli import DockerCli
from .file_ops import OwnerConfig, OwnerConfigError
from .line_specs import LineSpecError, parse_line_spec
from .locks import DirectoryLock, WudLockError
from .updater_lifecycle import StackLifecycleExecutor
from .updater_matching import (
    _failed_line_numbers,
    _stacks_to_update,
    _tag_exclusion_preflight_matches,
    _tag_exclusion_recreate_matches,
    _unique_matches,
)
from .updater_models import (
    DigestRequirementOutcomes,
    InFlightPending,
    StackStatus,
    UpdaterError,
)
from .updater_runner_matching import _RunnerMatchingMixin
from .updater_runner_operations import _RunnerOperationsMixin
from .updater_runner_output import _RunnerOutputMixin

if TYPE_CHECKING:
    from collections.abc import Callable, Mapping, Sequence
    from pathlib import Path

    from .run_lock import RunLock
    from .updater_models import (
        DigestPinCandidate,
        DigestPinUpdate,
        DigestUnpinUpdate,
        FailureRecord,
        ImageState,
        Match,
        TagExclusionUpdate,
        TagStreamUpdate,
        UpdaterOptions,
        UpdaterProgressEvent,
    )
    from .wud_file import ParsedWudFile, WudTarget

VALID_MODES = frozenset({"pause", "stop", "live"})
TAG_UPDATE_PLAN_VALIDATION_FAILED = "Tag update plan validation failed."


class UpdateFromWudRunner(
    _RunnerMatchingMixin,
    _RunnerOperationsMixin,
    _RunnerOutputMixin,
):
    def __init__(
        self,
        options: UpdaterOptions,
        *,
        environ: Mapping[str, str] | None = None,
        command_runner: CommandRunner | None = None,
        digest_verifier: DigestVerifier | None = None,
        progress_callback: Callable[[UpdaterProgressEvent], None] | None = None,
    ) -> None:
        self.options = options
        self.environ = os.environ if environ is None else environ
        self.owner = OwnerConfig.from_env(self.environ)
        self.command_runner = command_runner or CommandRunner()
        self.docker = DockerCli(runner=self.command_runner)
        self.digest_verifier = digest_verifier or DigestVerifier(
            self.docker,
            warn=lambda message: self.log.warning(message),
        )
        self.compose = ComposeCli(runner=self.command_runner)
        self.log_file = updater_logging.prepare_log_file(options.log_dir, self.owner)
        self.log = updater_logging.Logger(
            self.log_file,
            no_color=options.no_color,
            environ=self.environ,
        )
        self.failures: list[FailureRecord] = []
        self.preflight_digest_outcomes = DigestRequirementOutcomes()
        self.preflight_skipped_pending_line_numbers: set[int] = set()
        self.expected_digest_outcomes = DigestRequirementOutcomes()
        self.partially_selected_line_numbers: tuple[int, ...] = ()
        self.matched_tag_stream_updates: set[TagStreamUpdate] = set()
        # WUD entries removed before the update and not yet reconciled.
        self.in_flight_pending: InFlightPending | None = None
        self.audit_conn: sqlite3.Connection | None = None
        self.audit_run_id: int | None = None
        self.audit_db_path: Path | None = None
        self.run_lock: RunLock | None = None
        self.applied_digest_pins: dict[tuple[int, int, str], DigestPinUpdate] = {}
        self.applied_digest_unpins: dict[
            tuple[int, int, str],
            DigestUnpinUpdate,
        ] = {}
        self.stack_image_states: dict[
            int,
            tuple[dict[str, ImageState], dict[str, ImageState]],
        ] = {}
        # Image each lagging service's container still ran when a retry found
        # the update already pulled, keyed by stack index then service. A tag
        # shared by services can be current for one and behind for another.
        self.retry_previous_images: dict[int, dict[str, ImageState]] = {}
        self.stack_runtime_states: dict[
            int,
            tuple[tuple[str, ...], tuple[str, ...]],
        ] = {}
        self.stack_runtime_states_after: dict[
            int,
            tuple[tuple[str, ...], tuple[str, ...]],
        ] = {}
        # Updated services whose containers define no health check, per stack.
        self.services_without_healthcheck: dict[int, tuple[str, ...]] = {}
        # Stacks whose containers this run started to recreate.
        self.recreated_stacks: set[int] = set()
        # Stacks whose Compose project name is shared with another file set;
        # --remove-orphans would delete that file set's containers.
        self.stacks_keeping_orphans: set[int] = set()
        # Every discovered stack, so a project-name share can be told apart
        # from containers started with a Compose file no stack uses.
        self.discovered_stacks: tuple[ComposeStack, ...] = ()
        self.digest_pin_update_cache: dict[
            tuple[DigestPinCandidate, ...],
            tuple[DigestPinUpdate, ...],
        ] = {}
        self.progress_callback = progress_callback
        self.lifecycle = StackLifecycleExecutor(self)

    def _validate_options(self) -> None:
        opts = self.options
        if opts.mode not in VALID_MODES:
            raise UpdaterError("--mode must be pause|stop|live")
        if opts.max_wait < 0:
            raise UpdaterError("--max-wait must be an integer number of seconds")
        if opts.tag_overrides and not opts.allow_tag_updates:
            raise UpdaterError("--tag-override requires --allow-tag-updates")

    def run(self) -> int:
        opts = self.options
        self._validate_options()
        self.lifecycle.verified_update_scopes.clear()

        lock = DirectoryLock(
            opts.wud_file,
            timeout_seconds=self.environ.get("WUD_LOCK_TIMEOUT", "30"),
        )

        try:
            self._print_header()
            self._progress(
                "preflight",
                "running",
                "Checking pending entries, Compose stacks, and update safety.",
            )
            if not opts.wud_file.is_file():
                raise UpdaterError(f"List file not found: {opts.wud_file}")

            self._recover_cut_off_runs(confirmed=opts.assume_yes)
            parsed, excluded_tags = self._parse_wud_files()

            if not parsed.targets and not excluded_tags.targets:
                if opts.tag_stream_updates and not self._validate_tag_update_plan(()):
                    self._progress(
                        "preflight",
                        "failure",
                        TAG_UPDATE_PLAN_VALIDATION_FAILED,
                    )
                    return 1
                self.log.info("Nothing to do; list is empty.")
                self._progress("preflight", "success", "Pending list is empty.")
                self._progress("completion", "success", "No updates were pending.")
                return 0

            if parsed.targets:
                self._print_targets(parsed)
            self._print_tag_exclusions(excluded_tags)
            stacks = self.compose.discover_stacks(
                opts.docker_base,
                project_base=opts.host_docker_base,
                ignore_paths=opts.compose_ignore_paths,
            )
            self.discovered_stacks = tuple(stacks)
            exclusion_matches, invalid_exclusions = self._build_tag_exclusion_matches(
                excluded_tags,
                stacks,
            )
            exclusion_updates, exclusion_failures = self._plan_tag_exclusions(
                exclusion_matches,
                stacks,
            )
            exclusion_failures.extend(invalid_exclusions)
            self._print_tag_exclusion_plan(exclusion_updates, exclusion_failures)
            matches, skipped_tags = self._build_matches(parsed, stacks)
            self._print_skipped_tag_updates(skipped_tags)

            if not matches and not exclusion_updates:
                if opts.tag_stream_updates and not self._validate_tag_update_plan(
                    matches
                ):
                    self._progress(
                        "preflight",
                        "failure",
                        TAG_UPDATE_PLAN_VALIDATION_FAILED,
                        matches=matches,
                    )
                    return 1
                return self._handle_no_matches(
                    parsed,
                    excluded_tags,
                    matches,
                    skipped_tags,
                    exclusion_failures,
                )

            if matches:
                self._print_plan(matches)

            preflight_status = self._run_preflight_checks(
                parsed,
                matches,
                skipped_tags,
                exclusion_matches,
                exclusion_updates,
            )
            if preflight_status is not None:
                return preflight_status

            self._progress(
                "preflight",
                "success",
                "Preflight checks passed.",
                matches=matches,
            )
            if opts.dry_run:
                self.log.info(
                    "Dry-run only; no pull, restart, health wait, or cleanup performed."
                )
                self._progress("completion", "success", "Dry run completed.")
                return 0

            self._confirm_before_mutation()
            if not opts.assume_yes:
                self._recover_cut_off_runs(confirmed=True)
            in_flight = self._prepare_mutation(
                parsed,
                matches,
                skipped_tags,
                exclusion_updates,
                exclusion_failures,
                lock,
            )

            # Record outcomes on the in-flight record as they happen, so an
            # interrupted run knows which removed entries to put back.
            stack_statuses = in_flight.stack_statuses
            stack_statuses.update(self._preflight_matching_stack_digests(matches))
            exclusion_statuses = in_flight.exclusion_statuses
            exclusion_statuses.update(self._apply_tag_exclusions([
                update for update in exclusion_updates
                if update.stack.index not in stack_statuses
            ]))
            exclusion_statuses.update({
                (update.stack.index, update.source_line): StackStatus("failure", "preflight-skipped")
                for update in exclusion_updates
                if update.stack.index in stack_statuses
            })
            self._update_matching_stacks(
                [
                    match for match in matches
                    if match.stack.index not in stack_statuses
                ],
                stack_statuses,
            )

            self._reconcile_pending_entries(
                in_flight.parsed,
                matches,
                stack_statuses,
                exclusion_updates,
                exclusion_statuses,
                lock,
            )
            self.in_flight_pending = None
            return self._finish_run(
                matches,
                stack_statuses,
                exclusion_updates,
                exclusion_statuses,
                exclusion_failures,
            )
        except (CommandError, ComposeDiscoveryError, LineSpecError, OwnerConfigError, WudLockError) as exc:
            self._abort_run(lock)
            raise UpdaterError(str(exc)) from exc
        except OSError as exc:
            self._abort_run(lock)
            raise UpdaterError(f"Filesystem operation failed: {exc}") from exc
        except (sqlite3.Error, db.DatabaseError) as exc:
            self._abort_run(lock)
            raise UpdaterError(f"Could not update audit database: {exc}") from exc
        except BaseException:
            # UpdaterError, KeyboardInterrupt, and unexpected errors.
            self._abort_run(lock)
            raise
        finally:
            updater_audit.close_audit(self)
            lock.close()

    def _handle_no_matches(
        self,
        parsed: ParsedWudFile,
        excluded_tags: ParsedWudFile,
        matches: Sequence[Match],
        skipped_tags: Sequence[WudTarget],
        exclusion_failures: Sequence[tuple[WudTarget, str]],
    ) -> int:
        status = "failure" if exclusion_failures else "success"
        if not self.options.dry_run:
            audit_parsed = self._audit_parsed_file(
                parsed,
                [target.line_no for target in excluded_tags.targets],
            )
            updater_audit.start_audit(self, audit_parsed)
            updater_audit.mark_unmatched_pending(
                self,
                audit_parsed,
                matches,
                skipped_tags,
            )
            self._mark_tag_exclusion_failures(exclusion_failures)
            updater_audit.finish_audit_run(self, status)
        self.log.info("No stacks matched the list; nothing to do.")
        self._progress(
            "preflight",
            status,
            "No Compose stacks matched the selected pending entries.",
        )
        self._progress(
            "completion",
            status,
            "Updater finished without matching a stack.",
        )
        return 1 if exclusion_failures else 0

    def _run_preflight_checks(
        self,
        parsed: ParsedWudFile,
        matches: Sequence[Match],
        skipped_tags: Sequence[WudTarget],
        exclusion_matches: Sequence[Match],
        exclusion_updates: Sequence[TagExclusionUpdate],
    ) -> int | None:
        opts = self.options
        if not self._validate_tag_update_plan(matches):
            self._progress(
                "preflight",
                "failure",
                TAG_UPDATE_PLAN_VALIDATION_FAILED,
                matches=matches,
            )
            return 1
        if not self._validate_digest_pin_plan(matches):
            self._progress(
                "preflight",
                "failure",
                "Digest-pin plan validation failed.",
                matches=matches,
            )
            return 1
        if not self._validate_digest_unpin_plan(matches):
            self._progress(
                "preflight",
                "failure",
                "Digest-unpin plan validation failed.",
                matches=matches,
            )
            return 1

        preflight_matches = _unique_matches(
            (
                *matches,
                *_tag_exclusion_preflight_matches(
                    exclusion_matches,
                    exclusion_updates,
                ),
            )
        )
        if not updater_preflight.validate_self_update_scope(self, preflight_matches):
            if opts.dry_run:
                return 1
            return self._finish_preflight_failure(
                self._audit_parsed_file(
                    parsed, [match.target.line_no for match in preflight_matches],
                ),
                preflight_matches,
                skipped_tags,
            )
        if not self._validate_compose_runtime_ports(preflight_matches):
            if opts.dry_run:
                self.log.warning(
                    "Dry-run only; reported Compose runtime port issue without mutating."
                )
            else:
                audit_parsed = self._audit_parsed_file(
                    parsed,
                    [match.target.line_no for match in preflight_matches],
                )
                self._progress(
                    "preflight",
                    "failure",
                    "Compose runtime port preflight failed.",
                    matches=preflight_matches,
                )
                return self._finish_preflight_failure(
                    audit_parsed,
                    preflight_matches,
                    skipped_tags,
                )
        if not self._validate_compose_bind_mount_paths(matches):
            if opts.dry_run:
                self.log.warning(
                    "Dry-run only; reported container bind-mount path issue without mutating."
                )
            else:
                self._progress(
                    "preflight",
                    "failure",
                    "Compose bind-mount preflight failed.",
                    matches=matches,
                )
                return self._finish_preflight_failure(parsed, matches, skipped_tags)
        recreated = matches
        if opts.recreate_excluded_services:
            recreated = _unique_matches((
                *matches,
                *_tag_exclusion_recreate_matches(exclusion_matches, exclusion_updates),
            ))
        if not updater_preflight.validate_recreate_settings(self, recreated):
            if opts.dry_run:
                self.log.warning(
                    "Dry-run only; reported a change to app data or settings without mutating."
                )
            else:
                return self._finish_preflight_failure(
                    self._audit_parsed_file(
                        parsed, [match.target.line_no for match in preflight_matches],
                    ),
                    preflight_matches,
                    skipped_tags,
                )
        if not self._validate_tag_manifests(matches):
            self._progress(
                "preflight",
                "failure",
                "Target image manifest validation failed.",
                matches=matches,
            )
            if opts.dry_run:
                return 1
            return self._finish_preflight_failure(parsed, matches, skipped_tags)
        return None

    def _prepare_mutation(
        self,
        parsed: ParsedWudFile,
        matches: Sequence[Match],
        skipped_tags: Sequence[WudTarget],
        exclusion_updates: Sequence[TagExclusionUpdate],
        exclusion_failures: Sequence[tuple[WudTarget, str]],
        lock: DirectoryLock,
    ) -> InFlightPending:
        opts = self.options
        remove_line_numbers = parse_line_spec(
            opts.remove_lines_before_run,
            len(parsed.lines),
            "--remove-lines-before-run",
        )
        in_flight_lines = sorted(
            {match.target.line_no for match in matches}
            | set(remove_line_numbers)
            | {update.source_line for update in exclusion_updates}
        )
        audit_lines = sorted(
            set(in_flight_lines)
            | {target.line_no for target, _reason in exclusion_failures}
        )
        audit_parsed = self._audit_parsed_file(parsed, audit_lines)
        updater_audit.start_audit(self, audit_parsed)
        updater_audit.mark_unmatched_pending(
            self,
            audit_parsed,
            matches,
            skipped_tags,
        )
        updater_audit.mark_removed_pending(
            self,
            audit_parsed,
            remove_line_numbers,
            matches,
        )
        updater_audit.mark_matched_pending(self, matches, status="in_progress")
        self._mark_tag_exclusions_pending(exclusion_updates)
        self._mark_tag_exclusion_failures(exclusion_failures)
        in_flight = InFlightPending(
            parsed=audit_parsed,
            matches=tuple(matches),
            exclusion_updates=tuple(exclusion_updates),
        )
        # Take the lock first: a lock timeout then means nothing was removed,
        # so an abort has nothing to put back.
        lock.acquire()
        try:
            self.in_flight_pending = in_flight
            wud_file.remove_lines_before_run(
                opts.wud_file,
                audit_parsed,
                in_flight_lines,
                lock=lock,
                owner=self.owner,
            )
        finally:
            lock.release()
        self.log.info("Removed in-flight WUD entries before update.")
        return in_flight

    def _update_matching_stacks(
        self,
        matches: Sequence[Match],
        stack_statuses: dict[int, StackStatus],
    ) -> None:
        for stack in _stacks_to_update(matches):
            stack_matches = [
                match for match in matches if match.stack.index == stack.index
            ]
            stack_statuses[stack.index] = self._update_stack(stack, stack_matches)

    def _abort_run(self, lock: DirectoryLock) -> None:
        """Clean up after a run that stopped before it could finish normally.

        Every step runs even when an earlier one fails, and the audit run is
        always finished. A failed step is not reported again because logging
        may be what failed (a hung-up terminal or a full disk); the error that
        stopped the run still propagates.
        """

        in_flight = self.in_flight_pending
        self.in_flight_pending = None
        try:
            if in_flight is not None:
                with contextlib.suppress(Exception):
                    self._restore_unfinished_pending(in_flight, lock)
                with contextlib.suppress(Exception):
                    self._record_finished_stacks(in_flight)
        finally:
            try:
                updater_audit.mark_interrupted_pending(self)
            finally:
                updater_audit.finish_audit_run(self, "failure", best_effort=True)

    def _restore_unfinished_pending(
        self,
        in_flight: InFlightPending,
        lock: DirectoryLock,
    ) -> None:
        # Stale digest entries are put back too; the next run reports them.
        unfinished = set(self._unfinished_pending_lines(
            in_flight.matches,
            in_flight.stack_statuses,
            in_flight.exclusion_updates,
            in_flight.exclusion_statuses,
        )) | set(self.partially_selected_line_numbers)
        if not unfinished:
            return
        wud_label = self.options.wud_file_label or str(self.options.wud_file)
        lines = ", ".join(str(line_no) for line_no in sorted(unfinished))
        try:
            wud_file.restore_failed_lines(
                self.options.wud_file,
                in_flight.parsed,
                sorted(unfinished),
                lock=lock,
                owner=self.owner,
            )
        except Exception as exc:  # noqa: BLE001 - the run is already failing.
            entries = "; ".join(
                line.raw
                for line in in_flight.parsed.lines
                if line.line_no in unfinished
            )
            self.log.error(
                f"The update stopped, and unfinished WUD entries on lines {lines} "
                f"could not be kept pending in {wud_label}: {exc}. Check that WUD "
                f"still lists these updates, and add them back by hand if it does "
                f"not: {entries}"
            )
            return
        self.log.warning(
            f"The update stopped; kept unfinished WUD entries on lines {lines} "
            f"pending in {wud_label}."
        )

    def _record_finished_stacks(self, in_flight: InFlightPending) -> None:
        """Keep history for stacks that finished before the run stopped."""

        statuses = in_flight.stack_statuses
        attempted = tuple(
            match for match in in_flight.matches if match.stack.index in statuses
        )
        failed_lines = sorted({
            match.target.line_no
            for match in attempted
            if statuses[match.stack.index].status != "success"
        })
        # Tag exclusions are applied together, so either all have a status or none.
        exclusion_updates = tuple(
            update
            for update in in_flight.exclusion_updates
            if (update.stack.index, update.source_line) in in_flight.exclusion_statuses
        )
        try:
            # All matches, so a line shared with an unattempted stack stays open.
            updater_audit.mark_successful_pending(self, in_flight.matches, statuses)
            # Attempted matches only, so the reason comes from the stack that failed.
            updater_audit.mark_failed_pending(self, attempted, statuses, failed_lines)
            self._mark_successful_tag_exclusions(
                exclusion_updates,
                in_flight.exclusion_statuses,
            )
            updater_audit.record_update_events(
                self,
                attempted,
                statuses,
                insert_event=db.insert_update_event,
            )
            updater_audit.record_known_images(self, attempted, statuses)
        except Exception as exc:  # noqa: BLE001 - the run is already failing.
            self.log.error(
                "The update stopped, and the stacks that finished before it "
                f"could not be added to the update history: {exc}"
            )

    def _preflight_matching_stack_digests(
        self,
        matches: Sequence[Match],
    ) -> dict[int, StackStatus]:
        stacks = _stacks_to_update(matches)
        stale_statuses: dict[int, StackStatus] = {}
        for stack in stacks:
            stack_matches = [
                match for match in matches if match.stack.index == stack.index
            ]
            status = self.lifecycle._preflight_stack_expected_digests(
                stack,
                stack_matches,
            )
            if status is not None:
                stale_statuses[stack.index] = status
        if not stale_statuses:
            return {}
        stale_lines = {
            line_no
            for _stack_index, line_no, _image in self.preflight_digest_outcomes.stale
        }
        viable_lines = {
            line_no
            for _stack_index, line_no, _image in self.preflight_digest_outcomes.viable
        }
        definitively_stale_lines = stale_lines - viable_lines
        integrity_failed_lines = {
            line_no
            for _stack_index, line_no, _image in self.preflight_digest_outcomes.failed
        }
        self.preflight_skipped_pending_line_numbers = {
            match.target.line_no for match in matches
            if match.stack.index in stale_statuses
        } - definitively_stale_lines - integrity_failed_lines
        return stale_statuses

    def _reconcile_pending_entries(
        self,
        audit_parsed: ParsedWudFile,
        matches: Sequence[Match],
        stack_statuses: Mapping[int, StackStatus],
        exclusion_updates: Sequence[TagExclusionUpdate],
        exclusion_statuses: Mapping[tuple[int, int], StackStatus],
        lock: DirectoryLock,
    ) -> None:
        opts = self.options
        wud_label = opts.wud_file_label or str(opts.wud_file)
        self._progress(
            "cleanup",
            "running",
            "Reconciling pending entries after the update attempt.",
            matches=matches,
        )
        failed_lines = self._unfinished_pending_lines(
            matches,
            stack_statuses,
            exclusion_updates,
            exclusion_statuses,
        )
        partial_lines = set(self.partially_selected_line_numbers)
        stale_failed_lines = (
            self._stale_pending_digest_line_numbers(matches, failed_lines)
            - partial_lines
        )
        restorable_failed_lines = [
            line_no
            for line_no in failed_lines
            if line_no not in stale_failed_lines
        ]
        restore_line_numbers = sorted(
            set(restorable_failed_lines) | partial_lines
        )
        if restore_line_numbers:
            wud_file.restore_failed_lines(
                opts.wud_file,
                audit_parsed,
                restore_line_numbers,
                lock=lock,
                owner=self.owner,
            )
        if failed_lines:
            if restorable_failed_lines:
                self.log.warning(f"Kept failed WUD entries pending in {wud_label}")
            if stale_failed_lines:
                self.log.warning(
                    f"Removed stale digest WUD entries from {wud_label} for: "
                    f"{self._service_keys_for_lines(matches, stale_failed_lines)}. "
                    "Refresh pending updates for these services before retrying."
                )
            self._mark_failed_lines_restored(restorable_failed_lines)
            updater_audit.mark_failed_pending(
                self,
                matches,
                stack_statuses,
                failed_lines,
            )
            cleanup_message = (
                "Failed entries were reconciled; stale digest entries were removed."
                if stale_failed_lines
                else "Restored failed entries to the pending file."
            )
            self._report_cleanup_failure(matches, failed_lines, cleanup_message)
        else:
            self._mark_failed_lines_restored(())
            if partial_lines:
                lines = ", ".join(str(line_no) for line_no in sorted(partial_lines))
                self.log.info(
                    "Retained partially selected WUD entries for unselected "
                    f"Compose stacks: lines {lines}."
                )
            else:
                self.log.info("Successful WUD entries were removed before update.")
            self._progress(
                "cleanup",
                "success",
                "Pending entries were reconciled.",
                matches=matches,
            )

    @staticmethod
    def _unfinished_pending_lines(
        matches: Sequence[Match],
        stack_statuses: Mapping[int, StackStatus],
        exclusion_updates: Sequence[TagExclusionUpdate],
        exclusion_statuses: Mapping[tuple[int, int], StackStatus],
    ) -> list[int]:
        """Return removed WUD lines whose stack or tag exclusion did not succeed."""

        failed_lines = _failed_line_numbers(matches, stack_statuses)
        failed_exclusion_lines = {
            update.source_line
            for update in exclusion_updates
            if exclusion_statuses.get(
                (update.stack.index, update.source_line),
                StackStatus("failure", "missing"),
            ).status
            != "success"
        }
        failed_lines.extend(sorted(failed_exclusion_lines))
        return failed_lines

    def _finish_run(
        self,
        matches: Sequence[Match],
        stack_statuses: Mapping[int, StackStatus],
        exclusion_updates: Sequence[TagExclusionUpdate],
        exclusion_statuses: Mapping[tuple[int, int], StackStatus],
        exclusion_failures: Sequence[tuple[WudTarget, str]],
    ) -> int:
        updater_audit.mark_successful_pending(self, matches, stack_statuses)
        self._mark_successful_tag_exclusions(exclusion_updates, exclusion_statuses)
        updater_audit.record_update_events(
            self,
            matches,
            stack_statuses,
            insert_event=db.insert_update_event,
        )
        updater_audit.record_known_images(self, matches, stack_statuses)

        fail_count = sum(
            1 for status in stack_statuses.values() if status.status != "success"
        ) + sum(
            1
            for status in exclusion_statuses.values()
            if status.status != "success" and status.reason != "preflight-skipped"
        ) + len(exclusion_failures)
        if fail_count or any(
            status.reason == "preflight-skipped" for status in exclusion_statuses.values()
        ):
            updater_audit.finish_audit_run(self, "failure")
            error_report = self._write_error_report()
            summary = self._failure_summary(fail_count, exclusion_updates, exclusion_statuses)
            if error_report is not None:
                self.log.error(
                    f"{summary} "
                    f"See log: {self.log_file}; error report: {error_report}"
                )
            else:
                self.log.error(
                    f"{summary} See log: {self.log_file}"
                )
            self._progress(
                "completion",
                "failure",
                summary,
                matches=matches,
            )
            return 1

        updater_audit.finish_audit_run(self, "success")
        self.log.info(f"Done. See log: {self.log_file}")
        self._progress(
            "completion",
            "success",
            "Updater completed successfully.",
            matches=matches,
        )
        return 0

def run_update_from_wud(
    options: UpdaterOptions,
    *,
    environ: Mapping[str, str] | None = None,
    command_runner: CommandRunner | None = None,
) -> int:
    try:
        return UpdateFromWudRunner(
            options,
            environ=environ,
            command_runner=command_runner,
        ).run()
    except (UpdaterError, OwnerConfigError, WudLockError) as exc:
        log_dir = options.log_dir
        try:
            log_dir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass
        print(f"[{updater_logging.timestamp()}] {exc}", file=sys.stderr)
        return 1
