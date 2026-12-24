from __future__ import annotations

import http.client
import time
import unittest
import urllib.error
from collections.abc import Mapping
from unittest import mock

from wudup.release_note_breaking import has_breaking_wording
from wudup.release_note_models import ReleaseNoteContext, ReleaseNoteInfo
from wudup.release_note_providers import GitHubAuthenticationError, GitHubClient
from wudup.release_notes import _fetch_release_note

NOW = "2026-12-23T12:00:00+00:00"
API = "https://api.github.com/repos"

BAZARR_NOTES = """**LinuxServer Changes:**

**Full Changelog**: https://github.com/linuxserver/docker-bazarr/compare/{compare}

**Remote Changes:**

From newest to oldest:
- Fixed Assrt provider for anime season packs
- Renamed Gestdown provider to Subvault, with automatic migration of enabled providers at startup
- Simplified migrations get_engine() to use db.engine directly
"""
CALIBRE_NOTES = """**Remote Changes:**

## New Features

- Get books: Add the Fireside Folio store
- macOS: calibre now requires macOS 15 (Sequoia) or newer

## Bug Fixes

- Fix several path traversal vulnerabilities
"""


class BreakingWordingTests(unittest.TestCase):
    def test_wording_counts_without_installed_notes(self) -> None:
        self.assertTrue(has_breaking_wording("- Two database migrations run"))
        self.assertFalse(has_breaking_wording("- Fixed a typo"))

    def test_installed_bullets_are_ignored_and_new_ones_count(self) -> None:
        installed = "- Automatic migration of providers\n- Fixed A"
        target = "- Fixed B\n- Automatic migration\n  of providers\n- Fixed A"
        self.assertFalse(has_breaking_wording(target, installed))
        self.assertTrue(
            has_breaking_wording(f"{target}\n- Removed feature C", installed)
        )

    def test_repeated_introductions_count_when_their_details_are_new(self) -> None:
        for intro in (
            "## Breaking changes",
            "**Breaking changes**",
            "- Breaking changes",
            "- **These changes are breaking for everyone:**",
            "This release has breaking changes.",
        ):
            with self.subTest(intro=intro):
                installed = f"{intro}\n\n- The config file moved to /config"
                target = f"{intro}\n\n- The default port is now 9000"
                self.assertTrue(has_breaking_wording(target, installed))
                self.assertFalse(has_breaking_wording(installed, installed))

    def test_repeated_heading_checks_its_whole_section_only(self) -> None:
        installed = "## Breaking changes\n### API\n- Old\n## Fixes\n- One"
        self.assertFalse(
            has_breaking_wording(installed.replace("One", "Two"), installed)
        )
        self.assertTrue(
            has_breaking_wording(installed.replace("Old", "New"), installed)
        )

    def test_code_comment_does_not_end_a_section(self) -> None:
        installed = "## Breaking changes\n```sh\n# run this\n```\n- Old"
        self.assertTrue(
            has_breaking_wording(installed.replace("Old", "New"), installed)
        )

    def test_repeated_bullet_counts_when_nested_details_are_new(self) -> None:
        installed = "- The API has breaking response changes\n  - `a` is gone"
        target = "- The API has breaking response changes\n  - `b` is gone"
        self.assertTrue(has_breaking_wording(target, installed))

    def test_entry_that_moves_below_a_breaking_heading_is_new(self) -> None:
        for heading, earlier in (
            ("## Breaking changes", "## Deprecated"),
            ("**Breaking changes**", "## Deprecated"),
            ("**Breaking changes**", "**Deprecated**"),
            ("**Breaking changes**", "**Deprecated for later removal**"),
            ("- Breaking changes:", "- Deprecated:"),
            ("## Breaking changes", "## Non-breaking changes"),
            ("## Breaking changes\n### API", "## Deprecated\n### API"),
        ):
            with self.subTest(heading=heading, earlier=earlier):
                installed = f"{heading}\n- A\n\n{earlier}\n- Drop the v1 API"
                target = f"{heading}\n- Drop the v1 API"
                self.assertTrue(has_breaking_wording(target, installed))
                self.assertFalse(has_breaking_wording(installed, installed))

    def test_repeated_announcement_counts_when_sibling_bullets_are_new(self) -> None:
        for intro in (
            "- This release has breaking changes, see below",
            "- This release has a breaking change, see the notes",
        ):
            with self.subTest(intro=intro):
                installed = f"{intro}\n- Old"
                target = f"{intro}\n- The port is now 9000"
                self.assertTrue(has_breaking_wording(target, installed))

    def test_long_repetitive_notes_are_checked_quickly(self) -> None:
        for name, body in {
            "phrases": "no schema migrations, a\n" * 20_000,
            "deprecated": "deprecated x " * 40_000,
            "bullets": "".join(f"- breaking {n}\n" for n in range(20_000)),
            "headings": "".join(f"## breaking {n}\n" for n in range(20_000)),
            "paragraphs": "breaking\n\n" * 20_000,
            "title": f"non-breaking{'*' * 400_000} x",
        }.items():
            with self.subTest(name=name):
                started = time.monotonic()
                has_breaking_wording(body, f"{body}\n\n- end")
                has_breaking_wording(f"{body}\n\n- new", body)
                # Generous: the quadratic version needed minutes.
                self.assertLess(time.monotonic() - started, 10)

    def test_other_os_requirements_are_ignored(self) -> None:
        for line in (
            "- macOS: calibre now requires macOS 15 (Sequoia) or newer",
            "- The desktop app requires Windows 10 or later.",
            "* **Windows:** now requires Windows 11",
            "- Requires macOS 13.5+",
        ):
            with self.subTest(line=line):
                self.assertFalse(has_breaking_wording(line))

    def test_other_os_lines_with_anything_relevant_still_count(self) -> None:
        for line in (
            "- Now requires macOS 15 or newer and glibc 2.35 on Linux",
            "- Now requires macOS 15 or newer\n  and glibc 2.35",
            "- Now requires macOS 15 or newer\n  - On Linux, glibc 2.35 is needed",
            "- Linux: now requires glibc 2.35; macOS requires macOS 15",
            "- The Docker image requires Windows 10 or later",
            "- Migration requires Windows 10",
            "- Breaking: requires macOS 15",
            "- Now requires PostgreSQL 15",
            "- Now requires macOS 15 (or Linux)",
            "- requires macOS 15\n- requires Postgres 15",
        ):
            with self.subTest(line=line):
                self.assertTrue(has_breaking_wording(line))

    def test_phrases_saying_nothing_breaks_are_ignored(self) -> None:
        for line in (
            "- Fix a regression that caused non-breaking\n  spaces to be converted",
            "## Non-breaking changes",
            "**Non-breaking changes:**",
            "There are no database migrations and no new settings.",
            "Faster search.\n\nNo database migrations.",
            "Faster search. No migration is needed.",
        ):
            with self.subTest(line=line):
                self.assertFalse(has_breaking_wording(line))

    def test_negated_phrases_with_a_caveat_or_instruction_still_count(self) -> None:
        for line in (
            "No database migrations and no upgrade steps, except for API clients.",
            "The database format changed and there is no migration.",
            "There is no migration path from v1.",
            "No automatic migration is provided.",
            "There are no migrations.",
            "There are no database migrations. Delete the old database first.",
            "There are no database migrations.\n\nYou must start from scratch.",
            "No migration is needed unless you use Postgres.",
            "No database migrations. Breaking: the default port changed.",
            "Nothing changes unless telemetry is on, and there are no database migrations.",
            "Mostly non-breaking, but the config file moved and you must edit it.",
            "All changes are non-breaking except the dropped v1 API.",
            "All changes are non-breaking with the exception of the v1 API.",
            "All API changes are non-breaking; the v1 API is deleted.",
            "Using SQLite? No database migrations are needed.",
            "No database migrations.\n\nFixes.\n\nSee the upgrade\nnotes for the limit.",
            "This is not a non-breaking change.",
            "No database migrations are needed for 2.x, except from 1.x.",
            "Except for Postgres users, there are no database migrations.",
            "If you are on 2.x no migration is needed; older installs run the converter.",
            "No database migrations are needed when upgrading from 3.1.",
            "You must convert the config.\n\nThere are no database migrations.",
            "- Breaking and non-breaking API changes",
            "No database migrations.\n\n- Migration 12 rebuilds the index",
            "No database migrations.\n\nFixes.\n\n### Upgrade notes\n- Cache limit",
            "No database migrations. Three behaviour changes are listed below.",
        ):
            with self.subTest(line=line):
                self.assertTrue(has_breaking_wording(line))


