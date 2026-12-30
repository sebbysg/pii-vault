"""Rescan an exported document for accepted original values.

The check reads the finished file on its own terms, including PDF objects that
no page uses and every Word part, instead of trusting the code that wrote it.
"""

from __future__ import annotations

import tempfile
import zipfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator

from lxml import etree
from pypdf import PdfReader
from pypdf.generic import (
    ArrayObject,
    ByteStringObject,
    DictionaryObject,
    IndirectObject,
    StreamObject,
    TextStringObject,
)

from pii_vault.documents import load_document
from pii_vault.documents.base import SUPPORTED_SUFFIXES
from pii_vault.documents.docx_io import FORMAT_PARTS, parse_xml
from pii_vault.documents.pdf_io import content_strings
from pii_vault.matching import contains, is_distinctive, without_placeholders

RESIDUAL_WARNING = (
    "After export, {count} accepted value(s) are still present in the exported document. "
    "Check the file before sharing."
)


@dataclass
class LeakReport:
    remaining: int = 0
    unverified: list[str] = field(default_factory=list)

    def reasons(self) -> list[str]:
        found = [RESIDUAL_WARNING.format(count=self.remaining)] if self.remaining else []
        return found + self.unverified


@dataclass
class _Contents:
    """What was read from a file.

    ``words`` is text a person wrote. ``raw`` is everything else, where only a
    distinctive value counts, because a short word can appear there by chance.
    """

    words: list[str] = field(default_factory=list)
    raw: list[str] = field(default_factory=list)
    unverified: list[str] = field(default_factory=list)

    def add_bytes(self, data: bytes) -> None:
        self.raw.append(data.decode("utf-8", errors="ignore"))
        self.raw.append(data.decode("latin-1"))
        if b"\x00" in data:
            # PDF and Office can store text as two bytes a letter.
            for start in (0, 1):
                self.raw.append(data[start:].decode("utf-16-be", errors="ignore"))


def _read_docx(path: Path, contents: _Contents) -> None:
    with zipfile.ZipFile(path) as archive:
        for name in archive.namelist():
            data = archive.read(name)
            contents.words.append(name)
            if name.endswith((".xml", ".rels")):
                try:
                    root = parse_xml(data)
                except etree.XMLSyntaxError:
                    contents.unverified.append(f"The part {Path(name).name} is damaged and cannot be read.")
                    contents.add_bytes(data)
                    continue
                target = contents.raw if name.startswith(FORMAT_PARTS) else contents.words
                # Joined without gaps, so a value split across runs is still seen.
                target.append("".join(node.text or "" for node in root.iter("*")))
                target.extend(node.text for node in root.iter("*") if node.text)
                contents.raw.extend(value for node in root.iter("*") for value in node.attrib.values())
            elif Path(name).suffix.lower() in SUPPORTED_SUFFIXES:
                _read_nested(Path(name).name, data, contents)
            else:
                contents.add_bytes(data)


def _pdf_objects(reader: PdfReader) -> Iterator[object]:
    """Every object in the file, whether or not the document still uses it."""
    numbers = {(number, 0) for number in getattr(reader, "xref_objStm", {})}
    for generation, entries in reader.xref.items():
        numbers |= {(number, generation) for number in entries}
    for number, generation in sorted(numbers):
        yield reader.get_object(IndirectObject(number, generation, reader))


def _pdf_strings(item: object) -> Iterator[str]:
    if isinstance(item, ByteStringObject):
        yield item.decode("latin-1")
    elif isinstance(item, TextStringObject):
        yield str(item)
    elif isinstance(item, DictionaryObject):
        for key in item.keys():  # Bookmarks iterate over their children.
            yield from _pdf_strings(item.raw_get(key))
    elif isinstance(item, ArrayObject):
        for value in item:
            yield from _pdf_strings(value)


def _read_pdf(path: Path, contents: _Contents) -> None:
    reader = PdfReader(str(path))
    unreadable = False
    for item in _pdf_objects(reader):
        try:
            contents.words.extend(_pdf_strings(item))
            if isinstance(item, StreamObject) and item.get("/Subtype") != "/Image":
                data = item.get_data()
                contents.add_bytes(data)
                # A value can be split into pieces, with a small gap after each.
                contents.raw.append("".join(content_strings(data)))
        except Exception:
            unreadable = True
    if unreadable:
        contents.unverified.append("Part of the PDF is damaged and cannot be checked.")
    for name, payloads in (reader.attachments or {}).items():
        contents.words.append(name)
        for payload in payloads if isinstance(payloads, list) else [payloads]:
            if Path(name).suffix.lower() in SUPPORTED_SUFFIXES:
                _read_nested(name, bytes(payload), contents)


def _read_nested(name: str, data: bytes, contents: _Contents) -> None:
    with tempfile.TemporaryDirectory(prefix="pii-vault-check-") as folder:
        copy = Path(folder) / f"nested{Path(name).suffix.lower()}"
        copy.write_bytes(data)
        inner = _read(copy)
    contents.words.extend(inner.words)
    contents.raw.extend(inner.raw)
    contents.unverified.extend(f"{name}: {reason}" for reason in inner.unverified)


def _read(path: Path) -> _Contents:
    contents = _Contents()
    try:
        bundle = load_document(path)
        contents.words.extend(chunk.text for chunk in bundle.chunks if chunk.location != "initials")
        contents.unverified.extend(bundle.unverified)
        if path.suffix.lower() == ".docx":
            _read_docx(path, contents)
        elif path.suffix.lower() == ".pdf":
            _read_pdf(path, contents)
    except Exception:
        contents.unverified.append("The exported document could not be read back, so it was not checked.")
    contents.add_bytes(path.read_bytes())
    return contents


def _count_remaining(contents: _Contents, accepted_values: list[str], kept: list[str]) -> int:
    def visible(text: str) -> str:
        text = without_placeholders(text)
        for value in kept:
            text = text.replace(value, " ")
        return text

    words = [visible(text) for text in contents.words]
    raw = [visible(text) for text in contents.raw]
    values = {value.strip() for value in accepted_values if value.strip()}
    return sum(
        1
        for value in values
        if any(contains(text, value) for text in words)
        or (is_distinctive(value) and any(contains(text, value) for text in raw))
    )


def check_export(
    path: str | Path, accepted_values: list[str], kept: list[str] | None = None
) -> LeakReport:
    """Look for accepted values. ``kept`` lists what a person chose to leave in."""
    contents = _read(Path(path))
    return LeakReport(
        remaining=_count_remaining(contents, accepted_values, kept or []),
        unverified=list(dict.fromkeys(contents.unverified)),
    )


def check_text(text: str, accepted_values: list[str], kept: list[str] | None = None) -> LeakReport:
    """The same check for text that was never in a file."""
    return LeakReport(remaining=_count_remaining(_Contents(words=[text]), accepted_values, kept or []))


def residual_accepted_count(path: str | Path, accepted_values: list[str]) -> int:
    return check_export(path, accepted_values).remaining


def residual_warning(path: str | Path, accepted_values: list[str]) -> str:
    count = residual_accepted_count(path, accepted_values)
    return RESIDUAL_WARNING.format(count=count) if count else ""
