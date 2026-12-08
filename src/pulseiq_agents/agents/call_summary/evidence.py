"""The evidence check: find each quote in the transcript, in code (technical notes v0.4, section 5).

* Exact match first (``str.find``).
* Then a forgiving match: case, runs of spacing, punctuation and quote marks are ignored on both
  sides, a hyphen or dash counts as spacing, and the match is mapped back to positions in the
  ORIGINAL text, from its first matched character to its last.
* A match counts only when it starts and ends on a word boundary of the original text (expert
  ruling X78): "nine thousand" is not in "ninety-nine thousand", nor "ten days" in "often days".
  A hyphen or apostrophe between two letters joins a word; a dash with spacing, or a dash before a
  word ("Kerala—for"), separates. The first occurrence that keeps the rule wins.
* The model's own positions are never asked for or used.

Positions are kept in code points (Python string indices). The wire counts UTF-16 code units, so
the browser's ``substring`` gives the quote exactly: :func:`to_utf16` converts at read time.
"""

from __future__ import annotations

import unicodedata
from dataclasses import dataclass


@dataclass(frozen=True)
class Span:
    """``text[start:end]`` in code points."""

    start: int
    end: int


_WORD_JOINERS = frozenset("-\u2010\u2011'\u2019")
"""Hyphens and apostrophes: between two letters or digits they are part of the word."""


def _ignored(character: str) -> bool:
    """Punctuation (quote marks included) is ignored by the forgiving match."""
    return unicodedata.category(character).startswith("P")


def _spacing(character: str) -> bool:
    """Spacing for the forgiving match: white space, and hyphens and dashes (X78)."""
    return character.isspace() or unicodedata.category(character) == "Pd"


def _inside_word_before(text: str, index: int) -> bool:
    """Whether the character before ``index`` continues the word that starts at ``index``."""
    if index == 0 or not text[index].isalnum():
        return False
    before = text[index - 1]
    if before.isalnum():
        return True
    return before in _WORD_JOINERS and index >= 2 and text[index - 2].isalnum()


def _inside_word_after(text: str, end: int) -> bool:
    """Whether the character at ``end`` continues the word that ends just before it."""
    if end >= len(text) or not text[end - 1].isalnum():
        return False
    after = text[end]
    if after.isalnum():
        return True
    return after in _WORD_JOINERS and end + 1 < len(text) and text[end + 1].isalnum()


def _on_word_boundaries(text: str, start: int, end: int) -> bool:
    return not _inside_word_before(text, start) and not _inside_word_after(text, end)


def _normalise(text: str) -> tuple[str, list[int]]:
    """The forgiving form of ``text``, and for each of its characters the index in ``text`` it
    came from. Case is folded (a fold may grow, as ß to ss: each piece maps to the same index),
    punctuation dropped, and each run of spacing becomes one space."""
    out: list[str] = []
    origin: list[int] = []
    pending_space = False
    for index, character in enumerate(text):
        if _spacing(character):
            pending_space = bool(out)
            continue
        if _ignored(character):
            continue
        if pending_space:
            out.append(" ")
            origin.append(index)
            pending_space = False
        for folded in character.casefold():
            out.append(folded)
            origin.append(index)
    return "".join(out), origin


def locate(quote: str, text: str) -> Span | None:
    """Where ``quote`` is in ``text``, or None. See the module docstring."""
    if not quote.strip():
        return None
    start = text.find(quote)
    while start >= 0:
        if _on_word_boundaries(text, start, start + len(quote)):
            return Span(start, start + len(quote))
        start = text.find(quote, start + 1)
    wanted, _ = _normalise(quote)
    if not wanted:
        return None
    haystack, origin = _normalise(text)
    found = haystack.find(wanted)
    while found >= 0:
        span = Span(origin[found], origin[found + len(wanted) - 1] + 1)
        if _on_word_boundaries(text, span.start, span.end):
            return span
        found = haystack.find(wanted, found + 1)
    return None


def to_utf16(text: str, index: int) -> int:
    """A code-point index of ``text`` as UTF-16 code units: each character outside the basic
    plane (an emoji, for example) counts two."""
    return index + sum(1 for character in text[:index] if ord(character) > 0xFFFF)
