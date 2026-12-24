"""Decide whether release notes contain breaking wording that matters here.

Framework-free and network-free. Wording is judged by Markdown block (heading,
list item, or paragraph) and is ignored only when it is provably irrelevant:
it was already in the installed version's notes, it only states a minimum
version of an operating system that Linux containers do not run, or it says that
nothing breaks. Anything uncertain still counts, because a missed breaking change
is worse than a false one."""

from __future__ import annotations

import re
from dataclasses import dataclass

BREAKING_RE = re.compile(
    r"breaking|migration|incompatible|manual step|major change|"
    # Stopping at the next "deprecated" keeps long lines from being rescanned.
    r"requires [^ \n]+ [0-9]|deprecated(?:(?!deprecated)[^.\n])*remov|remove[ds] feature",
    re.IGNORECASE,
)
BREAKING_WORDING_REASON = (
    "Release notes mention a migration, incompatibility, or removal."
)
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:\s|$)")
_FENCE_RE = re.compile(r"^\s*(`{3,}|~{3,})")
_LIST_ITEM_RE = re.compile(r"^(\s*)(?:[*+•-]|[0-9]{1,3}[.)])\s+(.*)$")
_OTHER_OS = r"(?:macos|osx|windows|ios|ipados|tvos|watchos|android)"
# Words that make a statement about more than the other operating system.
_RELEVANT_WORD = (
    r"(?:and|or|but|linux|docker|containers?|images?|hosts?|servers?|breaking|"
    r"migrations?|incompatible|manual|major|deprecated|remove[ds]?)\b"
)
# Matches a whole block, so a requirement that also says anything else, such as
# "requires macOS 15 and glibc 2.35", is left alone.
_OTHER_OS_REQUIREMENT_RE = re.compile(
    rf"(?:[*_]*{_OTHER_OS}[*_]*:[*_]*\s+)?"
    rf"(?:(?!{_RELEVANT_WORD})[a-z][a-z'’]*\s+){{0,5}}"
    rf"requires {_OTHER_OS} [0-9]+(?:\.[0-9]+)*"
    rf"(?:\s+\((?!{_RELEVANT_WORD})[a-z]+(?: (?!{_RELEVANT_WORD})[a-z]+)?\))?"
    r"(?:\+|\s+(?:or|and)\s+(?:newer|later|higher|above|up))?\.?",
    re.IGNORECASE,
)
_NON_BREAKING_SPACE_RE = re.compile(
    r"\bnon[-\u2010\u2011 ]?breaking (?:spaces?|hyphens?|characters?)\b", re.IGNORECASE
)
# A bare title only; "all changes are non-breaking" may be limited elsewhere.
_NON_BREAKING_TITLE_RE = re.compile(
    r"(?:#+ )?[*_]*non[-\u2010\u2011 ]?breaking(?: changes?)?[*_]*(?::[*_]*)?", re.IGNORECASE
)
# A question can be a condition ("Using SQLite? No migration is needed.").
_SENTENCE_END_RE = re.compile(r"(?<=[.!;])\s+")
# Matches a whole sentence, so "no database migrations when upgrading from 3.1"
# still counts. "No migration" without more is left alone: it can mean that old
# data is not carried over.
_NO_MIGRATIONS_RE = re.compile(
    r"(?:"
    r"(?:there are )?no (?:database|schema) migrations"
    r"(?:(?:,| and|, and) no (?:new |other |config(?:uration)? )*(?:settings|options|changes))*"
    r"|no (?:(?:database|schema) )?migrations? (?:is|are) (?:needed|required|necessary)"
    r")[.;]?",
    re.IGNORECASE,
)
# Wording near a "no migrations" sentence that limits it or asks for action.
_CAUTION_RE = re.compile(
    r"\b(?:but|except|however|unless|though|although|if|until|when|while|not|never|"
    r"only|some|most|mostly|mainly|largely|almost|apart from|other than|no longer|"
    r"must|need to|have to|manual(?:ly)?|re-?create|re-?install|re-?build|convert|"
    r"reset|deleted?|wiped?|gone|discontinued|fresh|scratch|back ?up|unsupported|"
    r"drop(?:s|ped)?|remov(?:e|es|ed|al)|renam(?:e|es|ed)|moved)\b|n['\u2019]t\b",
    re.IGNORECASE,
)
# Notes that announce these are worth reading even when nothing is migrated.
_UPGRADE_NOTES_RE = re.compile(
    r"\bupgrad(?:e|ing) (?:notes?|steps?|instructions?|guide)\b|"
    r"\bbehaviou?r(?:al)? changes?\b",
    re.IGNORECASE,
)
# A list item this short ("- Breaking changes") introduces what follows it, and
# so does one that only announces breaking changes listed elsewhere.
_LEAD_IN_MAX_WORDS = 3
_LEAD_IN_RE = re.compile(r"\b(?:below|following|breaking changes?)\b", re.IGNORECASE)


@dataclass(frozen=True)
class _Block:
    kind: str  # "heading", "item", or "text"
    level: int  # heading level or indentation
    text: str  # whitespace-normalized, without the list marker
    breaking: bool
    # The breaking heading or introduction above (empty when there is none) and
    # the nearest one of any kind.
    section: tuple[str, str]


