"""Derived post-update verification summaries for WebUI run details."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any, Literal

from .updater_lifecycle_rollback import (
    ROLLBACK_FAILED,
    ROLLBACK_HEALTHY,
    ROLLBACK_NEW_IMAGE,
    ROLLBACK_NOT_NEEDED,
    ROLLBACK_STOPPED,
)
from .updater_models import STALE_PENDING_DIGEST_REASON
from .web_models import (
    PendingUpdateRecord,
    RunEventRecord,
    RunVerificationContainerStatus,
    RunVerificationHealthStatus,
    RunVerificationImageStatus,
    RunVerificationItem,
    RunVerificationRollbackStatus,
    RunVerificationSummary,
    RunVerificationWudStatus,
)

_UNKNOWN_STATUSES = {"unknown", "failed", "timed_out", "service_disappeared"}

_FailedStep = Literal["prepare", "image", "recreate", "health", "unknown"]
# Updater failure phases; the ones not listed fail while preparing the Compose file.
_PHASE_STEPS: dict[str, _FailedStep] = {
    "pull": "image",
    "digest": "image",
    "compose-digest-pin": "image",
    "stop": "recreate",
    "up": "recreate",
    "unpause": "recreate",
    "health": "health",
}
_FAILED_STEP_IMAGE: dict[_FailedStep, RunVerificationImageStatus] = {
    "prepare": "not_updated",
    "image": "failed",
    "recreate": "pulled",
    "health": "pulled",
    "unknown": "failed",
}
_FAILED_STEP_CONTAINER: dict[_FailedStep, RunVerificationContainerStatus] = {
    "prepare": "not_attempted",
    "image": "not_attempted",
    "recreate": "failed",
    "health": "recreated",
    "unknown": "unknown",
}
_ROLLBACK_STATUSES: dict[str, RunVerificationRollbackStatus] = {
    ROLLBACK_HEALTHY: "rolled_back",
    ROLLBACK_STOPPED: "rolled_back",
    ROLLBACK_NEW_IMAGE: "not_rolled_back",
    ROLLBACK_FAILED: "failed",
}


def verification_from_run_records(
    pending_updates: Iterable[PendingUpdateRecord],
    events: Iterable[RunEventRecord],
) -> RunVerificationSummary:
    """Build per-line verification from persisted audit rows."""

    event_list = list(events)
    updates = list(pending_updates)
    matched_events = [_matching_event(update, event_list) for update in updates]
    identities_by_event: dict[int, set[tuple[str, str]]] = {}
    for update, event in zip(updates, matched_events):
        if event is not None:
            identities_by_event.setdefault(id(event), set()).add(
                (update.stack_name, update.service_name or update.image)
            )
    items = [
        _verification_item(
            update,
            event if event is not None and len(identities_by_event[id(event)]) == 1 else None,
        )
        for update, event in zip(updates, matched_events)
    ]
    needs_review_count = sum(1 for item in items if item.follow_up_needed)
    return RunVerificationSummary(
        status="needs_review" if needs_review_count else "verified",
        total_count=len(items),
        verified_count=len(items) - needs_review_count,
        needs_review_count=needs_review_count,
        items=items,
    )


def _verification_item(
    update: PendingUpdateRecord,
    event: RunEventRecord | None,
) -> RunVerificationItem:
    image_status = _image_status(update, event)
    container_status = _container_status(event)
    health_status = _health_status(event)
    wud_status = _wud_status(update)
    rollback_status = _rollback_status(event)
    follow_up_needed = _follow_up_needed(
        image_status,
        container_status,
        health_status,
        wud_status,
    )
    target_image = event.target_image if event else ""
    return RunVerificationItem(
        line_no=update.line_no,
        event_id=event.id if event else None,
        service_key=update.service_key,
        stack_name=update.stack_name,
        service_name=update.service_name,
        image=update.image,
        target_image=target_image,
        image_status=image_status,
        container_status=container_status,
        health_status=health_status,
        wud_status=wud_status,
        rollback_status=rollback_status,
        follow_up_needed=follow_up_needed,
        summary=_summary(
            image_status,
            container_status,
            health_status,
            wud_status,
            rollback_status,
            follow_up_needed,
        ),
    )


def _matching_event(
    update: PendingUpdateRecord,
    events: list[RunEventRecord],
) -> RunEventRecord | None:
    # Legacy rows may omit identity fields, but known identities must never conflict.
    events = [
        event for event in events
        if not (update.stack_name and event.stack_name and update.stack_name != event.stack_name)
        and not (update.service_name and event.service_name and update.service_name != event.service_name)
    ]
    for event in events:
        if (
            event.stack_name
            and event.service_name
            and event.stack_name == update.stack_name
            and event.service_name == update.service_name
        ):
            return event
    matches = [event for event in events if event.service_name and event.service_name == update.service_name]
    if matches:
        return matches[0] if len(matches) == 1 else None
    matches = [event for event in events if event.image and event.image == update.image]
    return matches[0] if len(matches) == 1 else None


def _image_status(
    update: PendingUpdateRecord,
    event: RunEventRecord | None,
) -> RunVerificationImageStatus:
    if event is not None and event.status != "success":
        return _FAILED_STEP_IMAGE[_failed_step(event)]
    if update.status == "failed":
        return "failed"
    if event is None:
        return "unknown"
    reason = _event_reason(event)
    if reason == "already-current":
        return "already_current"
    if _image_changed(event):
        return "new_image_running"
    if reason == "updated" and event.target_image and event.target_image != event.image:
        return "new_image_running"
    return "unknown"


def _container_status(event: RunEventRecord | None) -> RunVerificationContainerStatus:
    if event is None:
        return "unknown"
    if event.status != "success":
        return _FAILED_STEP_CONTAINER[_failed_step(event)]
    reason = _event_reason(event)
    if reason == "already-current":
        return "skipped"
    if reason == "updated":
        return "recreated"
    return "unknown"


def _health_status(event: RunEventRecord | None) -> RunVerificationHealthStatus:
    if event is None:
        return "unknown"
    reason = _event_reason(event)
    evidence = _event_metadata_string(event, "health_evidence")
    if event.status == "success":
        if reason == "already-current":
            return "skipped"
        if reason == "updated":
            if _event_metadata_string(event, "runtime_state_after") == "not-running":
                return "skipped"
            return "no_healthcheck" if evidence == "no_healthcheck" else "passed"
        return "unknown"
    step = _failed_step(event)
    if step == "unknown":
        return "unknown"
    if step != "health":
        return "not_attempted"
    if evidence == "service_disappeared":
        return "service_disappeared"
    return "timed_out" if reason == "health-failed" else "failed"


def _rollback_status(event: RunEventRecord | None) -> RunVerificationRollbackStatus:
    if event is None or event.status == "success":
        return "none"
    rollback = _event_metadata_string(event, "rollback")
    if rollback and rollback != ROLLBACK_NOT_NEEDED:
        # An unrecognized result must not read as a rollback that worked.
        return _ROLLBACK_STATUSES.get(rollback, "failed")
    return "unchanged" if _left_containers_alone(event) else "none"


def _failed_step(event: RunEventRecord) -> _FailedStep:
    """Return how far a failed update got, or unknown when it was not recorded.

    Runs from before ``recreate_started`` was stored could start containers
    after an early failure and recorded a failed health wait as a failed
    recreate, so only their health failures are certain.
    """
    phase = _event_metadata_string(event, "failure_phase")
    step = _PHASE_STEPS.get(phase, "prepare")
    if _left_containers_alone(event):
        return step if step == "image" else "prepare"
    if step == "health" or (not phase and _event_reason(event) == "health-failed"):
        return "health"
    if step == "recreate" and event.metadata.get("recreate_started") is True:
        return "recreate"
    return "unknown"


def _left_containers_alone(event: RunEventRecord) -> bool:
    return event.metadata.get("recreate_started") is False


def _wud_status(update: PendingUpdateRecord) -> RunVerificationWudStatus:
    if update.status == "resolved":
        if update.status_reason == "removed-before-run":
            return "removed_before_run"
        return "removed"
    if update.status == "failed":
        if update.status_reason == STALE_PENDING_DIGEST_REASON:
            return "stale_removed"
        return "restored"
    return "unknown"


def _follow_up_needed(
    image_status: RunVerificationImageStatus,
    container_status: RunVerificationContainerStatus,
    health_status: RunVerificationHealthStatus,
    wud_status: RunVerificationWudStatus,
) -> bool:
    return (
        image_status in _UNKNOWN_STATUSES | {"pulled", "not_updated"}
        or container_status in _UNKNOWN_STATUSES
        or health_status in _UNKNOWN_STATUSES
        or wud_status in {"restored", "stale_removed", "unknown"}
    )


def _image_changed(event: RunEventRecord) -> bool:
    if event.old_image_id and event.new_image_id and event.old_image_id != event.new_image_id:
        return True
    return bool(
        event.old_digest
        and event.new_digest
        and event.old_digest != event.new_digest
    )


def _event_reason(event: RunEventRecord) -> str:
    return _event_metadata_string(event, "reason")


def _event_metadata_string(event: RunEventRecord, key: str) -> str:
    value: Any = event.metadata.get(key)
    return value if isinstance(value, str) else ""


def _summary(
    image_status: RunVerificationImageStatus,
    container_status: RunVerificationContainerStatus,
    health_status: RunVerificationHealthStatus,
    wud_status: RunVerificationWudStatus,
    rollback_status: RunVerificationRollbackStatus,
    follow_up_needed: bool,
) -> str:
    if follow_up_needed:
        return _FOLLOW_UP_SUMMARIES[rollback_status]
    parts = [
        _IMAGE_LABELS[image_status],
        _CONTAINER_LABELS[container_status],
        _HEALTH_LABELS[health_status],
        _WUD_LABELS[wud_status],
    ]
    return ", ".join(parts) + "."


_FOLLOW_UP_SUMMARIES: dict[RunVerificationRollbackStatus, str] = {
    "none": "Manual review needed.",
    "unchanged": "The update failed before the app was changed.",
    "not_rolled_back": (
        "The update failed and the app is still on the new version. "
        "Manual review needed."
    ),
    "rolled_back": "The update failed and was rolled back to the previous version.",
    "failed": "The update failed and could not be rolled back. Manual review needed.",
}
_IMAGE_LABELS = {
    "new_image_running": "new image running",
    "already_current": "image already current",
    "failed": "image update failed",
    "unknown": "image state unknown",
}
_CONTAINER_LABELS = {
    "recreated": "container recreated",
    "skipped": "recreate skipped",
    "failed": "container recreate failed",
    "unknown": "container state unknown",
}
_HEALTH_LABELS = {
    "passed": "health passed",
    "no_healthcheck": "running with no health check",
    "skipped": "health skipped",
    "timed_out": "health timed out",
    "service_disappeared": "service disappeared",
    "failed": "health failed",
    "unknown": "health unknown",
}
_WUD_LABELS = {
    "removed": "WUD line removed",
    "restored": "WUD line restored",
    "stale_removed": "stale WUD line removed",
    "removed_before_run": "WUD line removed before run",
    "unknown": "WUD line state unknown",
}
