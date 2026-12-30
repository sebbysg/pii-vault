"""Find and replace accepted values in every written form.

Scanning, exporting, restoring, and the final leak check all share these
rules, so a value one step knows about cannot be overlooked by the next.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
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


class PlaceholderPairs(list):
    """(placeholder, original) pairs, for restoring a document.

    An assistant often changes a placeholder a little: ``[PERSON_1]``,
    ``PERSON_1``, or ``\\[\\[PERSON\\_1\\]\\]``. These pairs still match it.
    """


# The words used in placeholders, apart from the short [[I1]] for initials.
PLACEHOLDER_KINDS = (
    "PERSON", "EMAIL", "PHONE", "NRIC", "ADDRESS", "POSTAL", "DOB", "ACCOUNT",
    "PASSPORT", "CREDIT_CARD", "IBAN", "CUSTOM",
)  # fmt: skip
_OPEN = r"\\?[\[{<\u3010\uff3b]"
_CLOSE = r"\\?[\]}>\u3011\uff3d]"
_JOIN = r"\\?[_ \-]"


@lru_cache(maxsize=64)
def _token_pattern(kinds: tuple[str, ...]) -> re.Pattern[str]:
    ordered = sorted({kind.upper() for kind in kinds}, key=len, reverse=True)
    kind = "|".join(re.escape(item).replace("_", r"\\?[_ ]") for item in ordered)
    return re.compile(
        rf"(?P<open>(?:{_OPEN}\s?){{1,2}})?"
        rf"(?:(?<![A-Za-z0-9_])(?P<name>(?:MASK{_JOIN})?(?:{kind}){_JOIN}\d+(?:\\?[_\-]\d+)?)"
        r"|(?P<initials>M?I\d+))"
        rf"(?![A-Za-z0-9]|\\?_\d)(?P<close>(?:\s?{_CLOSE}){{1,2}})?",
        re.IGNORECASE,
    )


def placeholder_kind(placeholder: str) -> str:
    """``[[MASK_PERSON_1_2]]`` is a ``PERSON``."""
    return re.sub(r"^MASK_|_\d+(?:_\d+)?$", "", placeholder.strip("[]"), flags=re.IGNORECASE)


@dataclass(frozen=True)
class Token:
    """Something in a text that reads as a placeholder."""

    start: int
    end: int
    placeholder: str
    text: str


def find_tokens(text: str, kinds: Iterable[str] = ()) -> list[Token]:
    """Find placeholders, including ones that were changed a little.

    ``kinds`` adds types that a person made up, such as ``PROJECT``.
    """
    tokens: list[Token] = []
    for match in _token_pattern((*PLACEHOLDER_KINDS, *sorted(set(kinds)))).finditer(text):
        core = match.group("name") or match.group("initials")
        bracketed = bool(match.group("open") and match.group("close"))
        plain = re.sub(r"\\?[_ \-]", "_", core).upper()
        # Without brackets, only the exact capitals and underscores count.
        # "Person 1" and "account-2" are ordinary words.
        if not bracketed and (match.group("initials") or core.replace("\\", "") != plain):
            continue
        start, end = match.span()
        single = bracketed and len(re.findall(_OPEN, match.group("open"))) == 1
        if not bracketed or (single and text[end : end + 1] == "("):
            # Brackets that belong to the sentence, or to a Markdown link, stay.
            start, end = match.span("name" if match.group("name") else "initials")
        tokens.append(Token(start, end, f"[[{plain}]]", text[start:end]))
    return tokens


def replacement_spans(
    text: str, pairs: Iterable[tuple[str, str]]
) -> list[tuple[int, int, str]]:
    """Non-overlapping (start, end, replacement) spans, found in one pass.

    One pass matters: replacing pair by pair would rewrite text inside
    placeholders that an earlier pair had just inserted.
    """
    if isinstance(pairs, PlaceholderPairs):
        originals = {placeholder.upper(): original for placeholder, original in pairs}
        kinds = {placeholder_kind(placeholder) for placeholder, _ in pairs}
        return [
            (token.start, token.end, originals[token.placeholder])
            for token in find_tokens(text or "", kinds)
            if token.placeholder in originals
        ]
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
