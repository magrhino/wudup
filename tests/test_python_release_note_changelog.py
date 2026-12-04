from __future__ import annotations

import http.client
import io
import json
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from typing import Self
from unittest import mock

from wudup.db import init_db, open_db
from wudup.release_note_changelog import (
    _RawGitHubRedirectHandler,
    changelog_section_for_release,
    extract_changelog_section,
    fetch_changelog_text,
    find_changelog_raw_url,
)
from wudup.release_note_models import ReleaseNoteContext
from wudup.release_note_providers import GitHubClient, _fetch_github_release_note
from wudup.release_notes import refresh_release_notes
from wudup.wud_file import parse_wud_text

REPO = "t-mart/mousehole"
RELEASE_URL = "https://github.com/t-mart/mousehole/releases/tag/v0.5.0"
CHANGELOG_BLOB = "https://github.com/t-mart/mousehole/blob/master/CHANGELOG.md"
CHANGELOG_RAW = "https://raw.githubusercontent.com/t-mart/mousehole/master/CHANGELOG.md"
CHANGELOG_LINK = f"[changelog]({CHANGELOG_BLOB})"
MOUSEHOLE_CHANGELOG = "\n".join(
    [
        "# Changelog",
        "",
        "## Unreleased",
        "",
        "- Future work",
        "",
        f"## [v0.5.0]({RELEASE_URL}) - 2026-06-20",
        "",
        "- **Breaking**: Live updates use Server-Sent Events instead of WebSockets.",
        "- **Added**: Docker secrets support.",
        "",
        "## [v0.4.0](https://github.com/t-mart/mousehole/releases/tag/v0.4.0)",
        "",
        "- Older release",
    ]
)


class FindChangelogRawUrlTests(unittest.TestCase):
    def test_converts_changelog_links_to_raw_urls(self) -> None:
        cases = {
            CHANGELOG_LINK: CHANGELOG_RAW,
            "[release notes](CHANGELOG.md)": (
                "https://raw.githubusercontent.com/t-mart/mousehole/HEAD/CHANGELOG.md"
            ),
            "[release notes](/docs/CHANGELOG.md)": (
                "https://raw.githubusercontent.com/t-mart/mousehole/HEAD/docs/CHANGELOG.md"
            ),
            "[Change Log](/other/project/blob/main/docs/CHANGELOG.md)": (
                "https://raw.githubusercontent.com/other/project/main/docs/CHANGELOG.md"
            ),
            f'[**changelog**]({CHANGELOG_RAW} "Changelog")': CHANGELOG_RAW,
        }
        for body, expected in cases.items():
            with self.subTest(body=body):
                self.assertEqual(find_changelog_raw_url(body, REPO), expected)

    def test_ignores_non_changelog_and_non_github_markdown_links(self) -> None:
        for body in (
            f"[docs]({CHANGELOG_BLOB})",
            "[changelog](https://example.com/acme/app/blob/main/CHANGELOG.md)",
            "[changelog](https://github.com/t-mart/mousehole/blob/master/CHANGELOG.txt)",
            "[changelog](#changelog)",
            "[changelog](https://github.com/t-mart/mousehole/compare/v0.4.0...v0.5.0)",
        ):
            with self.subTest(body=body):
                self.assertEqual(find_changelog_raw_url(body, REPO), "")


