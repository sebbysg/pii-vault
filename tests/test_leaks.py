from __future__ import annotations

import zipfile
from pathlib import Path

from docx import Document
from fpdf import FPDF
from pypdf import PdfReader, PdfWriter

from pii_vault.engine import export_file, restore_file, scan_file
from pii_vault.leakcheck import residual_accepted_count, residual_warning
from pii_vault.maskmode import is_permanently_masked

from conftest import TEST_PASSPHRASE

PLANTED = {
    "name": "Tan Wei Ming",
    "email": "wei.ming.tan@example.com",
    "nric": "S1234567D",
    "phone": "+65 9123 4567",
    "reviewer": "Alex Example",
}


def _assert_no_planted(path: Path, values: list[str]) -> None:
    raw = path.read_bytes()
    haystacks = [
        raw.decode("utf-8", errors="ignore"),
        raw.decode("latin-1", errors="ignore"),
    ]
    if path.suffix == ".docx":
        with zipfile.ZipFile(path) as archive:
            for name in archive.namelist():
                haystacks.append(archive.read(name).decode("utf-8", errors="ignore"))
    if path.suffix == ".pdf":
        reader = PdfReader(str(path))
        if reader.attachments:
            for name in reader.attachments:
                payload = reader.attachments[name]
                if isinstance(payload, list):
                    payload = payload[0]
                if isinstance(payload, str):
                    payload = payload.encode()
                haystacks.append(bytes(payload).decode("utf-8", errors="ignore"))
    for value in values:
        assert all(value not in hay for hay in haystacks), f"planted value still present in {path.name}"


def _export(source: Path, workdir: Path, mode: str) -> Path:
    session = scan_file(source)
    suffix = source.suffix
    output = workdir / f"{source.stem}.{mode}{suffix}"
    mapping = None if mode == "permanent-mask" else workdir / f"{source.stem}.pii-map.json"
    export_file(
        source,
        output,
        mapping,
        session,
        None if mode == "permanent-mask" else TEST_PASSPHRASE,
        mode=mode,
    )
    return output


def _write_txt(path: Path) -> None:
    path.write_text(
        "Name: Tan Wei Ming\n"
        "Email: wei.ming.tan@example.com\n"
        "NRIC: S1234567D\n"
        "Phone: +65 9123 4567\n",
        encoding="utf-8",
    )


def _write_docx(path: Path) -> None:
    document = Document()
    document.core_properties.author = "Tan Wei Ming"
    document.core_properties.title = "wei.ming.tan@example.com"
    document.add_paragraph("Tan Wei Ming S1234567D wei.ming.tan@example.com +65 9123 4567")
    paragraph = document.paragraphs[0]
    document.add_comment(
        runs=paragraph.runs,
        text="Reviewer note for wei.ming.tan@example.com",
        author="Alex Example",
        initials="AE",
    )
    document.save(path)
    tmp = path.with_suffix(".tmp.docx")
    with zipfile.ZipFile(path, "r") as reader, zipfile.ZipFile(tmp, "w") as writer:
        for info in reader.infolist():
            writer.writestr(info, reader.read(info.filename))
        writer.writestr(
            "word/people.xml",
            """<?xml version="1.0" encoding="UTF-8"?>
<w15:people xmlns:w15="http://schemas.microsoft.com/office/word/2012/wordml">
  <w15:person w15:author="Alex Example">
    <w15:presenceInfo w15:providerId="None" w15:userId="alex.example@example.com"/>
  </w15:person>
</w15:people>
""",
        )
        writer.writestr(
            "word/embeddings/notes.txt",
            b"Attachment email wei.ming.tan@example.com for Tan Wei Ming",
        )
    tmp.replace(path)


def _write_pdf(path: Path) -> None:
    raw = path.with_suffix(".raw.pdf")
    pdf = FPDF()
    pdf.add_page()
    pdf.set_font("Helvetica", size=12)
    for line in [
        "Tan Wei Ming",
        "wei.ming.tan@example.com",
        "S1234567D",
        "+65 9123 4567",
    ]:
        pdf.cell(0, 8, line, new_x="LMARGIN", new_y="NEXT")
    pdf.output(str(raw))
    reader = PdfReader(str(raw))
    writer = PdfWriter()
    writer.append(reader)
    writer.add_metadata({"/Author": "Tan Wei Ming", "/Title": "wei.ming.tan@example.com"})
    writer.add_attachment(
        "notes.txt",
        b"Attachment email wei.ming.tan@example.com for Tan Wei Ming",
    )
    with path.open("wb") as handle:
        writer.write(handle)
    raw.unlink(missing_ok=True)


def test_leak_txt_both_modes(workdir: Path):
    source = workdir / "planted.txt"
    _write_txt(source)
    values = [PLANTED["name"], PLANTED["email"], PLANTED["nric"], PLANTED["phone"]]
    for mode in ("pseudonymise", "permanent-mask"):
        output = _export(source, workdir, mode)
        _assert_no_planted(output, values)
        text = output.read_text(encoding="utf-8")
        marker = "[[MASK_PERSON_1]]" if mode == "permanent-mask" else "[[PERSON_1]]"
        assert marker in text


def test_leak_docx_hidden_places_both_modes(workdir: Path):
    source = workdir / "planted.docx"
    _write_docx(source)
    values = [
        PLANTED["name"],
        PLANTED["email"],
        PLANTED["nric"],
        PLANTED["phone"],
        PLANTED["reviewer"],
        "alex.example@example.com",
    ]
    for mode in ("pseudonymise", "permanent-mask"):
        output = _export(source, workdir, mode)
        _assert_no_planted(output, values)


def test_leak_pdf_metadata_and_attachment_both_modes(workdir: Path):
    source = workdir / "planted.pdf"
    _write_pdf(source)
    values = [PLANTED["name"], PLANTED["email"], PLANTED["nric"], PLANTED["phone"]]
    for mode in ("pseudonymise", "permanent-mask"):
        output = _export(source, workdir, mode)
        _assert_no_planted(output, values)


def test_permanent_mask_writes_no_mapping_and_restore_refuses(workdir: Path):
    source = workdir / "planted.txt"
    _write_txt(source)
    session = scan_file(source)
    output = workdir / "planted.masked.txt"
    mapping = workdir / "planted.pii-map.json"
    result = export_file(source, output, mapping, session, None, mode="permanent-mask")
    assert result is None
    assert not mapping.exists()
    assert is_permanently_masked(output)
    restored = workdir / "planted.restored.txt"
    try:
        restore_file(output, restored, None, None)
        raised = False
    except ValueError as exc:
        raised = True
        assert "cannot be undone" in str(exc)
    assert raised
    assert not restored.exists()


def test_residual_warning_omits_original_values(workdir: Path):
    path = workdir / "still-leaky.txt"
    path.write_text("Tan Wei Ming remains here.\n", encoding="utf-8")
    warning = residual_warning(path, ["Tan Wei Ming", "wei.ming.tan@example.com"])
    assert warning.startswith("After export, 1 accepted value(s) are still present")
    assert "Tan Wei Ming" not in warning
    assert "wei.ming.tan@example.com" not in warning
    assert residual_accepted_count(path, ["Tan Wei Ming"]) == 1
