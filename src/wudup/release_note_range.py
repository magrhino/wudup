"""Collect the releases between the installed and the offered version.

An update that jumps several versions also brings the changes of the releases in
between. This module lists a GitHub repository's releases once, picks the ones an
update includes, and flags breaking wording in them. It never touches SQLite and
does not apply to LinuxServer.io images, whose releases are classified separately."""

from __future__ import annotations

import logging
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any, Protocol

from .release_note_breaking import has_breaking_wording
from .release_note_changelog import ChangelogTooLargeError
from .release_note_models import (
    IncludedRelease,
    ReleaseNoteContext,
    ReleaseNoteInfo,
    ReleaseNoteLink,
)
from .release_note_providers import (
    GITHUB_RELEASE_MATCH_PER_PAGE,
    GitHubClient,
    _github_url,
    _object_list,
    _release_body_with_changelog,
)
from .release_tag_matching import (
    BUILD_SUFFIX_RE,
    image_tag_version,
    release_tag_version,
)

LOGGER = logging.getLogger(__name__)
# Together with the offered release itself, an update shows at most 25 releases.
INCLUDED_RELEASES_MAX = 24
# Releases may link to a changelog file per tag; read only a few of them.
INCLUDED_CHANGELOG_FILES_MAX = 5
# Release notes are read from the cache on every page load, so older notes that do
# not fit are left out and only linked. All checks run on the full text first.
INCLUDED_BODIES_MAX_CHARS = 60_000
INCLUDED_BREAKING_PREFIX = "Also included: "
_NAMED_RELEASES_MAX = 3
_TAG_DISPLAY_MAX_CHARS = 60
_VERSION_MAX_CHARS = 100
_VERSION_RE = re.compile(r"^(\d+(?:\.\d+)*)(.*)$", re.ASCII | re.DOTALL)
_PRERELEASE_RE = re.compile(
    r"^[-_.]?(?:alpha|beta|rc|pre|dev|nightly|canary|snapshot|unstable|edge|[ab](?=\d))",
    re.IGNORECASE | re.ASCII,
)
# ``-1`` is a numeric semver prerelease, as in ``release_tag_matching``.
_NUMERIC_PRERELEASE_RE = re.compile(r"^-\d+(?:\.\d+)*$", re.ASCII)
_SUFFIX_PART_RE = re.compile(r"\d+|[a-z]+", re.ASCII)
_PRERELEASE, _RELEASE, _POST_RELEASE = range(3)


@dataclass(frozen=True, order=True)
class _VersionKey:
    """Order of a version: ``1.2-rc1`` < ``1.2`` == ``1.2.0`` < ``1.2-hotfix1``."""

    numbers: tuple[int, ...]
    stage: int
    suffix: tuple[tuple[int, int, str], ...]
    # Orders builds of one version, but only where both sides name a build.
    build: int = field(default=0, compare=False)

    @property
    def named_prerelease(self) -> bool:
        """Whether the tag says so itself. Some projects use ``-1`` for a normal
        release, so a numeric suffix counts only when GitHub marks it."""

        return self.stage == _PRERELEASE and self.suffix[0][0] == 1

    def follows(self, other: _VersionKey) -> bool:
        if self == other:
            return 0 < other.build < self.build
        return self > other


class IncludedReleases(Protocol):
    """The part of a note, stored or in an API response, that names its releases."""

    @property
    def included_releases(self) -> Sequence[Any]: ...

    @property
    def included_truncated(self) -> bool: ...


class ListedReleaseClient(GitHubClient):
    """Answer release lookups from one listing of a repository's releases.

    The listing replaces the lookups by tag, so an update that needs the releases in
    between costs no more GitHub requests than one that does not. Everything the
    listing cannot answer goes to the wrapped client."""

    def __init__(self, client: GitHubClient, repo: str) -> None:
        # Attributes are resolved on use: lookups that never reach a changelog work
        # with any client exposing get_json.
        super().__init__(fetch_text=lambda url: client.get_text(url))
        self._client = client
        self._releases_url = f"https://api.github.com/repos/{repo}/releases"
        self.releases: list[dict[str, Any]] = []
        self.failed = False
        try:
            self.releases = _object_list(client.get_json(self._list_url))
        except (OSError, ValueError) as exc:
            self.failed = True
            LOGGER.warning(
                "Could not list the releases of %s, so its release notes may cover "
                "only the offered version. WUDup tries again after 15 minutes. "
                "Detail: %s",
                repo,
                exc,
            )

    @property
    def _list_url(self) -> str:
        return f"{self._releases_url}?per_page={GITHUB_RELEASE_MATCH_PER_PAGE}"

    @property
    def page_full(self) -> bool:
        return len(self.releases) >= GITHUB_RELEASE_MATCH_PER_PAGE

    def get_json(self, url: str) -> object:
        answer = self._listed_answer(url) if self.releases else None
        return self._client.get_json(url) if answer is None else answer

    def _listed_answer(self, url: str) -> object | None:
        if url == self._list_url:
            return self.releases
        tag = url.removeprefix(f"{self._releases_url}/tags/")
        if tag == url:
            return None
        for release in self.releases:
            if release.get("tag_name") == tag and not release.get("draft"):
                return release
        # A page that is not full lists every release.
        return None if self.page_full else {"message": "Not Found"}


