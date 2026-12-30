from __future__ import annotations

import time
from pathlib import Path

import pytest

from conftest import TEST_PASSPHRASE
from helpers import make_docx, run

pytest.importorskip("PySide6")

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication

from pii_vault.cli import build_parser, main
from pii_vault.gui.window import (
    COL_ACCEPT,
    COL_PLACEHOLDER,
    COL_VALUE,
    ExportBlockedDialog,
    MainWindow,
)
from pii_vault.maskmode import MASK_MESSAGE


@pytest.fixture(scope="session")
def qapp():
    app = QApplication.instance() or QApplication([])
    yield app


def wait_idle(window: MainWindow, qapp: QApplication, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while window.busy and time.time() < deadline:
        qapp.processEvents()
        time.sleep(0.01)
    qapp.processEvents()
    assert not window.busy, "GUI operation did not finish in time"


def _row_for_value(window: MainWindow, value: str) -> int:
    for row in range(window.table.rowCount()):
        cell = window.table.item(row, COL_VALUE)
        if cell is not None and cell.text() == value:
            return row
    raise AssertionError(f"Did not find detection {value!r}")


def test_cli_lists_gui_command():
    parser = build_parser()
    args = parser.parse_args(["gui"])
    assert args.command == "gui"
    help_text = parser.format_help()
    for command in ("scan", "export", "restore", "serve", "gui"):
        assert command in help_text


def test_gui_module_does_not_import_server():
    import pii_vault.gui.app as app_module
    import pii_vault.gui.window as window_module

    assert "pii_vault.server" not in getattr(app_module, "__dict__", {})
    source = Path(window_module.__file__).read_text(encoding="utf-8")
    assert "http.server" not in source
    assert "webbrowser" not in source
    assert "pii_vault.server" not in source


def test_gui_scan_review_export_restore(qapp, samples_dir: Path, workdir: Path):
    window = MainWindow(confirm_permanent=lambda: True)
    window.show()
    source = samples_dir / "synthetic_note.txt"
    window.set_source_path(source)
    window.start_scan()
    wait_idle(window, qapp)

    assert window.session is not None
    assert window.table.rowCount() >= 1
    nric_row = _row_for_value(window, "S1234567D")
    placeholder = window.table.item(nric_row, COL_PLACEHOLDER).text()
    assert placeholder.startswith("[[NRIC_")
    email_row = _row_for_value(window, "wei.ming.tan@example.com")
    window.table.item(email_row, COL_ACCEPT).setCheckState(Qt.CheckState.Unchecked)

    window.custom_value.setText("Synthetic intake note")
    window.add_custom_term()
    custom_row = _row_for_value(window, "Synthetic intake note")
    assert window.table.item(custom_row, COL_ACCEPT).checkState() == Qt.CheckState.Checked

    output = workdir / "note.pseudonymised.txt"
    mapping = workdir / "note.pii-map.json"
    window.output_edit.setText(str(output))
    window.map_edit.setText(str(mapping))
    window.passphrase_edit.setText(TEST_PASSPHRASE)
    window.confirm_edit.setText("does-not-match")
    window.start_export()
    assert not output.exists()
    assert "do not match" in window.export_summary.toPlainText().lower()

    window.confirm_edit.setText(TEST_PASSPHRASE)
    window.start_export()
    wait_idle(window, qapp)
    assert output.exists()
    assert mapping.exists()
    exported = output.read_text(encoding="utf-8")
    assert "S1234567D" not in exported
    assert "wei.ming.tan@example.com" in exported
    assert "Synthetic intake note" not in exported
    summary = window.export_summary.toPlainText()
    assert str(output) in summary
    assert str(mapping) in summary
    assert "S1234567D" not in summary

    window.tabs.setCurrentIndex(1)
    restored = workdir / "note.restored.txt"
    window.set_restore_document(output)
    window.restore_map_edit.setText(str(mapping))
    window.restore_pass_edit.setText("wrong-passphrase")
    window.restore_out_edit.setText(str(restored))
    window.start_restore()
    wait_idle(window, qapp)
    assert not restored.exists()
    assert "passphrase" in window.restore_messages.toPlainText().lower()

    window.restore_pass_edit.setText(TEST_PASSPHRASE)
    window.start_restore()
    wait_idle(window, qapp)
    text = restored.read_text(encoding="utf-8")
    assert "S1234567D" in text
    assert "Synthetic intake note" in text
    window.close()


def test_gui_permanent_mask_and_restore_refusal(qapp, samples_dir: Path, workdir: Path):
    cancelled = MainWindow(confirm_permanent=lambda: False)
    source = samples_dir / "synthetic_note.txt"
    cancelled.set_source_path(source)
    cancelled.start_scan()
    wait_idle(cancelled, qapp)
    cancelled.permanent_check.setChecked(True)
    assert not cancelled.passphrase_edit.isEnabled()
    output = workdir / "note.masked.txt"
    cancelled.output_edit.setText(str(output))
    cancelled.start_export()
    assert not output.exists()
    assert "cancelled" in cancelled.export_summary.toPlainText().lower()
    cancelled.close()

    window = MainWindow(confirm_permanent=lambda: True)
    window.set_source_path(source)
    window.start_scan()
    wait_idle(window, qapp)
    window.permanent_check.setChecked(True)
    window.output_edit.setText(str(output))
    window.start_export()
    wait_idle(window, qapp)
    assert output.exists()
    assert not (workdir / "note.pii-map.json").exists()
    exported = output.read_text(encoding="utf-8")
    assert "S1234567D" not in exported
    assert "[[MASK_" in exported
    assert "Permanent-mask export complete" in window.export_summary.toPlainText()

    window.tabs.setCurrentIndex(1)
    window.set_restore_document(output)
    window.start_restore()
    assert MASK_MESSAGE in window.restore_messages.toPlainText()
    window.close()


def test_gui_shows_docx_warnings(qapp, samples_dir: Path):
    window = MainWindow()
    window.set_source_path(samples_dir / "synthetic_letter.docx")
    window.start_scan()
    wait_idle(window, qapp)
    warnings = window.scan_warnings.toPlainText()
    assert warnings
    assert "oleObject1.bin" in warnings or "Embedded" in warnings or "images" in warnings.lower()
    values = {
        window.table.item(row, COL_VALUE).text()
        for row in range(window.table.rowCount())
        if window.table.item(row, COL_VALUE) is not None
    }
    assert "Alex Example" in values
    window.close()


def test_gui_select_all_and_deselect_all(qapp, samples_dir: Path):
    window = MainWindow()
    window.set_source_path(samples_dir / "synthetic_note.txt")
    window.start_scan()
    wait_idle(window, qapp)
    window.set_all_accepted(False)
    assert all(
        window.table.item(row, COL_ACCEPT).checkState() == Qt.CheckState.Unchecked
        for row in range(window.table.rowCount())
    )
    window.set_all_accepted(True)
    assert all(
        window.table.item(row, COL_ACCEPT).checkState() == Qt.CheckState.Checked
        for row in range(window.table.rowCount())
    )
    window.close()


def test_existing_cli_scan_still_works(samples_dir: Path, workdir: Path):
    source = samples_dir / "synthetic_note.txt"
    review = workdir / "note.review.json"
    assert main(["scan", str(source), "-o", str(review)]) == 0
    assert review.exists()


def _scan_picture_document(window: MainWindow, qapp, workdir: Path) -> Path:
    source = make_docx(
        workdir / "photo.docx",
        f"<w:p>{run('Tan Wei Ming')}</w:p>",
        {"word/media/image1.png": b"not a real picture"},
    )
    window.set_source_path(source)
    window.start_scan()
    wait_idle(window, qapp)
    output = workdir / "photo.out.docx"
    window.output_edit.setText(str(output))
    window.map_edit.setText(str(workdir / "photo.map.json"))
    window.passphrase_edit.setText(TEST_PASSPHRASE)
    window.confirm_edit.setText(TEST_PASSPHRASE)
    window.start_export()
    wait_idle(window, qapp)
    return output


def test_gui_stopped_export_writes_nothing_when_declined(qapp, workdir: Path):
    asked: list[list[str]] = []
    window = MainWindow(confirm_blocked=lambda reasons: bool(asked.append(reasons)))
    output = _scan_picture_document(window, qapp, workdir)
    assert len(asked) == 1 and any("images" in reason for reason in asked[0])
    assert not output.exists()
    assert not (workdir / "photo.map.json").exists()
    assert "Export stopped" in window.export_summary.toPlainText()
    window.close()


def test_gui_stopped_export_goes_ahead_when_confirmed(qapp, workdir: Path):
    asked: list[list[str]] = []
    window = MainWindow(confirm_blocked=lambda reasons: asked.append(reasons) or True)
    output = _scan_picture_document(window, qapp, workdir)
    assert len(asked) == 1
    assert output.exists()
    assert (workdir / "photo.map.json").exists()
    assert "images" in window.export_summary.toPlainText()
    window.close()


def test_gui_stopped_export_dialog_defaults_to_going_back(qapp):
    dialog = ExportBlockedDialog(["This document contains images."])
    assert dialog.back_button.isDefault()
    assert not dialog.export_button.isDefault()
    assert "contains images" in dialog.reasons.toPlainText()
    assert dialog.reasons.accessibleName()


def _pasted(qapp, text: str, **answers) -> tuple[MainWindow, object]:
    window = MainWindow(confirm_forget=answers.pop("confirm_forget", lambda: True), **answers)
    window.show()
    window.tabs.setCurrentWidget(window.paste_tab)
    tab = window.paste_tab
    tab.source_edit.setPlainText(text)
    tab.start_scan()
    wait_idle(tab, qapp)
    return window, tab


def test_gui_pasted_text_is_cleaned_copied_and_restored(qapp):
    window, tab = _pasted(qapp, "Hi Tan Wei Ming,\nCall me at 9123 4567 about Bluebird.\n")
    assert tab.table.rowCount() == 2
    tab.missed_edit.setText("Bluebird")
    tab.add_missed()
    assert "1 time" in tab.review_status.text()
    tab.clean_button.click()
    cleaned = tab.cleaned_edit.toPlainText()
    assert cleaned == "Hi [[PERSON_1]],\nCall me at [[PHONE_1]] about [[CUSTOM_1]].\n"
    tab.copy_cleaned_button.click()
    assert QApplication.clipboard().text() == cleaned
    tab.answer_edit.setPlainText("Dear [PERSON_1], I will call [[PHONE_1]].")
    tab.restore_button.click()
    assert tab.restored_edit.toPlainText() == "Dear Tan Wei Ming, I will call 9123 4567."
    assert "1 of 3" in tab.restore_status.text()
    tab.copy_restored_button.click()
    assert "Tan Wei Ming" in QApplication.clipboard().text()
    window.close()


def test_gui_pasted_text_must_be_scanned_again_after_an_edit(qapp):
    window, tab = _pasted(qapp, "Name: Tan Wei Ming\n")
    tab.clean_button.click()
    assert tab.copy_cleaned_button.isEnabled()
    tab.source_edit.appendPlainText("Name: Bernice Goh")
    assert tab.session is None and tab.table.rowCount() == 0
    assert tab.cleaned_edit.toPlainText() == ""
    assert not tab.clean_button.isEnabled() and not tab.copy_cleaned_button.isEnabled()
    tab.start_scan()
    wait_idle(tab, qapp)
    tab.clean_button.click()
    cleaned = tab.cleaned_edit.toPlainText()
    assert "Name: [[PERSON_1]]" in cleaned and "Name: [[PERSON_2]]" in cleaned
    window.close()


def test_gui_changing_a_tick_clears_the_cleaned_text(qapp):
    window, tab = _pasted(qapp, "Name: Tan Wei Ming\n")
    tab.clean_button.click()
    assert tab.cleaned_edit.toPlainText()
    tab.table.item(0, COL_ACCEPT).setCheckState(Qt.CheckState.Unchecked)
    assert tab.cleaned_edit.toPlainText() == ""
    assert tab.table.item(0, COL_PLACEHOLDER).text() == "—"
    tab.clean_button.click()
    assert tab.cleaned_edit.toPlainText() == "Name: Tan Wei Ming\n"
    window.close()


def test_gui_pasted_text_stops_when_a_name_survives(qapp):
    asked: list = []
    window, tab = _pasted(
        qapp, "Name: Tan Wei Ming\nFile: TanWeiMing.pdf\n",
        confirm_blocked=lambda reasons: bool(asked.append(reasons)),
    )
    tab.clean_button.click()
    assert len(asked) == 1
    assert tab.cleaned_edit.toPlainText() == ""
    assert "Stopped" in tab.review_status.text()
    window.close()


def test_gui_asks_before_it_forgets_a_conversation(qapp):
    answers = [False, False, True, True]
    window, tab = _pasted(qapp, "Name: Tan Wei Ming\n", confirm_forget=lambda: answers.pop(0))
    tab.clean_button.click()
    tab.start_new()
    assert tab.conversation.has_entries and tab.source_edit.toPlainText()
    assert not window.close()
    tab.start_new()
    assert not tab.conversation.has_entries
    assert tab.source_edit.toPlainText() == "" and not tab.restore_button.isEnabled()
    # Nothing is left to forget, so closing does not ask.
    assert window.close()
    assert answers == [True]


def test_gui_paste_fields_have_names_for_a_screen_reader(qapp):
    window = MainWindow()
    tab = window.paste_tab
    for widget in (
        tab.source_edit, tab.cleaned_edit, tab.answer_edit, tab.restored_edit,
        tab.missed_edit, tab.missed_type, tab.table, window.table,
    ):
        assert widget.accessibleName()
    assert tab.source_edit.tabChangesFocus()
    window.close()
