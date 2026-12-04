from __future__ import annotations

import unittest
import urllib.error
import urllib.request

from wudup.release_note_changelog import (
    _RawGitHubRedirectHandler,
    changelog_section_for_release,
    extract_changelog_section,
    fetch_changelog_text,
    find_changelog_raw_url,
)
from wudup.release_note_models import ReleaseNoteContext
from wudup.release_note_providers import GitHubClient, _fetch_github_release_note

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
        self.assertIn("Docker secrets support", section.body)
        self.assertEqual(section.source_url, CHANGELOG_BLOB)

    def test_skips_fetch_when_release_body_has_its_own_notes(self) -> None:
        body = f"{'Fixed many things in this release. ' * 10}\n\n{CHANGELOG_LINK}"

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

    def test_missing_version_heading_returns_none(self) -> None:
        with self.assertLogs("wudup.release_note_changelog", "INFO"):
            section = changelog_section_for_release(
                REPO, CHANGELOG_LINK, "v9.9.9", fetch_text=lambda _url: MOUSEHOLE_CHANGELOG
            )

        self.assertIsNone(section)


class ChangelogTransportTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