def listed_release_client(
    context: ReleaseNoteContext, client: GitHubClient
) -> ListedReleaseClient | None:
    """List the releases for an update between two versions, or return None.

    Moving tags such as ``latest`` name no version, so they have no range."""

    if not has_release_range(context.provider, context.current_tag, context.target_tag):
        return None
    return ListedReleaseClient(client, context.upstream_repo)


def has_release_range(provider: str, current_tag: str, target_tag: str) -> bool:
    """Whether an update may include releases between its two versions."""

    current = _version_key(image_tag_version(current_tag))
    target = _version_key(image_tag_version(target_tag))
    return (
        provider == "github"
        and current is not None
        and target is not None
        and target.follows(current)
    )


def add_included_releases(
    context: ReleaseNoteContext,
    info: ReleaseNoteInfo,
    listing: ListedReleaseClient,
) -> ReleaseNoteInfo:
    """Return ``info`` with the releases between installed and offered version."""

    if listing.failed:
        return replace(info, included_lookup_failed=True)
    releases, truncated = select_included_releases(
        listing.releases,
        context.current_tag,
        info.release_tag,
        context.upstream_repo,
        page_full=listing.page_full,
    )
    if not releases and not truncated:
        return info
    files = _ChangelogFiles(listing)
    changelogs = GitHubClient(fetch_text=files.get_text)
    included: list[IncludedRelease] = []
    lookup_failed = False
    for release in releases:
        tag = str(release.get("tag_name") or "")
        refused = files.refused
        body, links, failed = _release_body_with_changelog(
            changelogs, context.upstream_repo, str(release.get("body") or ""), tag
        )
        lookup_failed |= failed
        included.append(
            IncludedRelease(
                release_tag=tag,
                title=str(release.get("name") or tag),
                published_at=str(
                    release.get("published_at") or release.get("created_at") or ""
                ),
                url=str(release.get("html_url") or ""),
                body=body,
                breaking=has_breaking_wording(body),
                has_changelog=bool(links),
                changelog_unread=failed or files.refused > refused,
            )
        )
    releases_url = f"{_github_url(context.upstream_repo)}/releases"
    return replace(
        info,
        included_releases=included,
        included_truncated=truncated,
        included_lookup_failed=lookup_failed,
        links=[*info.links, ReleaseNoteLink("All releases", releases_url, "release_list")],
    )


def select_included_releases(
    releases: Iterable[Mapping[str, Any]],
    current_tag: str,
    offered_release_tag: str,
    repo: str,
    *,
    page_full: bool = False,
) -> tuple[list[Mapping[str, Any]], bool]:
    """Return releases after ``current_tag`` and before the offered one, newest first.

    Prereleases count only when the offered release is one. The last value is true
    when the update may include more releases than returned."""

    current = _version_key(image_tag_version(current_tag))
    offered = _version_key(release_tag_version(offered_release_tag, repo))
    if current is None or offered is None or not offered.follows(current):
        return [], False
    listed = [
        (key, release)
        for release in releases
        if not release.get("draft")
        and (key := _listed_key(str(release.get("tag_name") or ""), repo)) is not None
    ]
    with_prereleases = offered.named_prerelease or any(
        release.get("prerelease") and release.get("tag_name") == offered_release_tag
        for _key, release in listed
    )
    in_range = [
        (key, release)
        for key, release in listed
        if key.follows(current)
        and release.get("tag_name") != offered_release_tag
        and (offered.follows(key) or _same_version(key, offered))
        and (
            with_prereleases
            or not (release.get("prerelease") or key.named_prerelease)
        )
    ]
    page_too_short = page_full and not _reaches_installed(
        [key for key, _release in listed], current, offered
    )
    # Stable, so releases of the same version stay in GitHub's newest-first order.
    in_range.sort(key=lambda item: (item[0], item[0].build), reverse=True)
    newest_first = [release for _key, release in in_range]
    return (
        newest_first[:INCLUDED_RELEASES_MAX],
        page_too_short or len(newest_first) > INCLUDED_RELEASES_MAX,
    )


def _same_version(key: _VersionKey, other: _VersionKey) -> bool:
    """Whether both name one version and nothing orders their builds."""

    return key == other and not (key.build and other.build)


