from __future__ import annotations

import contextlib
import logging
import sqlite3
import unittest
import urllib.error
from collections.abc import Iterator
from dataclasses import replace
from email.message import Message
from typing import Any

from wudup.db import init_db, open_db
from wudup.release_note_changelog import ChangelogTooLargeError
from wudup.release_note_models import (
    IncludedRelease,
    ReleaseNoteInfo,
    ReleaseNoteLink,
)
from wudup.release_note_providers import GitHubAuthenticationError, GitHubClient
from wudup.release_note_range import (
    INCLUDED_BODIES_MAX_CHARS,
    INCLUDED_CHANGELOG_FILES_MAX,
    INCLUDED_RELEASES_MAX,
    release_names,
    select_included_releases,
)
from wudup.release_notes import cached_release_notes, refresh_release_notes
from wudup.web_discord import _digest_links, _included_release_lines
from wudup.web_models import ReleaseNoteInfo as ReleaseNoteResponse
from wudup.web_notification_reasons import (
    _notification_digest_reason,
    _NotificationTarget,
)
from wudup.web_release_notification_state import notification_identity
from wudup.wud_file import parse_wud_text

REPO = "acme/app"
API = f"https://api.github.com/repos/{REPO}"
LIST_URL = f"{API}/releases?per_page=100"
WORDING = "mentions a migration, incompatibility, or removal."
GHSA = "GHSA-AAAA-BBBB-CCCC"


def release(tag: str, body: str = "- Fixes", **extra: Any) -> dict[str, Any]:
    return {
        "tag_name": tag,
        "name": tag,
        "html_url": f"https://github.com/{REPO}/releases/tag/{tag}",
        "body": body,
        "draft": False,
        "prerelease": False,
        **extra,
    }


def verified_advisory() -> dict[str, Any]:
    return {
        "ghsa_id": GHSA,
        "severity": "critical",
        "state": "published",
        "published_at": "2026-01-01T00:00:00Z",
        "vulnerabilities": [
            {
                "package": {"ecosystem": "docker", "name": REPO},
                "vulnerable_version_range": "< 1.8.0",
                "patched_versions": "1.8.0",
            }
        ],
    }


def selected(tags: list[str], current: str, offered: str, **kwargs: Any) -> list[str]:
    releases, _truncated = select_included_releases(
        [release(tag) for tag in tags], current, offered, REPO, **kwargs
    )
    return [str(item["tag_name"]) for item in releases]


