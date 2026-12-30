"""Find names from the words around them, and link short names to full ones.

The bundled lists cannot hold every name. A greeting, a signature, a role, or
a list of people shows where a name is, whatever the name.
"""

from __future__ import annotations

import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Iterable, Iterator

DATA_DIR = Path(__file__).resolve().parent / "data"

_LATIN = [chr(code) for block in (range(0xC0, 0x250), range(0x1E00, 0x1F00)) for code in block]
UPPER = "A-Z" + "".join(ch for ch in _LATIN if unicodedata.category(ch) == "Lu")
LOWER = "a-z" + "".join(ch for ch in _LATIN if unicodedata.category(ch) == "Ll")
LETTER = UPPER + LOWER

# One capitalised word: Tan, O'Brien, D'Almeida, McDonald, Jean-Paul, TAN, Nguyễn.
NAME_WORD = (
    rf"(?:[{UPPER}]['’][{UPPER}][{LETTER}]+|[{UPPER}][{LOWER}]+(?:[{UPPER}][{LOWER}]+)?|[{UPPER}]{{2,}})"
    rf"(?:-[{UPPER}][{LETTER}]+)?"
)
RELATION = r"(?:[Bb]in|[Bb]inti|[Bb]inte|[Bb]te|BIN|BINTI|BINTE|BTE|[sdSD]/[oO]|[aA]/[lLpP])"
PARTICLE = r"(?:van|von|de|der|den|del|dela|di|da|la|le|al|el|bin)"
INITIAL = rf"[{UPPER}]\."
_PART = rf"(?:{INITIAL}|{NAME_WORD}|{RELATION}|{PARTICLE}(?=[ ]+(?:{PARTICLE}[ ]+)?[{UPPER}]))"
TITLES = (
    "Mr|Mrs|Ms|Miss|Mdm|Madam|Mdme|Dr|Prof|Sir|Fr|Father|Sister|Brother|Rev|Uncle|Auntie|Aunty|Aunt|"
    "Cikgu|Encik|Puan|Ustaz|Ustazah"
)
HONORIFIC = rf"(?:{TITLES})\.?"
NAME = rf"(?:{HONORIFIC}[ ]+)?(?:{INITIAL}[ ]?)*{NAME_WORD}(?:[ ]+{_PART}){{0,5}}"
_END = rf"(?![{LETTER}])"

ROLES = (
    "wife|husband|spouse|partner|son|daughter|child|mother|father|mum|mom|dad|brother|sister|sibling|"
    "grandmother|grandfather|grandma|grandpa|aunt|auntie|uncle|cousin|nephew|niece|"
    "daughter-in-law|son-in-law|mother-in-law|father-in-law|sister-in-law|brother-in-law|fiancé|fiancée|"
    "manager|supervisor|boss|director|colleague|assistant|secretary|assessor|officer|agent|lawyer|"
    "helper|nurse|teacher|tutor|coach|doctor|counsellor|caregiver|classmate|schoolmate|friend|"
    "neighbour|neighbor|housemate|roommate|flatmate|landlord|tenant|witness|driver|cyclist|passenger|"
    "patient|client|customer|student|pupil|applicant|candidate|employee|intern|trainee|volunteer|"
    "head|lead|contact|referee|beneficiary|insured|guardian"
)
LABELS = (
    "present|attendees|attended by|attending|participants|absent|apologies|absent with apologies|"
    "cc|bcc|from|to|attn|attention|prepared by|approved by|reviewed by|written by|reported by|signed by|"
    "submitted by|checked by|bill to|ship to|sold to|deliver to|recipient|sender|student|pupil|parent|parents|"
    "guardian|candidate|interviewee|interviewer|insured|assessor|witness|tenant|landlord|driver|standby|"
    "on duty|on call|volunteers|referee|referees|author|owner|contact person|next of kin|emergency contact|"
    "performance review|appraisal|beneficiary|beneficiaries|nominee|spouse|father|mother|"
    "sat|sun|mon|tue|wed|thu|fri|saturday|sunday|monday|tuesday|wednesday|thursday|friday|am|pm"
)
SAYING = (
    "said|says|asked|asks|told|tells|called|calls|wrote|writes|replied|replies|mentioned|noted|agreed|disagreed|"
    "confirmed|reported|presented|raised|explained|suggested|proposed|added|thinks|felt|feels|thanked|"
    "led|leads|joined|left|resigned|visited|arrived|came|fell|works|lives|stays|attended|declared|"
    "picked|brought|sent|sends|signed|paid|holds|started|returned|has been|had been|"
    "to (?:book|send|check|follow|prepare|update|review|submit|call|arrange|draft|confirm|share|email|wear|bring)"
)
CALLING = (
    "ask|call|contact|email|inform|tell|copy|meet|met|reach|text|whatsapp|message|see|saw|thank|remind|"
    "supervised|interviewed|hired|preferred|copying|calling|visited|with|by"
)

