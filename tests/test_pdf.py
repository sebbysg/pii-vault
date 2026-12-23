from pathlib import Path

from pypdf import PdfReader

from pii_vault.documents.pdf_io import load_pdf
from pii_vault.engine import export_file, restore_file, scan_file

from conftest import TEST_PASSPHRASE


def test_pdf_scans_metadata_and_annotations(samples_dir: Path):
    source = samples_dir / "synthetic_letter.pdf"
    bundle = load_pdf(source)
    combined = bundle.combined_text()
    locations = {chunk.location.split(":")[0] for chunk in bundle.chunks}
    assert "Tan Wei Ming" in combined
    assert "S1234567D" in combined
    assert "metadata" in locations
    assert "annotation" in locations
    assert "form" in locations
    assert "wei.ming.tan@example.com" in combined
    assert "attachment:notes.txt" in {chunk.location for chunk in bundle.chunks}
    assert any("scan.bin" in warning for warning in bundle.warnings)


def test_pdf_export_and_restore(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_letter.pdf"
    session = scan_file(source)
    output = workdir / "letter.pseudonymised.pdf"
    mapping_path = workdir / "letter.pii-map.json"
    export_file(source, output, mapping_path, session, TEST_PASSPHRASE)

    exported = load_pdf(output).combined_text()
    assert "Tan Wei Ming" not in exported
    assert "S1234567D" not in exported
    assert "wei.ming.tan@example.com" not in exported
    assert "+65 9123 4567" not in exported

    reader = PdfReader(str(output))
    assert reader.pages
    fields = reader.get_fields() or {}
    email_field = fields.get("applicant_email") or {}
    field_value = str(email_field.get("/V") or "")
    assert "wei.ming.tan@example.com" not in field_value
    assert "[[EMAIL_" in field_value

    restored = workdir / "letter.restored.pdf"
    restore_file(output, restored, mapping_path, TEST_PASSPHRASE)
    restored_text = load_pdf(restored).combined_text()
    assert "Tan Wei Ming" in restored_text
    assert "S1234567D" in restored_text
    assert "wei.ming.tan@example.com" in restored_text
