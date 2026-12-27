"""What a failed release-note refresh does to notes WUDup already has.

Framework-free and network-free: words the failure for operators and keeps the
last good notes. A non-empty ``error`` on kept notes marks them as possibly out
of date and makes the cache retry on the short error interval."""

from __future__ import annotations

import urllib.error
from dataclasses import replace

from .release_note_models import (
    ReleaseNoteContext,
    ReleaseNoteInfo,
    ReleaseSecurityAssessment,
)
from .release_note_providers import (
    GITHUB_TOKEN_REJECTED_MESSAGE,
    GitHubAuthenticationError,
)
from .release_note_security import SECURITY_BACKFILL_FAILURE_REASON_CODE

# "not_found" is also an answer from GitHub, and its links are part of the
# notification key.
_KEPT_STATUSES = frozenset({"ready", "not_found"})


def can_keep_notes(cached: ReleaseNoteInfo) -> bool:
    """Return whether ``cached`` is worth keeping when a refresh fails."""

    return cached.status in _KEPT_STATUSES


def refresh_error_message(context: ReleaseNoteContext, exc: Exception) -> str:
    """Describe a failed fetch in plain language, with the raw detail last."""

    if isinstance(exc, GitHubAuthenticationError):
        return str(exc)
    if isinstance(exc, urllib.error.HTTPError):
        if exc.code in {403, 429}:
            reason = (
                "GitHub refused the request, usually because its rate limit was "
                "reached. Setting GITHUB_TOKEN raises the limit."
            )
        else:
            reason = f"GitHub answered with HTTP {exc.code}."
    elif isinstance(exc, OSError):
        reason = "GitHub could not be reached. Check the container's network and DNS."
    else:
        reason = "WUDup could not read GitHub's reply."
    return (
        f"Could not load release notes for {context.upstream_repo}. {reason} "
        "WUDup tries again after 15 minutes. "
        f"Detail: {type(exc).__name__}: {exc}"
    )


def incomplete_refresh_error(cached: ReleaseNoteInfo, info: ReleaseNoteInfo) -> str:
    """Return why ``info`` must not replace ``cached``, or "" when it may.

    Providers turn some failed requests into a weaker result instead of raising.
    For the same release, that result would drop flags WUDup already found."""

    if info.status == "error":
        return info.error
    if cached.status != "ready" or not _same_release(cached, info):
        return ""
    if info.upstream_lookup_failed and not cached.upstream_lookup_failed:
        return (
            f"Could not load the upstream release notes for {info.upstream_repo} "
            "from GitHub. WUDup tries again after 15 minutes."
        )
    if info.changelog_lookup_failed and _has_changelog(cached):
        return (
            f"Could not load the changelog linked from the {info.upstream_repo} "
            "release. WUDup tries again after 15 minutes."
        )
    if _verified_security_lost(cached.security, info.security):
        token_note = (
            f" {GITHUB_TOKEN_REJECTED_MESSAGE}"
            if GITHUB_TOKEN_REJECTED_MESSAGE in info.security.reason
            else ""
        )
        return (
            "Could not check every GitHub security advisory for the "
            f"{info.upstream_repo} release.{token_note} "
            "WUDup tries again after 15 minutes."
        )
    return ""


def keep_earlier_changelog(
    cached: ReleaseNoteInfo, info: ReleaseNoteInfo
) -> ReleaseNoteInfo:
    """Return ``info`` with the cached changelog text unless it has its own.

    The changelog may be gone, or the release edited so that it is no longer read.
    GitHub answered and still offers the same release, so the notes are not out of
    date, but dropping the text would silently clear its warnings. Release text edited
    since then is added, and flags found in either count, so an outdated warning can
    stay until the next release. Apply this before the security assessment, so
    advisories are still checked against the full text."""

    if (
        cached.status != "ready"
        or info.changelog_lookup_failed
        or _has_changelog(info)
        or cached.release_tag != info.release_tag
        or not _has_changelog(cached)
        or not _same_release(cached, info)
    ):
        return info
    # By paragraph, because LinuxServer notes have the changelog in the middle.
    new_text = [
        part for part in info.body.split("\n\n") if part.strip() not in cached.body
    ]
    reasons = list(dict.fromkeys([*info.breaking_reasons, *cached.breaking_reasons]))
    return replace(
        info,
        body="\n\n".join([*new_text, cached.body]),
        breaking=bool(reasons),
        breaking_reasons=reasons,
        links=[*info.links, *(link for link in cached.links if link.kind == "changelog")],
    )


def keep_last_good_notes(
    cached: ReleaseNoteInfo,
    error: str,
    timestamp: str,
    *,
    security_unknown: bool,
) -> ReleaseNoteInfo:
    """Return ``cached`` marked with the failed refresh.

    ``security_unknown`` is for rows stored before WUDup assessed security, whose
    default assessment must not read as a clean result."""

    kept = replace(cached, refreshed_at=timestamp, error=error)
    if cached.status != "ready" or not (
        security_unknown
        or cached.security.reason_code == SECURITY_BACKFILL_FAILURE_REASON_CODE
    ):
        return kept
    token_note = (
        f" {GITHUB_TOKEN_REJECTED_MESSAGE}"
        if GITHUB_TOKEN_REJECTED_MESSAGE in error
        else ""
    )
    return replace(
        kept,
        security=ReleaseSecurityAssessment(
            outcome="needs_review",
            severity="unknown",
            reason_code=SECURITY_BACKFILL_FAILURE_REASON_CODE,
            reason=(
                "Existing release metadata was preserved, but GitHub security "
                f"evidence could not be checked.{token_note}"
            ),
        ),
    )


def _verified_security_lost(
    cached: ReleaseSecurityAssessment, fresh: ReleaseSecurityAssessment
) -> bool:
    if cached.outcome != "verified_critical_high" or not fresh.lookup_failed:
        return False
    # A partial result can still be verified with a lower severity or fewer
    # advisories, which changes the notification key. Accept it only when the
    # cached one was partial too.
    return fresh.outcome != "verified_critical_high" or not cached.lookup_failed


def _has_changelog(info: ReleaseNoteInfo) -> bool:
    return any(link.kind == "changelog" for link in info.links)


def _same_release(cached: ReleaseNoteInfo, info: ReleaseNoteInfo) -> bool:
    # Providers put the release's own link first.
    return bool(
        cached.links and info.links and cached.links[0].url == info.links[0].url
    )
