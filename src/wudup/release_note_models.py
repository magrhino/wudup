"""Shared release-note records and type aliases.

These existing dataclasses are re-exported by release_notes. A single definition
keeps providers, advisory assessment, and cache conversion independent of the
public orchestration module."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from .lsio_updates import LSIOUpdateClassification
from .wud_file import WudTarget

ReleaseNoteStatus = Literal[
    "cached",
    "ready",
    "missing",
    "unsupported",
    "not_found",
    "error",
]
ChangelogLookup = Literal["ok", "failed", "gone"]
ReleaseSecurityOutcome = Literal[
    "verified_critical_high",
    "needs_review",
    "ordinary",
]
ReleaseSecuritySeverity = Literal[
    "critical",
    "high",
    "moderate",
    "low",
    "unknown",
    "none",
]


@dataclass(frozen=True)
class ReleaseNoteLink:
    label: str
    url: str
    kind: str


@dataclass(frozen=True)
class ReleaseSecurityAssessment:
    outcome: ReleaseSecurityOutcome = "ordinary"
    severity: ReleaseSecuritySeverity = "none"
    reason_code: str = "no_security_signal"
    reason: str = "No security urgency signal was found in the release notes."
    advisory_ids: list[str] = field(default_factory=list)
    lookup_truncated: bool = False
    # At least one advisory request failed, whatever the outcome.
    lookup_failed: bool = False


@dataclass(frozen=True)
class ReleaseNoteInfo:
    line_no: int
    status: ReleaseNoteStatus
    provider: str
    image_repo: str
    upstream_repo: str
    release_tag: str = ""
    title: str = ""
    published_at: str = ""
    breaking: bool = False
    breaking_reasons: list[str] = field(default_factory=list)
    links: list[ReleaseNoteLink] = field(default_factory=list)
    # Last attempt, successful or not.
    refreshed_at: str = ""
    # With status "ready" or "not_found" (link-only notes aside): the last refresh
    # failed, so these are the last good notes and may be out of date.
    error: str = ""
    body: str = ""
    classification: LSIOUpdateClassification = field(
        default_factory=LSIOUpdateClassification
    )
    security: ReleaseSecurityAssessment = field(
        default_factory=ReleaseSecurityAssessment
    )
    # GitHub could not be asked for the upstream notes, so ``body`` is only the
    # LinuxServer part and the cache should look again soon.
    upstream_lookup_failed: bool = False
    # Set on a fresh result only, never cached. Unless "ok", ``body`` and the flags
    # miss the text of the changelog linked from the release: "failed" may work
    # later, "gone" will not.
    changelog_lookup: ChangelogLookup = "ok"


@dataclass(frozen=True)
class ReleaseNoteContext:
    line_no: int
    cache_key: str
    provider: str
    image_repo: str
    upstream_repo: str
    current_tag: str
    target_tag: str
    target_digest: str = ""
    error: str = ""
    # Links WUDup adds itself, such as the packaging repo of a mapped upstream.
    links: tuple[ReleaseNoteLink, ...] = ()


@dataclass(frozen=True)
class GitHubLatestCandidate:
    release_tag: str
    link_label: str
    link_url: str


ReleaseNoteSourceResolver = Callable[[WudTarget], str]
ReleaseNoteTargetTagResolver = Callable[[WudTarget], str]
