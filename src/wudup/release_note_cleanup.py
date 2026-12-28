"""Shorten release notes for a language model without losing what matters.

Framework-free and network-free. Removes only text that cannot change what an
operator should do: markup, trailing references to pull requests and commits with
their credits, sections LinuxServer.io repeats, and minor dependency updates. A line
is dropped only when all of it is known noise. Anything uncertain stays, because a
missed warning is worse than a longer prompt.

Notes are untrusted and cleaned on page loads, so cleanup must stay linear. Avoid
patterns with neighbouring repeats that accept the same character, and unanchored
patterns that end in ``$``; both backtrack badly. Code is kept as written.
"""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from html.entities import html5

# Stand-ins used while a line is cleaned; both are removed from the notes first.
_CODE = "\x00"
_REF = "\x01"
_STAND_INS = str.maketrans("", "", _CODE + _REF)

_FENCE_RE = re.compile(
    r"^[\s>]*(?:(?:[*+•-]|\d{1,3}[.)])\s+)?(`{3,}|~{3,})(.*)", re.DOTALL
)
_LIST_LINE_RE = re.compile(r"^\s*(?:[*+•-]|\d{1,3}[.)])\s")
# The start of a line, without its indent, that ends the paragraph before it.
_NEW_BLOCK_RE = re.compile(r"[#<>|]|[*+•-]\s|\d{1,3}[.)]\s|`{3}|~{3}")
_BACKTICKS_RE = re.compile(r"`+")
_CODE_STAND_IN_RE = re.compile(rf"{_CODE}(\d+){_CODE}")
_SPACES_RE = re.compile(r"\s+")
_IMAGE_RE = re.compile(r"!\[[^\[\]]*\]\([^()]*\)|<img\b[^<>]*>", re.IGNORECASE)
# These separate words on the page, so they become a space.
_BLOCK_TAG_RE = re.compile(
    r"</?(?:br|center|details|div|h[1-6]|li|ol|p|picture|sub|summary|sup|table|td|th|tr|ul)"
    r"(?:\s[^<>]*)?/?>",
    re.IGNORECASE,
)
_INLINE_TAG_RE = re.compile(
    r"</?(?:b|em|i|kbd|samp|span|strong)(?:\s[^<>]*)?/?>", re.IGNORECASE
)
# Bare "<a>" and "<source>" are kept: they are usually placeholders.
_LINK_TAG_RE = re.compile(r"<(?:a|source)\s[^<>]*>|</a>", re.IGNORECASE)
# Without the semicolon it is not an entity: "&region=" is part of a URL.
_ENTITY_RE = re.compile(
    r"&(?:#\d{1,7}|#[xX][0-9a-fA-F]{1,6}|[a-zA-Z][a-zA-Z0-9]{1,31});"
)

