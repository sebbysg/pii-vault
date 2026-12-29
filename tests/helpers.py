"""Builders for synthetic documents that hide text in awkward places."""

from __future__ import annotations

import re
import zipfile
import zlib
from pathlib import Path

from docx import Document
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
WORD_NAMESPACES = (
    f"{W} "
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:w14="http://schemas.microsoft.com/office/word/2010/wordml" '
    'xmlns:wp14="http://schemas.microsoft.com/office/word/2010/wordprocessingDrawing" '
    'mc:Ignorable="w14 wp14"'
)
RELS = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def run(text: str, tag: str = "t", props: str = "") -> str:
    return f'<w:r>{props}<w:{tag} xml:space="preserve">{text}</w:{tag}></w:r>'


def make_docx(path: Path, body: str, parts: dict[str, str | bytes] | None = None) -> Path:
    """Write a .docx whose document part is declared the way Word declares it."""
    base = path.with_name("base.docx")
    document = Document()
    document.core_properties.author = ""
    document.core_properties.comments = ""
    document.save(base)
    parts = dict(parts or {})
    parts["word/document.xml"] = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?>\n<w:document {WORD_NAMESPACES}>'
        f"<w:body>{body}<w:sectPr/></w:body></w:document>"
    )
    with zipfile.ZipFile(base) as reader, zipfile.ZipFile(path, "w") as writer:
        for info in reader.infolist():
            if info.filename not in parts:
                writer.writestr(info, reader.read(info.filename))
        for name, data in parts.items():
            writer.writestr(name, data)
    base.unlink()
    return path


def docx_part(path: Path, name: str = "word/document.xml") -> str:
    with zipfile.ZipFile(path) as archive:
        return archive.read(name).decode("utf-8")


def undeclared_prefixes(xml: str) -> list[str]:
    """Prefixes named in Ignorable that the same part never declares."""
    match = re.search(r'\w+:Ignorable="([^"]*)"', xml)
    assert match, "the Ignorable attribute is missing"
    return [prefix for prefix in match.group(1).split() if f"xmlns:{prefix}=" not in xml]


def make_pdf(
    path: Path,
    lines: list[str],
    *,
    comment: str = "",
    drawn_comment: str = "",
    bookmark: str = "",
    file_comment: bytes = b"",
    link: str = "",
    image: bool = False,
) -> Path:
    writer = PdfWriter()
    page = writer.add_blank_page(400, 400)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    resources = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): writer._add_object(font)})}
    )
    page[NameObject("/Resources")] = resources
    text = "BT /F1 12 Tf 20 360 Td " + " 0 -20 Td ".join(f"({line}) Tj" for line in lines) + " ET"
    content = DecodedStreamObject()
    content.set_data(text.encode("latin-1"))
    page[NameObject("/Contents")] = writer._add_object(content.flate_encode())
    annotations = ArrayObject()

    def rect(y: int) -> ArrayObject:
        return ArrayObject([NumberObject(n) for n in (20, y, 220, y + 20)])

    if comment or drawn_comment:
        note = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Annot"),
                NameObject("/Subtype"): NameObject("/FreeText"),
                NameObject("/Rect"): rect(50),
                NameObject("/Contents"): TextStringObject(comment),
                NameObject("/DA"): TextStringObject("/F1 12 Tf 0 g"),
            }
        )
        if drawn_comment:
            drawing = DecodedStreamObject()
            drawing.set_data(f"BT /F1 12 Tf 2 2 Td ({drawn_comment}) Tj ET".encode("latin-1"))
            drawing.update(
                {
                    NameObject("/Type"): NameObject("/XObject"),
                    NameObject("/Subtype"): NameObject("/Form"),
                    NameObject("/BBox"): ArrayObject([NumberObject(n) for n in (0, 0, 200, 20)]),
                    NameObject("/Resources"): resources,
                }
            )
            note[NameObject("/AP")] = DictionaryObject(
                {NameObject("/N"): writer._add_object(drawing.flate_encode())}
            )
        annotations.append(writer._add_object(note))
    if file_comment:
        embedded = DecodedStreamObject()
        embedded.set_data(file_comment)
        spec = DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Filespec"),
                NameObject("/F"): TextStringObject("notes.txt"),
                NameObject("/EF"): DictionaryObject(
                    {NameObject("/F"): writer._add_object(embedded.flate_encode())}
                ),
            }
        )
        annotations.append(
            writer._add_object(
                DictionaryObject(
                    {
                        NameObject("/Type"): NameObject("/Annot"),
                        NameObject("/Subtype"): NameObject("/FileAttachment"),
                        NameObject("/Rect"): rect(100),
                        NameObject("/FS"): writer._add_object(spec),
                    }
                )
            )
        )
    if link:
        annotations.append(
            writer._add_object(
                DictionaryObject(
                    {
                        NameObject("/Type"): NameObject("/Annot"),
                        NameObject("/Subtype"): NameObject("/Link"),
                        NameObject("/Rect"): rect(150),
                        NameObject("/A"): DictionaryObject(
                            {
                                NameObject("/S"): NameObject("/URI"),
                                NameObject("/URI"): TextStringObject(link),
                            }
                        ),
                    }
                )
            )
        )
    if annotations:
        page[NameObject("/Annots")] = annotations
    if image:
        pixel = DecodedStreamObject()
        pixel.set_data(b"\x00")
        pixel.update(
            {
                NameObject("/Type"): NameObject("/XObject"),
                NameObject("/Subtype"): NameObject("/Image"),
                NameObject("/Width"): NumberObject(1),
                NameObject("/Height"): NumberObject(1),
                NameObject("/ColorSpace"): NameObject("/DeviceGray"),
                NameObject("/BitsPerComponent"): NumberObject(8),
            }
        )
        resources[NameObject("/XObject")] = DictionaryObject(
            {NameObject("/Im1"): writer._add_object(pixel)}
        )
    if bookmark:
        writer.add_outline_item(title=bookmark, page_number=0)
    with path.open("wb") as handle:
        writer.write(handle)
    return path


def recoverable_text(path: Path) -> str:
    """Everything in a PDF that anyone could unpack without a PDF library."""
    data = path.read_bytes()
    pieces = [data.decode("latin-1")]
    for match in re.finditer(rb"stream\r?\n(.*?)\r?\n?endstream", data, re.DOTALL):
        try:
            pieces.append(zlib.decompress(match.group(1)).decode("latin-1"))
        except zlib.error:
            pass
    # PDF writers may spell a letter as a backslash and its octal number.
    plain = [re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), piece) for piece in pieces]
    return "\n".join(pieces + plain)
