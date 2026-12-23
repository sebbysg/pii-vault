from pathlib import Path
from zipfile import ZipFile

from pii_vault.documents.docx_io import load_docx
from pii_vault.engine import export_file, restore_file, scan_file

from conftest import TEST_PASSPHRASE


def _docx_text(path: Path) -> str:
    return load_docx(path).combined_text()


def test_docx_scans_hidden_locations(samples_dir: Path):
    source = samples_dir / "synthetic_letter.docx"
    bundle = load_docx(source)
    locations = {chunk.location for chunk in bundle.chunks}
    assert "header" in locations
    assert "footer" in locations
    assert "comment" in locations
    assert "metadata" in locations
    combined = bundle.combined_text()
    assert "Tan Wei Ming" in combined
    assert "+65 9123 4567" in combined
    assert "9876 5432" in combined


def test_docx_export_and_restore(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_letter.docx"
    session = scan_file(source)
    output = workdir / "letter.pseudonymised.docx"
    mapping_path = workdir / "letter.pii-map.json"
    export_file(source, output, mapping_path, session, TEST_PASSPHRASE)

    exported = _docx_text(output)
    assert "Tan Wei Ming" not in exported
    assert "S1234567D" not in exported
    assert "wei.ming.tan@example.com" not in exported
    assert "+65 9123 4567" not in exported
    assert "9876 5432" not in exported

    # Structure remains a valid docx zip with document.xml
    with ZipFile(output) as archive:
        assert "word/document.xml" in archive.namelist()

    restored = workdir / "letter.restored.docx"
    restore_file(output, restored, mapping_path, TEST_PASSPHRASE)
    restored_text = _docx_text(restored)
    assert "Tan Wei Ming" in restored_text
    assert "S1234567D" in restored_text
    assert "wei.ming.tan@example.com" in restored_text
    assert "+65 9123 4567" in restored_text
    assert "9876 5432" in restored_text
