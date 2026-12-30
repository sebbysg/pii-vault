"""Find whole Singapore addresses, not only the unit number."""

from __future__ import annotations

import re
from typing import Iterator

_WORD = r"(?!(?:Singapore|SINGAPORE)\b)(?:[A-Z][a-z'’]+|[A-Z]{2,})"
_TYPE = (
    r"(?:Street|St|Road|Rd|Avenue|Ave|Drive|Dr|Lane|Ln|Crescent|Cres|Close|Cl|Walk|Way|"
    r"Boulevard|Blvd|Place|Pl|Terrace|Ter|Link|Rise|Hill|View|Park|Central|Circle|Gardens?|"
    r"Grove|Green|Heights|Loop|Quay|Ring|Square|Track|Turn|Vale|Fields?)"
)
_TYPE_ANY = rf"(?:{_TYPE}|{_TYPE.upper()})"
_SIDE = r"(?:[ ]+(?:North|South|East|West|NORTH|SOUTH|EAST|WEST))?"
_NUMBER = r"(?:[ ]+\d{1,3}[A-Z]?)?"
_MALAY = r"(?:Jalan|Jln|Lorong|Lor|Kampong|JALAN|JLN|LORONG|LOR|KAMPONG)"
_STREET = (
    rf"(?:(?:{_WORD}[ ]+){{1,4}}?{_TYPE_ANY}(?:[ ]+{_TYPE_ANY})?\b{_SIDE}{_NUMBER}"
    rf"|{_MALAY}[ ]+(?:\d{{1,3}}[A-Z]?\b(?:[ ]+{_WORD}){{0,2}}|{_WORD}(?:[ ]+{_WORD}){{0,2}}){_NUMBER})"
)
_UNIT = r"(?:\#|(?:Unit|UNIT)[ ]*\#?)[ ]?[A-Z]?\d{1,3}[ ]?-[ ]?\d{1,5}[A-Z]?"
_GAP = r"[ ]*,?\s*"
_POSTAL = r"(?:Singapore|SINGAPORE|S)[ ]*\(?\d{6}\b\)?"
_BUILDING = rf"{_WORD}(?:[ ]+{_WORD}){{0,4}}"
# The unit, the building, and the postal code, each of which may be absent.
_REST = (
    rf"(?:{_GAP}{_UNIT})?"
    rf"(?:{_GAP}(?!Singapore|SINGAPORE){_BUILDING}(?={_GAP}(?:{_POSTAL}|{_UNIT})))?"
    rf"(?:{_GAP}{_UNIT})?"
    rf"(?:{_GAP}{_POSTAL}|{_GAP}(?:Singapore|SINGAPORE)\b)?"
)
_BLOCK = r"(?:Blk|BLK|blk|Block|BLOCK|block|Apt|APT)\.?[ ]*\d{1,4}[A-Z]?"

_PATTERNS = (
    # Blk 123 Yishun Street 81 #05-12 Singapore 760123
    re.compile(rf"\b{_BLOCK}{_GAP}{_STREET}{_REST}"),
    # 10 Anson Road #21-07 International Plaza Singapore 079903
    re.compile(rf"(?<![\d#\-/.])\b\d{{1,4}}[A-Z]?[ ]+{_STREET}{_REST}"),
    # Yishun Ring Road Blk 748 #05-12
    re.compile(rf"\b{_STREET}{_GAP}{_BLOCK}{_REST}"),
    # blk 5 toa payoh lor 7 #03-11, as typed in a chat
    re.compile(
        r"\b(?:blk|block)[ ]*\d{1,4}[a-z]?[ ]+(?:[a-z]+[ ]+){1,4}?"
        r"(?:st|street|ave|avenue|rd|road|dr|drive|lor|lorong|central|cres|crescent|close|link|way)\b"
        r"(?:[ ]+\d{1,3})?(?:[ ,]*\#\d{1,3}-\d{1,5})?(?:[ ,]*(?:singapore|s)[ ]*\(?\d{6}\)?)?"
    ),
    # 义顺81街第871座05-123
    re.compile(
        r"(?:(?<=住在)|(?<=地址)|(?<=地址：)|(?<=地址:)|(?<=[，。：:\s])|^)"
        r"[\u4e00-\u9fff]{2,6}?\d{0,3}(?:街|路|道|巷|弄)\d{0,3}(?:第?\d{1,4}[A-Z]?[座号號])?(?:\#?\d{1,3}-\d{1,5})?",
        re.MULTILINE,
    ),
    # A unit number with nothing else recognised around it
    re.compile(_UNIT),
)


def find_addresses(text: str) -> Iterator[tuple[int, int]]:
    for pattern in _PATTERNS:
        for match in pattern.finditer(text):
            start, end = match.span()
            while end > start and text[end - 1] in " ,\n\t":
                end -= 1
            yield start, end