class ExtractChangelogSectionTests(unittest.TestCase):
    def test_extracts_mousehole_style_tag_section(self) -> None:
        section = extract_changelog_section(MOUSEHOLE_CHANGELOG, "v0.5.0")

        self.assertTrue(section.startswith("## [v0.5.0]"))
        self.assertIn("Server-Sent Events", section)
        self.assertIn("Docker secrets support", section)
        self.assertNotIn("Older release", section)
        self.assertNotIn("Future work", section)

    def test_matches_tags_with_or_without_leading_v(self) -> None:
        self.assertIn(
            "Plain tag", extract_changelog_section("## [0.5.0]\n\n- Plain tag", "v0.5.0")
        )
        self.assertIn(
            "Prefixed tag",
            extract_changelog_section("## [v0.5.0]\n\n- Prefixed tag", "0.5.0"),
        )

    def test_does_not_strip_v_from_non_version_tags(self) -> None:
        for tag, near_match in (
            ("version-1.0", "ersion-1.0"),
            ("vault-1.0", "ault-1.0"),
            ("latest", "vlatest"),
        ):
            markdown = f"## [{near_match}]\n\n- Wrong section\n\n## [{tag}]\n\n- Exact"
            with self.subTest(tag=tag):
                section = extract_changelog_section(markdown, tag)
                self.assertIn("Exact", section)
                self.assertNotIn("Wrong section", section)

    def test_requires_delimited_version_and_ignores_link_urls(self) -> None:
        for heading in (
            "## [v1.2.1]",
            "## [v1.2-rc.1]",
            "## [v1.2/alpine]",
            "## [v1.2_hotfix]",
            f"## [Release notes]({RELEASE_URL.replace('v0.5.0', 'v1.2')})",
        ):
            markdown = f"{heading}\n\n- Wrong section\n\n## [v1.2]\n\n- Exact release"
            with self.subTest(heading=heading):
                section = extract_changelog_section(markdown, "v1.2")
                self.assertIn("Exact release", section)
                self.assertNotIn("Wrong section", section)

    def test_prefers_release_heading_over_subsection_mentioning_it(self) -> None:
        markdown = "## v2.0\n### Upgrading from v1.2\n- Breaking migration\n## v1.2\n- Bugfix"

        self.assertEqual(extract_changelog_section(markdown, "v1.2"), "## v1.2\n- Bugfix")
        self.assertIn(
            "Named", extract_changelog_section("## Release v1.2\n\n- Named", "v1.2")
        )

    def test_ignores_headings_inside_fenced_code(self) -> None:
        markdown = "\n".join(
            [
                "## v1.2",
                "```sh",
                "# Configuration",
                "",
                "export FOO=1",
                "```",
                "~~~",
                "## v1.2 example",
                "~~~",
                "- **Breaking**: later change",
                "## v1.1",
                "- Older",
            ]
        )

        section = extract_changelog_section(markdown, "v1.2")

        self.assertTrue(section.startswith("## v1.2\n```sh"))
        self.assertIn("later change", section)
        self.assertNotIn("Older", section)

    def test_keeps_underscores_inside_version_tags(self) -> None:
        self.assertEqual(
            extract_changelog_section("## v12\n\n- Wrong\n\n## v1_2\n\n- Right", "v1_2"),
            "## v1_2\n\n- Right",
        )
        self.assertIn(
            "Emphasised",
            extract_changelog_section("## _v1.2_\n\n- Emphasised", "v1.2"),
        )

    def test_version_tag_matching_handles_hyphen_suffixes_and_long_tags(self) -> None:
        self.assertIn(
            "Hyphen suffix",
            extract_changelog_section("## 1.2-3a\n\n- Hyphen suffix", "v1.2-3a"),
        )
        long_tag = "1" + "-1" * 5000 + "!"
        self.assertEqual(extract_changelog_section("## 1.0\n\n- Old", long_tag), "")

    def test_keeps_subheadings_and_returns_empty_when_missing(self) -> None:
        markdown = "## v2.0.0\n\n### Fixed\n\n- Bug\n\n## v1.9.0\n\n- Old"

        self.assertEqual(
            extract_changelog_section(markdown, "2.0.0"),
            "## v2.0.0\n\n### Fixed\n\n- Bug",
        )
        self.assertEqual(extract_changelog_section(markdown, "v3.0.0"), "")