_REPO_URL = r"https://github\.com/[\w.-]+/[\w.-]+/"
_BOT_LINK_RE = re.compile(
    r"\[([\w-]{1,60}\[bot\])\]\(https://github\.com/apps/[\w-]+\)"
)
_LINK_RE = re.compile(r"\[([^\[\]]{1,500})\]\(([^()\s]+)(?: \"[^\"]*\")?\)")
_COMMIT_URL_RE = re.compile(rf"{_REPO_URL}commit/[0-9a-f]+", re.IGNORECASE)
_COMMIT_TEXT_RE = re.compile(r"\(?[0-9a-f]{5,40}\)?", re.IGNORECASE)
_NUMBER_URL_RE = re.compile(
    rf"{_REPO_URL}(?:pull|issues)/(\d+)(?:#(?:issuecomment|discussion|pullrequestreview)[\w-]*)?"
)
_NUMBER_TEXT_RE = re.compile(r"\(?#\d+\)?")
_COMPARE_URL_RE = re.compile(rf"{_REPO_URL}compare/([\w.+~@%/-]+)")
_ONE_REF = rf"(?:#\d{{2,}}|{_REF}[^{_REF} ]+{_REF})"
_REF_GROUP_RE = re.compile(rf"[(\[] ?({_ONE_REF}(?:,? ?{_ONE_REF})*) ?[)\]]")
_REF_WORD_RE = re.compile(rf"(?:{_REF}[^{_REF}]+{_REF})+,?")
# Only in front of what reads as a new entry; otherwise the commit is the subject.
_LEADING_COMMIT_RE = re.compile(
    rf"^([*+•-] )(?:[0-9a-f]{{40}}|{_REF}\(?[0-9a-f]+\)?{_REF}):? "
    r"(?=[A-Z]|[a-z]{1,20}(?:\([^()]{1,60}\))?!?: )"
)
_BRACKETED_REF_RE = re.compile(rf"(?:{_REF}\([^{_REF}]+{_REF})+,?")
_BULLET_RE = re.compile(r"[*+•-] ")
# A reference after one of these is part of the sentence or its object, not a citation.
_JOINING_WORD_RE = re.compile(
    r"about|above|after|and|apply|are|as|at|backport|before|below|by|cherry-pick|follow|for|"
    r"from|in|into|is|like|merge|of|on|or|per|read|revert|review|see|than|that|this|to|"
    r"under|until|use|using|via|with"
)
_CLOSING_WORDS = frozenset({"closes", "fixes", "refs", "resolves"})
_CREDIT_NAME = r"@[\w-]{1,60}(?:\[bot\])?"
# Bold text in a credit stays: it can be a warning rather than a co-author.
_CREDIT_RE = re.compile(
    rf" (?:- )?by {_CREDIT_NAME}(?:(?:,| and|, and) {_CREDIT_NAME})*"
)
_MAX_CREDIT_CHARS = 300
_BOT_NAME_RE = re.compile(r" ?,? ?@(?:dependabot|renovate)\[bot\]", re.IGNORECASE)
_BOT_CREDIT_RE = re.compile(r"@\[?(?:dependabot|renovate)\[bot\]", re.IGNORECASE)