class SelectIncludedReleasesTests(unittest.TestCase):
    def test_returns_releases_between_versions_newest_first(self) -> None:
        tags = ["v3.0.1", "v2.39.0", "v3.0.0", "v2.40.0", "v2.9.0", "v3.1.0"]
        self.assertEqual(selected(tags, "2.39.0", "v3.0.1"), ["v3.0.0", "v2.40.0"])

    def test_compares_numbers_not_text_and_ignores_trailing_zeros(self) -> None:
        self.assertEqual(
            selected(["v1.9.0", "v1.10.0", "v1.8", "v1.8.0"], "1.8.0-alpine", "v1.11.0"),
            ["v1.10.0", "v1.9.0"],
        )

    def test_drafts_and_prereleases_are_left_out(self) -> None:
        releases = [
            release("v2.0.0"),
            release("v2.0.0-rc.1"),
            release("v1.9.0", prerelease=True),
            release("v1.8.0", draft=True),
            release("v1.7.0"),
        ]
        included, truncated = select_included_releases(releases, "1.6.0", "v2.0.0", REPO)
        self.assertEqual([item["tag_name"] for item in included], ["v1.7.0"])
        self.assertFalse(truncated)

    def test_prerelease_target_includes_prereleases(self) -> None:
        self.assertEqual(
            selected(["v2.0-rc10", "v2.0-rc2", "v2.0-beta1"], "1.0", "v2.0-rc10"),
            ["v2.0-rc2", "v2.0-beta1"],
        )

    def test_hotfix_follows_its_release_and_build_stamp_equals_it(self) -> None:
        self.assertEqual(
            selected(["v1.2-hotfix1", "v1.2-202610261649", "v1.2"], "1.2", "v1.3"),
            ["v1.2-hotfix1"],
        )

    def test_versions_without_an_order_have_no_range(self) -> None:
        tags = ["v1.1.0", "v1.2.0"]
        for current, offered in (
            ("latest", "v2.0.0"),
            ("1.0.0", "nightly"),
            ("2.0.0", "v1.0.0"),
            ("1.0.0", "v1.0.0"),
            ("1.0.0", "v" + "9." * 80 + "0"),
        ):
            with self.subTest(current=current, offered=offered[:20]):
                self.assertEqual(selected(tags, current, offered), [])

    def test_releases_of_the_same_version_are_all_kept(self) -> None:
        self.assertEqual(
            selected(["v12.4-20260115", "v12.4-20260101", "12.4"], "12.3", "v12.5"),
            ["v12.4-20260115", "v12.4-20260101", "12.4"],
        )

    def test_full_page_is_enough_within_one_version_line(self) -> None:
        tags = ["v1.0.5", "v2.1.0", "v1.0.4", "v2.0.0"]
        _included, truncated = select_included_releases(
            [release(tag) for tag in tags], "1.0.4", "v1.0.5", REPO, page_full=True
        )
        self.assertFalse(truncated)

    def test_full_page_with_one_line_out_of_order_is_truncated(self) -> None:
        _included, truncated = select_included_releases(
            [release(tag) for tag in ("v1.0.4", "v1.0.6")],
            "1.0.4", "v1.0.6", REPO, page_full=True,
        )
        self.assertTrue(truncated)

    def test_numeric_suffix_orders_as_a_prerelease(self) -> None:
        self.assertEqual(selected(["v1.1", "v1.1-1"], "1.0", "v1.1-2"), ["v1.1-1"])
        self.assertEqual(selected(["v1.1-1"], "1.0", "v1.1-rc1"), ["v1.1-1"])
        marked = [release("v1.1-1", prerelease=True), release("v1.1-3")]
        included, _truncated = select_included_releases(marked, "1.0", "v1.2", REPO)
        self.assertEqual([item["tag_name"] for item in included], ["v1.1-3"])

    def test_builds_of_the_installed_and_offered_version_are_ordered(self) -> None:
        old, middle, new = (f"v12.4-202610{day}0000" for day in ("01", "15", "26"))
        for tags, current, offered, expected in (
            ([new, middle], "12.3", new, [middle]),
            ([new, middle], "12.3", middle, []),
            (["v12.5", new, old], old, "v12.5", [new]),
            ([new, middle, old], old, new, [middle]),
            # Which build is installed is unknown, so its own version is left out.
            (["v12.5", new], "12.4", "v12.5", []),
            (["v12.5", "12.5"], "12.4", "v12.5", ["12.5"]),
        ):
            with self.subTest(current=current, offered=offered):
                self.assertEqual(selected(tags, current, offered), expected)

    def test_major_release_tagged_without_dots_is_included(self) -> None:
        self.assertEqual(
            selected(["v3.0.1", "v3", "chart-3", "v2"], "2.39.0", "v3.0.1"), ["v3"]
        )

    def test_range_is_capped_and_says_so(self) -> None:
        for count, expected in ((INCLUDED_RELEASES_MAX, False), (INCLUDED_RELEASES_MAX + 1, True)):
            with self.subTest(count=count):
                included, truncated = select_included_releases(
                    [release(f"v1.{minor}.0") for minor in range(1, count + 1)],
                    "1.0.0",
                    "v2.0.0",
                    REPO,
                )
                self.assertEqual(len(included), INCLUDED_RELEASES_MAX)
                self.assertEqual(included[0]["tag_name"], f"v1.{count}.0")
                self.assertEqual(truncated, expected)

    def test_full_page_that_ends_before_the_installed_version_is_truncated(self) -> None:
        for tags, expected in (
            (["v1.9.0"], True),
            (["v1.9.0", "v1.0.0"], False),
            # An older version on the page may be a recent backport.
            (["v1.9.0", "v0.9.9"], True),
            # The installed version was published after a newer line: a backport.
            (["v1.0.0", "v1.9.0"], True),
        ):
            with self.subTest(tags=tags):
                _included, truncated = select_included_releases(
                    [release(tag) for tag in tags], "1.0.0", "v2.0.0", REPO, page_full=True
                )
                self.assertEqual(truncated, expected)

    def test_release_names_are_bounded(self) -> None:
        self.assertEqual(release_names(["v1"]), "v1")
        self.assertEqual(release_names(["v3", "v2", "v1"]), "v3, v2 and v1")
        self.assertEqual(release_names(["v5", "v4", "v3", "v2", "v1"]), "v5, v4, v3 and 2 more")


