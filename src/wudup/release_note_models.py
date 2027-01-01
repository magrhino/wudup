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
class IncludedRelease:
    """A release between the installed and the offered version."""

    release_tag: str
    title: str = ""
    published_at: str = ""
    url: str = ""
    body: str = ""
    # The notes were checked but are too long to keep; ``url`` still has them.
    body_omitted: bool = False
    breaking: bool = False
    security_signal: bool = False
    # Kept beside the text, which may be too long to store.
    advisory_ids: list[str] = field(default_factory=list)
    # ``body`` has text from the changelog this release links to.
    has_changelog: bool = False
    # That changelog could not be read this time or was over the file limit, so the
    # checks did not see it.
    changelog_unread: bool = False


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
    # The offered release's linked changelog could not be fetched this time,
    # but asking again may work. Persisted to select the short cache interval.
    changelog_lookup_failed: bool = False
    # Releases after the installed version and before ``release_tag``, newest first.
    included_releases: list[IncludedRelease] = field(default_factory=list)
    # The update includes, or may include, more releases than listed above.
    included_truncated: bool = False
    # Those releases could not all be read, so the cache should look again soon.
    included_lookup_failed: bool = False
    # The installed release could not be fully read to compare breaking wording.
    installed_lookup_failed: bool = False

    @property
    def included_incomplete(self) -> bool:
        """Whether checks may have missed something in an included release."""

        return (
            self.included_truncated
            # Otherwise only changelogs failed, and those WUDup already had are fine.
            or (self.included_lookup_failed and not self.included_releases)
            or any(release.changelog_unread for release in self.included_releases)
        )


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
