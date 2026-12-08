"""The evidence check: find each quote in the transcript, in code (technical notes v0.4, section 5).

* Exact match first (``str.find``).
* Then a forgiving match: case, runs of spacing, punctuation and quote marks are ignored on both
  sides, and the match is mapped back to positions in the ORIGINAL text, from its first matched
  character to its last.
* The first occurrence wins. The model's own positions are never asked for or used.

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


def _ignored(character: str) -> bool:
    """Punctuation (quote marks included) is ignored by the forgiving match."""
    return unicodedata.category(character).startswith("P")


def _normalise(text: str) -> tuple[str, list[int]]:
    """The forgiving form of ``text``, and for each of its characters the index in ``text`` it
    came from. Case is folded (a fold may grow, as ß to ss: each piece maps to the same index),
    punctuation dropped, and each run of spacing becomes one space."""
    out: list[str] = []
    origin: list[int] = []
    pending_space = False
    for index, character in enumerate(text):
        if character.isspace():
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
    if start >= 0:
        return Span(start, start + len(quote))
    wanted, _ = _normalise(quote)
    if not wanted:
        return None
    haystack, origin = _normalise(text)
    found = haystack.find(wanted)
    if found < 0:
        return None
    return Span(origin[found], origin[found + len(wanted) - 1] + 1)


def to_utf16(text: str, index: int) -> int:
    """A code-point index of ``text`` as UTF-16 code units: each character outside the basic
    plane (an emoji, for example) counts two."""
    return index + sum(1 for character in text[:index] if ord(character) > 0xFFFF)