def _reaches_installed(
    newest_first: list[_VersionKey], current: _VersionKey, offered: _VersionKey
) -> bool:
    """Whether a full page shows every release published since the installed version.

    An older version on the page proves nothing, because it may be a recent backport.
    The installed release may be one too: then a newer version line was published
    before it, and more of that line may be on the next page."""

    position = next(
        (
            index
            for index, key in enumerate(newest_first)
            if key == current and key.build in {0, current.build}
        ),
        None,
    )
    if position is None:
        return False
    # Within one version line, newer lines published earlier say nothing.
    same_line = (*current.numbers, 0, 0)[:2] == (*offered.numbers, 0, 0)[:2]
    return not any(
        key.follows(current) and not (same_line and key > offered)
        for key in newest_first[position + 1 :]
    )


def report_included_breaking(info: ReleaseNoteInfo) -> ReleaseNoteInfo:
    """Raise the breaking flag for included releases, naming them in one reason."""

    reasons = [
        reason
        for reason in info.breaking_reasons
        if not reason.startswith(INCLUDED_BREAKING_PREFIX)
    ]
    tags = [release.release_tag for release in info.included_releases if release.breaking]
    if tags:
        verb = "mentions" if len(tags) == 1 else "mention"
        reasons.append(
            f"{INCLUDED_BREAKING_PREFIX}{release_names(tags)} {verb} a migration, "
            "incompatibility, or removal."
        )
    return replace(info, breaking=bool(reasons), breaking_reasons=reasons)


def trim_included_bodies(info: ReleaseNoteInfo) -> ReleaseNoteInfo:
    """Leave out notes that do not fit, newest kept first; their link stays."""

    remaining = INCLUDED_BODIES_MAX_CHARS
    included: list[IncludedRelease] = []
    for release in info.included_releases:
        if len(release.body) > remaining:
            release = replace(release, body="", body_omitted=True)
        remaining -= len(release.body)
        included.append(release)
    return replace(info, included_releases=included)


def release_names(tags: list[str]) -> str:
    """Name a few releases for an operator message, such as ``v2, v1 and 3 more``."""

    names = [tag[:_TAG_DISPLAY_MAX_CHARS] for tag in tags]
    if len(names) > _NAMED_RELEASES_MAX:
        shown = ", ".join(names[:_NAMED_RELEASES_MAX])
        return f"{shown} and {len(names) - _NAMED_RELEASES_MAX} more"
    return " and ".join(
        part for part in (", ".join(names[:-1]), *names[-1:]) if part
    )


def covered_releases_text(note: IncludedReleases) -> str:
    """Say how many releases an update covers, or "" for a single release."""

    if not note.included_releases:
        return "may cover more releases" if note.included_truncated else ""
    count = len(note.included_releases) + 1
    at_least = "at least " if note.included_truncated else ""
    return f"covers {at_least}{count} releases"


class _ChangelogFiles:
    """Read each changelog file once, and only a few of them per update."""

    def __init__(self, client: GitHubClient) -> None:
        self._client = client
        self._results: dict[str, str | Exception] = {}
        # Reads WUDup declined because of a limit, so asking again would not help.
        self.refused = 0

    def get_text(self, url: str) -> str:
        if url not in self._results:
            if len(self._results) >= INCLUDED_CHANGELOG_FILES_MAX:
                self.refused += 1
                raise ChangelogTooLargeError(
                    "WUDup reads at most "
                    f"{INCLUDED_CHANGELOG_FILES_MAX} changelog files for one update"
                )
            try:
                self._results[url] = self._client.get_text(url)
            except Exception as exc:  # noqa: BLE001 - raised below for every release.
                self._results[url] = exc
        result = self._results[url]
        if isinstance(result, ChangelogTooLargeError):
            self.refused += 1
        if isinstance(result, Exception):
            raise result
        return result


def _listed_key(tag: str, repo: str) -> _VersionKey | None:
    # A major release may be tagged without dots, such as ``v3``.
    return _version_key(
        release_tag_version(tag, repo) or release_tag_version(f"{tag}.0", repo)
    )


def _version_key(version: str) -> _VersionKey | None:
    match = _VERSION_RE.match(version) if len(version) <= _VERSION_MAX_CHARS else None
    if match is None:
        return None
    numbers = [int(part) for part in match.group(1).split(".")]
    while numbers and numbers[-1] == 0:
        numbers.pop()
    suffix = match.group(2).lower()
    if not suffix or BUILD_SUFFIX_RE.match(suffix):
        build = int(suffix[1:]) if suffix else 0
        return _VersionKey(tuple(numbers), _RELEASE, (), build)
    parts = tuple(
        (0, int(part), "") if part.isdigit() else (1, 0, part)
        for part in _SUFFIX_PART_RE.findall(suffix)
    )
    prerelease = _PRERELEASE_RE.match(suffix) or _NUMERIC_PRERELEASE_RE.match(suffix)
    stage = _PRERELEASE if prerelease else _POST_RELEASE
    return _VersionKey(tuple(numbers), stage, parts)
