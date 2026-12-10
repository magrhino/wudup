"""Which services a scheduled auto-update may change or recreate.

A scheduled run acts without anyone reviewing it, so it may only change
services that were selected for it, and only recreate services that also use
auto-update and are not held back. Anything else is refused, with a reason the
operator can read in History.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime

from .command import CommandError
from .compose import ComposeCli
from .db import (
    active_dependency_snooze_rows,
    active_release_skip_rows,
    active_snooze,
)
from .images import normalize_digest
from .plans import (
    DryRunPlan,
    PendingGroupingItem,
    PendingGroupingResult,
    PendingStackGroup,
)
from .web_wud_api import WudApiContainer


@dataclass(frozen=True)
class AutoUpdateScope:
    # Policy keys that name a service in more than one Compose stack.
    ambiguous_service_keys: frozenset[str] = frozenset()
    # Services a scheduled run may recreate alongside an updated one.
    recreatable_service_keys: frozenset[str] = frozenset()
    # Services that become recreatable once the services they wait for update.
    waits_for: Mapping[str, frozenset[str]] = field(default_factory=dict)

    def recreatable_with(self, updated_service_keys: Collection[str]) -> frozenset[str]:
        """Return what may be recreated while these services update.

        A dependency snooze ends when the service it waits for updates, so it
        must not block that update.
        """
        return self.recreatable_service_keys.union(
            key
            for key, waits in self.waits_for.items()
            if waits.issubset(updated_service_keys)
        )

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
            - self.recreatable_with(service_keys)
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
        may_recreate = selected | self.recreatable_with(selected)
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
    held_back.update(
        str(row["service_key"])
        for row in active_release_skip_rows(conn, service_keys=opted_in)
    )
    waits: dict[str, set[str]] = {}
    for row in map(dict, active_dependency_snooze_rows(conn, service_keys=opted_in)):
        waits.setdefault(str(row["service_key"]), set()).add(
            str(row["wait_for_service_key"])
        )
    available = opted_in - held_back - ambiguous
    return AutoUpdateScope(
        ambiguous_service_keys=ambiguous,
        recreatable_service_keys=frozenset(available - waits.keys()),
        waits_for={key: frozenset(waits[key]) for key in available & waits.keys()},
    )


def current_selection_ids(
    grouping: PendingGroupingResult,
    policy_service_keys: Collection[str],
    wud_containers: Iterable[WudApiContainer],
    compose: ComposeCli,
) -> frozenset[str]:
    """Return the pending updates whose services already run the new image.

    A pending line stays while any stack still needs it, so a stack that was
    already updated would otherwise be updated again at every slot. An update
    counts as done only when WUD reports the new digest for every container of
    its services; anything uncertain is left to run.
    """
    digests = {
        container.id: normalize_digest(container.local_digest)
        for container in wud_containers
        if container.id and container.local_digest
    }
    if not digests:
        return frozenset()
    return frozenset(
        item.selection_id
        for group in grouping.groups
        for item in group.items
        if item.digest
        and item.services
        and all(f"{group.name}/{name}" in policy_service_keys for name in item.services)
        and _runs_digest(group, item, digests, compose)
    )


def _runs_digest(
    group: PendingStackGroup,
    item: PendingGroupingItem,
    digests: Mapping[str, str],
    compose: ComposeCli,
) -> bool:
    wanted = normalize_digest(item.digest)
    for service in item.services:
        try:
            container_ids = compose.ps_quiet_checked(
                group.directory,
                group.compose_file,
                (service,),
                project_directory=group.project_directory or None,
                all_containers=True,
            )
        except CommandError:
            return False
        if not container_ids or any(digests.get(key) != wanted for key in container_ids):
            return False
    return True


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
