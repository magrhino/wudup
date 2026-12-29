"""Changelog sections for GitHub releases whose notes live in a CHANGELOG file.

Some projects publish a GitHub release whose body only links to a Markdown
changelog (for example ``[changelog](.../blob/master/CHANGELOG.md)``). This
module finds that link, fetches the raw file from ``raw.githubusercontent.com``
with size, time, and redirect bounds, and extracts the section for the release
tag, so the stored release note, Discord, and breaking/security detection see
the actual changes. Parsing is network-free; the provider supplies the fetch.
"""

from __future__ import annotations

import http.client
import logging
import re
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

LOGGER = logging.getLogger(__name__)

RAW_GITHUB_HOST = "raw.githubusercontent.com"
CHANGELOG_MAX_BYTES = 512 * 1024
CHANGELOG_TIMEOUT_SECONDS = 6.0
# A release body with more of its own text than this is treated as the notes,
# so linked changelogs are only fetched for link-only or near-empty releases.
CHANGELOG_THIN_BODY_MAX_CHARS = 200

_MARKDOWN_LINK_RE = re.compile(r'\[([^\[\]\n]+)\]\(([^()\s]+)(?:\s+"[^"\n]*")?\)')
_FORMATTING_RE = re.compile(r"[`*_~]+")
# Emphasis markers, keeping underscores inside words such as ``v1_2``.
_EMPHASIS_RE = re.compile(r"[`*~]+|(?<![0-9A-Za-z])_+|_+(?![0-9A-Za-z])", re.ASCII)
_FENCE_RE = re.compile(r"^(`{3,}|~{3,})")
_WHITESPACE_RE = re.compile(r"\s+")
_VERSION_TAG_RE = re.compile(
    r"^\d+(?:[._]\d+)*(?:[-+][0-9A-Za-z][0-9A-Za-z._+-]*)?$", re.ASCII
)
_TAG_CHAR_RE = re.compile(r"[0-9A-Za-z._+/-]", re.ASCII)
_LSIO_SECTION_RE = re.compile(
    r"^\*\*(?:CI Report|LinuxServer Changes|Remote Changes):\*\*", re.MULTILINE | re.IGNORECASE
)
_HEADING_WHITESPACE = " \t\n\r\f\v"


@dataclass(frozen=True)
class ChangelogSection:
    body: str
    source_url: str


def changelog_section_for_release(
    repo: str,
    release_body: str,
    release_tag: str,
    *,
    fetch_text: Callable[[str], str] | None = None,
) -> ChangelogSection | None:
    """Return the linked changelog section for a link-only release, or None.

    Fetch failures are logged and return None so the release note keeps the
    GitHub release text instead of failing.
    """

    if not release_tag.strip() or not _thin_release_body(release_body):
        return None
    raw_url = find_changelog_raw_url(release_body, repo)
    if not raw_url:
        return None
    try:
        markdown = (fetch_text or fetch_changelog_text)(raw_url)
    except (OSError, ValueError, http.client.HTTPException) as exc:
        LOGGER.warning(
            "Could not load the changelog linked from the %s release %s, so its "
            "release notes show only the GitHub release text. WUDup tries again "
            "when these release notes are next fetched from GitHub: after their "
            "cache expires, or right away on a forced refresh (POST "
            "/api/v1/release-notes/refresh?force=true). Detail: %s (%s)",
            repo,
            release_tag,
            exc,
            raw_url,
        )
        return None
    section = extract_changelog_section(markdown, release_tag)
    if not section:
        LOGGER.info(
            "The changelog linked from the %s release %s has no heading for that "
            "version; release notes show only the GitHub release text (%s).",
            repo,
            release_tag,
            raw_url,
        )
        return None
    return ChangelogSection(body=section, source_url=_github_blob_url(raw_url))


def find_changelog_raw_url(release_body: str, repo: str) -> str:
    """Return the raw GitHub URL of the first changelog link in a release body."""

    for match in _MARKDOWN_LINK_RE.finditer(release_body):
        if not _changelog_label(match.group(1)):
            continue
        raw_url = _github_markdown_url_to_raw(_resolve_github_href(match.group(2), repo))
        if raw_url:
            return raw_url
    return ""