_CONTEXT = (
    # Hi Nadiah,   Dear Mr Oon,   Thanks Suresh!
    re.compile(rf"(?:^|\n)[ \t>]*(?i:hi|hello|dear|hey|good (?:morning|afternoon|evening)|thanks|thank you),?[ ]+({NAME}){_END}(?=[ ]*[,!.:\n]|$)"),
    # Regards,\nShu Fen
    re.compile(
        r"(?i:regards|sincerely|faithfully|truly|respectfully|thanks|thank you|cheers|best|best wishes|warmly|love)"
        rf"[ ]*[,.!]?[ ]*\r?\n(?:[ \t]*\r?\n)?[ \t]*({NAME}){_END}(?=[ ]*(?:\r?\n|$|[,(]))"
    ),
    # his wife Bernice Goh   The cyclist, Zhang Weiqiang,
    re.compile(rf"\b(?i:{ROLES})s?(?:,[ ]+|[ ]+)({NAME}){_END}"),
    # Mdm Halimah Osman   Uncle Raymond
    re.compile(rf"\b(?:{TITLES}|MR|MRS|MDM|MADAM)\.?[ ]+({NAME}){_END}"),
    # Wong Li Ting (NRIC ...   OLUWASEUN ADEBAYO (FIN ...
    re.compile(rf"\b({NAME}){_END}[ ]*,?[ ]*\(?(?i:nric|fin|passport|ic no|hp|tel|mobile|holder of)\b"),
    # Vikram presented the timeline.   Haikal to send the list
    re.compile(rf"\b({NAME}){_END}[ ]+(?:{SAYING})\b"),
    # My name is Farhan   I'm Farhan   this is Farhan   a boy named Farhan
    re.compile(rf"(?:\b(?i:name is|names are|named|known as|this is|i am)|\b[Ii]['’]m)[ ]+({NAME}){_END}"),
    # Ask Desmond   told Iskandar
    re.compile(rf"\b(?i:{CALLING})[ ]+({NAME}){_END}"),
    # S. Thiagarajan
    re.compile(rf"(?<![{LETTER}.])((?:{INITIAL}[ ]?){{1,3}}[{UPPER}][{LOWER}]{{3,}}){_END}"),
    # Name <address@example.com>
    re.compile(rf"\b({NAME}){_END}[ ]*<[^<>\s]+@"),
)
# Farhan Zulkifli is away.   A whole name only, since "Monday is" is common.
_SUBJECT_RE = re.compile(
    rf"\b({NAME_WORD}(?:[ ]+{_PART}){{1,4}}){_END}[ ]+"
    r"(?:is|was|has|had|will|would|can|began|spent|went|works|worked|moved|grew|got|made|gave|wants|needs)\b"
)
# The first line of a CV or an address label: a whole name, then its details
_HEADING_RE = re.compile(rf"\A\s*({NAME_WORD}(?:[ ]+{_PART}){{1,5}})[ ]*\r?\n(?=(?:[^\n]*\n){{0,2}}?[^\n]*(?:@|\d{{2}}))")
# Present: Wong Li Ting, Vikram Desai and Haikal
_LABEL_RE = re.compile(rf"(?:^|\n|[.;][ ])[ \t\-•*\d.)]*(?:[A-Za-z]{{3}}[ ]+)?(?i:{LABELS})[ ]*:[ ]*([^\n]+)")
_SENDER_RE = re.compile(
    # [09:14] jun jie: hello      12/03/2026, 20:14 - Darren: I can
    rf"^[ \t]*\[?(?:\d{{1,2}}[/.\-]\d{{1,2}}[/.\-]\d{{2,4}},?[ ]+)?\d{{1,2}}[:.]\d{{2}}(?::\d{{2}})?(?:[ ]?[AaPp][Mm])?\]?"
    rf"[ ]*(?:-[ ]*)?([{LETTER}][{LETTER}'’. \-]{{1,40}}?):[ ]",
    re.MULTILINE,
)
_JOINED = re.compile(rf"(?:[ ]*,[ ]*(?:and[ ]+)?|[ ]+(?:and|or|&)[ ]+)({NAME}){_END}")
_JOINED_BEFORE = re.compile(rf"(?<![{LETTER}])({NAME})(?:[ ]*,[ ]*(?:and[ ]+)?|[ ]+(?:and|or|&)[ ]+)$")


