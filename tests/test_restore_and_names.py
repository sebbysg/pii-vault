"""Restore after an AI has edited placeholders, and names found from context.

All names, numbers, and addresses are made up.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from pii_vault.addresses import find_addresses
from pii_vault.detect import detect, surnames
from pii_vault.documents.base import load_document
from pii_vault.engine import add_missed_item, export_file, link_names, restore_file, scan_file
from pii_vault.mapping import build_mapping, load_mapping
from pii_vault.names import short_forms

from conftest import TEST_PASSPHRASE
from helpers import make_docx, make_pdf, run


def people(text: str) -> set[str]:
    return {span.value for span in detect(text) if span.type == "PERSON"}


def exported(tmp_path: Path, text: str, add: tuple = ()) -> tuple[Path, Path]:
    source, output = tmp_path / "note.txt", tmp_path / "out.txt"
    source.write_text(text, encoding="utf-8")
    session = scan_file(source)
    for value, kind in add:
        add_missed_item(session, value, kind)
    mapping = tmp_path / "note.pii-map.json"
    export_file(source, output, mapping, session, TEST_PASSPHRASE)
    return output, mapping


def restored(tmp_path: Path, edited: str, mapping: Path):
    answer, back = tmp_path / "answer.txt", tmp_path / "back.txt"
    answer.write_text(edited, encoding="utf-8")
    result = restore_file(answer, back, mapping, TEST_PASSPHRASE)
    return back.read_text(encoding="utf-8"), result


@pytest.mark.parametrize(
    "written",
    [
        "[[PERSON_1]]",
        "[PERSON_1]",
        "PERSON_1",
        "[[Person_1]]",
        "[[person_1]]",
        "[[ PERSON_1 ]]",
        "[[PERSON 1]]",
        r"\[\[PERSON\_1\]\]",
        "【PERSON_1】",
        "{{PERSON_1}}",
        "<PERSON_1>",
    ],
)
def test_restore_copes_with_an_edited_placeholder(tmp_path, written):
    _, mapping = exported(tmp_path, "Name: Tan Wei Ming\n")
    text, _ = restored(tmp_path, f"Please reply to {written} today.\n", mapping)
    assert text == "Please reply to Tan Wei Ming today.\n"


@pytest.mark.parametrize("written", ["Person 1", "PERSON_12", "person_1", "I1", "MYPERSON_1"])
def test_restore_leaves_ordinary_words_alone(tmp_path, written):
    _, mapping = exported(tmp_path, "Name: Tan Wei Ming\n")
    text, _ = restored(tmp_path, f"See {written} today.\n", mapping)
    assert text == f"See {written} today.\n"


def test_restore_keeps_the_brackets_of_a_link(tmp_path):
    _, mapping = exported(tmp_path, "Name: Tan Wei Ming\n")
    text, _ = restored(tmp_path, "[PERSON_1](https://example.com)\n", mapping)
    assert text == "[Tan Wei Ming](https://example.com)\n"


def test_restore_says_which_placeholders_are_unknown_or_missing(tmp_path):
    _, mapping = exported(tmp_path, "Name: Tan Wei Ming\nEmail: wm@example.com\n")
    text, result = restored(tmp_path, "[[PERSON_1]] and [[PERSON_7]]\n", mapping)
    assert text == "Tan Wei Ming and [[PERSON_7]]\n"
    notes = " ".join(result.restore_warnings)
    assert "PERSON_7" in notes
    assert "1 of 2 placeholders do not appear" in notes


def test_restore_copes_with_edited_placeholders_in_word(tmp_path):
    source = make_docx(tmp_path / "note.docx", f"<w:p>{run('Name: Tan Wei Ming')}</w:p>")
    mapping = tmp_path / "note.pii-map.json"
    export_file(source, tmp_path / "out.docx", mapping, scan_file(source), TEST_PASSPHRASE)
    answer = make_docx(tmp_path / "answer.docx", f"<w:p>{run('[PERSON')}{run('_1]')}{run(' agreed.')}</w:p>")
    restore_file(answer, tmp_path / "back.docx", mapping, TEST_PASSPHRASE)
    assert "Tan Wei Ming agreed." in load_document(tmp_path / "back.docx").combined_text()


def test_restore_copes_with_edited_placeholders_in_pdf(tmp_path):
    _, mapping = exported(tmp_path, "Name: Tan Wei Ming\n")
    answer = make_pdf(tmp_path / "answer.pdf", ["Reply to [PERSON_1] today."])
    restore_file(answer, tmp_path / "back.pdf", mapping, TEST_PASSPHRASE)
    text = load_document(tmp_path / "back.pdf").combined_text()
    assert "Tan Wei Ming" in text and "PERSON_1" not in text


def test_a_custom_type_is_restored_too(tmp_path):
    output, mapping = exported(tmp_path, "Project Bluebird starts.\n", add=(("Bluebird", "PROJECT"),))
    assert "[[PROJECT_1]]" in output.read_text(encoding="utf-8")
    text, _ = restored(tmp_path, "Plan for [PROJECT_1].\n", mapping)
    assert text == "Plan for Bluebird.\n"


def test_a_placeholder_already_in_the_source_is_not_used_again(tmp_path):
    source = "Earlier draft said [[PERSON_1]].\nName: Tan Wei Ming\n"
    output, mapping = exported(tmp_path, source)
    assert "Name: [[PERSON_2]]" in output.read_text(encoding="utf-8")
    text, _ = restored(tmp_path, output.read_text(encoding="utf-8"), mapping)
    assert text == source


def test_a_short_name_shares_the_number_of_the_full_name(tmp_path):
    source = "Present: Vikram Desai\nLater, Vikram left. Vikram's laptop stayed.\n"
    output, mapping = exported(tmp_path, source)
    text = output.read_text(encoding="utf-8")
    assert "Vikram" not in text and "PERSON_2" not in text
    entries = {entry.original: entry.placeholder for entry in load_mapping(mapping, TEST_PASSPHRASE).entries}
    assert entries["Vikram"] != entries["Vikram Desai"]
    assert restored(tmp_path, text, mapping)[0] == source


def test_a_short_name_shared_by_two_people_is_not_linked():
    values = [("PERSON", "Vikram Desai"), ("PERSON", "Vikram Nair"), ("PERSON", "Vikram")]
    assert "Vikram" not in link_names(values)
    placeholders = {e.original: e.placeholder for e in build_mapping(values, same_as=link_names(values)).entries}
    assert placeholders["Vikram"] == "[[PERSON_3]]"


def test_a_common_surname_is_not_linked_by_itself():
    assert "Tan" not in short_forms("Tan Wei Ming", surnames())
    assert "Wei Ming" in short_forms("Tan Wei Ming", surnames())


@pytest.mark.parametrize(
    ("text", "name"),
    [
        ("Hi Nadiah,\nThe form is ready.", "Nadiah"),
        ("See you soon.\n\nRegards,\nShu Fen\n", "Shu Fen"),
        ("He came with his wife Bernice Goh.", "Bernice Goh"),
        ("Absent: Oluwaseun Adebayo\n", "Oluwaseun Adebayo"),
        ("The report by S. Thiagarajan is late.", "S. Thiagarajan"),
        ("[09:14] jun jie: running late\n", "jun jie"),
        ("Please ask Desmond about it.", "Desmond"),
        ("My name is Nguyễn Thị Hồng.", "Nguyễn Thị Hồng"),
        ("Zephyrine Quillfeather is away this week.", "Zephyrine Quillfeather"),
    ],
)
def test_a_name_is_found_from_the_words_around_it(text, name):
    assert name in people(text)


@pytest.mark.parametrize(
    "text",
    [
        "The Annual General Meeting is on Monday.",
        "Dear Sir,\nPlease find the invoice attached.",
        "Regards,\nHuman Resources\n",
        "Tan Tock Seng Hospital was busy.",
        "Ask Finance about the Purchase Order.",
    ],
)
def test_ordinary_words_are_not_names(text):
    assert people(text) == set()


@pytest.mark.parametrize(
    "address",
    [
        "Blk 888 Yishun Street 81 #88-888 Singapore 768888",
        "88 Anson Road, #88-88 Example Plaza, Singapore 078888",
        "Block 888A Ang Mo Kio Ave 10 #88-888 S(568888)",
        "88 Jalan Bukit Merah Singapore 158888",
        "blk 888 toa payoh lor 8 #88-888",
    ],
)
def test_a_whole_address_is_found(address):
    text = f"Deliver to {address}.\nThank you."
    assert address in {text[start:end] for start, end in find_addresses(text)}