def points_to_changelog_only(release_body: str, repo: str) -> bool:
    """Return whether the notes say little themselves and link to a changelog.

    LinuxServer.io's own sections, which follow the app's text, do not count.
    """

    own_text = _LSIO_SECTION_RE.split(release_body, maxsplit=1)[0]
    return _thin_release_body(own_text) and bool(find_changelog_raw_url(own_text, repo))


def extract_changelog_section(markdown: str, release_tag: str) -> str:
    """Return the Markdown section whose heading names the release tag."""

    lines = markdown.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    headings = _markdown_headings(lines)
    matches = [
        (level, index)
        for index, level, text in headings
        if _heading_matches_tag(text, release_tag)
    ]
    if not matches:
        return ""
    # The outermost heading naming the version is the release entry; a deeper
    # one such as "Upgrading from v1.2" under a later release only mentions it.
    start_level, start = min(matches)
    end = next(
        (index for index, level, _text in headings if index > start and level <= start_level),
        len(lines),
    )
    return "\n".join(lines[start:end]).strip()


def _markdown_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """Return (line index, level, text) for ATX headings outside fenced code."""

    headings: list[tuple[int, int, str]] = []
    fence = ""
    for index, line in enumerate(lines):
        stripped = line.strip()
        marker_match = _FENCE_RE.match(stripped)
        marker = marker_match.group(1) if marker_match else ""
        if fence:
            if stripped == marker and marker.startswith(fence[0]) and len(marker) >= len(fence):
                fence = ""
            continue
        if marker:
            fence = marker
            continue
        heading = _atx_heading(line)
        if heading:
            headings.append((index, heading[0], heading[1]))
    return headings


class ChangelogTooLargeError(ValueError):
    """The linked changelog is over the size bound."""


def changelog_failure_is_lasting(exc: Exception) -> bool:
    """Return whether asking for the same changelog again would fail the same way."""

    if isinstance(exc, urllib.error.HTTPError):
        # 3xx here is a redirect WUDup refuses to follow.
        return 300 <= exc.code < 400 or exc.code in {404, 410, 451}
    return isinstance(exc, ChangelogTooLargeError)


def fetch_changelog_text(url: str) -> str:
    """Fetch a raw GitHub changelog over HTTPS with size, time, and host bounds."""

    if not _raw_github_url(url):
        raise ValueError("changelog URL is not an HTTPS raw.githubusercontent.com URL")
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "text/plain",
            "User-Agent": "wudup-webui-release-notes/1.0",
        },
    )
    opener = urllib.request.build_opener(_RawGitHubRedirectHandler())
    with opener.open(request, timeout=CHANGELOG_TIMEOUT_SECONDS) as response:
        length = response.headers.get("Content-Length") or "0"
        if length.isdigit() and int(length) > CHANGELOG_MAX_BYTES:
            raise ChangelogTooLargeError("changelog is larger than 512 KiB")
        data = response.read(CHANGELOG_MAX_BYTES + 1)
    if len(data) > CHANGELOG_MAX_BYTES:
        raise ChangelogTooLargeError("changelog is larger than 512 KiB")
    if length.isdigit() and len(data) < int(length):
        raise ValueError(
            f"changelog download ended early ({len(data)} of {length} bytes)"
        )
    return data.decode("utf-8", errors="replace")


class _RawGitHubRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Follow redirects only to other HTTPS raw.githubusercontent.com URLs."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> urllib.request.Request | None:
        if not _raw_github_url(newurl):
            raise urllib.error.HTTPError(
                newurl, code, "changelog redirect left raw.githubusercontent.com", headers, fp
            )
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _thin_release_body(release_body: str) -> bool:
    # Link labels are part of the release's own notes; only changelog links
    # are dropped, so a link-only release still counts as thin.
    text = _MARKDOWN_LINK_RE.sub(
        lambda match: "" if _changelog_label(match.group(1)) else match.group(1),
        release_body,
    )
    return len(_WHITESPACE_RE.sub(" ", text).strip()) <= CHANGELOG_THIN_BODY_MAX_CHARS


