"""Why a pending update deserves attention, for release-notification digests.

Classifies each update as security-urgent, needs-review, worth-noting or routine
from its release notes, security assessment and version change. Discord copy and
delivery stay in web_discord; scheduling and history stay in
web_release_notifications.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from dataclasses import dataclass

from . import web_wud_api
from .release_note_models import ReleaseNoteInfo as ReleaseNoteRecord
from .release_note_models import ReleaseNoteLink as ReleaseNoteLinkRecord
from .release_note_models import (
    ReleaseSecurityAssessment as ReleaseSecurityRecord,
)
from .release_note_range import (
    INCLUDED_BREAKING_PREFIX,
    covered_releases_text,
    release_names,
)
from .release_note_upstreams import LINK_ONLY_PROVIDER
from .web_models import ReleaseNoteInfo, ReleaseNoteLink, ReleaseSecurityAssessment
from .wud_file import WudTarget, is_digest_target_line

# Notes arrive as cached release-note records or as WebUI response models.
NotificationReleaseNote = ReleaseNoteInfo | ReleaseNoteRecord

SEMVER_PARTS_RE = re.compile(
    r"(?<![\dA-Za-z.])v?(\d{1,10})[.](\d{1,10})(?:[.](\d{1,10}))?",
    re.ASCII,
)


@dataclass(frozen=True)
class _NotificationTarget:
    target: WudTarget
    service_key: str = ""
    wud_container_id: str = ""


def _is_digest_update(
    target: _NotificationTarget,
    metadata: web_wud_api.WudApiContainer | None,
) -> bool:
    return (
        str(getattr(metadata, "update_kind", "") or "") == "digest"
        or is_digest_target_line(target.target)
    )


def _notification_digest_reason(
    target: _NotificationTarget,
    note: NotificationReleaseNote,
    metadata: web_wud_api.WudApiContainer | None,
    *,
    current_version: str,
    target_version: str,
) -> tuple[str, str, str]:
    category, code, label = _current_digest_reason(
        target,
        note,
        metadata,
        current_version=current_version,
        target_version=target_version,
    )
    covered = covered_releases_text(note)
    if covered:
        label = f"{label}, {covered}"
    if note.included_incomplete:
        # Never call an update routine while releases in between are unchecked.
        if category in {"routine", "worth_noting"}:
            category, code = "needs_review", "release_range_incomplete"
        label = f"{label}, not all checked"
    if (
        not note.error
        or note.status not in {"ready", "not_found"}
        or note.provider == LINK_ONLY_PROVIDER
    ):
        return category, code, label
    # The last refresh failed, so these are kept notes. Never call them routine.
    if category in {"routine", "worth_noting"}:
        category, code = "needs_review", "release_notes_stale"
    return category, code, f"{label} (notes may be out of date)"


def _current_digest_reason(
    target: _NotificationTarget,
    note: NotificationReleaseNote,
    metadata: web_wud_api.WudApiContainer | None,
    *,
    current_version: str,
    target_version: str,
) -> tuple[str, str, str]:
    security_reason = _security_digest_reason(note.security)
    if security_reason is not None:
        return security_reason
    semver_diff = str(getattr(metadata, "semver_diff", "") or "").lower()
    if not semver_diff:
        semver_diff = _semver_diff(current_version, target_version)
    classification = getattr(note, "classification", None)
    change_type = str(getattr(classification, "change_type", "") or "")
    provider_prefix = "LSIO image update: " if note.provider == "lsio" else ""

    if note.breaking:
        return (
            "needs_review",
            "breaking_change",
            f"{provider_prefix}possible breaking change{_breaking_source(note)}",
        )
    if semver_diff == "major":
        return "needs_review", "major_bump", f"{provider_prefix}major version bump"
    status_reason = _release_note_status_reason(note, provider_prefix)
    if status_reason is not None:
        return status_reason
    lsio_reason = _lsio_digest_reason(note.provider, change_type)
    mutable_latest_reason = _mutable_latest_digest_reason(
        current_version,
        target_version,
        note.provider,
        lsio_reason,
    )
    if mutable_latest_reason is not None:
        return mutable_latest_reason
    if not _has_release_or_changelog_link(note.links):
        return (
            "needs_review",
            "release_link_missing",
            f"{provider_prefix}release or changelog link unavailable",
        )
    if lsio_reason is not None:
        return "worth_noting", *lsio_reason
    if note.provider == "lsio":
        return "worth_noting", "lsio_update", "LSIO image update"
    return _version_change_reason(target, metadata, semver_diff)


def _breaking_source(note: NotificationReleaseNote) -> str:
    """Name every flagged release when one before the offered one is flagged."""
    tags = [release.release_tag for release in note.included_releases if release.breaking]
    if not tags:
        return ""
    if any(
        not reason.startswith(INCLUDED_BREAKING_PREFIX) for reason in note.breaking_reasons
    ):
        tags.insert(0, note.release_tag)
    return f" in {release_names(tags)}"


def _release_note_status_reason(
    note: NotificationReleaseNote,
    provider_prefix: str,
) -> tuple[str, str, str] | None:
    """Return a needs-review reason when the release notes could not be shown."""
    if note.provider == LINK_ONLY_PROVIDER:
        return "needs_review", "release_notes_link_only", "release notes on upstream site"
    status_reasons = {
        "error": ("release_notes_error", "release-note lookup failed"),
        "unsupported": ("release_notes_unsupported", "release notes unsupported"),
        "missing": ("release_notes_missing", "release notes unavailable"),
        "not_found": ("release_notes_not_found", "matching release not found"),
    }
    if note.status in status_reasons:
        code, label = status_reasons[note.status]
        return "needs_review", code, f"{provider_prefix}{label}"
    return None


def _version_change_reason(
    target: _NotificationTarget,
    metadata: web_wud_api.WudApiContainer | None,
    semver_diff: str,
) -> tuple[str, str, str]:
    """Return the reason for an update whose release notes are available."""
    if semver_diff == "minor":
        return "worth_noting", "minor_bump", "minor update with release notes"
    if semver_diff == "patch":
        return "routine", "patch_bump", "patch update with release notes"
    if _is_digest_update(target, metadata):
        return "routine", "routine_digest", "image digest update"
    return "routine", "routine_update", "update metadata available"


def _security_digest_reason(
    security: ReleaseSecurityAssessment | ReleaseSecurityRecord,
) -> tuple[str, str, str] | None:
    if security.outcome == "verified_critical_high":
        advisory_label = ", ".join(security.advisory_ids[:3])
        label = f"{security.severity.title()} security update"
        if advisory_label:
            label = f"{label} ({advisory_label})"
        return "security_urgent", "verified_security", label
    if security.outcome == "needs_review":
        return "needs_review", "security_needs_review", "security update needs review"
    return None


def _mutable_latest_digest_reason(
    current_version: str,
    target_version: str,
    provider: str,
    lsio_reason: tuple[str, str] | None,
) -> tuple[str, str, str] | None:
    normalized_target = target_version.lower()
    if (
        current_version.lower() != "latest"
        and normalized_target != "latest"
        and not normalized_target.startswith("latest (")
    ):
        return None
    if provider != "lsio":
        return "needs_review", "mutable_latest", "mutable latest tag"
    if lsio_reason is None:
        return (
            "needs_review",
            "lsio_latest",
            "LSIO image update via mutable latest",
        )
    code, label = lsio_reason
    return "needs_review", code, f"{label} via mutable latest"


def _lsio_digest_reason(provider: str, change_type: str) -> tuple[str, str] | None:
    if provider != "lsio":
        return None
    return {
        "upstream_update": ("lsio_upstream", "LSIO/upstream release"),
        "image_rebuild": ("lsio_rebuild", "LSIO image rebuild"),
    }.get(change_type)


def _semver_diff(current_version: str, target_version: str) -> str:
    current_match = SEMVER_PARTS_RE.search(current_version)
    target_match = SEMVER_PARTS_RE.search(target_version)
    if current_match is None or target_match is None:
        return ""
    current = tuple(int(part or 0) for part in current_match.groups())
    target = tuple(int(part or 0) for part in target_match.groups())
    if target[0] != current[0]:
        return "major"
    if target[1] != current[1]:
        return "minor"
    if target[2] != current[2]:
        return "patch"
    return ""


def _has_release_or_changelog_link(
    links: Sequence[ReleaseNoteLink | ReleaseNoteLinkRecord],
) -> bool:
    return any(
        link.url
        and (
            "release" in link.kind.lower()
            or "changelog" in link.kind.lower()
            or "release" in link.label.lower()
            or "changelog" in link.label.lower()
        )
        for link in links
    )
