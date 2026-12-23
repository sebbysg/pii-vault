from pathlib import Path

from pii_vault.cli import main


def test_cli_scan_export_restore(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    review = workdir / "note.review.json"
    output = workdir / "note.pseudonymised.txt"
    mapping = workdir / "note.pii-map.json"
    restored = workdir / "note.restored.txt"

    assert main(["scan", str(source), "-o", str(review)]) == 0
    assert review.exists()
    assert main(
        [
            "export",
            str(source),
            "--review",
            str(review),
            "-o",
            str(output),
            "--map",
            str(mapping),
        ]
    ) == 0
    exported = output.read_text(encoding="utf-8")
    assert "S1234567D" not in exported
    assert main(["restore", str(output), "--map", str(mapping), "-o", str(restored)]) == 0
    assert "S1234567D" in restored.read_text(encoding="utf-8")
