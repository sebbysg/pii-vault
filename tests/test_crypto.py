import json
from pathlib import Path

from pii_vault.cli import main
from pii_vault.crypto import PassphraseError
from pii_vault.engine import export_file, restore_file, scan_file
from pii_vault.mapping import load_mapping
from pii_vault.review import load_review, save_review

from conftest import TEST_PASSPHRASE


def test_new_mapping_and_review_files_are_encrypted(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    session = scan_file(source)
    review_path = workdir / "note.review.json"
    save_review(session, review_path, TEST_PASSPHRASE)
    review_raw = json.loads(review_path.read_text(encoding="utf-8"))
    assert review_raw["type"] == "pii-vault-encrypted"
    assert "S1234567D" not in review_path.read_text(encoding="utf-8")
    assert TEST_PASSPHRASE not in review_path.read_text(encoding="utf-8")

    output = workdir / "note.pseudonymised.txt"
    mapping_path = workdir / "note.pii-map.json"
    export_file(source, output, mapping_path, session, TEST_PASSPHRASE)
    mapping_text = mapping_path.read_text(encoding="utf-8")
    mapping_raw = json.loads(mapping_text)
    assert mapping_raw["type"] == "pii-vault-encrypted"
    assert mapping_raw["cipher"] == "AES-256-GCM"
    assert mapping_raw["kdf"] == "scrypt"
    assert "S1234567D" not in mapping_text
    assert TEST_PASSPHRASE not in mapping_text
    loaded = load_mapping(mapping_path, TEST_PASSPHRASE)
    assert any(entry.original == "S1234567D" for entry in loaded.entries)


def test_wrong_passphrase_fails_and_leaves_files_untouched(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    session = scan_file(source)
    output = workdir / "note.pseudonymised.txt"
    mapping_path = workdir / "note.pii-map.json"
    export_file(source, output, mapping_path, session, TEST_PASSPHRASE)
    restored = workdir / "note.restored.txt"
    try:
        restore_file(output, restored, mapping_path, "wrong-passphrase")
        raised = False
    except PassphraseError as exc:
        raised = True
        assert "Wrong passphrase" in str(exc)
    assert raised
    assert not restored.exists()
    assert "S1234567D" not in output.read_text(encoding="utf-8")


def test_plaintext_mapping_can_still_be_restored_with_warning(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    session = scan_file(source)
    output = workdir / "note.pseudonymised.txt"
    mapping_path = workdir / "legacy.pii-map.json"
    mapping = export_file(source, output, workdir / "tmp.pii-map.json", session, TEST_PASSPHRASE)
    mapping_path.write_text(json.dumps(mapping.to_dict(), indent=2), encoding="utf-8")
    loaded = load_mapping(mapping_path)
    assert loaded.plaintext_warning
    restored = workdir / "note.restored.txt"
    result = restore_file(output, restored, mapping_path)
    assert result.plaintext_warning
    assert "S1234567D" in restored.read_text(encoding="utf-8")


def test_cli_uses_env_passphrase(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    review = workdir / "note.review.json"
    output = workdir / "note.pseudonymised.txt"
    mapping = workdir / "note.pii-map.json"
    restored = workdir / "note.restored.txt"
    assert main(["scan", str(source), "-o", str(review)]) == 0
    assert "S1234567D" not in review.read_text(encoding="utf-8")
    loaded = load_review(review, TEST_PASSPHRASE)
    assert any(item.value == "S1234567D" for item in loaded.detections)
    assert main(["export", str(source), "--review", str(review), "-o", str(output), "--map", str(mapping)]) == 0
    assert main(["restore", str(output), "--map", str(mapping), "-o", str(restored)]) == 0
    assert "S1234567D" in restored.read_text(encoding="utf-8")
