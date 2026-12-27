"""Tag-exclusion planning and application helpers for the updater."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from . import compose_rewrite, updater_audit
from .command import CommandError
from .compose import (
    COMPOSE_RUNTIME_FORMAT,
    COMPOSE_RUNTIME_STATE_FORMAT,
    ComposeRuntimeServiceKey,
    ComposeStack,
    compose_override_files_message,
    compose_project_file_sets,
    compose_runtime_extra_config_files,
    compose_runtime_project_shared,
    compose_runtime_service_keys,
    compose_runtime_service_states,
)
from .db import active_tag_exclusion_rules
from .images import (
    docker_hub_official_repo_keys,
    image_has_tag,
    image_matches_resolved_target,
    image_repo_ref,
    image_with_tag,
    repo_key,
    same_docker_hub_official_image,
)
from .updater_lifecycle import INACTIVE_CONTAINER_STATES
from .updater_matching import (
    _expand_network_mode_services,
    _first_match_by_line,
    _network_mode_providers,
    _ordered_unique,
    _services_for_image,
)
from .updater_models import (
    ComposeTagRewriteError,
    Match,
    StackStatus,
    TagExclusionUpdate,
)
from .updater_planning import (
    _tag_exclusion_updates_by_stack,
    _unique_tag_exclusion_updates,
)
from .wud_file import ParsedWudFile, WudTarget


def print_tag_exclusions(runner: Any, parsed: ParsedWudFile) -> None:
    if not parsed.targets:
        return
    runner.log.info("Tag exclusions requested:")
    for target in parsed.targets:
        if target.desired_tag:
            desired_image = image_with_tag(target.first, target.desired_tag)
            runner.log.info(
                f"  line {target.line_no}: exclude {target.desired_tag} "
                f"for {desired_image}"
            )
        else:
            runner.log.info(f"  line {target.line_no}: cannot exclude {target.first}")


def print_tag_exclusion_plan(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
    failures: Sequence[tuple[WudTarget, str]],
) -> None:
    if updates:
        runner.log.info("Tag exclusions to write:")
        seen: set[tuple[str, str, str, str]] = set()
        for update in updates:
            key = (update.stack.name, update.service, update.image_repo, update.tag)
            if key in seen:
                continue
            seen.add(key)
            runner.log.info(
                f"  [{update.stack.name}] {update.service}: "
                f"exclude {update.tag} for {update.image_repo} "
                f"({update.scope})"
            )
    for target, reason in failures:
        runner.log.warning(
            f"Tag exclusion for line {target.line_no} could not be planned: "
            f"{reason}"
        )


def build_tag_exclusion_matches(
    runner: Any,
    parsed: ParsedWudFile,
    stacks: Sequence[ComposeStack],
) -> tuple[list[Match], list[tuple[WudTarget, str]]]:
    container_images = _container_images_by_name(runner)
    matches: list[Match] = []
    failures: list[tuple[WudTarget, str]] = []
    seen: set[tuple[int, int, str, str, str]] = set()

    for target in parsed.targets:
        if not target.desired_tag:
            failures.append((target, "not-a-tag-update"))
            continue

        resolved, allow_repo = _resolve_tag_exclusion_target(target, container_images)
        target_matches = _tag_exclusion_matches_for_target(
            target,
            resolved,
            allow_repo,
            stacks,
        )
        _append_unique_matches(matches, target_matches, seen)

        if not target_matches:
            failures.append((target, "unmatched"))

    matches.sort(key=_match_sort_key)
    return matches, failures


def _container_images_by_name(runner: Any) -> dict[str, str]:
    return {item.name: item.image for item in runner.docker.try_container_images()}


def _resolve_tag_exclusion_target(
    target: WudTarget,
    container_images: Mapping[str, str],
) -> tuple[str, bool]:
    resolved = container_images.get(target.first, target.first)
    allow_repo = target.allow_repo or resolved != target.first or not image_has_tag(resolved)
    return resolved, allow_repo


def _tag_exclusion_matches_for_target(
    target: WudTarget,
    resolved: str,
    allow_repo: bool,
    stacks: Sequence[ComposeStack],
) -> list[Match]:
    matches: list[Match] = []
    for stack in stacks:
        for image in stack.images:
            matches.extend(
                Match(stack, target, resolved, image, service)
                for service in _tag_exclusion_services_for_image(
                    stack,
                    image,
                    resolved,
                    allow_repo,
                )
            )
    return matches


def _tag_exclusion_services_for_image(
    stack: ComposeStack,
    image: str,
    resolved: str,
    allow_repo: bool,
) -> tuple[str, ...]:
    if not image_matches_resolved_target(image, resolved, allow_repo):
        return ()
    return _services_for_image(stack.service_images, image)


def _append_unique_matches(
    matches: list[Match],
    candidates: Sequence[Match],
    seen: set[tuple[int, int, str, str, str]],
) -> None:
    for match in candidates:
        key = _match_dedupe_key(match)
        if key in seen:
            continue
        matches.append(match)
        seen.add(key)


def _match_dedupe_key(match: Match) -> tuple[int, int, str, str, str]:
    return (
        match.stack.index,
        match.target.line_no,
        match.resolved,
        match.compose_image,
        match.service,
    )


def _match_sort_key(match: Match) -> tuple[int, int, str, str, str, str]:
    return (
        match.stack.index,
        match.target.line_no,
        match.target.first,
        match.resolved,
        match.compose_image,
        match.service,
    )


def plan_tag_exclusions(
    runner: Any,
    matches: Sequence[Match],
    stacks: Sequence[ComposeStack],
) -> tuple[list[TagExclusionUpdate], list[tuple[WudTarget, str]]]:
    updates: list[TagExclusionUpdate] = []
    failures: list[tuple[WudTarget, str]] = []

    by_line = _first_match_by_line(matches)
    for line_no in sorted(by_line):
        first_match = by_line[line_no]
        line_matches = [match for match in matches if match.target.line_no == line_no]
        if not all(match.service for match in line_matches):
            failures.append((first_match.target, "service-unmapped"))
            continue

        image_repo = repo_key(first_match.resolved)
        repo_updates = runner._tag_exclusion_repo_updates(
            stacks,
            line_matches=line_matches,
        )
        if repo_updates:
            repo_reason = tag_exclusion_rewrite_error(runner, repo_updates)
            if not repo_reason:
                updates.extend(repo_updates)
                continue
            runner.log.warning(
                f"Tag exclusion for line {line_no} cannot be written to every "
                f"service using {image_repo}, so WUDup will only try the "
                f"service(s) on this line: {repo_reason}"
            )

        service_updates = _service_tag_exclusion_updates(runner, line_matches, line_no)
        if service_updates is None:
            failures.append((first_match.target, "compose-label-unsupported"))
        else:
            updates.extend(service_updates)

    return _unique_tag_exclusion_updates(updates), failures


def _service_tag_exclusion_updates(
    runner: Any,
    line_matches: Sequence[Match],
    line_no: int,
) -> list[TagExclusionUpdate] | None:
    """Return service-scoped updates for a line, or None if they cannot be written.

    Callers pass only matches whose Compose service is known.
    """

    service_updates = [
        TagExclusionUpdate(
            stack=match.stack,
            service=match.service,
            image=match.compose_image,
            image_repo=repo_key(match.compose_image),
            tag=match.target.desired_tag,
            source_line=line_no,
            scope="service",
        )
        for match in line_matches
    ]
    reason = tag_exclusion_rewrite_error(runner, service_updates)
    if reason:
        runner.log.warning(
            f"Tag exclusion for line {line_no} cannot be written: {reason}"
        )
        return None
    return service_updates


def tag_exclusion_repo_updates(
    stacks: Sequence[ComposeStack],
    *,
    line_matches: Sequence[Match],
) -> list[TagExclusionUpdate]:
    """Return updates for the services a line matches and others on its image."""

    line_image = line_matches[0].resolved
    target = line_matches[0].target
    matched = {
        (match.stack.index, match.service, match.compose_image)
        for match in line_matches
    }
    updates: list[TagExclusionUpdate] = []
    for stack in stacks:
        for service_image in stack.service_images:
            key = (stack.index, service_image.service, service_image.image)
            if key not in matched and not _line_image_covers(
                line_image, service_image.image
            ):
                continue
            updates.append(
                TagExclusionUpdate(
                    stack=stack,
                    service=service_image.service,
                    image=service_image.image,
                    image_repo=repo_key(line_image),
                    tag=target.desired_tag,
                    source_line=target.line_no,
                    scope="image_repo",
                )
            )
    return updates


def _line_image_covers(line_image: str, image: str) -> bool:
    """Return whether a line's repo-wide exclusion reaches a Compose image.

    An official Docker Hub image reaches only its own spellings, so a private
    registry's image of the same name keeps its updates.
    """

    if docker_hub_official_repo_keys(line_image):
        return same_docker_hub_official_image(
            image_repo_ref(line_image), image_repo_ref(image)
        )
    return repo_key(line_image) == repo_key(image)


def can_apply_tag_exclusions(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
) -> bool:
    return not tag_exclusion_rewrite_error(runner, updates)


def tag_exclusion_rewrite_error(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
) -> str:
    """Return why the exclusion labels cannot be rendered, or an empty string."""

    try:
        for stack, stack_updates in _tag_exclusion_updates_by_stack(updates).items():
            existing_exact_tags = runner._existing_exact_tag_exclusions(stack_updates)
            compose_rewrite.render_compose_tag_exclusions(
                stack.directory / stack.file,
                stack_updates,
                existing_exact_tags=existing_exact_tags,
            )
    except ComposeTagRewriteError as exc:
        return str(exc) or "the Compose labels cannot be rewritten safely."
    return ""


def apply_tag_exclusions(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
) -> dict[tuple[int, int], StackStatus]:
    statuses = {
        (update.stack.index, update.source_line): StackStatus("success", "tag-excluded")
        for update in updates
    }
    if not updates:
        return statuses

    successful_updates: list[TagExclusionUpdate] = []
    recreate = runner.options.recreate_excluded_services
    runtime_keys = _compose_runtime_keys(runner) if recreate else None
    for stack, stack_updates in _tag_exclusion_updates_by_stack(updates).items():
        # Refuse before writing labels so a stack that cannot be recreated is
        # not left with a wud.tag.exclude label its containers do not carry.
        refusal_reason = (
            _compose_file_refusal_reason(runner, stack, runtime_keys)
            if recreate else ""
        )
        if refusal_reason:
            _fail_stack_updates(statuses, stack_updates, refusal_reason)
            continue
        successful_updates.extend(
            _write_stack_tag_exclusions(runner, stack, stack_updates, statuses)
        )

    if recreate:
        runner._recreate_tag_exclusion_services(successful_updates, statuses)
    return statuses


def _fail_stack_updates(
    statuses: dict[tuple[int, int], StackStatus],
    stack_updates: Sequence[TagExclusionUpdate],
    reason: str,
) -> None:
    for update in stack_updates:
        statuses[(update.stack.index, update.source_line)] = StackStatus(
            "failure",
            reason,
        )


def _write_stack_tag_exclusions(
    runner: Any,
    stack: ComposeStack,
    stack_updates: Sequence[TagExclusionUpdate],
    statuses: dict[tuple[int, int], StackStatus],
) -> list[TagExclusionUpdate]:
    existing_exact_tags = runner._existing_exact_tag_exclusions(stack_updates)
    try:
        applied = compose_rewrite.apply_compose_tag_exclusions(
            stack.directory / stack.file,
            stack_updates,
            existing_exact_tags=existing_exact_tags,
        )
    except ComposeTagRewriteError as exc:
        runner.log.error(
            f"[{stack.name}] Could not safely write wud.tag.exclude: {exc}"
        )
        _fail_stack_updates(statuses, stack_updates, "tag-exclusion-label-failed")
        return []
    except OSError as exc:
        runner.log.error(f"[{stack.name}] Could not write wud.tag.exclude: {exc}")
        _fail_stack_updates(statuses, stack_updates, "tag-exclusion-label-failed")
        return []

    for item in applied:
        runner.log.info(
            f"[{stack.name}] Updated wud.tag.exclude for service "
            f"{item.service}: {', '.join(item.tags)}"
        )
    runner._record_tag_exclusion_rules(stack_updates)
    return _applied_tag_exclusion_updates(stack_updates, applied)


def _applied_tag_exclusion_updates(
    stack_updates: Sequence[TagExclusionUpdate],
    applied: Sequence[Any],
) -> list[TagExclusionUpdate]:
    applied_services = {item.service for item in applied}
    return [update for update in stack_updates if update.service in applied_services]


def existing_exact_tag_exclusions(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
) -> dict[str, set[str]]:
    existing: dict[str, set[str]] = {}
    if runner.audit_conn is None:
        return existing
    for update in updates:
        tags = existing.setdefault(update.service, set())
        # A rule may be saved under any spelling of an official Docker Hub image.
        for image_repo in {
            update.image_repo,
            *docker_hub_official_repo_keys(update.image),
        }:
            rows = active_tag_exclusion_rules(
                runner.audit_conn,
                image_repo=image_repo,
                service_key=update.service_key,
            )
            tags.update(str(row["tag"]) for row in rows)
    return existing


def record_tag_exclusion_rules(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
) -> None:
    updater_audit.record_tag_exclusion_rules(runner, updates)


def recreate_tag_exclusion_services(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
    statuses: dict[tuple[int, int], StackStatus],
) -> None:
    for stack, stack_updates in _tag_exclusion_updates_by_stack(updates).items():
        services = tuple(sorted({update.service for update in stack_updates}))
        network_providers = _network_mode_providers(stack.service_images)
        up_services, uses_network_provider = _expand_network_mode_services(
            services,
            network_providers,
        )
        missing_providers = runner._missing_network_mode_providers(
            stack,
            services,
            network_providers,
        )
        if missing_providers:
            up_services = _ordered_unique((*missing_providers, *up_services))
            uses_network_provider = True
        if _recreate_preserving_runtime_state(
            runner,
            stack,
            up_services,
            network_providers,
            no_deps=not uses_network_provider,
        ):
            continue
        for update in stack_updates:
            statuses[(update.stack.index, update.source_line)] = StackStatus(
                "failure",
                "tag-exclusion-recreate-failed",
            )


def _compose_runtime_keys(runner: Any) -> set[ComposeRuntimeServiceKey] | None:
    try:
        return compose_runtime_service_keys(
            runner.docker.ps_format(COMPOSE_RUNTIME_FORMAT, all_containers=True)
        )
    except CommandError as exc:
        runner.log.error(
            "Could not check how Compose projects were started, so "
            "wud.tag.exclude labels were not written and services were not "
            f"recreated. Check that Docker is reachable and retry. ({exc})"
        )
        return None


def _compose_file_refusal_reason(
    runner: Any,
    stack: ComposeStack,
    runtime_keys: set[ComposeRuntimeServiceKey] | None,
) -> str:
    """Return a failure reason when the stack must not be recreated, else ``""``.

    Also records stacks that share their project name with another Compose
    file set, so they are recreated without ``--remove-orphans``.
    """
    if runtime_keys is None:
        return "tag-exclusion-recreate-failed"
    extra_files = compose_runtime_extra_config_files(
        stack.project_directory or stack.directory,
        stack.file,
        stack.project_name,
        runtime_keys,
        compose_project_file_sets(runner.discovered_stacks, stack.project_name),
    )
    if not extra_files:
        if compose_runtime_project_shared(
            stack.project_directory or stack.directory,
            stack.file,
            stack.project_name,
            runtime_keys,
        ):
            runner.stacks_keeping_orphans.add(stack.index)
        return ""
    runner.log.error(
        f"[{stack.name}] {compose_override_files_message(stack.file, extra_files)} "
        "The wud.tag.exclude label was not written and services were not "
        "recreated."
    )
    return "compose-override-files"


def _recreate_preserving_runtime_state(
    runner: Any,
    stack: ComposeStack,
    services: Sequence[str],
    network_providers: Mapping[str, str],
    *,
    no_deps: bool,
) -> bool:
    """Recreate services so WUD sees new labels without starting stopped ones."""

    runtime = _tag_exclusion_runtime_state(runner, stack, services)
    if runtime is None:
        return False
    running, stopped = runtime
    blocked = _running_consumers_of_stopped_providers(
        running,
        stopped,
        network_providers,
    )
    if blocked:
        providers = _ordered_unique(
            tuple(network_providers[service] for service in blocked)
        )
        runner.log.error(
            f"[{stack.name}] Service(s) {' '.join(blocked)} are running but use "
            f"the network of {' '.join(providers)}, which is not running. A "
            "recreated container could not start without it, so WUDup did not "
            f"recreate service(s) {' '.join(services)}. The wud.tag.exclude label "
            "was written; start the network service and recreate the service(s) "
            "yourself so WUD sees the new label."
        )
        return False
    no_deps = no_deps or bool(stopped)
    if running and not runner.lifecycle._record_services_to_recreate(
        stack, running, with_dependencies=not no_deps
    ).ok:
        runner.log.error(
            f"[{stack.name}] The wud.tag.exclude label was written, but service(s) "
            f"{' '.join(services)} were not recreated; recreate them yourself so "
            "WUD sees the new label."
        )
        return False
    recreated = _recreate_services(runner, stack, running, stopped, no_deps=no_deps)
    runner.lifecycle._finish_stack_record(stack)
    return recreated


def _recreate_services(
    runner: Any,
    stack: ComposeStack,
    running: Sequence[str],
    stopped: Sequence[str],
    *,
    no_deps: bool,
) -> bool:
    runner.recreated_stacks.add(stack.index)
    if stopped:
        runner.log.info(
            f"[{stack.name}] Recreating stopped service(s) without starting them: "
            f"{' '.join(stopped)}"
        )
        if not runner.lifecycle._run_compose_up_no_start(stack, stopped).ok:
            return False
    if running:
        result = runner._run_compose_up(stack, running, no_deps=no_deps)
        if not result.ok or not (
            result.wait_handled or runner._wait_for_health(stack, running)
        ):
            return False
    if stopped:
        return runner.lifecycle._verify_services_stopped(stack, stopped).ok
    return True


def _running_consumers_of_stopped_providers(
    running: Sequence[str],
    stopped: Sequence[str],
    network_providers: Mapping[str, str],
) -> tuple[str, ...]:
    """Return running services whose network_mode provider will stay stopped."""

    unavailable = set(stopped)
    blocked: list[str] = []
    changed = True
    while changed:
        changed = False
        for service in running:
            if service in unavailable:
                continue
            if network_providers.get(service) in unavailable:
                unavailable.add(service)
                blocked.append(service)
                changed = True
    return tuple(blocked)


def _tag_exclusion_runtime_state(
    runner: Any,
    stack: ComposeStack,
    services: Sequence[str],
) -> tuple[tuple[str, ...], tuple[str, ...]] | None:
    """Split services into running and stopped, or log why that is unknown."""

    service_list = " ".join(services)
    try:
        if not stack.project_name:
            raise ValueError("Compose project identity is unavailable.")
        runtime_states = compose_runtime_service_states(
            runner.docker.ps_format(COMPOSE_RUNTIME_STATE_FORMAT, all_containers=True)
        )
    except (CommandError, ValueError) as exc:
        runner.log.error(
            f"[{stack.name}] Could not check the running state of service(s) "
            f"{service_list}, so WUDup did not recreate them. The wud.tag.exclude "
            "label was written; recreate them yourself so WUD sees the new label. "
            f"Details: {exc}"
        )
        return None
    running: list[str] = []
    stopped: list[str] = []
    for service in services:
        states = runner.lifecycle._compose_service_runtime_states(
            stack,
            service,
            runtime_states,
        )
        state_values = set(states)
        if len(states) > 1 or (
            state_values
            and state_values != {"running"}
            and not state_values <= INACTIVE_CONTAINER_STATES
        ):
            runner.log.error(
                f"[{stack.name}] Service {service} has more than one container or "
                "an unexpected state, so WUDup did not recreate it. The "
                "wud.tag.exclude label was written; recreate the service yourself "
                "so WUD sees the new label."
            )
            return None
        (running if state_values == {"running"} else stopped).append(service)
    return tuple(running), tuple(stopped)


def mark_tag_exclusions_pending(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
) -> None:
    updater_audit.mark_tag_exclusions_pending(runner, updates)


def mark_successful_tag_exclusions(
    runner: Any,
    updates: Sequence[TagExclusionUpdate],
    statuses: Mapping[tuple[int, int], StackStatus],
) -> None:
    updater_audit.mark_successful_tag_exclusions(runner, updates, statuses)


def mark_tag_exclusion_failures(
    runner: Any,
    failures: Sequence[tuple[WudTarget, str]],
) -> None:
    updater_audit.mark_tag_exclusion_failures(runner, failures)
