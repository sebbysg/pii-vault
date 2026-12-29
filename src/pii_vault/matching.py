"""Find and replace accepted values in every written form.

Scanning, exporting, restoring, and the final leak check all share these
rules, so a value one step knows about cannot be overlooked by the next.
"""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Iterable

PLACEHOLDER_RE = re.compile(r"\[\[[A-Z][A-Z0-9_]*\]\]")

_EDGE = "A-Za-z0-9"


def canonical(value: str) -> str:
    """One key for all written forms of the same value."""
    return " ".join(value.split()).casefold()


def _is_single_word(value: str) -> bool:
    return value.isalpha() and value.isascii()


def is_distinctive(value: str) -> bool:
    """True when a match cannot be a coincidence in raw file data."""
    if "@" in value or len(value.split()) > 1:
        return len(value) >= 5
    if not value.isascii():
        return len(value) >= 2
    return sum(ch.isdigit() for ch in value) >= 4


def _bounded(body: str, value: str) -> str:
    # Only ASCII letters and digits need a boundary: Chinese text has no spaces.
    left = f"(?<![{_EDGE}])" if re.match(f"[{_EDGE}]", value) else ""
    right = f"(?![{_EDGE}])" if re.search(f"[{_EDGE}]$", value) else ""
    return f"{left}{body}{right}"


@lru_cache(maxsize=4096)
def variant_pattern(value: str, loose: bool = False) -> re.Pattern[str]:
    """Match a value whatever its capitals or spacing.

    A single word such as ``Tan`` also matches ``TAN`` but not ``tan``, which
    is an ordinary word. ``loose`` also ignores punctuation between words, so
    the leak check finds ``Tan_Wei_Ming`` and ``TanWeiMing``.
    """
    value = value.strip()
    if _is_single_word(value):
        forms = {value}
        if len(value) > 3 or value.istitle():
            forms |= {value.upper(), value.title()}
        body = "(?:" + "|".join(re.escape(form) for form in sorted(forms)) + ")"
        return re.compile(_bounded(body, value))
    joiner = r"[\W_]*" if loose else r"\s+"
    body = joiner.join(re.escape(part) for part in value.split())
    return re.compile(_bounded(body, value), re.IGNORECASE)


def find_forms(text: str, value: str) -> list[tuple[int, int]]:
    if not text or not value.strip():
        return []
    return [match.span() for match in variant_pattern(value).finditer(text)]


def contains(text: str, value: str) -> bool:
    return bool(value.strip()) and variant_pattern(value, loose=True).search(text) is not None


def without_placeholders(text: str) -> str:
    return PLACEHOLDER_RE.sub(" ", text)


@lru_cache(maxsize=64)
def _replacer(originals: tuple[str, ...]) -> re.Pattern[str]:
    ordered = sorted(set(originals), key=len, reverse=True)
    return re.compile("|".join(_bounded(re.escape(item), item) for item in ordered))


def replacement_spans(
    text: str, pairs: Iterable[tuple[str, str]]
) -> list[tuple[int, int, str]]:
    """Non-overlapping (start, end, replacement) spans, found in one pass.

    One pass matters: replacing pair by pair would rewrite text inside
    placeholders that an earlier pair had just inserted.
    """
    lookup: dict[str, str] = {}
    for original, replacement in pairs:
        if original:
            lookup.setdefault(original, replacement)
    if not text or not lookup:
        return []
    pattern = _replacer(tuple(lookup))
    return [(m.start(), m.end(), lookup[m.group(0)]) for m in pattern.finditer(text)]


def apply_pairs(text: str, pairs: Iterable[tuple[str, str]]) -> str:
    spans = replacement_spans(text, pairs)
    if not spans:
        return text
    parts: list[str] = []
    position = 0
    for start, end, replacement in spans:
        parts.append(text[position:start])
        parts.append(replacement)
        position = end
    parts.append(text[position:])
    return "".join(parts)