@lru_cache(maxsize=1)
def not_names() -> frozenset[str]:
    words: set[str] = set()
    for name in ("not_names.txt", "stop_names.txt"):
        for line in (DATA_DIR / name).read_text(encoding="utf-8").splitlines():
            if line.strip() and not line.startswith("#"):
                words.add(line.strip().lower())
    return frozenset(words)


def _trim(text: str, start: int, end: int) -> tuple[int, int] | None:
    """Drop words that cannot be part of a name. None when nothing is left."""
    words = [(m.group(0), start + m.start(), start + m.end()) for m in re.finditer(r"\S+", text[start:end])]
    honorific = re.compile(rf"{HONORIFIC}\Z")

    def blocked(word: str) -> bool:
        return word.strip(".,'’").lower() in not_names()

    lead = words[0] if words and honorific.match(words[0][0]) else None
    if lead:
        words = words[1:]
    while words and blocked(words[0][0]):
        words, lead = words[1:], None
    for index, word in enumerate(words):
        if blocked(word[0]):
            words = words[:index]
            break
    if not words or not any(len(word.strip(".")) > 1 for word, _, _ in words):
        return None
    return words[0][1], words[-1][2]


def names_in_context(text: str) -> Iterator[tuple[int, int]]:
    for pattern in _CONTEXT:
        for match in pattern.finditer(text):
            found = _trim(text, *match.span(1))
            if found:
                yield found
    for match in _LABEL_RE.finditer(text):
        base = match.start(1)
        for item in re.finditer(r"[^,;/&()]+", re.sub(r" and ", " ,,, ", match.group(1))):
            name = re.match(rf"\s*({NAME}){_END}\s*(?:$|<)", item.group(0))
            if name:
                found = _trim(text, base + item.start() + name.start(1), base + item.start() + name.end(1))
                if found:
                    yield found
    # "Annual General Meeting is" must not leave "Annual" behind.
    for match in _SUBJECT_RE.finditer(text):
        if _trim(text, *match.span(1)) == match.span(1):
            yield match.span(1)
    heading = _HEADING_RE.match(text)
    if heading and _trim(text, *heading.span(1)) == heading.span(1):
        yield heading.span(1)
    for match in _SENDER_RE.finditer(text):
        yield match.span(1)


def names_beside(text: str, spans: Iterable[tuple[int, int]]) -> Iterator[tuple[int, int]]:
    """Names joined to a known name: "Benedict Oei, Yusof and Ploy Srisai"."""
    known = set(spans)
    pending = list(known)
    while pending:
        start, end = pending.pop()
        after = _JOINED.match(text, end)
        before = _JOINED_BEFORE.search(text[max(0, start - 80) : start])
        candidates = [after.span(1)] if after else []
        # In "Later, Vikram left" the first word only opens the sentence.
        opening = before and re.search(r"(?:\A|[.!?\n][ \t]*)\Z", text[: max(0, start - 80) + before.start(1)])
        if before and not (opening and " " not in before.group(1) and "," in before.group(0)):
            offset = max(0, start - 80)
            candidates.append((offset + before.start(1), offset + before.end(1)))
        for candidate in candidates:
            found = _trim(text, *candidate)
            if found and not any(found[0] < stop and found[1] > begin for begin, stop in known):
                known.add(found)
                pending.append(found)
                yield found


def short_forms(name: str, surnames: Iterable[str]) -> list[str]:
    """Parts of a full name that people use alone, longest first."""
    words = name.split()
    if len(words) < 2 or not all(re.search(rf"[{LETTER}]", word) for word in words):
        return []
    forms: list[str] = []
    for size in range(len(words) - 1, 0, -1):
        for start in range(len(words) - size + 1):
            part = words[start : start + size]
            edges = (part[0], part[-1])
            if any(re.fullmatch(rf"{RELATION}|{PARTICLE}|{INITIAL}|{HONORIFIC}", word) for word in edges):
                continue
            if size == 1 and not _stands_alone(part[0], surnames):
                continue
            forms.append(" ".join(part))
    return forms


def _stands_alone(word: str, surnames: Iterable[str]) -> bool:
    """A short surname such as Tan or Lee is too common to link by itself."""
    lowered = word.lower()
    return len(word) >= 3 and lowered not in not_names() and not (len(word) <= 5 and lowered in surnames)
