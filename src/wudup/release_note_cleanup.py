"""Shorten release notes for a language model without losing what matters.

Framework-free and network-free. Removes only text that cannot change what an
operator should do: markup, links back to pull requests and commits, author
credits, repeated LinuxServer.io sections, and bot dependency updates. Anything
uncertain stays, because a missed warning is worse than a longer prompt.

Notes are untrusted and can be large, so cleanup must stay linear: whitespace is
collapsed first, and each pattern stops at a character that could start its next
match. Code blocks are kept as written.
"""

from __future__ import annotations

import html
import re

_FENCE_RE = re.compile(r"\s*(`{3,}|~{3,})")
_SPACES_RE = re.compile(r"[ \t\u00a0]+")
_BLANK_LINES_RE = re.compile(r"\n{3,}")
_IMAGE_RE = re.compile(r"!\[[^\[\]\n]*\]\([^()\n]*\)|<img\b[^<>]*>", re.IGNORECASE)
_TAG_RE = re.compile(
    r"</?(?:a|b|br|center|details|div|em|h[1-6]|i|kbd|li|ol|p|picture|samp|source|"
    r"span|strong|sub|summary|sup|ul)\b[^<>]*>",
    re.IGNORECASE,
)
_COMMIT_LINK_RE = re.compile(
    r"\[`?[0-9a-f]{5,40}`?\]\(https://github\.com/[^()\s]+\)", re.IGNORECASE
)
_LINK_RE = re.compile(r"\[([^\[\]\n]+)\]\([^()\s]+(?: \"[^\"\n]*\")?\)")
_CREDIT = r"(?:@[\w-]+|\*\*[^*\n]{1,60}\*\*)"
# "by @user in <pull request>", or the same credit at the end of the line.
_AUTHOR_RE = re.compile(
    rf" (?:- )?by @[\w-]+(?:(?:, | and ){_CREDIT})*(?= in https://github\.com/| in #\d|$)"
)
# Other URLs stay because they can be part of a setting.
_GITHUB_REFERENCE_RE = re.compile(
    r"(?: in )?https://github\.com/[^\s/]+/[^\s/]+/"
    r"(?:pull|issues|commit|compare)/[^\s)>\]]+"
)
# A commit hash has a letter and a digit, unlike a word such as "added" or a port.
_HASH = r"(?=[0-9]*[a-f])(?=[a-f]*[0-9])[0-9a-f]"
_REFERENCE_GROUP_RE = re.compile(
    rf" ?(?:- )?[(\[] ?(?:#\d+|{_HASH}{{5,40}})(?:, ?(?:#\d+|{_HASH}{{5,40}}))* ?[)\]]"
)
_EMPTY_GROUP_RE = re.compile(r" ?(?:- )?\( ?\)")
_LIST_ITEM_RE = re.compile(r"\s*[*+•-] ")
_LEADING_HASH_RE = re.compile(rf"(\s*[*+•-] ){_HASH}{{7,40}}:? ")
_TRAILING_REFERENCE_RE = re.compile(
    rf"(?:(?:,? (?:closes|fixes|refs))?(?: (?:#\d+|{_HASH}{{7,40}}|@[\w-]+))+|, closes)$"
)
_BOILERPLATE_LINE_RE = re.compile(
    r"[\s*_#>-]*(?:"
    r"full changelog[\s*_:]*(?:\S+\.\.\.?\S+)?"
    r"|view changes on github"
    r"|new contributors\b[^\w]*"
    r"|ci report:?"
    r"|https://ci-tests\.linuxserver\.io/\S+"
    r")[\s*_]*",
    re.IGNORECASE,
)
_FIRST_CONTRIBUTION_RE = re.compile(r"\bmade their first contribution\b", re.IGNORECASE)
_REMOTE_CHANGES_RE = re.compile(r"[\s*_#]*remote changes:?[\s*_]*", re.IGNORECASE)
_HEADING_RE = re.compile(r"\s{0,3}(#{1,6}) ")
_DEPENDENCY_RE = re.compile(
    r"\s*[*+•-] (?:"
    r"(?:chore|fix|build|ci)\([\w-]*deps[\w-]*\): "
    r"|(?:chore: |build: )?(?:bump \S+(?: and \S+)? (?:from \S+ to |in )"
    r"|update dependency \S+ to |lock file maintenance\b)"
    r"|update all non-major dependencies\b"
    r"|(?:\*\([\w-]+\)\* )?(?:multiple translations updated by|update translations from)"
    r" weblate\b)",
    re.IGNORECASE,
)
# A dependency update with any of these can still need action, so it stays.
_IMPORTANT_DEPENDENCY_RE = re.compile(
    r"secur|cve-|ghsa|vulnerab|breaking|major|remov|drop|deprecat|migrat|requir|"
    r"postgres|mysql|mariadb|mongo|redis|valkey|elasticsearch|meilisearch|sqlite",
    re.IGNORECASE,
)
_MIN_REPEATED_CHARS = 20


