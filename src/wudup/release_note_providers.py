"""GitHub transport, source discovery, and GitHub/LinuxServer release lookup.

Owns request bounds, provider fallback order, and release classification. This
module does not access SQLite or decide cache freshness or security urgency."""

from __future__ import annotations

import http.client
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import Any

from .images import image_repo_ref
from .lsio_updates import (
    LSIOUpdateClassification,
    classify_lsio_update,
    normalize_lsio_version,
    parse_lsio_tag,
)
from .release_note_breaking import (
    BREAKING_RE,  # noqa: F401 - compatibility re-export
    BREAKING_WORDING_REASON,
    has_breaking_wording,
)
from .release_note_changelog import (
    changelog_failure_is_lasting,
    changelog_section_for_release,
    fetch_changelog_text,
)
from .release_note_models import (
    ReleaseNoteContext,
    ReleaseNoteInfo,
    ReleaseNoteLink,
)
from .release_tag_matching import (
    image_tag_version,
    match_release_by_version,
    release_tag_version,
)

DEFAULT_GITHUB_TIMEOUT_SECONDS = 6.0
LSIO_RELEASE_SCAN_MAX_PAGES = 10
GITHUB_RELEASE_MATCH_PER_PAGE = 100
LOGGER = logging.getLogger(__name__)
GITHUB_HOST = "github.com"
UPSTREAM_MAP_FILENAME = "upstreams.txt"
GITHUB_REPO_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
SEMVER_RE = re.compile(
    r"(?<![0-9A-Za-z])v?([0-9]+)(?:\.[0-9]+){1,3}"
    r"(?:[._-][0-9A-Za-z]+)*(?![0-9A-Za-z])"
)
COMPOSITE_UPSTREAM_RE = re.compile(r"^([vV]?\d+(?:\.\d+){1,3})_v?\d", re.ASCII)
GHSA_ID_RE = re.compile(
    r"^GHSA-[0-9a-z]{4}-[0-9a-z]{4}-[0-9a-z]{4}$",
    re.IGNORECASE | re.ASCII,
)
CVE_ID_RE = re.compile(r"^CVE-\d{4}-\d{4,}$", re.IGNORECASE | re.ASCII)
SECURITY_ADVISORY_FETCH_MAX = 4
GITHUB_TOKEN_REJECTED_MESSAGE = (
    "GitHub rejected the configured GITHUB_TOKEN (expired, revoked, or mistyped). "
    "Create a new token or remove GITHUB_TOKEN to use anonymous access, "
    "then restart WUDup. Cached release-note errors are retried after 15 minutes."
)


class GitHubAuthenticationError(RuntimeError):
    """GitHub rejected the configured token; the operator must replace or remove it."""