class ChangelogSectionForReleaseTests(unittest.TestCase):
    def test_fetches_section_for_link_only_release(self) -> None:
        calls: list[str] = []

        def fetch_text(url: str) -> str:
            calls.append(url)
            return MOUSEHOLE_CHANGELOG

        section = changelog_section_for_release(
            REPO, CHANGELOG_LINK, "v0.5.0", fetch_text=fetch_text
        )

        self.assertEqual(calls, [CHANGELOG_RAW])
        assert section is not None
        self.assertTrue(section.body.startswith("## [v0.5.0]"))
        self.assertIn("Docker secrets support", section.body)
        self.assertNotIn("Future work", section.body)
        self.assertNotIn("Older release", section.body)
        self.assertEqual(section.source_url, CHANGELOG_BLOB)

    def test_skips_fetch_when_release_body_has_its_own_notes(self) -> None:
        body = f"{'Fixed many things in this release. ' * 10}\n\n{CHANGELOG_LINK}"

        section = changelog_section_for_release(
            REPO, body, "v0.5.0", fetch_text=lambda url: self.fail(url)
        )

        self.assertIsNone(section)

    def test_link_labels_count_as_release_notes(self) -> None:
        pr_link = "(https://github.com/t-mart/mousehole/pull/12)"
        body = "\n".join(
            [f"- [Fix a long-standing issue number {n} in sync]{pr_link}" for n in range(6)]
            + [CHANGELOG_LINK]
        )

        section = changelog_section_for_release(
            REPO, body, "v0.5.0", fetch_text=lambda url: self.fail(url)
        )

        self.assertIsNone(section)

    def test_fetch_failure_keeps_release_text_and_logs(self) -> None:
        def fetch_text(url: str) -> str:
            raise urllib.error.URLError("timed out")

        with self.assertLogs("wudup.release_note_changelog", "WARNING") as logs:
            section = changelog_section_for_release(
                REPO, CHANGELOG_LINK, "v0.5.0", fetch_text=fetch_text
            )

        self.assertIsNone(section)
        self.assertIn("Could not load the changelog", logs.output[0])

    def test_http_protocol_failure_keeps_release_text(self) -> None:
        def fetch_text(url: str) -> str:
            raise http.client.IncompleteRead(b"partial", 100)

        with self.assertLogs("wudup.release_note_changelog", "WARNING") as logs:
            section = changelog_section_for_release(
                REPO, CHANGELOG_LINK, "v0.5.0", fetch_text=fetch_text
            )

        self.assertIsNone(section)
        self.assertIn("after their cache expires", logs.output[0])
        self.assertIn("refresh?force=true", logs.output[0])

    def test_missing_version_heading_returns_none(self) -> None:
        with self.assertLogs("wudup.release_note_changelog", "INFO"):
            section = changelog_section_for_release(
                REPO, CHANGELOG_LINK, "v9.9.9", fetch_text=lambda _url: MOUSEHOLE_CHANGELOG
            )

        self.assertIsNone(section)


class _FakeResponse:
    def __init__(
        self,
        body: bytes,
        content_length: str | None,
        read_error: Exception | None = None,
    ) -> None:
        self._body = io.BytesIO(body)
        self._read_error = read_error
        self.headers = {} if content_length is None else {"Content-Length": content_length}

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None

    def read(self, amount: int) -> bytes:
        if self._read_error is not None:
            raise self._read_error
        return self._body.read(amount)


class _FakeOpener:
    def __init__(self, response: _FakeResponse) -> None:
        self.response = response
        self.requests: list[urllib.request.Request] = []

    def open(self, request: urllib.request.Request, timeout: float) -> _FakeResponse:
        self.requests.append(request)
        return self.response


