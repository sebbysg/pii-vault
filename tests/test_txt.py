from pathlib import Path

from pii_vault.engine import export_file, restore_file, scan_file
from pii_vault.mapping import load_mapping

from conftest import TEST_PASSPHRASE


def test_txt_pseudonymise_and_restore(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    session = scan_file(source)
    values = {item.value for item in session.detections}
    assert "S1234567D" in values
    assert "wei.ming.tan@example.com" in values

    output = workdir / "note.pseudonymised.txt"
    mapping_path = workdir / "note.pii-map.json"
    mapping = export_file(source, output, mapping_path, session, TEST_PASSPHRASE)
    exported = output.read_text(encoding="utf-8")

    assert "S1234567D" not in exported
    assert "wei.ming.tan@example.com" not in exported
    assert "Tan Wei Ming" not in exported
    assert "[[NRIC_1]]" in exported
    assert mapping.entries
    loaded = load_mapping(mapping_path, TEST_PASSPHRASE)
    assert loaded.entries[0].original

    restored = workdir / "note.restored.txt"
    restore_file(output, restored, mapping_path, TEST_PASSPHRASE)
    restored_text = restored.read_text(encoding="utf-8")
    original = source.read_text(encoding="utf-8")
    assert "S1234567D" in restored_text
    assert "wei.ming.tan@example.com" in restored_text
    assert "Tan Wei Ming" in restored_text
    assert original.strip() == restored_text.strip()