def _changelog_label(label: str) -> bool:
    normalized = _WHITESPACE_RE.sub(" ", _FORMATTING_RE.sub("", label)).strip().lower()
    return any(
        phrase in normalized for phrase in ("changelog", "change log", "release notes")
    )


def _resolve_github_href(href: str, repo: str) -> str:
    if not href or href.startswith("#"):
        return ""
    if re.match(r"^https?://", href, re.IGNORECASE):
        return href
    base = f"https://github.com/{repo}/blob/HEAD/"
    if href.startswith("/"):
        parts = [part for part in href.split("/") if part]
        if "/".join(parts[:2]) == repo or (len(parts) >= 5 and parts[2] == "blob"):
            return urllib.parse.urljoin("https://github.com", href)
        return urllib.parse.urljoin(base, href.lstrip("/"))
    return urllib.parse.urljoin(base, href)


def _github_markdown_url_to_raw(value: str) -> str:
    try:
        parsed = urllib.parse.urlsplit(value)
    except ValueError:
        return ""
    parts = [part for part in parsed.path.split("/") if part]
    if parsed.scheme.lower() not in {"http", "https"}:
        return ""
    if not re.search(r"\.(md|markdown)$", "/".join(parts), re.IGNORECASE):
        return ""
    host = (parsed.hostname or "").lower()
    if host == RAW_GITHUB_HOST and len(parts) >= 4:
        return f"https://{RAW_GITHUB_HOST}/{'/'.join(parts)}"
    if host != "github.com" or len(parts) < 5 or parts[2] != "blob":
        return ""
    return f"https://{RAW_GITHUB_HOST}/{parts[0]}/{parts[1]}/{'/'.join(parts[3:])}"


def _raw_github_url(url: str) -> bool:
    parsed = urllib.parse.urlsplit(url)
    return parsed.scheme == "https" and (parsed.hostname or "").lower() == RAW_GITHUB_HOST


def _github_blob_url(raw_url: str) -> str:
    parts = [part for part in urllib.parse.urlsplit(raw_url).path.split("/") if part]
    if len(parts) < 4:
        return raw_url
    return f"https://github.com/{parts[0]}/{parts[1]}/blob/{'/'.join(parts[2:])}"


def _atx_heading(line: str) -> tuple[int, str] | None:
    trimmed = line.strip()
    level = len(trimmed) - len(trimmed.lstrip("#"))
    if not 1 <= level <= 6 or level >= len(trimmed):
        return None
    if trimmed[level] not in _HEADING_WHITESPACE:
        return None
    text = trimmed[level:].strip(_HEADING_WHITESPACE)
    if not text:
        return None
    closed = text.rstrip("#")
    if closed and closed != text:
        text = closed.rstrip(_HEADING_WHITESPACE) or text
    return level, text


def _heading_matches_tag(heading: str, release_tag: str) -> bool:
    text = _plain_markdown_text(heading).lower()
    return any(
        _contains_delimited_tag(text, tag.lower()) for tag in _tag_variants(release_tag)
    )


def _plain_markdown_text(value: str) -> str:
    labels = _MARKDOWN_LINK_RE.sub(lambda match: match.group(1), value)
    return _WHITESPACE_RE.sub(" ", _EMPHASIS_RE.sub("", labels)).strip()


def _tag_variants(release_tag: str) -> list[str]:
    trimmed = release_tag.strip()
    if not trimmed:
        return []
    without_v = trimmed[1:] if trimmed[:1] in {"v", "V"} else trimmed
    if not _VERSION_TAG_RE.fullmatch(without_v):
        return [trimmed]
    return list(dict.fromkeys([trimmed, without_v, f"v{without_v}"]))


def _contains_delimited_tag(text: str, tag: str) -> bool:
    start = text.find(tag)
    while start != -1:
        before = text[start - 1] if start > 0 else ""
        after = text[start + len(tag) : start + len(tag) + 1]
        if not _TAG_CHAR_RE.fullmatch(before) and not _TAG_CHAR_RE.fullmatch(after):
            return True
        start = text.find(tag, start + 1)
    return False
