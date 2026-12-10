"""What an update run records about one service's result.

The WebUI's verification labels read this metadata, so it has to say which step
failed, what state the service was left in, and whether the update was rolled
back.
"""

from __future__ import annotations

from typing import Any

from .updater_models import FailureRecord, Match, StackStatus


def event_metadata_for_match(
    runner: Any,
    match: Match,
    status: StackStatus,
) -> dict[str, Any]:
    metadata = {"reason": status.reason}
    metadata.update(_runtime_metadata_for_match(runner, match, status))
    if status.status == "success" and _lacks_healthcheck(runner, match):
        metadata["health_evidence"] = "no_healthcheck"
    failure = _failure_for_match(runner, match, status)
    if failure is None:
        return metadata
    metadata["failure_phase"] = failure.phase
    if failure.rollback:
        metadata["rollback"] = failure.rollback
    health_evidence = _health_evidence(failure)
    if health_evidence:
        metadata["health_evidence"] = health_evidence
    return metadata


def _runtime_metadata_for_match(
    runner: Any,
    match: Match,
    status: StackStatus,
) -> dict[str, Any]:
    runtime_state = runner.stack_runtime_states.get(match.stack.index)
    if runtime_state is None:
        return {}

    metadata: dict[str, Any] = {}
    stopped_services = runtime_state[1]
    verified_after = runner.stack_runtime_states_after.get(match.stack.index)
    after_running, after_stopped = verified_after or ((), ())
    if stopped_services:
        metadata["stopped_services_before"] = list(stopped_services)
        if verified_after is not None:
            metadata["stopped_services_after"] = list(after_stopped)
        elif status.status == "success":
            metadata["stopped_services_after"] = list(stopped_services)
    if match.service not in stopped_services:
        return metadata

    metadata["runtime_state_before"] = "not-running"
    if match.service in after_stopped:
        metadata["runtime_state_after"] = "not-running"
    elif match.service in after_running:
        metadata["runtime_state_after"] = "running"
    elif status.status == "success" and verified_after is None:
        metadata["runtime_state_after"] = "not-running"
    else:
        metadata["runtime_state_after"] = "unknown"
    return metadata


def _failure_for_match(
    runner: Any,
    match: Match,
    status: StackStatus,
) -> FailureRecord | None:
    for failure in reversed(runner.failures):
        if failure.reason != status.reason:
            continue
        if match in failure.matches:
            return failure
    return None


def _health_evidence(failure: FailureRecord) -> str:
    if not failure.health_details:
        return ""
    if "docker compose ps -q returned no containers" in failure.health_details:
        return "service_disappeared"
    if failure.reason == "health-failed":
        return "timed_out"
    return ""


def _lacks_healthcheck(runner: Any, match: Match) -> bool:
    """Return whether nothing but "the container is running" was checked."""
    unchecked = runner.services_without_healthcheck.get(match.stack.index, ())
    if match.service:
        return match.service in unchecked
    return any(
        item.service in unchecked
        for item in match.stack.service_images
        if item.image == match.compose_image
    )