_CHANGELOG_TITLE = "full changelog"
_VERSION_RANGE_RE = re.compile(r"[\w.+~@%/-]+")
_CI_REPORT_PREFIX = "https://ci-tests.linuxserver.io/"
_FIRST_CONTRIBUTION_RE = re.compile(
    rf"[*+•-] @[\w-]+(?:\[bot\])? made their first contribution"
    rf"(?: in (?:#\d+|{_REF}[^{_REF} ]+{_REF}))?[.!]?",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(r"\s{0,3}(#{1,6}) (.*)")
_NOT_A_LETTER_RE = re.compile(r"[\W\d_]+")
# The only headings that may go once cleanup has emptied the section below them.
_NOISE_HEADINGS = frozenset(
    {
        "chores", "dependencies", "dependency updates", "maintenance", "misc", "miscellaneous chores",
        "new contributors", "other changes", "other work", "translations", "what s changed",
    }
)  # fmt: skip
_CAUTION_RE = re.compile(
    r"action|attention|before|break|caution|cve|deprecat|ghsa|important|migrat|must|note|remov|"
    r"requir|secur|upgrad|vulnerab|warn",
    re.IGNORECASE,
)

_TRANSLATION_RE = re.compile(
    r"[*+•-] (?:\*\(\w{1,20}\)\* |\w{1,20}\(\w{1,20}\): )?"
    r"(?:multiple translations updated by|update translations from) weblate",
    re.IGNORECASE,
)
_DEPENDENCY_SCOPE_RE = re.compile(
    r"[*+•-] (?:chore|fix|build|ci)\((?:deps|deps-dev|dev-deps)\): "
)
_PACKAGE = r"[@\w./-]+"
_VERSION = r"v?(\d+)\.[\w.+-]+"
_BUMP_RE = re.compile(
    rf"(?:[*+•-] )?bump {_PACKAGE} from {_VERSION} to {_VERSION}(?: in /[\w./-]*)?",
    re.IGNORECASE,
)
# Renovate names a major update by its major version alone ("to v24"). A first release
# such as "v24.0.0" can come from a custom title, so it is kept too.
_RENOVATE_RE = re.compile(
    rf"(?:[*+•-] )?(?:update dependency {_PACKAGE} to (?!v?\d+\.0(?:\.0)?$){_VERSION}"
    r"|update all non-major dependencies|lock file maintenance)",
    re.IGNORECASE,
)
# Updates to these can need action even when the version change looks small.
_SENSITIVE_PACKAGE_RE = re.compile(
    r"clickhouse|elastic|mariadb|meili|mongo|mysql|openssl|postg|pgvect|redis|sqlite|valkey",
    re.IGNORECASE,
)
# A list item this short, such as "- Security:", is a label for what follows.
_LABEL_MAX_WORDS = 3
_MIN_REPEATED_CHARS = 20

# Written by cleanup itself, so it says nothing about the release.
LEFT_OUT_NOTICE_RE = re.compile(
    r"\(\d+ dependency or translation updates? not shown\.\)"
)


@dataclass
class _Notes:
    """What cleanup knows so far while it walks the lines."""

    lines: list[str] = field(default_factory=list)
    code_lines: set[int] = field(default_factory=set)
    # Positions where cleanup dropped something, to find headings it emptied.
    dropped_at: set[int] = field(default_factory=set)
    app_lines: set[str] = field(default_factory=set)
    lsio_section: str = ""
    # Column where the text of the open list item starts; 0 outside a list.
    list_column: int = 0
    # Heading level whose section may need action; 7 for a line that is not a heading.
    cautious_level: int = 0
    # Open list items as (indent, whether they or their parents need caution).
    open_items: list[tuple[int, bool]] = field(default_factory=list)
    updates_left_out: int = 0

    def add_code(self, line: str) -> None:
        self.code_lines.add(len(self.lines))
        self.lines.append(line)

    def is_indented_code(self, line: str) -> bool:
        """Tell an indented code block from text that continues a list item."""

        if not line.strip():
            return False
        line = line.expandtabs(4)
        indent = len(line) - len(line.lstrip())
        if indent >= self.list_column + 4:
            previous = len(self.lines) - 1
            if previous < 0 or previous in self.code_lines or not self.lines[previous]:
                return True
        item = _LIST_LINE_RE.match(line)
        if item:
            self.list_column = item.end()
        elif not indent:
            self.list_column = 0
        return False

    def is_under_caution(self, line: str) -> bool:
        """Track what a line is nested under, and tell whether that needs caution."""

        columns = line.expandtabs(4)
        indent = len(columns) - len(columns.lstrip())
        while self.open_items and self.open_items[-1][0] >= indent:
            self.open_items.pop()
        inherited = bool(self.open_items) and self.open_items[-1][1]
        if _LIST_LINE_RE.match(line):
            cautious = inherited or bool(_CAUTION_RE.search(line))
            self.open_items.append((indent, cautious))
        return inherited

    def drop(self) -> None:
        self.dropped_at.add(len(self.lines))


def clean_release_notes(body: str) -> str:
    """Return the notes with reference noise removed and every change kept."""

    notes = _Notes()
    raw_lines = body.replace("\r\n", "\n").translate(_STAND_INS).split("\n")
    ends_in_paragraph = _comment_ends_in_paragraph(raw_lines)
    last_comment_end = max(
        (i for i, line in enumerate(raw_lines) if "-->" in line), default=-1
    )
    fence = ""
    in_comment = False
    for index, raw_line in enumerate(raw_lines):
        if fence:
            notes.add_code(raw_line)
            if _closes_fence(raw_line, fence):
                fence = ""
            continue
        line = raw_line
        if in_comment:
            _, end, line = line.partition("-->")
            in_comment = not end
            line = line.lstrip()
            if not line:
                continue
        elif (fence := _opened_fence(line)) or notes.is_indented_code(line):
            notes.add_code(line)
            continue
        line, in_comment = _clean_line(
            line,
            block_comment_ends=index < last_comment_end,
            inline_comment_ends=ends_in_paragraph[index],
        )
        _keep_or_drop(notes, line, by_bot=bool(_BOT_CREDIT_RE.search(raw_line)))
    return _joined(notes)


def _opened_fence(line: str) -> str:
    match = _FENCE_RE.match(line)
    # Backticks after the opening ones mean inline code, not a block.
    if match is None or (match[1][0] == "`" and "`" in match[2]):
        return ""
    return match[1]


def _closes_fence(line: str, fence: str) -> bool:
    marker = line.strip(" \t>")
    return len(marker) >= len(fence) and not marker.strip(fence[0])


def _comment_ends_in_paragraph(lines: list[str]) -> list[bool]:
    """For each line, tell whether "-->" follows before its paragraph ends."""

    ends = [False] * len(lines)
    for index in range(len(lines) - 2, -1, -1):
        following = lines[index + 1].lstrip()
        same_paragraph = following and not _NEW_BLOCK_RE.match(following)
        ends[index] = bool(same_paragraph) and ("-->" in following or ends[index + 1])
    return ends


def _clean_line(
    raw_line: str, *, block_comment_ends: bool, inline_comment_ends: bool
) -> tuple[str, bool]:
    """Return one cleaned prose line, and whether it leaves a comment open."""

    without_code, code = _code_hidden(raw_line)

    def show_code(text: str) -> str:
        return _CODE_STAND_IN_RE.sub(lambda match: code[int(match[1])], text)

    def linked_text(match: re.Match[str]) -> str:
        return _linked_text(
            match[1], match[2], shown=show_code(match[1]).replace("`", "")
        )

    line, in_comment = _without_comments(
        without_code,
        block_comment_ends=block_comment_ends,
        inline_comment_ends=inline_comment_ends,
    )
    indent = line[: len(line) - len(line.lstrip())]
    # Tags go before entities are decoded: an escaped tag is text, often a placeholder.
    line = _INLINE_TAG_RE.sub("", _BLOCK_TAG_RE.sub(" ", _IMAGE_RE.sub("", line)))
    line = _LINK_TAG_RE.sub("", line)
    line = _ENTITY_RE.sub(_decoded_entity, line).replace(_REF, "")
    line = _SPACES_RE.sub(" ", line).strip()
    line = _LINK_RE.sub(linked_text, _BOT_LINK_RE.sub(r"\1", line))
    line = _NUMBER_URL_RE.sub(rf"{_REF}#\1{_REF}", line)
    line = _COMPARE_URL_RE.sub(r"\1", line)
    line = _REF_GROUP_RE.sub(_marked_group, line)
    line = _LEADING_COMMIT_RE.sub(r"\1", line)
    line = _without_trailing_references(line)
    if not line:
        return "", in_comment
    return show_code(indent + line), in_comment


def _code_hidden(line: str) -> tuple[str, list[str]]:
    """Return the line with stand-ins for its code spans, and those spans.

    A span ends at the next run of exactly as many backticks as opened it, so it
    can hold shorter and longer runs.
    """

    runs = [match.span() for match in _BACKTICKS_RE.finditer(line)]
    closing: list[int | None] = [None] * len(runs)
    next_of_length: dict[int, int] = {}
    for index in range(len(runs) - 1, -1, -1):
        start, end = runs[index]
        closing[index] = next_of_length.get(end - start)
        next_of_length[end - start] = index
    code: list[str] = []
    kept: list[str] = []
    position = index = 0
    while index < len(runs):
        close = closing[index]
        if close is not None:
            start, end = runs[index][0], runs[close][1]
            kept.append(f"{line[position:start]}{_CODE}{len(code)}{_CODE}")
            code.append(line[start:end])
            position, index = end, close
        index += 1
    kept.append(line[position:])
    return "".join(kept), code


def _decoded_entity(match: re.Match[str]) -> str:
    entity = match[0]
    return html.unescape(entity) if entity[1] == "#" else html5.get(entity[1:], entity)


def _without_comments(
    line: str, *, block_comment_ends: bool, inline_comment_ends: bool
) -> tuple[str, bool]:
    kept: list[str] = []
    position = 0
    while (start := line.find("<!--", position)) != -1:
        end = line.find("-->", start + 4)
        if end == -1:
            # GitHub shows a comment that never closes in its own block, so keep it too.
            starts_line = not line[:start].strip()
            if inline_comment_ends or (starts_line and block_comment_ends):
                kept.append(line[position:start])
                return "".join(kept), True
            break
        kept.append(line[position:start])
        position = end + 3
    kept.append(line[position:])
    return "".join(kept), False


def _linked_text(text: str, url: str, *, shown: str) -> str:
    """Return the text a link leaves behind; ``shown`` is that text without markup."""

    if (_COMMIT_URL_RE.fullmatch(url) and _COMMIT_TEXT_RE.fullmatch(shown)) or (
        _NUMBER_URL_RE.fullmatch(url) and _NUMBER_TEXT_RE.fullmatch(shown)
    ):
        return f"{_REF}{shown}{_REF}"
    versions = _COMPARE_URL_RE.fullmatch(url)
    if versions and shown.strip(" *_").lower() == _CHANGELOG_TITLE:
        return f"{text} {versions[1]}"
    return text


def _marked_group(match: re.Match[str]) -> str:
    return f"{_REF}({match[1].replace(_REF, '').replace(' ', '')}){_REF}"


def _without_trailing_references(line: str) -> str:
    """Drop references cited at the end of a line, with the credit before them.

    Only a credit, a word such as "closes", or brackets mark a citation. Any other
    reference may be what the sentence is about, so it stays.
    """

    words = line.split(" ")
    end = _end_before(words, _REF_WORD_RE)
    if end == len(words):
        return line
    without_credit = _without_credit(" ".join(words[:end]))
    if without_credit is not None:
        return without_credit
    if words[end - 1].strip(",:").lower() in _CLOSING_WORDS:
        return " ".join(words[: end - 1]).rstrip(" ,")
    end = _end_before(words, _BRACKETED_REF_RE)
    before = words[end - 1].strip(",:").lower()
    # A line that can need action keeps its references: one may be what to act on.
    if _CAUTION_RE.search(line) or _JOINING_WORD_RE.fullmatch(before) or _BULLET_RE.fullmatch(f"{words[end - 1]} "):
        return line
    return " ".join(words[:end]).rstrip(" ,")


def _end_before(words: list[str], reference: re.Pattern[str]) -> int:
    end = len(words)
    while end > 1 and (
        reference.fullmatch(words[end - 1])
        or (end < len(words) and words[end - 1] == "-")
    ):
        end -= 1
    return end


def _without_credit(text: str) -> str | None:
    text = text.removesuffix(" in")
    start = text.rfind(" by @", max(0, len(text) - _MAX_CREDIT_CHARS))
    if start == -1:
        return None
    if text[max(0, start - 2) : start] == " -":
        start -= 2
    if not _CREDIT_RE.fullmatch(text, start):
        return None
    return text[:start].rstrip()


def _keep_or_drop(notes: _Notes, line: str, *, by_bot: bool) -> None:
    if not line:
        notes.lines.append("")
        return
    under_caution = notes.is_under_caution(line)
    heading = _HEADING_RE.fullmatch(line)
    _note_caution(notes, line, heading)
    label = line.strip(" *_").lower()
    if label in {"linuxserver changes:", "remote changes:"} and not heading:
        # Only LinuxServer.io writes both labels, in this order.
        if label.startswith("linuxserver") or notes.lsio_section:
            notes.lsio_section = label
        notes.cautious_level = 0
    elif (
        not notes.cautious_level
        and not under_caution
        and _is_minor_update(line, by_bot=by_bot)
    ):
        notes.updates_left_out += 1
        notes.drop()
        return
    elif _is_boilerplate(line, label) or _is_lsio_repeat(
        notes, line, is_heading=bool(heading)
    ):
        notes.drop()
        return
    notes.lines.append(line.replace(_REF, ""))


def _note_caution(notes: _Notes, line: str, heading: re.Match[str] | None) -> None:
    """Remember whether the section or label a line opens needs caution."""

    if heading:
        level = len(heading[1])
        if not 0 < notes.cautious_level < level:
            notes.cautious_level = level if _CAUTION_RE.search(heading[2]) else 0
    elif not notes.cautious_level and _is_label(line) and _CAUTION_RE.search(line):
        notes.cautious_level = 7


def _is_label(line: str) -> bool:
    """Tell whether a line can introduce the lines after it."""

    item = _LIST_LINE_RE.match(line)
    if not item:
        return True
    text = line[item.end() :].rstrip(": ")
    if text.startswith("**") and text.find("**", 2) == len(text) - 2:
        return True
    return len(_NOT_A_LETTER_RE.sub(" ", line).split()) <= _LABEL_MAX_WORDS


def _is_boilerplate(line: str, label: str) -> bool:
    if label in {"ci report:", "ci report", "view changes on github"}:
        return True
    if label.startswith(_CI_REPORT_PREFIX) and " " not in label:
        return True
    text = label.lstrip("#> *_")
    if text.startswith(_CHANGELOG_TITLE) and not _HEADING_RE.fullmatch(line):
        rest = text.removeprefix(_CHANGELOG_TITLE).strip(" *_:")
        # A bare title can have entries below it.
        return (
            ".." in rest
            and any(map(str.isdigit, rest))
            and bool(_VERSION_RANGE_RE.fullmatch(rest))
        )
    return bool(_FIRST_CONTRIBUTION_RE.fullmatch(line))


def _is_minor_update(line: str, *, by_bot: bool) -> bool:
    text = line.strip()
    if _TRANSLATION_RE.fullmatch(text):
        return True
    scoped = _DEPENDENCY_SCOPE_RE.match(text)
    change = text[scoped.end() :] if scoped else text
    if by_bot:
        change = _BOT_NAME_RE.sub("", change)
    if _SENSITIVE_PACKAGE_RE.search(change):
        return False
    if _RENOVATE_RE.fullmatch(change):
        return True
    # "Bump x from 1.0 to 1.1" can also be about a setting, so it needs a second sign.
    bump = _BUMP_RE.fullmatch(change)
    return bool(bump and (scoped or by_bot) and bump[1] == bump[2])


def _is_lsio_repeat(notes: _Notes, line: str, *, is_heading: bool) -> bool:
    """Tell whether LinuxServer.io repeats a line of the app's own notes."""

    if is_heading or len(line) < _MIN_REPEATED_CHARS or line[0].isspace():
        return False
    if not notes.lsio_section:
        notes.app_lines.add(line)
    return notes.lsio_section.startswith("remote") and line in notes.app_lines


def _joined(notes: _Notes) -> str:
    kept: list[str] = []
    previous_blank = True
    empty_headings = _emptied_noise_headings(notes)
    for index, line in enumerate(notes.lines):
        is_code = index in notes.code_lines
        blank = not is_code and not line.strip()
        if index in empty_headings or (blank and previous_blank):
            continue
        kept.append(line)
        previous_blank = blank
    if notes.updates_left_out:
        if not previous_blank:
            kept.append("")
        noun = "update" if notes.updates_left_out == 1 else "updates"
        kept.append(
            f"({notes.updates_left_out} dependency or translation {noun} not shown.)"
        )
    return "\n".join(kept).strip("\n")


def _emptied_noise_headings(notes: _Notes) -> set[int]:
    emptied: set[int] = set()
    has_text = False
    dropped = len(notes.lines) in notes.dropped_at
    for index in range(len(notes.lines) - 1, -1, -1):
        line = notes.lines[index]
        heading = None if index in notes.code_lines else _HEADING_RE.fullmatch(line)
        if heading is None:
            has_text = has_text or bool(line.strip())
        else:
            title = " ".join(_NOT_A_LETTER_RE.sub(" ", heading[2]).lower().split())
            if dropped and not has_text and title in _NOISE_HEADINGS:
                emptied.add(index)
            has_text = dropped = False
        dropped = dropped or index in notes.dropped_at
    return emptied
