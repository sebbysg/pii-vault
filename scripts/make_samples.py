"""Create synthetic sample documents. No real personal data."""

from __future__ import annotations

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

from docx import Document
from docx.oxml.ns import qn
from fpdf import FPDF
from pypdf import PdfReader, PdfWriter
from pypdf.annotations import FreeText
from pypdf.generic import (
    ArrayObject,
    DictionaryObject,
    FloatObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"

SYNTHETIC_TXT = """Synthetic intake note
Name: Tan Wei Ming
NRIC: S1234567D
Email: wei.ming.tan@example.com
Phone: +65 9123 4567
Date of birth: 12/03/1988
Address: Blk 123 Example Street #04-56 Singapore 018956
Bank account: 123-456789-001
Please contact Siti Aisyah binti Rahman at siti.aisyah@example.com or 8765 4321.
"""


def write_txt() -> Path:
    path = SAMPLES / "synthetic_note.txt"
    path.write_text(SYNTHETIC_TXT, encoding="utf-8")
    return path


def write_docx() -> Path:
    path = SAMPLES / "synthetic_letter.docx"
    document = Document()
    document.core_properties.author = "Tan Wei Ming"
    document.core_properties.title = "Synthetic letter for wei.ming.tan@example.com"
    section = document.sections[0]
    section.header.paragraphs[0].text = "Confidential header for Tan Wei Ming"
    section.footer.paragraphs[0].text = "Footer phone +65 9123 4567"
    paragraph = document.add_paragraph("Dear hiring team,")
    body = document.add_paragraph(
        "I am Tan Wei Ming, NRIC S1234567D. Email wei.ming.tan@example.com. "
        "I live at Blk 123 Example Street #04-56 Singapore 018956."
    )
    document.add_paragraph("Date of birth: 12/03/1988. Bank account: 123-456789-001.")
    document.add_comment(
        runs=body.runs,
        text="Reviewer note: call +65 9123 4567 before Friday.",
        author="Alex Example",
        initials="AE",
    )
    # Tracked insertion with a synthetic phone number.
    tracked = document.add_paragraph("Updated mobile: ")
    insert = tracked._p.makeelement(qn("w:ins"), {qn("w:id"): "1", qn("w:author"): "Alex Example"})
    run = insert.makeelement(qn("w:r"), {})
    text = run.makeelement(qn("w:t"), {})
    text.text = "9876 5432"
    run.append(text)
    insert.append(run)
    tracked._p.append(insert)
    document.save(path)
    _add_people_and_embedding(path)
    return path


def _add_people_and_embedding(path: Path) -> None:
    people_xml = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">
  <w15:person w15:author="Alex Example">
    <w15:presenceInfo w15:providerId="None" w15:userId="alex.example@example.com"/>
  </w15:person>
</w15:people>
"""
    tmp = path.with_suffix(".tmp.docx")
    with ZipFile(path, "r") as reader, ZipFile(tmp, "w", compression=ZIP_DEFLATED) as writer:
        for info in reader.infolist():
            writer.writestr(info, reader.read(info.filename))
        writer.writestr("word/people.xml", people_xml)
        writer.writestr("word/embeddings/oleObject1.bin", b"OLE synthetic payload for Casey Example")
    tmp.replace(path)


def write_pdf() -> Path:
    raw = SAMPLES / "_synthetic_letter_raw.pdf"
    path = SAMPLES / "synthetic_letter.pdf"
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    lines = [
        "Synthetic appointment letter",
        "Name: Tan Wei Ming",
        "NRIC: S1234567D",
        "Email: wei.ming.tan@example.com",
        "Phone: +65 9123 4567",
        "Date of birth: 12/03/1988",
        "Address: Blk 123 Example Street Singapore 018956",
        "Bank account: 123-456789-001",
    ]
    for line in lines:
        pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(raw))

    reader = PdfReader(str(raw))
    writer = PdfWriter()
    writer.append(reader)
    writer.add_metadata(
        {
            "/Author": "Tan Wei Ming",
            "/Title": "Synthetic letter wei.ming.tan@example.com",
            "/Subject": "NRIC S1234567D",
        }
    )
    writer.add_annotation(
        page_number=0,
        annotation=FreeText(
            text="Call +65 9123 4567",
            rect=(50, 50, 250, 80),
        ),
    )
    page = writer.pages[0]
    field = DictionaryObject()
    field.update(
        {
            NameObject("/FT"): NameObject("/Tx"),
            NameObject("/T"): TextStringObject("applicant_email"),
            NameObject("/V"): TextStringObject("wei.ming.tan@example.com"),
            NameObject("/TU"): TextStringObject("Applicant email"),
            NameObject("/Subtype"): NameObject("/Widget"),
            NameObject("/Rect"): ArrayObject(
                [FloatObject(50), FloatObject(700), FloatObject(280), FloatObject(720)]
            ),
            NameObject("/F"): NumberObject(4),
            NameObject("/P"): page.indirect_reference,
        }
    )
    field_ref = writer._add_object(field)
    annots = page.get("/Annots")
    if annots is None:
        page[NameObject("/Annots")] = ArrayObject([field_ref])
    else:
        annots.append(field_ref)
    acro = DictionaryObject()
    acro.update(
        {
            NameObject("/Fields"): ArrayObject([field_ref]),
            NameObject("/NeedAppearances"): NameObject("/True"),
        }
    )
    writer._root_object[NameObject("/AcroForm")] = writer._add_object(acro)
    writer.add_attachment(
        "notes.txt",
        b"Attachment contact: Tan Wei Ming, wei.ming.tan@example.com, +65 9123 4567\n",
    )
    writer.add_attachment("scan.bin", b"Unprocessable synthetic attachment for Casey Example")
    with path.open("wb") as handle:
        writer.write(handle)
    raw.unlink(missing_ok=True)
    return path


def main() -> None:
    SAMPLES.mkdir(parents=True, exist_ok=True)
    write_txt()
    write_docx()
    write_pdf()
    (SAMPLES / "README.md").write_text(
        "These files contain synthetic personal data only. They are safe to commit.\n",
        encoding="utf-8",
    )


if __name__ == "__main__":
    main()
