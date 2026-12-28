from __future__ import annotations

import time

import pytest

from wudup.release_note_cleanup import clean_release_notes
from wudup.release_note_models import ReleaseNoteInfo
from wudup.release_risk import release_risk_request


@pytest.mark.parametrize(
    ("raw", "cleaned"),
    [
        (
            "* Require auth by @a in https://github.com/acme/app/pull/12",
            "* Require auth",
        ),
        (
            (
                "- **api**: Drop v1 &nbsp;-&nbsp; by @a and **Some Bot 1.2** in "
                "https://github.com/acme/app/issues/5 "
                "[<samp>(68b3e)</samp>](https://github.com/acme/app/commit/68b3ecee)"
            ),
            "- **api**: Drop v1",
        ),
        (
            (
                "* fix port ([#12](https://github.com/acme/app/issues/12)) "
                "([d3c6171](https://github.com/acme/app/commit/d3c61715f6ad))"
            ),
            "* fix port",
        ),
        (
            "* af772b051ac27a0615c7f8b7f78622b6dc183be0 New: Rename setting [ #12048 ]",
            "* New: Rename setting",
        ),
        (
            "* [785243](https://github.com/acme/app/commit/785243) Fixed: Cache",
            "* Fixed: Cache",
        ),
        ("- feat: log out of OIDC @user (#8907)", "- feat: log out of OIDC"),
        ("- fix sync, closes [#1](https://github.com/acme/app/issues/1)", "- fix sync"),
        ("<details><summary><b>See More</b></summary>", "See More"),
        ("Read [the guide](https://docs.test/x).", "Read the guide."),
    ],
)
def test_reference_noise_is_removed(raw: str, cleaned: str) -> None:
    assert clean_release_notes(raw) == cleaned


@pytest.mark.parametrize(
    "line",
    [
        "* The default port is now (5656)",
        "- Set API_URL=https://api.example.test/v1",
        "- Rename `<config>/app.db` to `<config>/main.db`",
        "- **Breaking** (added) `OLD_KEY` is ignored",
        "  - Pin image@sha256:" + "a1" * 32,
        "- Thanks @user for the report; back up first",
        "- Bump PostgreSQL to 18",
        "- fix(deps): update dependency pypdf to v6 [security]",
        "- chore(deps): update postgres docker tag to v18",
        "- chore(deps)!: bump runtime from 1 to 2",
        "Bump the memory limit from 1 GB to 2 GB before you start.",
    ],
)
def test_lines_that_can_need_action_are_kept(line: str) -> None:
    assert clean_release_notes(f"Intro\n{line}") == f"Intro\n{line}"


def test_dependency_updates_are_counted_and_their_empty_heading_dropped() -> None:
    body = (
        "## Fixes\n- Fix login\n\n"
        "## Dependencies\n"
        "- Bump undici from 1.0 to 1.1 by @dependabot[bot] in "
        "https://github.com/acme/app/pull/3\n"
        "- chore(deps): update dependency vite to v9 @[renovate[bot]]"
        "(https://github.com/apps/renovate) (#4)\n\n"
        "## New Contributors\n"
        "* @new made their first contribution in https://github.com/acme/app/pull/9\n\n"
        "**Full Changelog**: https://github.com/acme/app/compare/v1...v2"
    )

    assert clean_release_notes(body) == (
        "## Fixes\n- Fix login\n\n(2 dependency or translation updates not shown.)"
    )


def test_a_heading_that_was_already_empty_is_kept() -> None:
    body = "## Breaking: needs PostgreSQL 15\n\n## Fixes\n- Fix login"

    assert clean_release_notes(body) == body


def test_only_lsio_repeats_are_dropped() -> None:
    change = "* Remove the OLD_TOKEN setting"
    repeated = (
        f"## What's Changed\n{change}\n\n**LinuxServer Changes:**\n\nRebase to Alpine 3.24.\n\n"
        f"**Remote Changes:**\n\n## What's Changed\n{change}\n* Only listed down here now"
    )
    separate = f"## Server\n{change}\n\n## Agent\n{change}"

    cleaned = clean_release_notes(repeated)

    assert cleaned.count(change) == 1
    assert "Rebase to Alpine 3.24." in cleaned
    assert "* Only listed down here now" in cleaned
    assert clean_release_notes(separate) == separate


def test_code_blocks_are_kept_as_written() -> None:
    body = "Run:\n```sh\ngit checkout a1b2c3d  # by @me\n<br>\n```\nDone"

    assert clean_release_notes(body) == body


def test_hostile_notes_are_cleaned_quickly() -> None:
    size = 200_000
    for unit in ("[", "<", "<a ", " ", "<!--", " by @a, ", "(#1, ", "a1", "https://github.com/a/", "**"):
        body = "* " + unit * (size // len(unit))
        started = time.perf_counter()
        clean_release_notes(body)
        assert time.perf_counter() - started < 2, unit


@pytest.mark.parametrize(
    ("body", "sent"),
    [
        ("* Require auth by default by @a in https://github.com/acme/app/pull/12", True),
        ("**LinuxServer Changes:**\n\n**Remote Changes:**\n\nUpdating to 5.2.4", False),
        ("**Full Changelog**: https://github.com/acme/app/compare/v1...v2", False),
    ],
)
def test_one_short_change_is_enough_detail_but_labels_are_not(body: str, sent: bool) -> None:
    note = ReleaseNoteInfo(
        line_no=1,
        status="ready",
        provider="github",
        image_repo="acme/app",
        upstream_repo="acme/app",
        body=body,
    )

    assert (release_risk_request(note, model="claude-haiku-5-5") is not None) is sent
