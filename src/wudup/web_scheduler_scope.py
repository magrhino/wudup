"""Which services a scheduled auto-update may change or recreate.

A scheduled run acts without anyone reviewing it, so it may only change
services that were selected for it, and only recreate services that also use
auto-update and are not held back. Anything else is refused, with a reason the
operator can read in History.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterable
from dataclasses import dataclass
from datetime import datetime

from .db import (
    active_dependency_snooze_rows,
    active_release_skip_rows,
    active_snooze,
)
from .plans import DryRunPlan, PendingGroupingResult


@dataclass(frozen=True)
class AutoUpdateScope:
    # Policy keys that name a service in more than one Compose stack.
    ambiguous_service_keys: frozenset[str] = frozenset()
    # Services a scheduled run may recreate alongside an updated one.
    recreatable_service_keys: frozenset[str] = frozenset()

    def refusal(
        self,
        service_keys: Collection[str],
        runtime_service_keys: Collection[str],
    ) -> str:
        """Return why an update must not run unattended, or ``""``."""
        ambiguous = self.ambiguous_service_keys.intersection(service_keys)
        if ambiguous:
            return (
                f"More than one Compose stack provides {_names(ambiguous)}, so "
                "WUDup cannot tell which one the auto-update policy is for. "
                "Rename one of the stack folders, or apply the update from "
                "Pending updates."
            )
        if not set(service_keys).issubset(runtime_service_keys):
            return (
                f"WUDup could not determine which services updating "
                f"{_names(service_keys)} would recreate. Apply the update from "
                "Pending updates."
            )
        outside = (
            set(runtime_service_keys)
            - set(service_keys)
            - self.recreatable_service_keys
        )
        return outside_scope_reason(outside) if outside else ""

    def outside_selection(
        self,
        plan: DryRunPlan,
        selected_service_keys: Collection[str],
    ) -> frozenset[str]:
        """Return the services a plan would touch that it must not.

        Candidates are already filtered when they are selected; this is the
        last check on the plan itself before it is submitted.
        """
        selected = set(selected_service_keys) - self.ambiguous_service_keys
        may_recreate = selected | self.recreatable_service_keys
        outside: set[str] = set()
        for stack in plan.stacks:
            updated = {line.service for line in stack.lines}
            updated.update(stack.pull_services)
            for pin in stack.digest_pin_updates:
                updated.update(pin.services)
            for unpin in stack.digest_unpin_updates:
                updated.update(unpin.services)
            recreated = {*stack.services, *stack.stop_services}
            # An empty name means WUDup would act on the whole stack.
            if not recreated:
                recreated.add("")
            outside.update(_service_keys(stack.name, updated) - selected)
            outside.update(_service_keys(stack.name, recreated) - may_recreate)
        return frozenset(outside)


def load_auto_update_scope(
    conn: sqlite3.Connection,
    grouping: PendingGroupingResult,
    *,
    now_utc: datetime,
) -> AutoUpdateScope:
    ambiguous = grouping.ambiguous_service_keys
    rows = conn.execute(
        """
        SELECT service_key
        FROM service_policy
        WHERE auto_update = 1
          AND auto_update_time IS NOT NULL
        """
    ).fetchall()
    opted_in = {str(row["service_key"]) for row in rows}
    now_text = now_utc.replace(microsecond=0).isoformat()
    # Recreating a service can move it to an image that was already pulled, so
    # any snooze or skip keeps it out, not only one for the pending release.
    held_back = {
        key
        for key in opted_in
        if active_snooze(conn, service_key=key, now=now_text) is not None
    }
    for held_rows in (
        active_dependency_snooze_rows(conn, service_keys=opted_in),
        active_release_skip_rows(conn, service_keys=opted_in),
    ):
        held_back.update(str(row["service_key"]) for row in held_rows)
    return AutoUpdateScope(
        ambiguous_service_keys=ambiguous,
        recreatable_service_keys=frozenset(opted_in - held_back - ambiguous),
    )


def outside_scope_reason(service_keys: Iterable[str]) -> str:
    return (
        "The update would also change or recreate services that are not set to "
        f"auto-update, or are snoozed or skipped: {_names(service_keys)}. Turn on "
        "auto-update for them, or apply the update from Pending updates."
    )


def _service_keys(stack_name: str, services: Iterable[str]) -> set[str]:
    return {f"{stack_name}/{service or '(all services)'}" for service in services}


def _names(service_keys: Iterable[str]) -> str:
    return ", ".join(sorted(service_keys))