class InstalledReleaseTests(unittest.TestCase):
    def fetch(
        self,
        responses: Mapping[str, object],
        *,
        current: str,
        target: str,
        provider: str = "lsio",
        image_repo: str = "linuxserver/docker-bazarr",
        upstream_repo: str = "morpheus65535/bazarr",
    ) -> tuple[ReleaseNoteInfo, list[str]]:
        calls: list[str] = []

        def fetch_json(url: str) -> object:
            path = url.removeprefix(f"{API}/")
            calls.append(path)
            response = responses.get(path, {"message": "Not Found"})
            if isinstance(response, Exception):
                raise response
            return response

        context = ReleaseNoteContext(
            line_no=1,
            cache_key="key",
            provider=provider,
            image_repo=image_repo,
            upstream_repo=upstream_repo,
            current_tag=current,
            target_tag=target,
        )
        info = _fetch_release_note(context, GitHubClient(fetch_json=fetch_json), NOW)
        self.assertEqual(info.status, "ready")
        return info, calls

    def github(
        self, installed: object, *, current: str = "v1.0.0", target: str = "v1.1.0"
    ) -> tuple[ReleaseNoteInfo, list[str]]:
        return self.fetch(
            {
                f"acme/app/releases/tags/{target}": _release(
                    "acme/app", target, "- Automatic migration of settings"
                ),
                f"acme/app/releases/tags/{current}": installed,
            },
            current=current,
            target=target,
            provider="github",
            image_repo="acme/app",
            upstream_repo="acme/app",
        )

    def test_bazarr_rebuild_with_repeated_migration_lines_is_not_breaking(self) -> None:
        repo = "linuxserver/docker-bazarr"
        info, calls = self.fetch(
            {
                f"{repo}/releases/tags/v1.6.3-ls378": _release(
                    repo, "v1.6.3-ls378", BAZARR_NOTES.format(compare="ls377...ls378")
                ),
                f"{repo}/releases/tags/v1.6.3-ls377": _release(
                    repo, "v1.6.3-ls377", BAZARR_NOTES.format(compare="ls376...ls377")
                ),
            },
            current="v1.6.3-ls377",
            target="v1.6.3-ls378",
        )
        self.assertFalse(info.breaking)
        self.assertEqual(info.breaking_reasons, [])
        self.assertEqual(len(calls), 2)

    def test_calibre_macos_requirement_is_not_breaking(self) -> None:
        repo = "linuxserver/docker-calibre"
        info, calls = self.fetch(
            {
                f"{repo}/releases/tags/v9.21.0-ls440": _release(
                    repo, "v9.21.0-ls440", CALIBRE_NOTES
                )
            },
            current="v9.21.0-ls439",
            target="v9.21.0-ls440",
            image_repo=repo,
            upstream_repo="kovidgoyal/calibre",
        )
        self.assertFalse(info.breaking)
        self.assertEqual(len(calls), 1)

    def test_lsio_upstream_update_compares_the_installed_upstream_release(self) -> None:
        repo = "linuxserver/docker-bazarr"
        upstream = "morpheus65535/bazarr"
        note = "- Automatic migration of enabled providers"
        responses = {
            f"{repo}/releases/tags/v1.6.3-ls377": _release(repo, "v1.6.3-ls377", "Rebuild"),
            f"{repo}/releases/tags/v1.6.2-ls375": _release(repo, "v1.6.2-ls375", "Rebuild"),
            f"{upstream}/releases/tags/v1.6.3": _release(
                upstream, "v1.6.3", f"{note}\n- Fixed B"
            ),
            f"{upstream}/releases/tags/v1.6.2": _release(upstream, "v1.6.2", note),
        }
        info, _calls = self.fetch(
            responses, current="v1.6.2-ls375", target="v1.6.3-ls377"
        )
        self.assertEqual(info.release_tag, "v1.6.3")
        self.assertFalse(info.breaking)

        responses[f"{upstream}/releases/tags/v1.6.2"] = urllib.error.URLError("down")
        with self.assertLogs("wudup.release_note_installed", "WARNING"):
            info, _calls = self.fetch(
                responses, current="v1.6.2-ls375", target="v1.6.3-ls377"
            )
        self.assertTrue(info.breaking)

    def test_github_installed_release_decides_what_is_new(self) -> None:
        old = _release("acme/app", "v1.0.0", "- Automatic migration of settings")
        info, _calls = self.github(old)
        self.assertFalse(info.breaking)
        info, _calls = self.github(_release("acme/app", "v1.0.0", "- First release"))
        self.assertTrue(info.breaking)

    def test_unreadable_installed_release_keeps_the_flag(self) -> None:
        info, _calls = self.github({"message": "Not Found"})
        self.assertTrue(info.breaking)
        for error in (
            urllib.error.URLError("offline"),
            urllib.error.HTTPError("url", 403, "rate limited", None, None),  # type: ignore[arg-type]
            GitHubAuthenticationError("rejected"),
        ):
            with (
                self.subTest(error=error),
                self.assertLogs("wudup.release_note_installed", "WARNING") as logs,
            ):
                info, _calls = self.github(error)
            self.assertTrue(info.breaking)
            self.assertIn("stays marked as possibly breaking", logs.output[0])

    def test_cut_off_github_reply_is_a_failed_request(self) -> None:
        response = mock.MagicMock()
        response.__enter__.return_value.read.side_effect = http.client.IncompleteRead(b"")
        with (
            mock.patch("urllib.request.urlopen", return_value=response),
            self.assertRaisesRegex(OSError, "closed the connection"),
        ):
            GitHubClient().get_json(f"{API}/acme/app/releases/latest")

    def test_uncertain_installed_version_keeps_the_flag_without_a_lookup(self) -> None:
        for current, target in (("latest", "v1.1.0"), ("v1.1.0", "v1.1.0")):
            with self.subTest(current=current):
                info, calls = self.github(
                    _release("acme/app", current, "- Automatic migration of settings"),
                    current=current,
                    target=target,
                )
                self.assertTrue(info.breaking)
                self.assertEqual(len(calls), 1)

    def test_major_version_change_survives_repeated_wording(self) -> None:
        info, _calls = self.github(
            _release("acme/app", "v1.0.0", "- Automatic migration of settings"),
            target="v2.0.0",
        )
        self.assertTrue(info.breaking)
        self.assertEqual(info.breaking_reasons, ["Major version changes from 1 to 2."])


def _release(repo: str, tag: str, body: str) -> dict[str, object]:
    return {
        "tag_name": tag,
        "name": tag,
        "html_url": f"https://github.com/{repo}/releases/tag/{tag}",
        "body": body,
    }


if __name__ == "__main__":
    unittest.main()
