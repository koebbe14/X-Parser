"""Shared keyword matching: whole-word, case-insensitive (for highlights and search helpers)."""

from __future__ import annotations

import re
from collections.abc import Iterable, Sequence


def text_matches_whole_word_ci(haystack: str, term: str) -> bool:
    term = (term or "").strip()
    if not term or not haystack:
        return False
    return bool(re.search(rf"\b{re.escape(term)}\b", haystack, flags=re.IGNORECASE))


def text_matches_any_terms_ci(haystack: str, terms: Iterable[str]) -> bool:
    for t in terms:
        if text_matches_whole_word_ci(haystack, t):
            return True
    return False


def text_matches_keyword_specs_ci(haystack: str, specs: Sequence[tuple[str, bool]] | None) -> bool:
    """(term, _) tuples ignore the bool; matching is always whole-word, case-insensitive."""
    if not haystack or not specs:
        return False
    for term, _ in specs:
        if text_matches_whole_word_ci(haystack, term):
            return True
    return False
