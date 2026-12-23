from pathlib import Path

from pii_vault.engine import add_missed_item, export_file, scan_file

from conftest import TEST_PASSPHRASE


def test_review_can_reject_and_add_items(samples_dir: Path, workdir: Path):
    source = workdir / "review.txt"
    source.write_text(
        "Tan Wei Ming works with Project Nightingale. Email wei.ming.tan@example.com.\n",
        encoding="utf-8",
    )
    session = scan_file(source)
    email = next(item for item in session.detections if item.value == "wei.ming.tan@example.com")
    email.accepted = False
    add_missed_item(session, "Project Nightingale", "CUSTOM")

    output = workdir / "review.pseudonymised.txt"
    mapping_path = workdir / "review.pii-map.json"
    export_file(source, output, mapping_path, session, TEST_PASSPHRASE)
    exported = output.read_text(encoding="utf-8")

    assert "wei.ming.tan@example.com" in exported
    assert "Project Nightingale" not in exported
    assert "Tan Wei Ming" not in exported
    assert "[[CUSTOM_1]]" in exported
