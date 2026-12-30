"""Offline PII detection using bundled dictionaries and local patterns.

No network calls are made. Name lists ship with the package.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from pii_vault.addresses import find_addresses
from pii_vault.matching import find_forms
from pii_vault.names import NAME_WORD, names_beside, names_in_context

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

# Singapore NRIC/FIN: S/T/F/G/M + 7 digits + checksum letter. A wrong checksum
# letter is still reported, because a mistyped NRIC identifies someone too.
NRIC_RE = re.compile(r"\b[STFGM]\d{7}[A-Z]\b", re.IGNORECASE)
NRIC_SPACED_RE = re.compile(r"\b[STFGM][ \-]?\d{7}[ \-]?[A-Z]\b", re.IGNORECASE)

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

HONORIFIC_RE = re.compile(
    r"\b(?:Mr|Mrs|Ms|Miss|Mdm|Madam|Dr|Prof|Sir|MR|MRS|MISS|MDM|MADAM|PROF)\.?[ \t]+"
    rf"({NAME_WORD}(?:[ \t]+{NAME_WORD}){{0,4}})(?![A-Za-zÀ-ɏḀ-ỿ])"
)

LABELED_NAME_RE = re.compile(
    r"(?:(?:[Ff]ull[ \t]+)?[Nn]ame|[Aa]pplicant|[Pp]atient|[Ee]mployee|[Cc]lient|[Cc]ustomer|[Cc]ontact"
    r"|NAME|APPLICANT|PATIENT|EMPLOYEE|CLIENT|CUSTOMER|CONTACT)"
    r"[ \t]*[:\-][ \t]*"
    r"([A-Z][A-Za-z'’\-]+(?:[ \t]+(?:[A-Z][A-Za-z'’\-]+|[sdSD]/[oO]|[aA]/[lLpP]|bin|binti|binte|bte))*)"
)

# Relationship names: Malay "bin"/"binti" and Indian "s/o", "d/o", "a/l", "a/p".
RELATION_NAME_RE = re.compile(
    rf"\b({NAME_WORD}(?:[ \t]+{NAME_WORD}){{0,3}}[ \t]+"
    r"(?:[Bb]in|[Bb]inti|[Bb]inte|[Bb]te|BIN|BINTI|BINTE|BTE|[sdSD]/[oO]|[aA]/[lLpP])[ \t]+"
    rf"{NAME_WORD}(?:[ \t]+{NAME_WORD}){{0,2}})(?![A-Za-zÀ-ɏḀ-ỿ])"
)

# A run of capitalised words, later narrowed to the part that looks like a name.
CAPITALISED_RUN_RE = re.compile(rf"(?<![A-Za-zÀ-ɏḀ-ỿ]){NAME_WORD}(?:[ \t]+{NAME_WORD})*(?![A-Za-zÀ-ɏḀ-ỿ])")
# The same across one line break, used only where a long line has wrapped.
WRAPPED_RUN_RE = re.compile(
    rf"(?<![A-Za-zÀ-ɏḀ-ỿ]){NAME_WORD}(?:[ \t]+{NAME_WORD})*[ \t]*\r?\n[ \t]*{NAME_WORD}(?:[ \t]+{NAME_WORD})*(?![A-Za-zÀ-ɏḀ-ỿ])"
)
WRAPPED_LINE_LENGTH = 50
MAX_NAME_WORDS = 5

HONORIFICS = {"mr", "mrs", "ms", "miss", "mdm", "madam", "dr", "prof", "sir"}
# Words that start a sentence or a greeting and are never part of the name.
LEAD_WORDS = HONORIFICS | {
    "dear", "hi", "hello", "contact", "please", "call", "email", "from", "to", "the", "and", "or",
    "but", "by", "of", "on", "at", "in", "as", "for", "with", "when", "while", "if", "after", "before", "yesterday", "today", "tomorrow",
    "regards", "sincerely", "thanks", "attention", "attn", "cc", "re", "subject", "signed", "name",
}
# A run of words that ends in one of these is a place or an organisation.
PLACE_WORDS = {
    "hospital", "polyclinic", "school", "college", "university", "polytechnic", "institute", "centre",
    "council", "mosque", "temple", "church", "street", "road", "avenue", "drive", "mrt", "lrt", "station",
    "airport", "foundation", "stadium", "library", "museum",
}
PLACE_NAMES = {"hong kong", "ang mo kio", "toa payoh", "choa chu kang", "lim chu kang"}
# Months that are also first names count as names only in front of a surname.
MONTH_NAMES = {"april", "may", "june", "august"}

# Chinese names, recognised only where the surrounding text makes them clear.
HAN = r"\u3400-\u9fff"
CHINESE_SURNAMES = (
    "王李张張刘劉陈陳杨楊黄黃赵趙吴吳周徐孙孫马馬朱胡郭何高林罗羅郑鄭梁谢謝宋唐许許韩韓冯馮邓鄧曹彭曾肖蕭萧田董潘袁"
    "蔡蒋蔣余于杜叶葉程魏苏蘇吕呂丁任卢盧姚沈钟鍾姜崔谭譚陆陸范汪廖石金韦韋贾賈夏付方白邹鄒孟熊秦邱江尹薛闫阎段"
    "雷侯龙龍史陶黎贺賀顾顧毛郝龚龔邵万萬钱錢严嚴覃武戴莫孔向汤湯温溫康施洪傅纪紀符翁卓柯欧歐庄莊饶饒丘涂凌"
)
CHINESE_COMPOUND = "(?:欧阳|歐陽|司徒|上官|诸葛|諸葛|司马|司馬)"
CHINESE_NAME = rf"(?:{CHINESE_COMPOUND}[{HAN}]{{1,2}}|[{CHINESE_SURNAMES}][{HAN}]{{1,2}})"
CHINESE_LABELLED_RE = re.compile(
    rf"(?:姓名|名字|家长|家長|学生|學生|收件人|寄件人|我是|我叫|联系|聯絡|外婆|外公|爸爸|妈妈|联系人|聯絡人|申请人|申請人|患者|病人|客户|客戶|员工|員工)[ \t]*[:：]?[ \t]*({CHINESE_NAME})"
)
CHINESE_TITLED_RE = re.compile(
    rf"({CHINESE_NAME}|[{CHINESE_SURNAMES}])(?=先生|女士|小姐|太太|医生|醫生|老师|老師|经理|經理)"
)
CHINESE_ALONE_RE = re.compile(rf"(?<![{HAN}])({CHINESE_NAME})(?![{HAN}])")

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
    # The M series, in use since 2022, counts its letters from the other end.
    return letter == M_CHECK[10 - remainder]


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


def _in_name_lists(word: str) -> bool:
    lowered = word.lower()
    if lowered in given_names() or lowered in surnames():
        return True
    return any(part in given_names() or part in surnames() for part in lowered.split("-"))


def _name_parts(run: str) -> list[tuple[int, int]]:
    """Narrow a run of capitalised words to the parts that look like names."""
    words = [(m.group(0), m.start(), m.end()) for m in re.finditer(r"\S+", run)]
    groups: list[list[tuple[str, int, int]]] = [[]]
    for index, word in enumerate(words):
        lowered = word[0].lower()
        following = words[index + 1][0].lower() if index + 1 < len(words) else ""
        month_as_name = lowered in MONTH_NAMES and following in surnames()
        if lowered in PLACE_WORDS:
            groups[-1] = []
            continue
        if lowered in LEAD_WORDS or (lowered in stop_names() and not month_as_name):
            groups.append([])
            continue
        groups[-1].append(word)
    parts: list[tuple[int, int]] = []
    for group in groups:
        if len(group) < 2 or " ".join(word.lower() for word, _, _ in group) in PLACE_NAMES:
            continue
        listed = [i for i, (word, _, _) in enumerate(group) if _in_name_lists(word)]
        if not listed:
            continue
        if len(group) <= MAX_NAME_WORDS:
            parts.append((group[0][1], group[-1][2]))
            continue
        # A long run is usually a heading in capitals. Keep the words around
        # each listed name, so the name is still caught.
        first, last = listed[0], listed[0]
        for i in listed[1:] + [None]:
            if i is not None and i - last <= 2:
                last = i
                continue
            start, stop = max(0, first - 1), min(len(group), max(last + 2, first + 3))
            parts.append((group[start][1], group[stop - 1][2]))
            if i is not None:
                first = last = i
    return parts


def detect(text: str) -> list[Span]:
    """Return non-overlapping detections, longest and highest priority first."""
    if not text:
        return []
    spans: list[Span] = []

    for match in EMAIL_RE.finditer(text):
        _add(spans, text, match.start(), match.end(), "EMAIL")

    for match in NRIC_RE.finditer(text):
        _add(spans, text, match.start(), match.end(), "NRIC")

    for match in NRIC_SPACED_RE.finditer(text):
        if nric_checksum_ok(re.sub(r"[ \-]", "", match.group(0))):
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

    for start, end in find_addresses(text):
        _add(spans, text, start, end, "ADDRESS")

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

    for match in RELATION_NAME_RE.finditer(text):
        start, end = match.span(1)
        for word in re.finditer(r"\S+\s*", text[start:end]):
            if word.group(0).strip().lower() not in stop_names() | LEAD_WORDS:
                _add(spans, text, start + word.start(), end, "PERSON")
                break

    for match in CAPITALISED_RUN_RE.finditer(text):
        for start, end in _name_parts(match.group(0)):
            _add(spans, text, match.start() + start, match.start() + end, "PERSON")

    for match in WRAPPED_RUN_RE.finditer(text):
        line_break = text.index("\n", match.start())
        line_start = text.rfind("\n", 0, match.start()) + 1
        if line_break - line_start < WRAPPED_LINE_LENGTH:
            continue
        for start, end in _name_parts(match.group(0)):
            _add(spans, text, match.start() + start, match.start() + end, "PERSON")

    for start, end in names_in_context(text):
        _add(spans, text, start, end, "PERSON")

    people = [(span.start, span.end) for span in resolve_overlaps(spans) if span.type == "PERSON"]
    for start, end in names_beside(text, people):
        _add(spans, text, start, end, "PERSON")

    for pattern in (CHINESE_LABELLED_RE, CHINESE_TITLED_RE, CHINESE_ALONE_RE):
        for match in pattern.finditer(text):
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


def find_value(text: str, value: str, pii_type: str = "CUSTOM") -> list[Span]:
    """Find a known value in every written form, such as full capitals."""
    return [
        Span(start, end, pii_type, text[start:end], _context(text, start, end))
        for start, end in find_forms(text, value)
    ]