def has_breaking_wording(body: str, installed_body: str = "") -> bool:
    """Return whether ``body`` has breaking wording that is new and relevant.

    ``installed_body`` holds the installed version's release notes; leave it
    empty when they are unknown, so all breaking wording counts as new."""
    if not BREAKING_RE.search(body):
        return False
    blocks = _blocks(body)
    upgrade_notes = any(_UPGRADE_NOTES_RE.search(block.text) for block in blocks)
    first_new = _first_new_blocks(blocks, _blocks(installed_body))
    return any(
        block.breaking
        and not _says_nothing_breaks(blocks, index, upgrade_notes)
        and not _only_other_os_requirement(blocks, index)
        and not _already_installed(blocks, index, first_new)
        for index, block in enumerate(blocks)
    )


def _says_nothing_breaks(
    blocks: list[_Block], index: int, upgrade_notes: bool
) -> bool:
    """Return whether every match is a phrase such as "no database migrations"."""
    if _NON_BREAKING_TITLE_RE.fullmatch(blocks[index].text):
        return True
    text = _NON_BREAKING_SPACE_RE.sub(" ", blocks[index].text)
    nearby = blocks[max(0, index - 1) : index + 2]
    if not upgrade_notes and not any(
        _CAUTION_RE.search(block.text) for block in nearby
    ):
        text = " ".join(
            sentence
            for sentence in _SENTENCE_END_RE.split(text)
            if not _NO_MIGRATIONS_RE.fullmatch(sentence)
        )
    return not BREAKING_RE.search(text)


def _only_other_os_requirement(blocks: list[_Block], index: int) -> bool:
    block = blocks[index]
    if block.kind == "heading" or not _OTHER_OS_REQUIREMENT_RE.fullmatch(block.text):
        return False
    # Nested entries may add a requirement that does apply here.
    return (
        block.kind != "item"
        or index + 1 == len(blocks)
        or _ends_item(block, blocks[index + 1])
    )


def _first_new_blocks(blocks: list[_Block], installed: list[_Block]) -> list[int]:
    """Return, for each position, the index of the first new block from there on.

    Below a breaking heading, text counts as old only in the same section: a
    deprecation listed earlier may now have happened."""
    anywhere = {block.text for block in installed}
    in_section = {(block.section, block.text) for block in installed}
    first_new = [len(blocks)] * (len(blocks) + 1)
    for index in range(len(blocks) - 1, -1, -1):
        block = blocks[index]
        old = block.text in anywhere and (
            not block.section[0] or (block.section, block.text) in in_section
        )
        first_new[index] = first_new[index + 1] if old else index
    return first_new


def _already_installed(blocks: list[_Block], index: int, first_new: list[int]) -> bool:
    """Return whether a block and everything it introduces was already there.

    A repeated "Breaking changes" heading says nothing new by itself, but the
    entries below it may be new and use no breaking wording of their own."""
    block = blocks[index]
    new = first_new[index]
    if new == index:
        return False
    if new == len(blocks):
        return True
    if block.kind == "heading":
        return any(
            blocks[later].kind == "heading" and blocks[later].level <= block.level
            for later in range(index + 1, new + 1)
        )
    if block.kind == "item" and not _is_lead_in(block.text):
        return any(
            _ends_item(block, blocks[later]) for later in range(index + 1, new + 1)
        )
    return False


def _ends_item(item: _Block, later: _Block) -> bool:
    return later.kind == "heading" or later.level <= item.level


def _is_lead_in(text: str) -> bool:
    return (
        text.rstrip("*_ ").endswith(":")
        or len(text.split()) <= _LEAD_IN_MAX_WORDS
        or bool(_LEAD_IN_RE.search(text))
    )


def _blocks(body: str) -> list[_Block]:
    blocks: list[_Block] = []
    lines: list[str] = []
    kind = "text"
    level = 0
    fence = ""
    heading_level = 0  # level of the breaking heading above, if any
    breaking_section = ""
    nearest_section = ""

    def close() -> None:
        nonlocal heading_level, breaking_section, nearest_section
        if not lines:
            return
        text = " ".join(" ".join(lines).split())
        # Checked per line so wrapping never changes what matches.
        breaking = any(BREAKING_RE.search(line) for line in lines)
        if kind == "heading" and level <= (heading_level or level):
            heading_level = 0
            breaking_section = nearest_section = ""
        blocks.append(
            _Block(
                kind=kind,
                level=level,
                text=text,
                breaking=breaking,
                section=(breaking_section, nearest_section),
            )
        )
        lead_in = kind == "heading" or _is_lead_in(text)
        # Any paragraph may be a title, such as "**Deprecated for later removal**".
        if lead_in or kind == "text":
            nearest_section = text
            if lead_in and breaking and not breaking_section:
                breaking_section = text
                heading_level = level if kind == "heading" else 0
        lines.clear()

    for line in body.splitlines():
        marker = _FENCE_RE.match(line)
        # A "# comment" in a code block is not a heading that ends a section.
        in_code = bool(fence or marker)
        if fence:
            if marker and marker.group(1).startswith(fence):
                fence = ""
        elif marker:
            fence = marker.group(1)
        heading = None if in_code else _HEADING_RE.match(line)
        item = None if in_code else _LIST_ITEM_RE.match(line)
        if heading:
            close()
            kind, level = "heading", len(heading.group(1))
            lines.append(line)
            close()
            kind, level = "text", 0
        elif not line.strip():
            close()
            kind, level = "text", 0
        elif item:
            close()
            kind, level = "item", _indent(item.group(1))
            lines.append(item.group(2))
        else:
            if not lines:
                kind, level = "text", _indent(line)
            lines.append(line)
    close()
    return blocks


def _indent(line: str) -> int:
    expanded = line.expandtabs(4)
    return len(expanded) - len(expanded.lstrip())
