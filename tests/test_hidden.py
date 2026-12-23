from pathlib import Path
from zipfile import ZipFile

from pypdf import PdfReader

from pii_vault.engine import export_file, restore_file, scan_file
from pii_vault.mapping import load_mapping

from conftest import TEST_PASSPHRASE


def _zip_text(path: Path) -> str:
    parts = []
    with ZipFile(path) as archive:
        for name in archive.namelist():
            if name.endswith(".xml") or name.endswith(".rels"):
                parts.append(archive.read(name).decode("utf-8", errors="replace"))
    return "\n".join(parts)


def test_docx_hidden_identities_are_reviewed_replaced_and_restored(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_letter.docx"
    session = scan_file(source)
    values = {item.value for item in session.detections}
    locations = {location for item in session.detections for location in item.locations}
    assert "Alex Example" in values
    assert "AE" in values
    assert "alex.example@example.com" in values
    assert "identity" in locations

    output = workdir / "letter.pseudonymised.docx"
    mapping_path = workdir / "letter.pii-map.json"
    mapping = export_file(source, output, mapping_path, session, TEST_PASSPHRASE)
    exported_xml = _zip_text(output)
    assert "Alex Example" not in exported_xml
    assert "alex.example@example.com" not in exported_xml
    assert "Tan Wei Ming" not in exported_xml
    with ZipFile(output) as archive:
        assert "word/embeddings/oleObject1.bin" not in archive.namelist()
    assert any(part.name.endswith("oleObject1.bin") for part in mapping.removed_parts)
    assert any("oleObject1.bin" in warning for warning in session.warnings)

    restored = workdir / "letter.restored.docx"
    restore_file(output, restored, mapping_path, TEST_PASSPHRASE)
    restored_xml = _zip_text(restored)
    assert "Alex Example" in restored_xml
    assert "alex.example@example.com" in restored_xml
    assert "Tan Wei Ming" in restored_xml
    with ZipFile(restored) as archive:
        assert archive.read("word/embeddings/oleObject1.bin") == b"OLE synthetic payload for Casey Example"


def test_pdf_attachments_are_processed_or_removed_and_restored(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_letter.pdf"
    session = scan_file(source)
    output = workdir / "letter.pseudonymised.pdf"
    mapping_path = workdir / "letter.pii-map.json"
    mapping = export_file(source, output, mapping_path, session, TEST_PASSPHRASE)

    reader = PdfReader(str(output))
    names = list(reader.attachments.keys()) if reader.attachments else []
    assert "scan.bin" not in names
    assert "notes.txt" in names
    notes = reader.attachments["notes.txt"]
    if isinstance(notes, list):
        notes = notes[0]
    notes_text = notes.decode("utf-8") if isinstance(notes, (bytes, bytearray)) else str(notes)
    assert "Tan Wei Ming" not in notes_text
    assert "wei.ming.tan@example.com" not in notes_text
    assert any(part.name == "scan.bin" for part in mapping.removed_parts)
    assert any("scan.bin" in warning for warning in session.warnings)

    restored = workdir / "letter.restored.pdf"
    restore_file(output, restored, mapping_path, TEST_PASSPHRASE)
    restored_reader = PdfReader(str(restored))
    restored_names = list(restored_reader.attachments.keys())
    assert "scan.bin" in restored_names
    assert "notes.txt" in restored_names
    restored_notes = restored_reader.attachments["notes.txt"]
    if isinstance(restored_notes, list):
        restored_notes = restored_notes[0]
    restored_text = (
        restored_notes.decode("utf-8") if isinstance(restored_notes, (bytes, bytearray)) else str(restored_notes)
    )
    assert "Tan Wei Ming" in restored_text
    restored_bin = restored_reader.attachments["scan.bin"]
    if isinstance(restored_bin, list):
        restored_bin = restored_bin[0]
    assert b"Casey Example" in (restored_bin if isinstance(restored_bin, (bytes, bytearray)) else str(restored_bin).encode())
    loaded = load_mapping(mapping_path, TEST_PASSPHRASE)
    assert loaded.removed_parts