def clean_release_notes(body: str) -> str:
    """Return the notes with reference noise removed and every change kept."""

    text = _without_html_comments(body.replace("\r\n", "\n"))
    kept: list[str] = []
    # Headings stay unless cleanup itself emptied the section below them.
    emptied: set[int] = set()
    seen: set[str] = set()
    fence = ""
    in_remote_changes = False
    left_out = 0
    for raw_line in text.split("\n"):
        marker = _FENCE_RE.match(raw_line)
        if fence:
            kept.append(raw_line)
            if marker and marker.group(1).startswith(fence):
                fence = ""
            continue
        if marker:
            fence = marker.group(1)
            kept.append(raw_line)
            continue
        line = _clean_line(raw_line)
        if _REMOTE_CHANGES_RE.fullmatch(line):
            in_remote_changes = True
        elif _is_routine_dependency(line):
            left_out += 1
            emptied.add(len(kept))
            continue
        elif _BOILERPLATE_LINE_RE.fullmatch(line) or _FIRST_CONTRIBUTION_RE.search(line):
            emptied.add(len(kept))
            continue
        elif len(line) >= _MIN_REPEATED_CHARS and not line[0].isspace():
            # LinuxServer.io repeats the app's own notes under "Remote Changes".
            # Elsewhere the same line can be about a different app or setting.
            if line in seen and in_remote_changes:
                emptied.add(len(kept))
                continue
            if not in_remote_changes:
                seen.add(line)
        kept.append(line)
    lines = _without_emptied_headings(kept, emptied)
    if left_out:
        noun = "update" if left_out == 1 else "updates"
        lines += ["", f"({left_out} dependency or translation {noun} not shown.)"]
    return _BLANK_LINES_RE.sub("\n\n", "\n".join(lines)).strip()


def _clean_line(raw_line: str) -> str:
    line = html.unescape(raw_line).replace("\n", " ").replace("[bot]", "-bot")
    indent = line[: len(line) - len(line.lstrip(" \t"))]
    line = _SPACES_RE.sub(" ", _TAG_RE.sub("", _IMAGE_RE.sub("", line))).strip()
    line = _COMMIT_LINK_RE.sub("", line)
    line = _LINK_RE.sub(r"\1", line)
    line = _AUTHOR_RE.sub("", line)
    line = _GITHUB_REFERENCE_RE.sub("", line)
    line = _REFERENCE_GROUP_RE.sub("", line)
    line = _SPACES_RE.sub(" ", _EMPTY_GROUP_RE.sub("", line)).rstrip()
    if _LIST_ITEM_RE.match(line):
        line = _LEADING_HASH_RE.sub(r"\1", line)
        line = _TRAILING_REFERENCE_RE.sub("", line)
    return indent + line if line else ""


def _is_routine_dependency(line: str) -> bool:
    return bool(_DEPENDENCY_RE.match(line)) and not _IMPORTANT_DEPENDENCY_RE.search(line)


def _without_emptied_headings(lines: list[str], emptied: set[int]) -> list[str]:
    kept: list[str] = []
    # Walk backwards so nested headings empty their parents.
    section_has_text = False
    section_emptied = len(lines) in emptied
    level_below = 0
    in_fence = False
    for index in range(len(lines) - 1, -1, -1):
        line = lines[index]
        if _FENCE_RE.match(line):
            in_fence = not in_fence
        heading = None if in_fence else _HEADING_RE.match(line)
        if heading is None:
            section_has_text = section_has_text or bool(line.strip())
            kept.append(line)
        else:
            level = len(heading.group(1))
            has_subsection = level_below > level
            if section_has_text or has_subsection or not section_emptied:
                kept.append(line)
                level_below = level
            section_has_text = False
            section_emptied = False
        section_emptied = section_emptied or index in emptied
    kept.reverse()
    return kept


def _without_html_comments(text: str) -> str:
    # A lazy regex rescans the rest of the text for every unclosed comment.
    kept: list[str] = []
    position = 0
    while (start := text.find("<!--", position)) != -1:
        end = text.find("-->", start + 4)
        if end == -1:
            break
        kept.append(text[position:start])
        position = end + 3
    kept.append(text[position:])
    return "".join(kept)
