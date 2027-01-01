"""Drop breaking flags whose wording the installed version's notes already had.

Release notes are often cumulative, so an old migration note would flag every
later rebuild. This module looks up the installed release, only for notes that
are flagged for their wording, and keeps the flag whenever that release is
unknown or cannot be read. It never touches SQLite."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from dataclasses import replace
from typing import Any

from .lsio_updates import parse_lsio_tag
from .release_note_breaking import BREAKING_WORDING_REASON, has_breaking_wording
from .release_note_models import ReleaseNoteContext, ReleaseNoteInfo
from .release_note_providers import (
    GitHubAuthenticationError,
    GitHubClient,
    _fetch_lsio_upstream_release,
    _fetch_release,
    _github_release_link_tag,
    _object_or_none,
    _release_body_with_changelog,
)
from .release_tag_matching import image_tag_version

LOGGER = logging.getLogger(__name__)


def drop_installed_breaking_wording(
    context: ReleaseNoteContext,
    info: ReleaseNoteInfo,
    client: GitHubClient,
) -> ReleaseNoteInfo:
    """Return ``info`` without the wording reason when none of it is new.

    Flags of included releases are dropped the same way. Other reasons, such as a
    major version change, are kept."""

    if BREAKING_WORDING_REASON not in info.breaking_reasons and not any(
        release.breaking for release in info.included_releases
    ):
        return info
    try:
        installed_body, lookup_failed = _installed_notes(context, info, client)
    except (OSError, ValueError, GitHubAuthenticationError) as exc:
        LOGGER.warning(
            "Could not read the release notes of the installed version %s of %s, "
            "so this update stays marked as possibly breaking. WUDup checks again "
            "at the next release-note refresh. Detail: %s",
            context.current_tag,
            context.image_repo,
            exc,
        )
        return replace(info, installed_lookup_failed=True)
    info = replace(
        info,
        installed_lookup_failed=lookup_failed,
        included_releases=[
            replace(
                release,
                breaking=release.breaking
                and has_breaking_wording(release.body, installed_body),
            )
            for release in info.included_releases
        ],
    )
    if BREAKING_WORDING_REASON not in info.breaking_reasons or has_breaking_wording(
        info.body, installed_body
    ):
        return info
    reasons = [r for r in info.breaking_reasons if r != BREAKING_WORDING_REASON]
    return replace(info, breaking=bool(reasons), breaking_reasons=reasons)


def _installed_notes(
    context: ReleaseNoteContext,
    info: ReleaseNoteInfo,
    client: GitHubClient,
) -> tuple[str, bool]:
    """Return the installed release notes and whether a transient lookup failed."""

    if context.current_tag == context.target_tag:
        return "", False
    if context.provider == "lsio":
        return _installed_lsio_notes(context, info, client)
    # Moving tags such as ``latest`` name no version.
    if not image_tag_version(context.current_tag):
        return "", False
    release = _fetch_release(client, context.upstream_repo, context.current_tag)
    # The offered release itself says nothing about what is installed.
    if release is None or str(release.get("tag_name") or "") == info.release_tag:
        return "", False
    return _notes_text(client, context.upstream_repo, release)


def _installed_lsio_notes(
    context: ReleaseNoteContext,
    info: ReleaseNoteInfo,
    client: GitHubClient,
) -> tuple[str, bool]:
    # Only a full build tag (``-ls123``) names one release; version and branch
    # tags move between builds.
    current = parse_lsio_tag(context.current_tag)
    if current.kind != "build" or context.current_tag == _link_tag(info, "lsio_release"):
        return "", False
    release = _object_or_none(
        client.get_json(
            f"https://api.github.com/repos/{context.image_repo}/"
            f"releases/tags/{context.current_tag}"
        )
    )
    if release is None:
        return "", False
    notes = [str(release.get("body") or "")]
    lookup_failed = False
    if _link_tag(info, "github_release"):
        # The offered notes include the upstream release, so compare that too.
        upstream = _fetch_lsio_upstream_release(
            client, context.upstream_repo, current.upstream_version
        )
        if upstream is not None:
            body, lookup_failed = _notes_text(client, context.upstream_repo, upstream)
            notes.append(body)
    return "\n\n".join(notes), lookup_failed


def _link_tag(info: ReleaseNoteInfo, kind: str) -> str:
    return next(
        (_github_release_link_tag(link.url) for link in info.links if link.kind == kind),
        "",
    )


def _notes_text(
    client: GitHubClient, repo: str, release: Mapping[str, Any]
) -> tuple[str, bool]:
    body, _links, lookup_failed = _release_body_with_changelog(
        client, repo, str(release.get("body") or ""), str(release.get("tag_name") or "")
    )
    return body, lookup_failed