class IncludedReleaseRefreshTests(unittest.TestCase):
    def setUp(self) -> None:
        self.releases = [release("v1.8.1"), release("v1.8.0"), release("v1.7.8")]
        self.failures: dict[str, Exception] = {}
        self.changelogs: dict[str, str] = {}
        self.advisories: dict[str, object] = {}
        self.calls: list[str] = []
        logging.getLogger("wudup").setLevel(logging.CRITICAL)
        self.addCleanup(logging.getLogger("wudup").setLevel, logging.NOTSET)

    def fetch_json(self, url: str) -> object:
        self.calls.append(url)
        for part, error in self.failures.items():
            if part in url:
                raise error
        if url == LIST_URL:
            return self.releases
        if "/releases/tags/" in url:
            tag = url.rsplit("/", 1)[-1]
            return next(
                (item for item in self.releases if item["tag_name"] == tag),
                {"message": "Not Found"},
            )
        return self.advisories.get(url.rsplit("/", 1)[-1], {"message": "Not Found"})

    def fetch_text(self, url: str) -> str:
        self.calls.append(url)
        for part, error in self.failures.items():
            if part in url:
                raise error
        return self.changelogs[url]

    @contextlib.contextmanager
    def db(self) -> Iterator[sqlite3.Connection]:
        with open_db(":memory:") as conn:
            init_db(conn)
            yield conn

    def refresh(
        self,
        conn: sqlite3.Connection,
        line: str = "ghcr.io/acme/app:1.7.8 tag=1.8.1",
        time: str = "00:00:00",
    ) -> ReleaseNoteInfo:
        self.calls.clear()
        targets = parse_wud_text(f"{line}\n").targets
        [info] = refresh_release_notes(
            conn,
            targets,
            {},
            client=GitHubClient(fetch_json=self.fetch_json, fetch_text=self.fetch_text),
            now=f"2026-01-01T{time}+00:00",
        )
        [stored] = cached_release_notes(conn, targets, {})
        self.assertEqual(stored.included_releases, info.included_releases)
        self.assertEqual(stored.included_truncated, info.included_truncated)
        self.assertEqual(stored.included_lookup_failed, info.included_lookup_failed)
        return info

    def tags(self, info: ReleaseNoteInfo) -> list[str]:
        return [item.release_tag for item in info.included_releases]

    def test_flags_breaking_wording_in_a_release_in_between(self) -> None:
        self.releases[1]["body"] = "## Breaking changes\n- API tokens were removed"
        with self.db() as conn:
            info = self.refresh(conn)

        self.assertEqual(info.release_tag, "v1.8.1")
        self.assertEqual(self.tags(info), ["v1.8.0"])
        self.assertTrue(info.included_releases[0].breaking)
        self.assertTrue(info.breaking)
        self.assertEqual(info.breaking_reasons, [f"Also included: v1.8.0 {WORDING}"])
        # One listing answers every release lookup, the installed release included.
        self.assertEqual(self.calls, [LIST_URL])
        self.assertEqual(info.links[0].url, self.releases[0]["html_url"])
        self.assertEqual(
            (info.links[-1].kind, info.links[-1].url),
            ("release_list", f"https://github.com/{REPO}/releases"),
        )

    def test_wording_the_installed_version_already_had_is_not_flagged(self) -> None:
        for item in self.releases[1:]:
            item["body"] = "- Migration needed when coming from 1.0"
        with self.db() as conn:
            info = self.refresh(conn)
        self.assertFalse(info.breaking)
        self.assertFalse(info.included_releases[0].breaking)

    def test_single_release_and_moving_tags_behave_as_before(self) -> None:
        with self.db() as conn:
            info = self.refresh(conn, "ghcr.io/acme/app:1.8.0 tag=1.8.1")
            self.assertEqual(info.included_releases, [])
            self.assertNotIn("release_list", [link.kind for link in info.links])

            self.releases.append(release("latest"))
            self.refresh(conn, "ghcr.io/acme/app:latest tag=1.8.1")
            self.assertNotIn(LIST_URL, self.calls)

    def test_a_tag_outside_a_full_page_is_still_looked_up(self) -> None:
        old = release("v1.0.1")
        page = [release(f"v2.{minor}.0") for minor in range(100)]

        def fetch(url: str) -> object:
            if url == LIST_URL:
                return page
            return old if url.endswith("/tags/v1.0.1") else {"message": "Not Found"}

        with self.db() as conn:
            [info] = refresh_release_notes(
                conn,
                parse_wud_text("ghcr.io/acme/app:1.0.0 tag=1.0.1\n").targets,
                {},
                client=GitHubClient(fetch_json=fetch),
            )
        self.assertEqual(info.release_tag, "v1.0.1")
        self.assertTrue(info.included_truncated)

    def test_security_wording_in_between_names_the_release(self) -> None:
        self.releases[1]["body"] = "- Security hardening"
        with self.db() as conn:
            info = self.refresh(conn)
        self.assertEqual(info.security.outcome, "needs_review")
        self.assertIn("found in included release v1.8.0.", info.security.reason)
        self.assertTrue(info.included_releases[0].security_signal)

    def test_advisory_fixed_in_between_is_verified(self) -> None:
        self.releases[1]["body"] = f"- Fixes {GHSA}"
        self.advisories[GHSA] = verified_advisory()
        with self.db() as conn:
            info = self.refresh(conn)
        self.assertEqual(info.security.outcome, "verified_critical_high")
        self.assertEqual(info.security.advisory_ids, [GHSA])

    def test_offered_release_advisories_are_looked_up_first(self) -> None:
        self.releases[0]["body"] = "Fixes GHSA-zzzz-zzzz-zzzz"
        self.releases[1]["body"] = " ".join(f"GHSA-aaaa-aaaa-000{n}" for n in range(6))
        with self.db() as conn:
            info = self.refresh(conn)
        advisory_calls = [url for url in self.calls if "advisories" in url]
        self.assertTrue(advisory_calls[0].endswith("GHSA-ZZZZ-ZZZZ-ZZZZ"))
        self.assertTrue(info.security.lookup_truncated)

    def test_failed_listing_still_shows_the_offered_release_and_retries(self) -> None:
        self.failures["per_page=100"] = TimeoutError("timed out")
        with self.db() as conn:
            info = self.refresh(conn)
            self.assertEqual((info.status, info.release_tag), ("ready", "v1.8.1"))
            self.assertTrue(info.included_lookup_failed)

            self.failures.clear()
            self.refresh(conn, time="00:14:59")
            self.assertEqual(self.calls, [])
            info = self.refresh(conn, time="00:15:00")
        self.assertEqual(self.tags(info), ["v1.8.0"])
        self.assertFalse(info.included_lookup_failed)

    def test_failed_listing_keeps_the_releases_found_before(self) -> None:
        self.releases[1]["body"] = "Breaking: new port"
        with self.db() as conn:
            good = self.refresh(conn)
            self.failures["per_page=100"] = urllib.error.HTTPError(
                LIST_URL, 502, "Bad Gateway", Message(), None
            )
            kept = self.refresh(conn, time="06:00:00")
        self.assertEqual(kept.included_releases, good.included_releases)
        self.assertTrue(kept.breaking)
        self.assertIn("Could not list the acme/app releases", kept.error)

    def test_rejected_token_is_reported(self) -> None:
        self.failures["per_page=100"] = GitHubAuthenticationError("token rejected")
        with self.db() as conn:
            info = self.refresh(conn)
        self.assertEqual((info.status, info.error), ("error", "token rejected"))

    def test_a_flag_is_dropped_when_the_release_is_corrected(self) -> None:
        self.releases[1]["body"] = "Breaking: new port"
        with self.db() as conn:
            self.assertTrue(self.refresh(conn).breaking)
            self.releases[1]["body"] = "- Fixes"
            self.assertFalse(self.refresh(conn, time="06:00:00").breaking)

    def test_changelogs_linked_in_between_are_read_a_bounded_number_of_times(self) -> None:
        raw = f"https://raw.githubusercontent.com/{REPO}"
        self.releases = [release("v2.0.0"), release("v1.0.0")]
        for minor in range(1, INCLUDED_CHANGELOG_FILES_MAX + 3):
            tag = f"v1.{minor}.0"
            url = f"https://github.com/{REPO}/blob/{tag}/CHANGELOG.md"
            self.releases.append(release(tag, f"[changelog]({url})"))
            self.changelogs[f"{raw}/{tag}/CHANGELOG.md"] = f"## {tag}\n\nBreaking: {tag}\n"
        with self.db() as conn:
            info = self.refresh(conn, "ghcr.io/acme/app:1.0.0 tag=2.0.0")
        self.assertEqual(
            len([url for url in self.calls if url.startswith(raw)]),
            INCLUDED_CHANGELOG_FILES_MAX,
        )
        self.assertIn("Breaking: v1.7.0", info.included_releases[0].body)
        self.assertFalse(info.included_lookup_failed)
        self.assertEqual(
            [item.changelog_unread for item in info.included_releases],
            [False] * INCLUDED_CHANGELOG_FILES_MAX + [True, True],
        )
        self.assertTrue(info.included_incomplete)

    def test_changelog_over_the_size_limit_is_reported_as_unread(self) -> None:
        page = f"https://github.com/{REPO}/blob/main/CHANGELOG.md"
        self.releases[1]["body"] = f"[changelog]({page})"
        self.releases.append(release("v1.7.9", f"[changelog]({page})"))
        self.failures["raw.githubusercontent.com"] = ChangelogTooLargeError("too large")
        with self.db() as conn:
            info = self.refresh(conn)
        self.assertEqual(
            [item.changelog_unread for item in info.included_releases], [True, True]
        )
        self.assertTrue(info.included_incomplete)
        # Asking again soon would not help.
        self.assertFalse(info.included_lookup_failed)

    def test_row_from_before_the_range_check_is_incomplete_and_refreshed(self) -> None:
        targets = parse_wud_text("ghcr.io/acme/app:1.7.8 tag=1.8.1\n").targets
        with self.db() as conn:
            self.refresh(conn)
            conn.execute(
                "UPDATE release_note_cache SET metadata_json = "
                "json_remove(metadata_json, '$.included_releases')"
            )
            [old] = cached_release_notes(conn, targets, {})
            self.assertTrue(old.included_incomplete)
            info = self.refresh(conn, time="00:15:00")
        self.assertEqual(self.tags(info), ["v1.8.0"])
        self.assertFalse(info.included_incomplete)

    def test_overlapping_failed_refresh_keeps_the_other_ones_warning(self) -> None:
        self.releases[1]["body"] = "Breaking: new port"
        targets = parse_wud_text("ghcr.io/acme/app:1.7.8 tag=1.8.1\n").targets
        with self.db() as conn:

            def fetch(url: str) -> object:
                if url == LIST_URL:
                    # The other refresh finishes while this one waits, then fails.
                    self.refresh(conn)
                    raise TimeoutError("timed out")
                return self.fetch_json(url)

            [info] = refresh_release_notes(
                conn, targets, {}, client=GitHubClient(fetch_json=fetch),
                now="2026-01-01T00:00:01+00:00",
            )
            [stored] = cached_release_notes(conn, targets, {})
        self.assertTrue(info.breaking)
        self.assertEqual(stored.breaking_reasons, [f"Also included: v1.8.0 {WORDING}"])

    def test_one_changelog_shared_by_releases_is_read_once(self) -> None:
        url = f"https://github.com/{REPO}/blob/main/CHANGELOG.md"
        raw = f"https://raw.githubusercontent.com/{REPO}/main/CHANGELOG.md"
        self.releases.append(release("v1.7.9", f"[changelog]({url})"))
        self.releases[1]["body"] = f"[changelog]({url})"
        self.changelogs[raw] = "## v1.8.0\n\nBreaking: port\n\n## v1.7.9\n\n- Fix\n"
        with self.db() as conn:
            info = self.refresh(conn)
        self.assertEqual(self.calls.count(raw), 1)
        self.assertEqual([item.breaking for item in info.included_releases], [True, False])

    def linked_changelogs(self, **sections: str) -> dict[str, str]:
        """Link v1.8.0 and v1.7.9 to one changelog file each; return their URLs."""

        urls: dict[str, str] = {}
        self.releases = [release("v1.8.1"), release("v1.7.8")]
        for name, tag in (("newer", "v1.8.0"), ("older", "v1.7.9")):
            page = f"https://github.com/{REPO}/blob/{tag}/CHANGELOG.md"
            urls[name] = f"https://raw.githubusercontent.com/{REPO}/{tag}/CHANGELOG.md"
            self.changelogs[urls[name]] = f"## {tag}\n\n{sections.get(name, '- Fix')}\n"
            self.releases.insert(-1, release(tag, f"[changelog]({page})"))
        return urls

    def test_alternating_changelog_failures_keep_earlier_warnings(self) -> None:
        urls = self.linked_changelogs(newer="Breaking: port. Security fix.")
        with self.db() as conn:
            self.failures = {urls["older"]: TimeoutError("timed out")}
            first = self.refresh(conn)
            self.assertTrue(first.breaking)
            self.assertEqual(
                [item.changelog_unread for item in first.included_releases], [False, True]
            )
            self.failures = {urls["newer"]: TimeoutError("timed out")}
            second = self.refresh(conn, time="00:15:00")
        self.assertTrue(second.breaking)
        self.assertEqual(second.breaking_reasons, first.breaking_reasons)
        self.assertEqual(second.security.outcome, "needs_review")
        self.assertIn("Breaking: port", second.included_releases[0].body)
        self.assertTrue(second.included_releases[1].has_changelog)
        # Both changelogs were read by now, but WUDup still retries soon.
        self.assertFalse(second.included_incomplete)
        self.assertTrue(second.included_lookup_failed)

    def test_removed_changelog_keeps_warnings_and_verified_advisory(self) -> None:
        filler = "- Fix\n" * (INCLUDED_BODIES_MAX_CHARS // 5)
        for name, text in (("stored", ""), ("too long to store", filler)):
            with self.subTest(name), self.db() as conn:
                self.failures = {}
                urls = self.linked_changelogs(newer=f"Breaking: port. {GHSA}\n{text}")
                self.advisories[GHSA] = verified_advisory()
                first = self.refresh(conn)
                self.assertEqual(first.security.outcome, "verified_critical_high")
                self.assertEqual(first.included_releases[0].body_omitted, bool(text))
                self.failures = {
                    urls["newer"]: urllib.error.HTTPError(
                        urls["newer"], 404, "Not Found", Message(), None
                    )
                }
                second = self.refresh(conn, time="06:00:00")
                self.assertTrue(second.breaking)
                self.assertEqual(second.security, first.security)
                self.assertEqual(second.included_releases, first.included_releases)

    def test_flagged_release_stays_when_a_backport_fills_the_list(self) -> None:
        line = "ghcr.io/acme/app:1.0.0 tag=2.0.0"
        flagged = release("v1.1.0", f"Breaking: port. Fixes {GHSA}")
        self.advisories[GHSA] = verified_advisory()
        self.advisories[GHSA]["vulnerabilities"][0].update(  # type: ignore[index]
            vulnerable_version_range="< 1.1.0", patched_versions="1.1.0"
        )
        newer = [release(f"v1.{n}.0") for n in range(INCLUDED_RELEASES_MAX, 1, -1)]
        self.releases = [release("v2.0.0"), *newer, flagged, release("v1.0.0")]
        with self.db() as conn:
            first = self.refresh(conn, line)
            self.assertEqual(len(first.included_releases), INCLUDED_RELEASES_MAX)
            for number, time in ((1, "06:00:00"), (2, "12:00:00")):
                self.releases.insert(0, release(f"v1.24.{number}"))
                info = self.refresh(conn, line, time=time)
                self.assertTrue(info.included_truncated)
                self.assertEqual(self.tags(info).count("v1.1.0"), 1)
                self.assertEqual(self.tags(info)[-1], "v1.1.0")
                # An unflagged release that no longer fits is not kept.
                self.assertEqual(len(info.included_releases), INCLUDED_RELEASES_MAX + 1)
                self.assertEqual(info.breaking_reasons, first.breaking_reasons)
                self.assertEqual(info.security, first.security)

            # Not cut off: a release that is gone from GitHub is dropped.
            self.releases = [release("v2.0.0"), release("v1.0.0")]
            self.assertEqual(self.refresh(conn, line, time="18:00:00").breaking_reasons,
                             ["Major version changes from 1 to 2."])

    def test_unverified_advisory_in_between_does_not_change_the_alert(self) -> None:
        self.releases[0]["body"] = f"Fixes {GHSA}"
        self.advisories[GHSA] = verified_advisory()
        [target] = parse_wud_text("ghcr.io/acme/app:1.7.8 tag=1.8.1\n").targets
        keys = []
        for body in ("- Fix", "Mentions CVE-2020-12345 and GHSA-zzzz-zzzz-zzzz"):
            self.releases[1]["body"] = body
            with self.db() as conn:
                info = self.refresh(conn)
            self.assertEqual(info.security.outcome, "verified_critical_high")
            self.assertEqual(info.security.advisory_ids, [GHSA])
            keys.append(notification_identity(target, info).notification_key)
        self.assertEqual(keys[0], keys[1])

    def test_one_long_release_does_not_hide_shorter_older_notes(self) -> None:
        self.releases[1]["body"] = "x" * (INCLUDED_BODIES_MAX_CHARS + 1)
        self.releases.append(release("v1.7.9", "- Short"))
        with self.db() as conn:
            info = self.refresh(conn)
        self.assertEqual(
            [(item.body, item.body_omitted) for item in info.included_releases],
            [("", True), ("- Short", False)],
        )

    def test_old_notes_that_do_not_fit_are_checked_but_not_stored(self) -> None:
        self.releases.append(
            release("v1.7.9", "- Fix\n" * INCLUDED_BODIES_MAX_CHARS + "\nBreaking: port")
        )
        with self.db() as conn:
            info = self.refresh(conn)
        newest, oldest = info.included_releases
        self.assertEqual((newest.body, newest.body_omitted), ("- Fixes", False))
        self.assertEqual((oldest.body, oldest.body_omitted), ("", True))
        self.assertTrue(oldest.breaking)
        self.assertTrue(info.breaking)


class IncludedReleaseNotificationTests(unittest.TestCase):
    def reason(self, note: ReleaseNoteInfo | ReleaseNoteResponse) -> str:
        [target] = parse_wud_text("ghcr.io/acme/app:1.7.8 tag=1.8.1\n").targets
        return _notification_digest_reason(
            _NotificationTarget(target), note, None,
            current_version="1.7.8", target_version="1.8.1",
        )[2]

    def test_digest_reason_names_the_flagged_release_and_the_count(self) -> None:
        note = ReleaseNoteInfo(
            line_no=1,
            status="ready",
            provider="github",
            image_repo=REPO,
            upstream_repo=REPO,
            release_tag="v1.8.1",
            breaking=True,
            included_releases=[
                IncludedRelease("v1.8.0", breaking=True),
                IncludedRelease("v1.7.9"),
            ],
        )
        self.assertEqual(
            self.reason(note), "possible breaking change in v1.8.0, covers 3 releases"
        )
        self.assertEqual(
            self.reason(replace(note, included_truncated=True)),
            "possible breaking change in v1.8.0, covers at least 3 releases, "
            "not all checked",
        )

    def test_digest_reason_also_names_a_flagged_offered_release(self) -> None:
        note = ReleaseNoteInfo(
            line_no=1, status="ready", provider="github", image_repo=REPO,
            upstream_repo=REPO, release_tag="v2.0.1", breaking=True,
            breaking_reasons=[
                "Major version changes from 1 to 2.", f"Also included: v2.0.0 {WORDING}"
            ],
            included_releases=[IncludedRelease("v2.0.0", breaking=True)],
        )
        self.assertEqual(
            self.reason(note),
            "possible breaking change in v2.0.1 and v2.0.0, covers 2 releases",
        )

    def test_detailed_notification_says_what_the_update_covers(self) -> None:
        note = ReleaseNoteInfo(
            line_no=1, status="ready", provider="github", image_repo=REPO,
            upstream_repo=REPO, release_tag="v1.8.1",
        )
        covered = [IncludedRelease("v1.8.0"), IncludedRelease("v1.7.9")]
        unchecked = (
            "Not every release in between could be checked. See the project's "
            "releases page."
        )
        for changes, expected in (
            ({}, []),
            (
                {"included_releases": covered},
                ["This update covers 3 releases: `v1.7.9` to `v1.8.1`"],
            ),
            (
                {"included_truncated": True},
                ["This update may cover more releases", unchecked],
            ),
            ({"included_lookup_failed": True}, [unchecked]),
        ):
            with self.subTest(changes=changes):
                self.assertEqual(
                    _included_release_lines(replace(note, **changes)), expected
                )

    def test_unchecked_releases_are_never_routine(self) -> None:
        note = ReleaseNoteInfo(
            line_no=1,
            status="ready",
            provider="github",
            image_repo=REPO,
            upstream_repo=REPO,
            release_tag="v1.8.1",
            links=[ReleaseNoteLink("Release", "https://example.invalid", "github_release")],
        )
        [target] = parse_wud_text("ghcr.io/acme/app:1.8.0 tag=1.8.1\n").targets
        unread = IncludedRelease("v1.8.0", changelog_unread=True)
        for changes, category, text in (
            ({}, "routine", ""),
            ({"included_lookup_failed": True}, "needs_review", "not all checked"),
            ({"included_truncated": True}, "needs_review", "may cover more releases"),
            ({"included_releases": [unread]}, "needs_review", "not all checked"),
        ):
            with self.subTest(changes=changes):
                result = _notification_digest_reason(
                    _NotificationTarget(target), replace(note, **changes), None,
                    current_version="1.8.0", target_version="1.8.1",
                )
                self.assertEqual(result[0], category)
                self.assertIn(text, result[2])

    def test_release_list_link_is_named_in_the_digest(self) -> None:
        response = ReleaseNoteResponse.model_validate(
            {
                "line_no": 1, "status": "ready", "provider": "github",
                "image_repo": REPO, "upstream_repo": REPO,
                "links": [
                    {"label": "All releases", "url": "https://example.invalid/r", "kind": "release_list"}
                ],
            }
        )
        self.assertEqual(
            _digest_links(response.links), ["[all releases](https://example.invalid/r)"]
        )


if __name__ == "__main__":
    unittest.main()
