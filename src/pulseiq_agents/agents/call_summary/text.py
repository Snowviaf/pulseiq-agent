"""Counting words and hashing the transcript: one function each, for both paths (ruling X70)."""

from __future__ import annotations

import hashlib


def count_words(text: str) -> int:
    """Words as runs of non-space characters. Used for the short-call rule on both the button
    path and the pipeline path; CRM's own ``word_count`` is never used for it (X70)."""
    return len(text.split())


def content_hash(text: str) -> str:
    """SHA-256 of the text exactly as received (UTF-8), lower-case hex: ``content_hash``."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
