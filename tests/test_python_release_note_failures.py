from __future__ import annotations

import contextlib
import io
import logging
import sqlite3
import unittest
import unittest.mock
import urllib.error
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any

from wudup import web_retags
from wudup.db import init_db, open_db
from wudup.release_note_changelog import (
    ChangelogTooLargeError,
    changelog_failure_is_lasting,
)
from wudup.release_note_models import ReleaseNoteInfo
from wudup.release_note_providers import (
    GITHUB_TOKEN_REJECTED_MESSAGE,
    GitHubAuthenticationError,
    GitHubClient,
)
from wudup.release_notes import (
    cached_release_notes,
    github_latest_candidate_from_info,
    refresh_release_notes,
)
from wudup.web_discord import _status_line
from wudup.web_notification_reasons import (
    _notification_digest_reason,
    _NotificationTarget,
)
from wudup.web_release_notification_state import notification_identity
from wudup.wud_file import parse_wud_text

NOT_FOUND = {"message": "Not Found"}
GITHUB_LINE = "ghcr.io/acme/app:1.2.0 tag=1.2.1"
LSIO_LINE = "linuxserver/radarr:5.0.0-ls1 tag=5.1.0-ls1"
GHSA = "GHSA-aaaa-bbbb-cccc"
ADVISORY = {
    "ghsa_id": GHSA,
    "severity": "critical",
    "state": "published",
    "published_at": "2026-01-01T00:00:00Z",
    "html_url": f"https://github.com/acme/app/security/advisories/{GHSA}",
    "vulnerabilities": [
        {
            "package": {"ecosystem": "docker", "name": "acme/app"},
            "vulnerable_version_range": "< 1.2.1",
            "patched_versions": "1.2.1",
        }
    ],
}


class FakeGitHub:
    """Answers release requests; ``failures`` maps a URL part to an exception."""

    def __init__(self, body: str = f"Breaking: new port. Fixes {GHSA}.") -> None:
        self.failures: dict[str, Exception] = {}
        self.calls = 0
        self.changelog = ""
        self.advisories: dict[str, dict[str, Any]] = {}
        self.releases: dict[str, dict[str, Any]] = {
            "acme/app/releases/tags/1.2.1": self.release("acme/app", "1.2.1", body),
            "linuxserver/docker-radarr/releases/tags/5.1.0-ls1": self.release(
                "linuxserver/docker-radarr", "5.1.0-ls1", "- Routine rebuild"
            ),
            "Radarr/Radarr/releases/tags/v5.1.0": self.release(
                "Radarr/Radarr", "v5.1.0", "- Breaking: new port"
            ),
        }

    @staticmethod
    def release(repo: str, tag: str, body: str) -> dict[str, Any]:
        return {
            "tag_name": tag,
            "name": tag,
            "html_url": f"https://github.com/{repo}/releases/tag/{tag}",
            "body": body,
        }

    def get_text(self, url: str) -> str:
        for part, error in self.failures.items():
            if part in url:
                raise error
        return self.changelog

    def get(self, url: str) -> object:
        self.calls += 1
        for part, error in self.failures.items():
            if part in url:
                raise error
        if "advisories" in url:
            return self.advisories.get(url.rsplit("/", 1)[-1].upper(), ADVISORY)
        return next(
            (value for part, value in self.releases.items() if url.endswith(part)),
            NOT_FOUND,
        )


class FailedRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        self.github = FakeGitHub()
        logging.getLogger("wudup").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("wudup").setLevel, logging.NOTSET)

    @contextlib.contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with open_db(":memory:") as conn:
            init_db(conn)
            yield conn

    def refresh(
        self, conn: sqlite3.Connection, time: str, line: str = GITHUB_LINE
    ) -> ReleaseNoteInfo:
        [info] = refresh_release_notes(
            conn,
            parse_wud_text(f"{line}\n").targets,
            {},
            client=GitHubClient(
                fetch_json=self.github.get, fetch_text=self.github.get_text
            ),
            now=f"2026-01-01T{time}+00:00",
            redact_error=lambda text: text.replace("s3cret", "[redacted]"),
        )
        return info

    @staticmethod
    def key(info: ReleaseNoteInfo, line: str = GITHUB_LINE) -> str:
        [target] = parse_wud_text(f"{line}\n").targets
        return notification_identity(target, info).notification_key

    def assert_kept(
        self, info: ReleaseNoteInfo, good: ReleaseNoteInfo, line: str = GITHUB_LINE
    ) -> None:
        for name in (
            "status",
            "release_tag",
            "title",
            "body",
            "links",
            "breaking",
            "breaking_reasons",
            "security",
        ):
            self.assertEqual(getattr(info, name), getattr(good, name), name)
        self.assertEqual(self.key(info, line), self.key(good, line))
        self.assertTrue(info.error)

    def test_rejected_token_keeps_notes_flags_and_key_then_recovers(self) -> None:
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.assertEqual((good.status, good.breaking, good.error), ("ready", True, ""))
            self.assertEqual(good.security.outcome, "verified_critical_high")

            self.github.failures[""] = GitHubAuthenticationError(
                f"{GITHUB_TOKEN_REJECTED_MESSAGE} Detail: HTTP 401"
            )
            kept = self.refresh(conn, "06:00:00")
            [stored] = cached_release_notes(
                conn, parse_wud_text(f"{GITHUB_LINE}\n").targets, {}
            )
            for info in (kept, stored):
                self.assert_kept(info, good)
                self.assertTrue(info.error.startswith(GITHUB_TOKEN_REJECTED_MESSAGE))

            calls = self.github.calls
            self.refresh(conn, "06:14:59")
            self.assertEqual(self.github.calls, calls)
            self.assert_kept(self.refresh(conn, "06:15:00"), good)
            self.assertEqual(self.github.calls, calls + 1)

            self.github.failures.clear()
            recovered = self.refresh(conn, "06:30:00")
            self.assertEqual(recovered.error, "")
            self.assertEqual(self.key(recovered), self.key(good))
            calls = self.github.calls
            self.refresh(conn, "12:29:59")
            self.assertEqual(self.github.calls, calls)

    def test_network_failure_explains_itself_and_stays_redacted(self) -> None:
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.github.failures[""] = urllib.error.URLError("no route s3cret")
            with self.assertLogs("wudup.release_notes", "WARNING") as logs:
                kept = self.refresh(conn, "06:00:00")
            with self.assertNoLogs("wudup.release_notes", "WARNING"):
                self.refresh(conn, "06:15:00")

        self.assert_kept(kept, good)
        self.assertTrue(
            kept.error.startswith(
                "Could not load release notes for acme/app. GitHub could not be reached."
            )
        )
        self.assertIn("Detail: URLError:", kept.error)
        self.assertNotIn("s3cret", kept.error + "".join(logs.output))

    def test_first_fetch_failure_is_still_an_error(self) -> None:
        for code, reason in ((403, "rate limit"), (500, "GitHub answered with HTTP 500")):
            with self.subTest(code=code), self.db() as conn:
                error = urllib.error.HTTPError("https://x", code, "no", {}, io.BytesIO())
                self.addCleanup(error.close)
                self.github.failures[""] = error
                info = self.refresh(conn, "00:00:00")
                self.assertEqual((info.status, info.breaking), ("error", False))
                self.assertIn(reason, info.error)

    def test_other_target_or_digest_does_not_inherit_notes(self) -> None:
        with self.db() as conn:
            self.refresh(conn, "00:00:00")
            self.github.failures[""] = TimeoutError("timed out")
            for line in (
                "ghcr.io/acme/app:1.2.0 tag=1.2.2",
                f"ghcr.io/acme/app:1.2.0 tag=1.2.1 sha256={'a' * 64}",
            ):
                with self.subTest(line=line):
                    info = self.refresh(conn, "06:00:00", line)
                    self.assertEqual((info.status, info.body), ("error", ""))

    def test_not_found_answer_keeps_its_key(self) -> None:
        self.github.releases.clear()
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.assertEqual(good.status, "not_found")
            self.github.failures[""] = TimeoutError("timed out")
            self.assert_kept(self.refresh(conn, "06:00:00"), good)

    def test_failed_advisory_lookup_keeps_verified_flag(self) -> None:
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.github.failures["advisories"] = TimeoutError("timed out")
            self.assert_kept(self.refresh(conn, "06:00:00"), good)

    def test_capped_and_failed_advisory_lookup_keeps_verified_flag(self) -> None:
        ids = " ".join(f"GHSA-aaaa-bbbb-ccc{n}" for n in range(5))
        self.github = FakeGitHub(f"Breaking: new port. Fixes {ids}.")
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.assertEqual(good.security.outcome, "verified_critical_high")
            self.github.failures["advisories"] = TimeoutError("timed out")
            self.assert_kept(self.refresh(conn, "06:00:00"), good)

    def test_partly_failed_advisory_lookup_keeps_severity_and_key(self) -> None:
        other = "GHSA-dddd-eeee-ffff"
        self.github = FakeGitHub(f"Fixes {GHSA} and {other}.")
        self.github.advisories[other.upper()] = {**ADVISORY, "ghsa_id": other, "severity": "high"}
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.assertEqual(good.security.severity, "critical")
            self.github.failures[GHSA.upper()] = TimeoutError("timed out")
            self.assert_kept(self.refresh(conn, "06:00:00"), good)

        # A result that was partial from the start is not marked out of date forever.
        with self.db() as conn:
            first = self.refresh(conn, "00:00:00")
            self.assertEqual(first.security.severity, "high")
            again = self.refresh(conn, "06:00:00")
            self.assertEqual((again.error, self.key(again)), ("", self.key(first)))

    def test_failed_changelog_fetch_keeps_its_flags(self) -> None:
        self.github = FakeGitHub(
            "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)"
        )
        self.github.changelog = f"## 1.2.1\n\n- Breaking: new port. Fixes {GHSA}.\n"
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.assertEqual(
                (good.breaking, good.security.outcome), (True, "verified_critical_high")
            )
            self.github.failures["raw.githubusercontent.com"] = TimeoutError("timed out")
            self.assert_kept(self.refresh(conn, "06:00:00"), good)
            self.github.failures.clear()
            self.assertEqual(self.refresh(conn, "06:15:00").error, "")

    def test_first_changelog_failure_retries_after_fifteen_minutes(self) -> None:
        self.github = FakeGitHub(
            "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)"
        )
        self.github.changelog = "## 1.2.1\n\n- Breaking: new port.\n"
        self.github.failures["raw.githubusercontent.com"] = TimeoutError()
        with self.db() as conn:
            self.assertFalse(self.refresh(conn, "00:00:00").breaking)
            self.github.failures.clear()
            self.assertFalse(self.refresh(conn, "00:14:59").breaking)
            self.assertTrue(self.refresh(conn, "00:15:00").breaking)
            calls = self.github.calls
            self.refresh(conn, "06:14:59")
            self.assertEqual(self.github.calls, calls)

    def test_first_installed_notes_failure_retries_after_fifteen_minutes(self) -> None:
        self.github = FakeGitHub("Breaking: new port.")
        installed = "acme/app/releases/tags/1.2.0"
        self.github.releases[installed] = self.github.release(
            "acme/app", "1.2.0", "Breaking: new port."
        )
        self.github.failures[installed] = TimeoutError()
        with self.db() as conn:
            self.assertTrue(self.refresh(conn, "00:00:00").breaking)
            self.github.failures.clear()
            self.assertTrue(self.refresh(conn, "00:14:59").breaking)
            self.assertFalse(self.refresh(conn, "00:15:00").breaking)

    def test_first_partial_advisory_lookup_retries_after_fifteen_minutes(self) -> None:
        other = "GHSA-dddd-eeee-ffff"
        self.github = FakeGitHub(f"Fixes {GHSA} and {other}.")
        self.github.advisories[other.upper()] = {
            **ADVISORY, "ghsa_id": other, "severity": "high"
        }
        self.github.failures[GHSA.upper()] = TimeoutError()
        with self.db() as conn:
            self.assertEqual(self.refresh(conn, "00:00:00").security.severity, "high")
            self.github.failures.clear()
            self.assertEqual(self.refresh(conn, "00:14:59").security.severity, "high")
            self.assertEqual(self.refresh(conn, "00:15:00").security.severity, "critical")

    def test_first_capped_failed_advisory_lookup_retries(self) -> None:
        ids = " ".join(f"GHSA-aaaa-bbbb-ccc{n}" for n in range(5))
        self.github = FakeGitHub(f"Fixes {ids}.")
        self.github.failures["advisories"] = TimeoutError()
        with self.db() as conn:
            self.assertTrue(self.refresh(conn, "00:00:00").security.lookup_failed)
            self.github.failures.clear()
            calls = self.github.calls
            self.refresh(conn, "00:14:59")
            self.assertEqual(self.github.calls, calls)
            self.assertFalse(self.refresh(conn, "00:15:00").security.lookup_failed)

    def test_first_installed_changelog_failure_retries(self) -> None:
        self.github = FakeGitHub("Breaking: new port.")
        installed = "acme/app/releases/tags/1.2.0"
        self.github.releases[installed] = self.github.release(
            "acme/app", "1.2.0",
            "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)",
        )
        self.github.changelog = "## 1.2.0\n\n- Breaking: new port.\n"
        self.github.failures["raw.githubusercontent.com"] = TimeoutError()
        with self.db() as conn:
            self.assertTrue(self.refresh(conn, "00:00:00").breaking)
            self.github.failures.clear()
            self.assertTrue(self.refresh(conn, "00:14:59").breaking)
            self.assertFalse(self.refresh(conn, "00:15:00").breaking)

    def test_lasting_changelog_failure_keeps_normal_interval(self) -> None:
        self.github = FakeGitHub(
            "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)"
        )
        self.github.changelog = "## 1.2.1\n\n- Breaking: new port.\n"
        self.github.failures["raw.githubusercontent.com"] = ChangelogTooLargeError()
        with self.db() as conn:
            self.assertFalse(self.refresh(conn, "00:00:00").breaking)
            self.github.failures.clear()
            self.assertFalse(self.refresh(conn, "00:15:00").breaking)
            self.assertTrue(self.refresh(conn, "06:00:00").breaking)

    def test_removed_changelog_keeps_flags_without_marking_them_stale(self) -> None:
        self.github = FakeGitHub(
            "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)"
        )
        self.github.changelog = f"## 1.2.1\n\n- Breaking: new port. Fixes {GHSA}.\n"
        gone = urllib.error.HTTPError("https://x", 404, "Not Found", {}, io.BytesIO())
        self.addCleanup(gone.close)
        for error in (gone, ChangelogTooLargeError("too large")):
            with self.subTest(error=error), self.db() as conn:
                self.github.failures.clear()
                good = self.refresh(conn, "00:00:00")
                self.assertTrue(good.breaking)
                self.github.failures["raw.githubusercontent.com"] = error
                kept = self.refresh(conn, "06:00:00")
                self.assertEqual(
                    (kept.error, kept.breaking, kept.body, kept.security, self.key(kept)),
                    ("", True, good.body, good.security, self.key(good)),
                )
                calls = self.github.calls
                self.refresh(conn, "11:59:59")
                self.assertEqual(self.github.calls, calls)

                # Another release never inherits the removed changelog's text.
                self.github.releases["acme/app/releases/tags/1.2.1"]["html_url"] += "-new"
                self.assertFalse(self.refresh(conn, "12:00:00").breaking)
                self.github.releases["acme/app/releases/tags/1.2.1"][
                    "html_url"
                ] = good.links[0].url

    def test_removed_changelog_text_is_still_checked_for_advisories(self) -> None:
        self.github = FakeGitHub(
            "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)"
        )
        self.github.changelog = f"## 1.2.1\n\n- Fixes {GHSA}.\n"
        self.github.advisories[GHSA.upper()] = NOT_FOUND
        with self.db() as conn:
            first = self.refresh(conn, "00:00:00")
            self.assertEqual(first.security.reason_code, "advisory_unresolved")
            self.github.failures["raw.githubusercontent.com"] = ChangelogTooLargeError()
            self.github.advisories.clear()
            verified = self.refresh(conn, "00:15:00")
        self.assertEqual((verified.error, verified.body), ("", first.body))
        self.assertEqual(verified.security.outcome, "verified_critical_high")

    def test_removed_lsio_changelog_is_kept_only_for_the_same_upstream(self) -> None:
        upstream = "Radarr/Radarr/releases/tags/v5.1.0"
        self.github.releases[upstream]["body"] = (
            "See the [changelog](https://github.com/Radarr/Radarr/blob/main/CHANGELOG.md)"
        )
        self.github.changelog = "## 5.1.0\n\n- Breaking: new port.\n"
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00", LSIO_LINE)
            self.assertTrue(good.breaking)
            self.github.failures["raw.githubusercontent.com"] = ChangelogTooLargeError()
            kept = self.refresh(conn, "06:00:00", LSIO_LINE)
            self.assertEqual((kept.error, kept.breaking, kept.body), ("", True, good.body))
            self.github.releases[upstream]["tag_name"] = "v5.1.0-moved"
            moved = self.refresh(conn, "12:00:00", LSIO_LINE)
            self.assertNotIn("new port", moved.body)

    def test_release_text_edited_after_its_changelog_is_removed_counts(self) -> None:
        link = "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)"
        for name, section, edit, breaking, outcome in (
            ("breaking", f"Fixes {GHSA}.", "Breaking: new port.", True, None),
            ("security", "Breaking: new port.", f"Fixes {GHSA}.", True, None),
            ("neutral", "Routine fixes.", "Thanks to everyone.", False, "ordinary"),
        ):
            with self.subTest(name), self.db() as conn:
                self.github = FakeGitHub(link)
                self.github.changelog = f"## 1.2.1\n\n- {section}\n"
                good = self.refresh(conn, "00:00:00")
                self.github.failures["raw.githubusercontent.com"] = ChangelogTooLargeError()

                unchanged = self.refresh(conn, "06:00:00")
                self.assertEqual(
                    (unchanged.body, unchanged.breaking, self.key(unchanged)),
                    (good.body, good.breaking, self.key(good)),
                )

                release = self.github.releases["acme/app/releases/tags/1.2.1"]
                release["body"] = f"{edit}\n\n{link}"
                edited = self.refresh(conn, "12:00:00")
                self.assertEqual((edited.error, edited.breaking), ("", breaking))
                self.assertEqual(
                    edited.security.outcome, outcome or "verified_critical_high"
                )
                self.assertEqual(edited.body.count(edit), 1)
                self.assertIn(section, edited.body)

                # The added text is kept once, however often the notes are refreshed.
                again = self.refresh(conn, "18:00:00")
                self.assertEqual(again.body, edited.body)
                self.assertEqual(self.key(again), self.key(edited))
                calls = self.github.calls
                self.refresh(conn, "23:59:59")
                self.assertEqual(self.github.calls, calls)

    def test_release_edited_to_skip_its_changelog_keeps_the_warnings(self) -> None:
        link = "See the [changelog](https://github.com/acme/app/blob/main/CHANGELOG.md)"
        for name, edited_body in (
            ("link removed", "Released."),
            ("over 200 characters", f"{'Thanks to everyone. ' * 15}\n\n{link}"),
        ):
            with self.subTest(name), self.db() as conn:
                self.github = FakeGitHub(link)
                self.github.changelog = (
                    f"## 1.2.1\n\n- Breaking: new port. Fixes {GHSA}.\n"
                )
                good = self.refresh(conn, "00:00:00")
                self.assertEqual(
                    (good.breaking, good.security.outcome),
                    (True, "verified_critical_high"),
                )
                self.github.failures["raw.githubusercontent.com"] = ChangelogTooLargeError()
                self.refresh(conn, "06:00:00")
                release = self.github.releases["acme/app/releases/tags/1.2.1"]
                release["body"] = edited_body
                edited = self.refresh(conn, "12:00:00")
                self.assertEqual(
                    (edited.error, edited.breaking, edited.security, self.key(edited)),
                    ("", True, good.security, self.key(good)),
                )
                self.assertIn(edited_body.split("\n\n")[0].strip(), edited.body)

                # Once the changelog loads again, its current text decides.
                self.github.failures.clear()
                release["body"] = link
                self.github.changelog = "## 1.2.1\n\n- Routine fixes.\n"
                loaded = self.refresh(conn, "18:00:00")
                self.assertEqual(
                    (loaded.error, loaded.breaking, loaded.security.outcome),
                    ("", False, "ordinary"),
                )
                self.assertNotIn("new port", loaded.body)

    def test_lasting_changelog_failures_are_told_apart(self) -> None:
        for code, lasting in ((302, True), (404, True), (403, False), (500, False)):
            error = urllib.error.HTTPError("https://x", code, "x", {}, io.BytesIO())
            self.addCleanup(error.close)
            self.assertIs(changelog_failure_is_lasting(error), lasting, code)
        self.assertFalse(changelog_failure_is_lasting(TimeoutError()))

    def test_failed_lsio_upstream_lookup_keeps_full_notes(self) -> None:
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00", LSIO_LINE)
            self.assertEqual((good.release_tag, good.breaking), ("v5.1.0", True))
            self.github.failures["Radarr/Radarr"] = TimeoutError("timed out")
            self.assert_kept(self.refresh(conn, "06:00:00", LSIO_LINE), good, LSIO_LINE)

            # A new LinuxServer release is not the one the kept notes describe.
            self.github.releases["linuxserver/docker-radarr/releases/tags/5.1.0-ls1"] = (
                FakeGitHub.release("linuxserver/docker-radarr", "5.1.0-ls2", "- New")
            )
            newer = self.refresh(conn, "06:15:00", LSIO_LINE)
            self.assertEqual((newer.release_tag, newer.error), ("5.1.0-ls2", ""))

    def test_kept_notes_are_not_presented_as_current(self) -> None:
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.github.failures[""] = TimeoutError("timed out")
            kept = self.refresh(conn, "06:00:00")

        self.assertIsNotNone(github_latest_candidate_from_info(good))
        self.assertIsNone(github_latest_candidate_from_info(kept))
        self.assertEqual(web_retags._github_latest_info_warning(kept), kept.error)
        settings: Any = SimpleNamespace(command_env={})
        with unittest.mock.patch(
            "wudup.web_discord._redact_sensitive_text", lambda _settings, text: text
        ):
            self.assertIn("may be out of date", _status_line(settings, kept))

    def test_digest_reason_marks_kept_notes(self) -> None:
        self.github = FakeGitHub("Routine fixes.")
        with self.db() as conn:
            good = self.refresh(conn, "00:00:00")
            self.github.failures[""] = TimeoutError("timed out")
            kept = self.refresh(conn, "06:00:00")
        [target] = parse_wud_text(f"{GITHUB_LINE}\n").targets
        row = _NotificationTarget(target=target, service_key="web/app")
        good_reason, kept_reason = (
            _notification_digest_reason(
                row, note, None, current_version="1.2.0", target_version="1.2.1"
            )
            for note in (good, kept)
        )
        self.assertEqual(good_reason[:2], ("routine", "patch_bump"))
        self.assertEqual(kept_reason[:2], ("needs_review", "release_notes_stale"))
        self.assertTrue(kept_reason[2].endswith("(notes may be out of date)"))


if __name__ == "__main__":
    unittest.main()
