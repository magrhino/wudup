"""Decide whether release notes contain breaking wording that matters here.

Framework-free and network-free. Wording is judged by Markdown block (heading,
list item, or paragraph) and is ignored only when it is provably irrelevant:
it was already in the installed version's notes, it only states a minimum
version of an operating system that Linux containers do not run, or it says that
nothing breaks. Anything uncertain still counts, because a missed breaking change
is worse than a false one."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

BREAKING_RE = re.compile(
    r"breaking|migration|incompatible|manual step|major change|"
    r"requires [^ \n]+ [0-9]|deprecated[^.\n]*remov|remove[ds] feature",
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
_NON_BREAKING_RE = re.compile(r"\bnon[-\u2010\u2011 ]?breaking\b", re.IGNORECASE)
# "No migration" alone can mean that old data is not carried over, so only
# wording that lists migrations among the things a release does not need counts.
_NO_MIGRATIONS_RE = re.compile(
    r"\bno (?:"
    r"(?:database|schema) migrations(?=[.,;]|$| and no | or )"
    r"|migrations(?=, no | and no )"
    r"|(?:(?:database|schema) )?migrations? (?:is|are) (?:needed|required|necessary)\b"
    r")(?![^.]*\b(?:but|except|however|unless|though|although|if|until)\b)",
    re.IGNORECASE,
)
# Instructions near "no migrations" suggest the operator has to act instead.
_OPERATOR_ACTION_RE = re.compile(
    r"\b(?:must|need to|have to|manual(?:ly)?|re-?create|re-?install|re-?build|"
    r"reset|delete|wipe|fresh|scratch|back ?up|not supported|unsupported)\b",
    re.IGNORECASE,
)
# Notes that announce these are worth reading even when nothing is migrated.
_UPGRADE_NOTES_RE = re.compile(
    r"\bupgrad(?:e|ing) (?:notes?|steps?|instructions?|guide)\b|"
    r"\bbehaviou?r(?:al)? changes?\b",
    re.IGNORECASE,
)
# A list item this short ("- Breaking changes") introduces what follows it.
_LEAD_IN_MAX_WORDS = 3


@dataclass(frozen=True)
class _Block:
    kind: str  # "heading", "item", or "text"
    level: int  # heading level or indentation
    text: str  # whitespace-normalized, without the list marker
    breaking: bool


def has_breaking_wording(body: str, installed_body: str = "") -> bool:
    """Return whether ``body`` has breaking wording that is new and relevant.

    ``installed_body`` holds the installed version's release notes; leave it
    empty when they are unknown, so all breaking wording counts as new."""
    if not BREAKING_RE.search(body):
        return False
    blocks = _blocks(body)
    installed = {block.text for block in _blocks(installed_body)}
    return any(
        block.breaking
        and not _says_nothing_breaks(blocks, index)
        and not _only_other_os_requirement(blocks, index)
        and not _already_installed(blocks, index, installed)
        for index, block in enumerate(blocks)
    )


def _says_nothing_breaks(blocks: list[_Block], index: int) -> bool:
    """Return whether every match is a phrase such as "no database migrations"."""
    text = _NON_BREAKING_RE.sub(" ", blocks[index].text)
    nearby = " ".join(block.text for block in blocks[index : index + 2])
    if not _OPERATOR_ACTION_RE.search(nearby) and not any(
        _UPGRADE_NOTES_RE.search(block.text) for block in blocks
    ):
        text = _NO_MIGRATIONS_RE.sub(" ", text)
    return not BREAKING_RE.search(text)


def _only_other_os_requirement(blocks: list[_Block], index: int) -> bool:
    block = blocks[index]
    if block.kind == "heading" or not _OTHER_OS_REQUIREMENT_RE.fullmatch(block.text):
        return False
    # Nested entries may add a requirement that does apply here.
    return block.kind != "item" or not _introduced(blocks, index)


def _already_installed(blocks: list[_Block], index: int, installed: set[str]) -> bool:
    """Return whether a block and everything it introduces was already there.

    A repeated "Breaking changes" heading says nothing new by itself, but the
    entries below it may be new and use no breaking wording of their own."""
    if blocks[index].text not in installed:
        return False
    return all(block.text in installed for block in _introduced(blocks, index))


def _introduced(blocks: list[_Block], index: int) -> list[_Block]:
    block = blocks[index]
    rest = blocks[index + 1 :]
    if block.kind == "heading":
        end = _first(rest, lambda b: b.kind == "heading" and b.level <= block.level)
    elif block.kind == "item" and not _is_lead_in(block.text):
        end = _first(rest, lambda b: b.kind == "heading" or b.level <= block.level)
    else:
        end = len(rest)
    return rest[:end]


def _first(blocks: list[_Block], ends: Callable[[_Block], bool]) -> int:
    return next((i for i, block in enumerate(blocks) if ends(block)), len(blocks))


def _is_lead_in(text: str) -> bool:
    return text.rstrip("*_ ").endswith(":") or len(text.split()) <= _LEAD_IN_MAX_WORDS


def _blocks(body: str) -> list[_Block]:
    blocks: list[_Block] = []
    lines: list[str] = []
    kind = "text"
    level = 0
    fence = ""

    def close() -> None:
        if lines:
            blocks.append(
                _Block(
                    kind=kind,
                    level=level,
                    text=" ".join(" ".join(lines).split()),
                    # Checked per line so wrapping never changes what matches.
                    breaking=any(BREAKING_RE.search(line) for line in lines),
                )
            )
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
