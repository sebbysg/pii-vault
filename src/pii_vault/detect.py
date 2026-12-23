"""Offline PII detection using bundled dictionaries and local patterns.

No network calls are made. Name lists ship with the package.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

DATA_DIR = Path(__file__).resolve().parent / "data"

# Higher number wins when spans overlap.
TYPE_PRIORITY = {
    "NRIC": 100,
    "EMAIL": 95,
    "PHONE": 90,
    "CREDIT_CARD": 88,
    "IBAN": 86,
    "ACCOUNT": 84,
    "DOB": 82,
    "PASSPORT": 80,
    "POSTAL": 70,
    "ADDRESS": 68,
    "PERSON": 60,
    "CUSTOM": 50,
}


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    type: str
    value: str
    context: str = ""


def _load_word_list(name: str) -> set[str]:
    path = DATA_DIR / name
    words = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        item = line.strip().lower()
        if item and not item.startswith("#"):
            words.add(item)
    return words


@lru_cache(maxsize=1)
def given_names() -> set[str]:
    return _load_word_list("given_names.txt")


@lru_cache(maxsize=1)
def surnames() -> set[str]:
    return _load_word_list("surnames.txt")


@lru_cache(maxsize=1)
def stop_names() -> set[str]:
    return _load_word_list("stop_names.txt")


EMAIL_RE = re.compile(
    r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b"
)

# Singapore NRIC/FIN: S/T/F/G/M + 7 digits + checksum letter.
NRIC_RE = re.compile(r"\b[STFGM]\d{7}[A-Z]\b", re.IGNORECASE)

PHONE_RE = re.compile(
    r"""
    (?:
        (?:\+|00)65[\s\-.]?[689]\d{3}[\s\-.]?\d{4}
        |
        (?<!\d)[689]\d{3}[\s\-.]?\d{4}(?!\d)
        |
        (?:\+|00)\d{1,3}[\s\-.]?(?:\(?\d{1,4}\)?[\s\-.]?)?\d{3,4}[\s\-.]?\d{3,4}
    )
    """,
    re.VERBOSE,
)

SG_POSTAL_RE = re.compile(
    r"(?:Singapore\s+|S\(|\bS(?:ingapore)?\s*)(\d{6})\b",
    re.IGNORECASE,
)
SG_POSTAL_BARE_RE = re.compile(r"\b\d{6}\b")

DOB_LABEL_RE = re.compile(
    r"""
    (?:
        date\s*of\s*birth|d\.?o\.?b\.?|born(?:\s+on)?|birthday|birth\s*date
    )
    [:.\s]*
    (
        \d{1,2}[\/.\-]\d{1,2}[\/.\-]\d{2,4}
        |
        \d{4}[\/.\-]\d{1,2}[\/.\-]\d{1,2}
        |
        \d{1,2}\s+(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?|
        Jul(?:y)?|Aug(?:ust)?|Sep(?:t(?:ember)?)?|Oct(?:ober)?|Nov(?:ember)?|Dec(?:ember)?)\s+\d{2,4}
    )
    """,
    re.IGNORECASE | re.VERBOSE,
)

ACCOUNT_RE = re.compile(
    r"""
    (?:
        (?:bank\s+)?(?:account|acct|a\/c)\s*(?:no\.?|number|\#)?
        |
        (?:iban|swift|sort\s*code)
    )
    [:.\s\#]*
    ([A-Z]{0,4}[\d][\d\-\s]{5,28}\d)
    """,
    re.IGNORECASE | re.VERBOSE,
)

PASSPORT_RE = re.compile(
    r"""
    (?:passport)\s*(?:no\.?|number|\#)?
    [:.\s\#]*
    ([A-Z0-9]{6,12})
    """,
    re.IGNORECASE | re.VERBOSE,
)

CREDIT_CARD_RE = re.compile(r"\b(?:\d[ \-]?){13,19}\b")

IBAN_RE = re.compile(r"\b[A-Z]{2}\d{2}[A-Z0-9]{10,30}\b")

STREET_TYPE = (
    r"(?:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Lane|Ln|Crescent|Close|"
    r"Walk|Way|Boulevard|Blvd|Place|Pl|Terrace|Lorong|Jalan|Link|Rise|Hill)"
)

ADDRESS_RE = re.compile(
    rf"""
    (?:
        (?:Blk|Block)\s+\d+[A-Z]?\s+[A-Za-z0-9 .'\-]{{3,60}}?\b{STREET_TYPE}\b
        (?:\s*,?\s*\#\d{{1,3}}\-\d{{1,4}})?
        (?:\s*,?\s*Singapore)?
        (?:\s+\d{{6}})?
        |
        \d{{1,4}}[A-Z]?\s+[A-Z][A-Za-z0-9 .'\-]{{2,40}}?\b{STREET_TYPE}\b
        (?:\s*,?\s*\#\d{{1,3}}\-\d{{1,4}})?
        (?:\s*,?\s*Singapore)?
        (?:\s+\d{{6}})?
        |
        \#\d{{1,3}}\-\d{{1,4}}
    )
    """,
    re.VERBOSE | re.IGNORECASE,
)

HONORIFIC_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Prof|Sir)\.?\s+"
    r"([A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,3})\b"
)

LABELED_NAME_RE = re.compile(
    r"(?:(?:[Ff]ull[ \t]+)?[Nn]ame|[Aa]pplicant|[Pp]atient|[Ee]mployee|[Cc]lient|[Cc]ustomer|[Cc]ontact)"
    r"[ \t]*[:\-][ \t]*"
    r"([A-Z][A-Za-z'’\-]+(?:[ \t]+[A-Z][A-Za-z'’\-]+){0,4})"
)

MALAY_NAME_RE = re.compile(
    r"\b([A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,3}[ \t]+(?:bin|binti|binte|bte|Bin|Binti|Binte|Bte)[ \t]+[A-Z][a-z]+(?:[ \t]+[A-Z][a-z]+){0,2})\b"
)

CAPITALISED_NAME_RE = re.compile(
    r"\b([A-Z][a-z]+(?:\s+[A-Z][a-z]+){1,3})\b"
)

ST_CHECK = "JZIHGFEDCBA"
FG_CHECK = "XWUTRQPNMLK"
M_CHECK = "KLJNPQRTUWX"


def nric_checksum_ok(value: str) -> bool:
    text = value.upper()
    if not re.fullmatch(r"[STFGM]\d{7}[A-Z]", text):
        return False
    digits = [int(ch) for ch in text[1:8]]
    weights = [2, 7, 6, 5, 4, 3, 2]
    total = sum(d * w for d, w in zip(digits, weights))
    prefix = text[0]
    if prefix in "TG":
        total += 4
    elif prefix == "M":
        total += 3
    remainder = total % 11
    letter = text[-1]
    if prefix in "ST":
        return letter == ST_CHECK[remainder]
    if prefix in "FG":
        return letter == FG_CHECK[remainder]
    return letter == M_CHECK[remainder]


def luhn_ok(value: str) -> bool:
    digits = [int(ch) for ch in value if ch.isdigit()]
    if len(digits) < 13 or len(digits) > 19:
        return False
    checksum = 0
    parity = len(digits) % 2
    for index, digit in enumerate(digits):
        if index % 2 == parity:
            digit *= 2
            if digit > 9:
                digit -= 9
        checksum += digit
    return checksum % 10 == 0


def _context(text: str, start: int, end: int, radius: int = 40) -> str:
    left = max(0, start - radius)
    right = min(len(text), end + radius)
    snippet = text[left:right].replace("\n", " ")
    prefix = "…" if left else ""
    suffix = "…" if right < len(text) else ""
    return f"{prefix}{snippet}{suffix}"


def _add(spans: list[Span], text: str, start: int, end: int, pii_type: str) -> None:
    value = text[start:end]
    if not value.strip():
        return
    spans.append(Span(start, end, pii_type, value, _context(text, start, end)))


def _looks_like_name(tokens: list[str]) -> bool:
    lowered = [token.lower().strip(".'’-") for token in tokens]
    if any(token in stop_names() for token in lowered):
        return False
    if any(len(token) < 2 for token in lowered):
        return False
    given = given_names()
    family = surnames()
    if any(token in given or token in family for token in lowered):
        return True
    return False


def detect(text: str) -> list[Span]:
    """Return non-overlapping detections, longest and highest priority first."""
    if not text:
        return []
    spans: list[Span] = []

    for match in EMAIL_RE.finditer(text):
        _add(spans, text, match.start(), match.end(), "EMAIL")

    for match in NRIC_RE.finditer(text):
        raw = match.group(0)
        if nric_checksum_ok(raw):
            _add(spans, text, match.start(), match.end(), "NRIC")

    for match in PHONE_RE.finditer(text):
        digits = re.sub(r"\D", "", match.group(0))
        if 8 <= len(digits) <= 15:
            _add(spans, text, match.start(), match.end(), "PHONE")

    for match in CREDIT_CARD_RE.finditer(text):
        if luhn_ok(match.group(0)):
            _add(spans, text, match.start(), match.end(), "CREDIT_CARD")

    for match in IBAN_RE.finditer(text):
        _add(spans, text, match.start(), match.end(), "IBAN")

    for match in ACCOUNT_RE.finditer(text):
        _add(spans, text, match.start(1), match.end(1), "ACCOUNT")

    for match in PASSPORT_RE.finditer(text):
        _add(spans, text, match.start(1), match.end(1), "PASSPORT")

    for match in DOB_LABEL_RE.finditer(text):
        _add(spans, text, match.start(1), match.end(1), "DOB")

    for match in ADDRESS_RE.finditer(text):
        _add(spans, text, match.start(), match.end(), "ADDRESS")

    for match in SG_POSTAL_RE.finditer(text):
        _add(spans, text, match.start(1), match.end(1), "POSTAL")

    # Bare 6-digit postal codes only when an address-like cue is nearby.
    for match in SG_POSTAL_BARE_RE.finditer(text):
        window = text[max(0, match.start() - 40) : match.end() + 10].lower()
        if any(cue in window for cue in ("singapore", "postal", "blk", "block", "street", "road", "avenue")):
            _add(spans, text, match.start(), match.end(), "POSTAL")

    for match in HONORIFIC_RE.finditer(text):
        _add(spans, text, match.start(1), match.end(1), "PERSON")

    for match in LABELED_NAME_RE.finditer(text):
        _add(spans, text, match.start(1), match.end(1), "PERSON")

    for match in MALAY_NAME_RE.finditer(text):
        start, end = match.start(1), match.end(1)
        value = text[start:end]
        tokens = value.split()
        while tokens and tokens[0].lower() in stop_names() | {"contact", "please", "dear", "from", "to"}:
            skipped = value.lower().find(tokens[0].lower())
            start += skipped + len(tokens[0])
            while start < end and text[start].isspace():
                start += 1
            tokens = tokens[1:]
        if tokens:
            _add(spans, text, start, end, "PERSON")

    for match in CAPITALISED_NAME_RE.finditer(text):
        tokens = match.group(1).split()
        if _looks_like_name(tokens):
            _add(spans, text, match.start(1), match.end(1), "PERSON")

    return resolve_overlaps(spans)


def resolve_overlaps(spans: list[Span]) -> list[Span]:
    ordered = sorted(
        spans,
        key=lambda span: (
            -(span.end - span.start),
            -TYPE_PRIORITY.get(span.type, 0),
            span.start,
        ),
    )
    chosen: list[Span] = []
    occupied: list[tuple[int, int]] = []
    for span in ordered:
        if any(not (span.end <= start or span.start >= end) for start, end in occupied):
            continue
        chosen.append(span)
        occupied.append((span.start, span.end))
    chosen.sort(key=lambda span: span.start)
    return chosen


def find_literal(text: str, value: str, pii_type: str = "CUSTOM") -> list[Span]:
    spans: list[Span] = []
    if not value:
        return spans
    start = 0
    while True:
        index = text.find(value, start)
        if index < 0:
            break
        spans.append(Span(index, index + len(value), pii_type, value, _context(text, index, index + len(value))))
        start = index + max(1, len(value))
    return spans