class GitHubClient:
    """Small GitHub Releases API client using only the standard library."""

    def __init__(
        self,
        *,
        token: str = "",
        timeout: float = DEFAULT_GITHUB_TIMEOUT_SECONDS,
        fetch_json: Callable[[str], object] | None = None,
        fetch_text: Callable[[str], str] | None = None,
    ) -> None:
        self.token = token
        self.timeout = timeout
        self._fetch_json = fetch_json
        self._fetch_text = fetch_text

    def get_text(self, url: str) -> str:
        """Fetch a raw changelog file; the token is never sent to the raw host."""

        return (self._fetch_text or fetch_changelog_text)(url)

    def get_json(self, url: str) -> object:
        if self._fetch_json is not None:
            return self._fetch_json(url)
        request = urllib.request.Request(
            url,
            headers={
                "Accept": "application/vnd.github+json",
                "User-Agent": "wudup-webui-release-notes/1.0",
                **({"Authorization": f"Bearer {self.token}"} if self.token else {}),
            },
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 404:
                return {"message": "Not Found"}
            if exc.code == 401 and self.token:
                raise GitHubAuthenticationError(
                    f"{GITHUB_TOKEN_REJECTED_MESSAGE} Detail: GitHub API returned "
                    f"HTTP 401 {exc.reason} for {url}."
                ) from exc
            raise
        except http.client.HTTPException as exc:
            # A cut-off reply is not an OSError, which callers treat as a failed
            # request.
            raise OSError(
                f"GitHub closed the connection before the reply for {url} was complete"
            ) from exc

    def repository_advisory(self, repo: str, advisory_id: str) -> object:
        if not _github_repo_valid(repo) or not GHSA_ID_RE.fullmatch(advisory_id):
            raise ValueError("invalid GitHub repository advisory lookup")
        return self.get_json(
            f"https://api.github.com/repos/{repo}/security-advisories/"
            f"{advisory_id.upper()}"
        )

    def global_advisory(self, advisory_id: str) -> object:
        if not GHSA_ID_RE.fullmatch(advisory_id):
            raise ValueError("invalid GitHub advisory lookup")
        return self.get_json(
            f"https://api.github.com/advisories/{advisory_id.upper()}"
        )

    def global_advisories_for_cve(self, cve_id: str) -> object:
        if not CVE_ID_RE.fullmatch(cve_id):
            raise ValueError("invalid CVE advisory lookup")
        query = urllib.parse.urlencode(
            {"cve_id": cve_id.upper(), "per_page": str(SECURITY_ADVISORY_FETCH_MAX)}
        )
        return self.get_json(f"https://api.github.com/advisories?{query}")


def detect_breaking(body: str, current_tag: str, release_tag: str) -> tuple[bool, list[str]]:
    reasons: list[str] = []
    if has_breaking_wording(body):
        reasons.append(BREAKING_WORDING_REASON)
    current_major = _semver_major(current_tag)
    release_major = _semver_major(release_tag)
    if (
        current_major is not None
        and release_major is not None
        and release_major > current_major
    ):
        reasons.append(f"Major version changes from {current_major} to {release_major}.")
    return bool(reasons), reasons


def _breaking_check_version(release_tag: str, repo: str) -> str:
    # A tag found by version matching may name its version without dots
    # (``curl-8_23_0``), which the major-version check cannot read; compare
    # the normalized version and keep the raw tag for display and links.
    return release_tag_version(release_tag, repo) or release_tag


def _release_body_with_changelog(
    client: GitHubClient,
    repo: str,
    body: str,
    release_tag: str,
) -> tuple[str, list[ReleaseNoteLink], bool]:
    """Append the linked changelog section when a release body only links to it.

    The last value is true when fetching that changelog may work later."""

    lookup_failed = False

    def fetch_text(url: str) -> str:
        nonlocal lookup_failed
        try:
            return client.get_text(url)
        except Exception as exc:
            lookup_failed = not changelog_failure_is_lasting(exc)
            raise

    # Resolve get_text only when a changelog link is fetched, so release lookups
    # that never reach a changelog work with any client exposing get_json.
    section = changelog_section_for_release(
        repo, body, release_tag, fetch_text=fetch_text
    )
    if section is None:
        return body, [], lookup_failed
    combined = "\n\n".join(part for part in (body.strip(), section.body) if part)
    links = [ReleaseNoteLink("Changelog", section.source_url, "changelog")]
    return combined, links, lookup_failed


def _github_release_link_tag(url: str) -> str:
    parsed = urllib.parse.urlsplit(url)
    if parsed.netloc.lower() != GITHUB_HOST:
        return ""
    marker = "/releases/tag/"
    if marker not in parsed.path:
        return ""
    tag = parsed.path.split(marker, 1)[1].strip("/")
    return urllib.parse.unquote(tag)


def _fetch_github_release_note(
    context: ReleaseNoteContext,
    client: GitHubClient,
    timestamp: str,
) -> ReleaseNoteInfo:
    release = _fetch_release(client, context.upstream_repo, context.target_tag)
    if release is None:
        project_url = _project_url(client, context.upstream_repo)
        return ReleaseNoteInfo(
            line_no=context.line_no,
            status="not_found",
            provider=context.provider,
            image_repo=context.image_repo,
            upstream_repo=context.upstream_repo,
            release_tag=context.target_tag,
            title=f"{context.upstream_repo} releases",
            links=[ReleaseNoteLink("GitHub project", project_url, "github_project")],
            refreshed_at=timestamp,
        )
    release_tag = str(release.get("tag_name") or "")
    body, changelog_links, changelog_lookup_failed = _release_body_with_changelog(
        client, context.upstream_repo, str(release.get("body") or ""), release_tag
    )
    breaking, reasons = detect_breaking(
        body,
        context.current_tag,
        _breaking_check_version(release_tag, context.upstream_repo),
    )
    return ReleaseNoteInfo(
        line_no=context.line_no,
        status="ready",
        provider=context.provider,
        image_repo=context.image_repo,
        upstream_repo=context.upstream_repo,
        release_tag=release_tag,
        title=str(release.get("name") or release_tag),
        published_at=str(release.get("published_at") or release.get("created_at") or ""),
        breaking=breaking,
        breaking_reasons=reasons,
        links=[
            ReleaseNoteLink(
                "GitHub release",
                str(release.get("html_url") or _github_url(context.upstream_repo)),
                "github_release",
            ),
            *changelog_links,
        ],
        refreshed_at=timestamp,
        body=body,
        changelog_lookup_failed=changelog_lookup_failed,
    )


def _fetch_lsio_release_note(
    context: ReleaseNoteContext,
    client: GitHubClient,
    timestamp: str,
) -> ReleaseNoteInfo:
    lsio_release = _fetch_lsio_release(client, context)
    if lsio_release is None:
        return ReleaseNoteInfo(
            line_no=context.line_no,
            status="error",
            provider=context.provider,
            image_repo=context.image_repo,
            upstream_repo=context.upstream_repo,
            refreshed_at=timestamp,
            error=f"LSIO release not found for {context.image_repo}",
            classification=_classify_context(context),
        )
    lsio_body = str(lsio_release.get("body") or "")
    lsio_tag = str(lsio_release.get("tag_name") or "")
    upstream_version = _lsio_context_upstream_version(context, lsio_body, lsio_tag)
    classification = _classify_context(
        context,
        lsio_tag=lsio_tag,
        upstream_version=upstream_version,
    )
    links = [
        ReleaseNoteLink(
            "LSIO release",
            str(lsio_release.get("html_url") or _github_url(context.image_repo)),
            "lsio_release",
        )
    ]
    breaking, reasons = detect_breaking(lsio_body, context.current_tag, lsio_tag)
    lsio_info = ReleaseNoteInfo(
        line_no=context.line_no,
        status="ready",
        provider=context.provider,
        image_repo=context.image_repo,
        upstream_repo=context.upstream_repo,
        release_tag=lsio_tag,
        title=str(lsio_release.get("name") or lsio_tag),
        published_at=str(
            lsio_release.get("published_at")
            or lsio_release.get("created_at")
            or ""
        ),
        breaking=breaking,
        breaking_reasons=reasons,
        links=links,
        refreshed_at=timestamp,
        body=lsio_body,
        classification=classification,
    )
    if context.upstream_repo == context.image_repo or _lsio_only_update(
        context, classification
    ):
        return lsio_info
    # The upstream release only enriches an LSIO note that was already found,
    # so a failed GitHub request must not replace that note with an error.
    # A rejected GITHUB_TOKEN is a RuntimeError and still propagates.
    try:
        upstream_release = _fetch_lsio_upstream_release(
            client, context.upstream_repo, upstream_version
        )
    except (OSError, ValueError) as exc:
        LOGGER.warning(
            "Could not look up the GitHub release for %s upstream version %s; "
            "using the LinuxServer release notes without upstream notes, unless "
            "WUDup already has both. "
            "WUDup asks again at a later release-note refresh. "
            "Detail: %s",
            context.upstream_repo,
            upstream_version,
            exc,
        )
        return replace(lsio_info, upstream_lookup_failed=True)
    if upstream_release is None:
        return lsio_info
    release_tag = str(upstream_release.get("tag_name") or "")
    body, changelog_links, changelog_lookup_failed = _release_body_with_changelog(
        client,
        context.upstream_repo,
        str(upstream_release.get("body") or ""),
        release_tag,
    )
    breaking, reasons = detect_breaking(
        "\n".join([body, lsio_body]),
        context.current_tag,
        _breaking_check_version(release_tag, context.upstream_repo),
    )
    links.append(
        ReleaseNoteLink(
            "Upstream release",
            str(upstream_release.get("html_url") or _github_url(context.upstream_repo)),
            "github_release",
        )
    )
    links.extend(changelog_links)
    return ReleaseNoteInfo(
        line_no=context.line_no,
        status="ready",
        provider=context.provider,
        image_repo=context.image_repo,
        upstream_repo=context.upstream_repo,
        release_tag=release_tag,
        title=str(upstream_release.get("name") or release_tag),
        published_at=str(
            upstream_release.get("published_at")
            or upstream_release.get("created_at")
            or ""
        ),
        breaking=breaking,
        breaking_reasons=reasons,
        links=links,
        refreshed_at=timestamp,
        body="\n\n".join(part for part in (body, lsio_body) if part),
        classification=classification,
        changelog_lookup_failed=changelog_lookup_failed,
    )


def _lsio_only_update(
    context: ReleaseNoteContext,
    classification: LSIOUpdateClassification,
) -> bool:
    """Return true for classified rebuilds and same-tag digest-only updates."""

    if classification.change_type == "image_rebuild":
        return True
    return bool(
        context.target_digest
        and context.current_tag
        and context.current_tag.lower() == context.target_tag.lower()
    )


def _fetch_lsio_release(
    client: GitHubClient,
    context: ReleaseNoteContext,
) -> dict[str, Any] | None:
    arch, branch, upstream_version, build_suffix = _lsio_release_target(context)
    target = parse_lsio_tag(context.target_tag)
    if not branch:
        if target.kind == "build" and target.build_suffix:
            url = (
                f"https://api.github.com/repos/{context.image_repo}/"
                f"releases/tags/{context.target_tag}"
            )
            return _object_or_none(client.get_json(url))
        if not arch:
            return _fetch_latest(client, context.image_repo)
    for page in range(1, LSIO_RELEASE_SCAN_MAX_PAGES + 1):
        releases = _object_list(
            client.get_json(_lsio_releases_url(context.image_repo, page))
        )
        release = _matching_lsio_release(
            releases,
            arch=arch,
            branch=branch,
            upstream_version=upstream_version,
            build_suffix=build_suffix,
        )
        if release is not None:
            return release
        if len(releases) < 30:
            return None
    return None


def _matching_lsio_release(
    releases: Iterable[dict[str, Any]],
    *,
    arch: str,
    branch: str,
    upstream_version: str,
    build_suffix: str,
) -> dict[str, Any] | None:
    for release in releases:
        parts = parse_lsio_tag(str(release.get("tag_name") or ""))
        if parts.arch.lower() != arch.lower():
            continue
        if parts.branch != branch:
            continue
        if upstream_version and normalize_lsio_version(
            parts.upstream_version
        ) != normalize_lsio_version(upstream_version):
            continue
        if build_suffix and parts.build_suffix != build_suffix:
            continue
        return release
    return None


def _lsio_releases_url(repo: str, page: int) -> str:
    url = f"https://api.github.com/repos/{repo}/releases?per_page=30"
    if page > 1:
        url = f"{url}&page={page}"
    return url


def _lsio_release_target(context: ReleaseNoteContext) -> tuple[str, str, str, str]:
    target = parse_lsio_tag(context.target_tag)
    if target.kind in {"build", "version"} and (target.arch or target.branch):
        return (
            target.arch,
            target.branch,
            target.upstream_version,
            target.build_suffix,
        )
    arch, branch = _lsio_tracking_target(context)
    return arch, branch, "", ""


def _lsio_tracking_target(context: ReleaseNoteContext) -> tuple[str, str]:
    for tag in (context.target_tag, context.current_tag):
        parts = parse_lsio_tag(tag)
        if parts.kind in {"build", "version"} and (parts.arch or parts.branch):
            return parts.arch, parts.branch
    return "", ""


def _lsio_context_upstream_version(
    context: ReleaseNoteContext,
    lsio_body: str,
    lsio_tag: str,
) -> str:
    target = parse_lsio_tag(context.target_tag)
    if target.kind in {"build", "version"}:
        return target.upstream_version
    return _lsio_upstream_version(lsio_body, lsio_tag)


def _fetch_lsio_upstream_release(
    client: GitHubClient,
    repo: str,
    tag: str,
) -> dict[str, Any] | None:
    if tag.lower() == "latest" or not tag:
        return _fetch_latest(client, repo)
    fallback = _composite_upstream_base(tag)
    tags = [tag, fallback] if fallback and fallback != tag else [tag]
    for candidate in tags:
        release = _fetch_exact_release(client, repo, candidate)
        if release is not None:
            return release
    return _match_listed_release(client, repo, tags)


def _classify_context(
    context: ReleaseNoteContext,
    *,
    lsio_tag: str = "",
    upstream_version: str = "",
) -> LSIOUpdateClassification:
    return classify_lsio_update(
        image_repo=context.image_repo,
        current_tag=context.current_tag,
        target_tag=context.target_tag,
        lsio_tag=lsio_tag,
        upstream_version=upstream_version,
    )


def _fetch_release(
    client: GitHubClient,
    repo: str,
    tag: str,
) -> dict[str, Any] | None:
    if tag.lower() == "latest" or not tag:
        return _fetch_latest(client, repo)
    release = _fetch_exact_release(client, repo, tag)
    if release is not None:
        return release
    return _match_listed_release(client, repo, [tag])


def _fetch_exact_release(
    client: GitHubClient,
    repo: str,
    tag: str,
) -> dict[str, Any] | None:
    candidates = [tag] if tag[:1].lower() == "v" else [f"v{tag}", tag]
    for candidate in candidates:
        release = _object_or_none(
            client.get_json(f"https://api.github.com/repos/{repo}/releases/tags/{candidate}")
        )
        if release is not None:
            return release
    return None


def _match_listed_release(
    client: GitHubClient,
    repo: str,
    tags: list[str],
) -> dict[str, Any] | None:
    """List recent releases once and match the first tag naming a version.

    Skips the listing when no tag names a version, so tags such as ``stable``
    cost no extra request."""
    versioned = [tag for tag in tags if image_tag_version(tag)]
    if not versioned:
        return None
    releases = _object_list(
        client.get_json(
            f"https://api.github.com/repos/{repo}/releases"
            f"?per_page={GITHUB_RELEASE_MATCH_PER_PAGE}"
        )
    )
    for tag in versioned:
        release = match_release_by_version(releases, tag, repo)
        if release is not None:
            return dict(release)
    return None


def _fetch_latest(client: GitHubClient, repo: str) -> dict[str, Any] | None:
    return _object_or_none(
        client.get_json(f"https://api.github.com/repos/{repo}/releases/latest")
    )


def _project_url(client: GitHubClient, repo: str) -> str:
    repo_json = _object_or_none(client.get_json(f"https://api.github.com/repos/{repo}"))
    if repo_json is not None:
        html_url = str(repo_json.get("html_url") or "")
        if html_url.startswith("https://github.com/"):
            return html_url
    return _github_url(repo)


def _object_or_none(value: object) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    if str(value.get("message") or "") == "Not Found":
        return None
    return value


def _object_list(value: object) -> list[dict[str, Any]]:
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _lsio_upstream_version(body: str, lsio_tag: str) -> str:
    remote = _extract_block(body, "remote changes:")
    match = re.search(r"[Uu]pdat(?:e|ing)[^0-9vV]*(v?[0-9][0-9A-Za-z._-]*)", remote)
    if match:
        found = _first_semver(match.group(1))
        if found:
            return found
    return _strip_lsio_suffix(_first_semver(lsio_tag))


def _extract_block(body: str, header: str) -> str:
    target = header.lower()
    lines = body.replace("\r", "").splitlines()
    collecting = False
    result: list[str] = []
    for line in lines:
        stripped = line.strip()
        header = _block_header_text(stripped)
        is_header = bool(
            header
            and not _markdown_bullet(stripped)
            and re.fullmatch(r"[A-Za-z0-9 _-]+:", header)
        )
        if header.lower() == target:
            collecting = True
            result.append(line)
            continue
        if collecting and is_header:
            break
        if collecting:
            result.append(line)
    return "\n".join(result)


def _block_header_text(value: str) -> str:
    header = re.sub(r"^#{1,6}\s*", "", value.strip())
    match = re.fullmatch(r"\*\*([^*]+:)\*\*", header)
    if match:
        header = match.group(1)
    return header.strip()


def _markdown_bullet(value: str) -> bool:
    return bool(re.match(r"^[*+•-]\s+", value))


def read_map_file(path: Path) -> str | None:
    """Return a map file's text, or None with a warning when it cannot be read."""

    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        LOGGER.warning(
            "Skipping release-note map %s because it could not be read as UTF-8 "
            "text. Fix or remove the file to use it. (%s)",
            path,
            exc,
        )
        return None


def _load_upstream_map(environ: Mapping[str, str]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for path in _upstream_map_paths(environ):
        if not path.is_file():
            continue
        text = read_map_file(path)
        if text is None:
            continue
        mapping = _parse_upstream_map(text)
        if mapping:
            return mapping
    return mapping


def _parse_upstream_map(text: str) -> dict[str, str]:
    """Return valid ``owner/repo: owner/repo`` entries; other lines are skipped."""
    mapping: dict[str, str] = {}
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#") or ":" not in stripped:
            continue
        key, value = stripped.split(":", 1)
        key = key.strip()
        value = value.strip()
        if _github_repo_valid(key) and _github_repo_valid(value):
            mapping[key] = value
    return mapping


def _upstream_map_paths(environ: Mapping[str, str]) -> list[Path]:
    paths: list[Path] = []
    for name in ("WUD_WEB_UPSTREAM_MAP", "UPSTREAM_MAP"):
        value = environ.get(name, "")
        if value:
            paths.append(Path(value))
    app_dir = environ.get("WUD_APP_DIR", "/app")
    if app_dir:
        paths.append(Path(app_dir) / "wud" / UPSTREAM_MAP_FILENAME)
    paths.append(Path("/app/wud/upstreams.txt"))
    paths.append(Path(__file__).resolve().parents[2] / "wud" / UPSTREAM_MAP_FILENAME)
    unique: list[Path] = []
    seen: set[Path] = set()
    for path in paths:
        if path in seen:
            continue
        seen.add(path)
        unique.append(path)
    return unique


def _lsio_repo(repo: str) -> str:
    if not repo.startswith("linuxserver/"):
        return ""
    name = repo.split("/", 1)[1]
    if not name:
        return ""
    if name.startswith("docker-"):
        return f"linuxserver/{name}"
    return f"linuxserver/docker-{name}"


def github_repo_from_ghcr_image(image: str) -> str:
    repo = image_repo_ref(image)
    registry, sep, candidate = repo.partition("/")
    if registry.lower() != "ghcr.io" or not sep:
        return ""
    return candidate if _github_repo_valid(candidate) else ""


def github_repo_from_source(source: str) -> str:
    return _github_source_repo(source)


def _github_source_repo(source: str) -> str:
    value = source.strip()
    if not value or GITHUB_HOST not in value.lower():
        return ""
    if value.startswith("git@github.com:"):
        candidate = value.removeprefix("git@github.com:")
    else:
        parse_value = value if "://" in value else f"//{value}"
        parsed = urllib.parse.urlsplit(parse_value)
        if parsed.netloc.lower() != GITHUB_HOST:
            return ""
        candidate = parsed.path.lstrip("/")
    candidate = candidate.removesuffix(".git").strip("/")
    parts = [part for part in candidate.split("/") if part]
    if len(parts) < 2:
        return ""
    repo = f"{parts[0]}/{parts[1].removesuffix('.git')}"
    return repo if _github_repo_valid(repo) else ""


def _github_repo_valid(value: str) -> bool:
    return bool(GITHUB_REPO_RE.fullmatch(value))


def _github_url(repo: str) -> str:
    return f"https://github.com/{repo}"


def _first_semver(value: str) -> str:
    match = SEMVER_RE.search(value)
    return match.group(0) if match else ""


def _strip_lsio_suffix(value: str) -> str:
    return re.sub(r"(?i)[._-]ls[0-9]+(?:[._-][0-9a-z]+)*$", "", value)


def _composite_upstream_base(value: str) -> str:
    match = COMPOSITE_UPSTREAM_RE.match(value)
    return match.group(1) if match else ""


def _semver_major(value: str) -> int | None:
    match = SEMVER_RE.search(value)
    if not match:
        return None
    return int(match.group(1))
