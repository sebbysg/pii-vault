from pathlib import Path

from pii_vault.cli import main
from pii_vault.engine import export_file, restore_file, scan_file

from conftest import TEST_PASSPHRASE


def test_cli_permanent_mask_and_restore_refusal(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    output = workdir / "note.masked.txt"
    mapping = workdir / "note.pii-map.json"
    assert main(["export", str(source), "--yes", "--permanent", "-o", str(output)]) == 0
    assert output.exists()
    assert not mapping.exists()
    exported = output.read_text(encoding="utf-8")
    assert "S1234567D" not in exported
    assert "[[MASK_NRIC_1]]" in exported
    restored = workdir / "note.restored.txt"
    assert main(["restore", str(output), "-o", str(restored)]) == 1
    assert not restored.exists()


def test_permanent_mask_keeps_consistent_markers(workdir: Path):
    source = workdir / "repeat.txt"
    source.write_text("Tan Wei Ming met Tan Wei Ming.\n", encoding="utf-8")
    session = scan_file(source)
    if not any(item.value == "Tan Wei Ming" for item in session.detections):
        from pii_vault.engine import add_missed_item

        add_missed_item(session, "Tan Wei Ming", "PERSON")
    output = workdir / "repeat.masked.txt"
    export_file(source, output, None, session, None, mode="permanent-mask")
    text = output.read_text(encoding="utf-8")
    assert "Tan Wei Ming" not in text
    assert text.count("[[MASK_PERSON_1]]") == 2


def test_old_mapping_cannot_restore_permanent_mask(workdir: Path):
    source = workdir / "repeat.txt"
    source.write_text("Tan Wei Ming met Tan Wei Ming.\n", encoding="utf-8")
    session = scan_file(source)
    reversible = workdir / "repeat.pseudonymised.txt"
    mapping = workdir / "repeat.pii-map.json"
    export_file(source, reversible, mapping, session, TEST_PASSPHRASE)
    masked = workdir / "repeat.masked.txt"
    export_file(source, masked, None, scan_file(source), None, mode="permanent-mask")
    restored = workdir / "repeat.restored.txt"
    try:
        restore_file(masked, restored, mapping, TEST_PASSPHRASE)
        raised = False
    except ValueError as exc:
        raised = True
        assert "cannot be undone" in str(exc)
    assert raised
    assert not restored.exists()
