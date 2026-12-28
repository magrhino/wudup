"""Per-stack scope of pending updates shown in the WebUI.

WUD reports updates per container, but a pending line matches every stack that
uses the image. This owner removes stacks that already run the new image and
marks updates that would stop the Docker endpoint WUDup depends on.
"""

from __future__ import annotations

import logging
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import replace

from .command import CommandError
from .compose import ComposeCli
from .container_identity import docker_endpoint, resolve_docker_endpoint
from .docker_cli import DockerCli
from .images import normalize_digest
from .plans import PendingGroupingItem, PendingGroupingResult, PendingStackGroup
from .updater_self_scope import docker_endpoint_container_ids
from .web_scheduler_scope import current_selection_ids
from .web_wud_api import WudApiContainer

LOGGER = logging.getLogger(__name__)

_PROJECT_LABEL = "com.docker.compose.project"
_SERVICE_LABEL = "com.docker.compose.service"
_CONTAINER_SERVICE_FORMAT = (
    f'{{{{.ID}}}}\t{{{{.Label "{_PROJECT_LABEL}"}}}}\t{{{{.Label "{_SERVICE_LABEL}"}}}}'
)


def without_current_updates(
    grouping: PendingGroupingResult,
    wud_containers: Sequence[WudApiContainer],
    compose: ComposeCli,
    *,
    digest_pin_updates: bool,
) -> PendingGroupingResult:
    """Drop updates from stacks whose containers already run the new image.

    A line stays in every stack when dropping it would leave it in none: WUD
    still reports the update, so it must not disappear from the page. Nothing is
    dropped while digest pinning is on, because the Compose file of a stack that
    already runs the new image may still need its pin.
    """
    if digest_pin_updates:
        return grouping

    candidates = _reported_current(grouping, wud_containers)
    if not candidates:
        return grouping
    # WUD's labels only narrow the search; Compose confirms the containers.
    current = candidates.keys() & current_selection_ids(
        grouping, frozenset().union(*candidates.values()), wud_containers, compose,
    )
    still_needed = {
        item.line_no
        for group in grouping.groups
        for item in group.items
        if item.selection_id not in current
    }
    groups = (
        _group_with_items(
            group,
            tuple(
                item
                for item in group.items
                if item.selection_id not in current or item.line_no not in still_needed
            ),
        )
        for group in grouping.groups
    )
    return replace(grouping, groups=tuple(group for group in groups if group.items))


def _reported_current(
    grouping: PendingGroupingResult,
    wud_containers: Iterable[WudApiContainer],
) -> dict[str, set[str]]:
    """Return service keys by selection for updates WUD reports as installed."""

    running = {
        (
            container.labels.get(_PROJECT_LABEL, ""),
            container.labels.get(_SERVICE_LABEL, ""),
            normalize_digest(container.local_digest),
        )
        for container in wud_containers
        if container.local_digest
    }
    return {
        item.selection_id: {f"{group.name}/{service}" for service in item.services}
        for group in grouping.groups
        for item in group.items
        if item.selection_id
        and item.services
        and _changes_only_the_image(item)
        and all(
            (group.project_name, service, normalize_digest(item.digest)) in running
            for service in item.services
        )
    }


def _changes_only_the_image(item: PendingGroupingItem) -> bool:
    """Return False when the Compose file itself would still need an edit."""

    return (
        bool(item.digest)
        and not item.desired_tag
        and not any("@" in image for image in item.compose_images)
    )


def _group_with_items(
    group: PendingStackGroup,
    items: tuple[PendingGroupingItem, ...],
) -> PendingStackGroup:
    if len(items) == len(group.items):
        return group
    services = tuple(
        service
        for service in group.services
        if any(service in item.services for item in items)
    )
    return replace(
        group,
        items=items,
        services=services,
        services_label=", ".join(services),
        line_numbers=tuple(item.line_no for item in items),
    )


def with_docker_endpoint_services(
    grouping: PendingGroupingResult,
    docker: DockerCli,
    environ: Mapping[str, str],
    *,
    timeout_seconds: float,
) -> PendingGroupingResult:
    """Mark updates that would recreate the container serving ``DOCKER_HOST``.

    This only keeps them out of bulk selection. When the lookup fails they stay
    unmarked, and plan review and the apply preflight still block them.
    """

    endpoint = docker_endpoint(environ)
    pending = {
        (group.project_name, service)
        for group in grouping.groups
        for item in group.items
        for service in item.runtime_services
        if group.project_name
    }
    if endpoint is None or not pending:
        return grouping
    try:
        services_by_id = _pending_container_services(
            docker.ps_format(_CONTAINER_SERVICE_FORMAT, timeout_seconds=timeout_seconds),
            pending,
        )
        if not services_by_id:
            return grouping
        serving_ids = docker_endpoint_container_ids(
            docker,
            docker.containers_dns_details(
                tuple(services_by_id), timeout_seconds=timeout_seconds,
            ),
            resolve_docker_endpoint(endpoint),
            timeout_seconds=timeout_seconds,
        )
    except (CommandError, TypeError, ValueError):
        LOGGER.warning(
            "Could not check which pending update serves the Docker endpoint WUDup "
            "uses (DOCKER_HOST). It may be selectable on the Pending page, but plan "
            "review still blocks it. Check Docker access."
        )
        return grouping
    # `docker ps` prints short IDs; `docker inspect` returns full ones.
    serving = {
        service
        for container_id, service in services_by_id.items()
        if any(full_id.startswith(container_id) for full_id in serving_ids)
    }
    if not serving:
        return grouping
    return replace(
        grouping,
        groups=tuple(
            replace(
                group,
                items=tuple(
                    replace(
                        item,
                        docker_endpoint_services=tuple(
                            service
                            for service in item.runtime_services
                            if (group.project_name, service) in serving
                        ),
                    )
                    for item in group.items
                ),
            )
            for group in grouping.groups
        ),
    )


def _pending_container_services(
    rows: Iterable[str],
    pending: Collection[tuple[str, str]],
) -> dict[str, tuple[str, str]]:
    services: dict[str, tuple[str, str]] = {}
    for row in rows:
        fields = row.split("\t")
        if len(fields) == 3 and fields[0] and (fields[1], fields[2]) in pending:
            services[fields[0]] = (fields[1], fields[2])
    return services
