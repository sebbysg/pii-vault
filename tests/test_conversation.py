"""Pasted text: cleaned for an AI assistant, then restored, without files.

All names, numbers, and addresses are made up.
"""

from __future__ import annotations

import pytest

from pii_vault.conversation import Conversation
from pii_vault.engine import ExportBlocked, link_names
from pii_vault.mapping import build_mapping


def clean(chat: Conversation, text: str, leave: tuple = (), add: tuple = ()) -> str:
    session = chat.scan(text)
    for value, kind in add:
        chat.add_missed(session, text, value, kind)
    for item in session.detections:
        item.accepted = item.value not in leave
    shown = chat.placeholders(session, text)
    cleaned = chat.clean(text, session)
    for item in session.accepted_items():
        if item.count:
            assert shown[item.type, item.value] in cleaned
    return cleaned


def test_text_goes_out_clean_and_comes_back():
    chat = Conversation()
    text = "Hi Tan Wei Ming,\nCall me at 9123 4567.\n"
    cleaned = clean(chat, text)
    assert cleaned == "Hi [[PERSON_1]],\nCall me at [[PHONE_1]].\n"
    restored, notes = chat.restore(cleaned)
    assert restored == text and notes == []


def test_an_edited_answer_is_restored_with_notes():
    chat = Conversation()
    clean(chat, "Hi Tan Wei Ming,\nCall me at 9123 4567.\n")
    restored, notes = chat.restore("Dear [PERSON_1], and [[PERSON_9]].")
    assert restored == "Dear Tan Wei Ming, and [[PERSON_9]]."
    text = " ".join(notes)
    assert "1 placeholder" in text and "PERSON_9" in text and "1 of 2" in text
    assert "mapping file" not in text


def test_a_second_text_never_reuses_a_number():
    chat = Conversation()
    assert "[[PERSON_1]]" in clean(chat, "Name: Tan Wei Ming\n")
    assert clean(chat, "Name: Bernice Goh\n") == "Name: [[PERSON_2]]\n"
    assert clean(chat, "Name: Tan Wei Ming\n") == "Name: [[PERSON_1]]\n"
    restored, notes = chat.restore("[[PERSON_1]] met [[PERSON_2]].")
    assert restored == "Tan Wei Ming met Bernice Goh."
    assert notes == []


def test_a_full_name_after_a_short_one_keeps_its_number():
    chat = Conversation()
    assert "[[PERSON_1]]" in clean(chat, "Hi Vikram,\nthanks.\n")
    assert clean(chat, "Name: Vikram Desai\n") == "Name: [[PERSON_1_2]]\n"
    assert clean(chat, "Name: VIKRAM DESAI\n") == "Name: [[PERSON_1_3]]\n"
    assert chat.restore("[[PERSON_1]], [[PERSON_1_2]]")[0] == "Vikram, Vikram Desai"


def test_placeholders_stay_unique_as_names_are_added():
    known: list = []
    for name in ("Vikram", "Vikram Desai", "Vikram Nair", "VIKRAM", "Desai", "Nair", "Vikram Desai Kumar"):
        values = [(entry.type, entry.original) for entry in known] + [("PERSON", name)]
        before = [(entry.original, entry.placeholder) for entry in known]
        known = build_mapping([("PERSON", name)], same_as=link_names(values), known=known).entries
        assert [(entry.original, entry.placeholder) for entry in known][: len(before)] == before
    placeholders = [entry.placeholder for entry in known]
    assert len(placeholders) == 7 == len(set(placeholders))


def test_an_item_added_by_hand_is_remembered():
    chat = Conversation()
    assert clean(chat, "Bluebird starts.", add=(("Bluebird", "CUSTOM"),)) == "[[CUSTOM_1]] starts."
    assert clean(chat, "When does Bluebird end?") == "When does [[CUSTOM_1]] end?"


def test_an_item_left_in_stays_even_when_an_earlier_text_replaced_it():
    chat = Conversation()
    clean(chat, "Name: Tan Wei Ming\n")
    assert clean(chat, "Name: Tan Wei Ming\n", leave=("Tan Wei Ming",)) == "Name: Tan Wei Ming\n"


def test_a_placeholder_quoted_in_an_earlier_text_is_not_reused():
    chat = Conversation()
    clean(chat, "The old note says [[EMAIL_1]].\n")
    assert clean(chat, "Write to wm@example.com\n") == "Write to [[EMAIL_2]]\n"


def test_a_name_that_survives_stops_the_text():
    chat = Conversation()
    text = "Name: Tan Wei Ming\nFile: TanWeiMing.pdf\n"
    session = chat.scan(text)
    with pytest.raises(ExportBlocked) as stopped:
        chat.clean(text, session)
    assert "1 accepted value" in stopped.value.reasons[0]
    assert "Tan" not in stopped.value.reasons[0]
    assert not chat.has_entries
    assert "[[PERSON_1]]" in chat.clean(text, session, confirmed=True)


def test_nothing_is_written_to_disk(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("tempfile.tempdir", str(tmp_path))
    chat = Conversation()
    chat.restore(clean(chat, "Name: Tan Wei Ming\n"))
    assert list(tmp_path.iterdir()) == []