class ChangelogTransportTests(unittest.TestCase):
    def _fetch(self, body: bytes, content_length: str | None) -> str:
        opener = _FakeOpener(_FakeResponse(body, content_length))
        with mock.patch("urllib.request.build_opener", return_value=opener):
            return fetch_changelog_text(CHANGELOG_RAW)

    def test_returns_complete_changelog_text(self) -> None:
        body = MOUSEHOLE_CHANGELOG.encode()

        self.assertEqual(self._fetch(body, str(len(body))), MOUSEHOLE_CHANGELOG)
        self.assertEqual(self._fetch(body, None), MOUSEHOLE_CHANGELOG)

    def test_rejects_oversized_and_truncated_changelogs(self) -> None:
        too_big = 512 * 1024 + 1
        cases = (
            (b"# Changelog", str(too_big), "larger than 512 KiB"),
            (b"x" * too_big, None, "larger than 512 KiB"),
            (b"short", "100", "ended early"),
        )
        for body, content_length, message in cases:
            with self.subTest(message=message, content_length=content_length):
                with self.assertRaisesRegex(ValueError, message):
                    self._fetch(body, content_length)

    def test_real_fetch_protocol_error_keeps_release_text(self) -> None:
        response = _FakeResponse(b"", None, http.client.IncompleteRead(b"partial", 100))

        with (
            mock.patch("urllib.request.build_opener", return_value=_FakeOpener(response)),
            self.assertLogs("wudup.release_note_changelog", "WARNING") as logs,
        ):
            section = changelog_section_for_release(REPO, CHANGELOG_LINK, "v0.5.0")

        self.assertIsNone(section)
        self.assertIn("IncompleteRead", logs.output[0])

    def test_raw_fetch_never_sends_the_github_token(self) -> None:
        opener = _FakeOpener(_FakeResponse(b"# Changelog", None))

        with mock.patch("urllib.request.build_opener", return_value=opener):
            GitHubClient(token="example-token").get_text(CHANGELOG_RAW)

        self.assertEqual(len(opener.requests), 1)
        headers = {key.lower() for key, _value in opener.requests[0].header_items()}
        self.assertNotIn("authorization", headers)

    def test_rejects_urls_outside_raw_github_https(self) -> None:
        for url in (
            "http://raw.githubusercontent.com/t-mart/mousehole/master/CHANGELOG.md",
            "https://example.com/CHANGELOG.md",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                fetch_changelog_text(url)

    def test_redirects_must_stay_on_raw_github(self) -> None:
        handler = _RawGitHubRedirectHandler()
        request = urllib.request.Request(CHANGELOG_RAW)

        with self.assertRaises(urllib.error.HTTPError):
            handler.redirect_request(
                request, None, 302, "Found", {}, "https://example.com/CHANGELOG.md"
            )
        redirected = handler.redirect_request(
            request,
            None,
            302,
            "Found",
            {},
            "https://raw.githubusercontent.com/t-mart/mousehole/main/CHANGELOG.md",
        )
        self.assertIsNotNone(redirected)


class GitHubProviderChangelogTests(unittest.TestCase):
    def test_release_note_body_includes_linked_changelog_section(self) -> None:
        release = {
            "tag_name": "v0.5.0",
            "name": "v0.5.0",
            "html_url": RELEASE_URL,
            "body": CHANGELOG_LINK,
            "published_at": "2026-06-20T00:00:00Z",
        }
        client = GitHubClient(
            fetch_json=lambda url: release,
            fetch_text=lambda url: MOUSEHOLE_CHANGELOG,
        )
        context = ReleaseNoteContext(
            line_no=1,
            cache_key="mousehole",
            provider="github",
            image_repo="ghcr.io/t-mart/mousehole",
            upstream_repo=REPO,
            current_tag="v0.4.0",
            target_tag="v0.5.0",
        )

        info = _fetch_github_release_note(context, client, "2026-06-21T00:00:00Z")

        self.assertTrue(info.body.startswith(CHANGELOG_LINK))
        self.assertIn("Server-Sent Events", info.body)
        self.assertNotIn("Older release", info.body)
        self.assertEqual(
            [(link.kind, link.url) for link in info.links],
            [("github_release", RELEASE_URL), ("changelog", CHANGELOG_BLOB)],
        )

    def test_lsio_upstream_release_includes_linked_changelog_section(self) -> None:
        fixture = Path(__file__).with_name("fixtures") / "release-note-parity.json"
        lsio = json.loads(fixture.read_text(encoding="utf-8"))["lsio_remote_semver"]
        upstream_tag = str(lsio["upstream_tag"])
        upstream_repo = str(lsio["upstream_repo"])
        upstream_blob = f"https://github.com/{upstream_repo}/blob/develop/CHANGELOG.md"
        responses = {
            f"https://api.github.com/repos/{lsio['lsio_repo']}/releases/latest": {
                "tag_name": lsio["lsio_tag"],
                "name": lsio["lsio_tag"],
                "html_url": f"https://github.com/{lsio['lsio_repo']}/releases",
                "body": lsio["lsio_body"],
                "published_at": "2026-01-02T00:00:00Z",
            },
            (
                f"https://api.github.com/repos/{upstream_repo}/releases/tags/"
                f"{upstream_tag}"
            ): {
                "tag_name": upstream_tag,
                "name": upstream_tag,
                "html_url": f"https://github.com/{upstream_repo}/releases",
                "body": f"[Changelog]({upstream_blob})",
                "published_at": "2026-01-02T00:00:00Z",
            },
        }
        changelog = f"## {upstream_tag}\n\n- Upstream fix\n\n## v1.2.2\n\n- Older"
        client = GitHubClient(
            fetch_json=lambda url: responses[url],
            fetch_text=lambda _url: changelog,
        )

        with tempfile.TemporaryDirectory() as tmp:
            upstream_map = Path(tmp) / "upstreams.txt"
            upstream_map.write_text(
                f"{lsio['lsio_repo']}: {upstream_repo}\n", encoding="utf-8"
            )
            with open_db(":memory:") as conn:
                init_db(conn)
                [info] = refresh_release_notes(
                    conn,
                    parse_wud_text(str(lsio["image"])).targets,
                    {"UPSTREAM_MAP": str(upstream_map)},
                    client=client,
                )

        self.assertEqual(info.provider, "lsio")
        self.assertIn("- Upstream fix", info.body)
        self.assertNotIn("- Older", info.body)
        self.assertIn("Rebase to Alpine 3.20", info.body)
        self.assertIn(("changelog", upstream_blob), [(link.kind, link.url) for link in info.links])


if __name__ == "__main__":
    unittest.main()
