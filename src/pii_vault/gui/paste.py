"""Paste text tab: clean text for an AI assistant and restore its answer."""

from __future__ import annotations

from PySide6.QtCore import QObject, QThread, Signal, Slot
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QComboBox,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

from pii_vault.conversation import Conversation
from pii_vault.engine import ExportBlocked
from pii_vault.gui.review_table import PII_TYPES, ReviewTable
from pii_vault.review import ReviewSession


class TextScanWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, conversation: Conversation, text: str) -> None:
        super().__init__()
        self.conversation = conversation
        self.text = text

    @Slot()
    def run(self) -> None:
        try:
            self.finished.emit(self.conversation.scan(self.text))
        except Exception as exc:  # noqa: BLE001 - GUI surface
            self.failed.emit(str(exc))


def _button(text: str, name: str, slot, secondary: bool = False) -> QPushButton:
    button = QPushButton(text)
    button.setObjectName("secondaryButton" if secondary else name)
    button.setAccessibleName(text)
    button.clicked.connect(slot)
    return button


def _text_box(name: str, read_only: bool = False) -> QPlainTextEdit:
    box = QPlainTextEdit()
    box.setObjectName(name)
    box.setReadOnly(read_only)
    box.setTabChangesFocus(True)
    box.setMinimumHeight(130)
    return box


def _label(text: str, buddy: QWidget | None = None) -> QLabel:
    label = QLabel(text)
    label.setWordWrap(True)
    if buddy is not None:
        label.setBuddy(buddy)
        buddy.setAccessibleName(text)
    return label


def _status(name: str) -> QLabel:
    label = QLabel("")
    label.setObjectName(name)
    label.setWordWrap(True)
    return label


class PasteTab(QWidget):
    """Nothing here is saved. The placeholders live as long as the window."""

    busyChanged = Signal(bool)

    def __init__(self, confirm_blocked, confirm_forget=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._confirm_blocked = confirm_blocked
        self._confirm_forget = confirm_forget
        self.conversation = Conversation()
        self.session: ReviewSession | None = None
        self.scanned_text = ""
        self.busy = False
        self._thread: QThread | None = None
        self._worker: TextScanWorker | None = None

        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)
        layout.addWidget(self._build_source())
        layout.addWidget(self._build_review())
        layout.addWidget(self._build_cleaned())
        layout.addWidget(self._build_restore())
        layout.addStretch(1)
        scroll.setWidget(inner)
        outer.addWidget(scroll)
        self.source_edit.textChanged.connect(self._on_source_changed)
        self.table.acceptedChanged.connect(self._clear_cleaned)
        self._refresh_enabled()

    def _build_source(self) -> QGroupBox:
        card = QGroupBox("1. Paste your text")
        layout = QVBoxLayout(card)
        self.source_edit = _text_box("pasteSource")
        self.scan_button = _button("Scan pasted text", "pasteScanButton", self.start_scan)
        self.new_button = _button("Start a new conversation", "", self.start_new, secondary=True)
        self.scan_status = _status("scanStatus")
        row = QHBoxLayout()
        row.addWidget(self.scan_button)
        row.addWidget(self.new_button)
        row.addStretch(1)
        layout.addWidget(
            _label(
                "Nothing is saved to a file. A person keeps the same placeholder in every text of one "
                "conversation. Closing PII Vault or starting a new conversation forgets the originals."
            )
        )
        layout.addWidget(_label("Text to clean", self.source_edit))
        layout.addWidget(self.source_edit)
        layout.addLayout(row)
        layout.addWidget(self.scan_status)
        return card

    def _build_review(self) -> QGroupBox:
        card = QGroupBox("2. Review detections")
        layout = QVBoxLayout(card)
        self.table = ReviewTable(self._placeholders)
        self.table.setObjectName("pasteReviewTable")
        self.table.setAccessibleName("Detections in the pasted text")
        self.select_all_button = _button(
            "Select all", "", lambda: self.table.set_all_accepted(True), secondary=True
        )
        self.deselect_all_button = _button(
            "Deselect all", "", lambda: self.table.set_all_accepted(False), secondary=True
        )
        self.missed_edit = QLineEdit()
        self.missed_edit.setObjectName("pasteMissedValue")
        self.missed_edit.setPlaceholderText("Exact text to replace")
        self.missed_type = QComboBox()
        self.missed_type.addItems(PII_TYPES)
        self.missed_type.setAccessibleName("Type of the missed item")
        self.missed_button = _button("Add missed item", "", self.add_missed, secondary=True)
        self.missed_edit.returnPressed.connect(self.add_missed)
        self.clean_button = _button("Clean text", "pasteCleanButton", self.clean_text)
        self.review_status = _status("scanStatus")
        select_row = QHBoxLayout()
        select_row.addWidget(self.select_all_button)
        select_row.addWidget(self.deselect_all_button)
        select_row.addStretch(1)
        missed_row = QHBoxLayout()
        missed_row.addWidget(_label("Add a missed item", self.missed_edit))
        missed_row.addWidget(self.missed_edit, 1)
        missed_row.addWidget(self.missed_type)
        missed_row.addWidget(self.missed_button)
        layout.addLayout(select_row)
        layout.addWidget(self.table)
        layout.addLayout(missed_row)
        layout.addWidget(self.clean_button)
        layout.addWidget(self.review_status)
        return card

    def _build_cleaned(self) -> QGroupBox:
        card = QGroupBox("3. Copy the cleaned text to your AI assistant")
        layout = QVBoxLayout(card)
        self.cleaned_edit = _text_box("pasteCleaned", read_only=True)
        self.copy_cleaned_button = _button("Copy cleaned text", "pasteCopyCleaned", self.copy_cleaned)
        self.cleaned_status = _status("scanStatus")
        layout.addWidget(_label("Cleaned text. Read it before you share it", self.cleaned_edit))
        layout.addWidget(self.cleaned_edit)
        layout.addWidget(self.copy_cleaned_button)
        layout.addWidget(self.cleaned_status)
        return card

    def _build_restore(self) -> QGroupBox:
        card = QGroupBox("4. Restore the answer")
        layout = QVBoxLayout(card)
        self.answer_edit = _text_box("pasteAnswer")
        self.restore_button = _button("Restore answer", "pasteRestoreButton", self.restore_answer)
        self.restored_edit = _text_box("pasteRestored", read_only=True)
        self.copy_restored_button = _button(
            "Copy restored answer", "", self.copy_restored, secondary=True
        )
        self.restore_status = _status("scanStatus")
        self.answer_edit.textChanged.connect(self._clear_restored)
        layout.addWidget(_label("Answer from your AI assistant", self.answer_edit))
        layout.addWidget(self.answer_edit)
        layout.addWidget(self.restore_button)
        layout.addWidget(
            _label("Restored answer. It has personal data, so do not send it to an AI assistant", self.restored_edit)
        )
        layout.addWidget(self.restored_edit)
        layout.addWidget(self.copy_restored_button)
        layout.addWidget(self.restore_status)
        return card

    def _placeholders(self) -> dict[tuple[str, str], str]:
        if self.session is None:
            return {}
        return self.conversation.placeholders(self.session, self.scanned_text)

    def _refresh_enabled(self) -> None:
        reviewing = self.session is not None and not self.busy
        for widget in (
            self.table,
            self.select_all_button,
            self.deselect_all_button,
            self.missed_edit,
            self.missed_type,
            self.missed_button,
            self.clean_button,
        ):
            widget.setEnabled(reviewing)
        self.source_edit.setReadOnly(self.busy)
        self.scan_button.setEnabled(not self.busy)
        self.new_button.setEnabled(not self.busy)
        self.copy_cleaned_button.setEnabled(bool(self.cleaned_edit.toPlainText()))
        self.restore_button.setEnabled(self.conversation.has_entries and not self.busy)
        self.copy_restored_button.setEnabled(bool(self.restored_edit.toPlainText()))

    def _on_source_changed(self) -> None:
        # A review of the old text says nothing about the new one.
        if self.session is not None:
            self.session = None
            self.table.show_session(None)
            self.scan_status.setText("The text has changed. Scan it again.")
        self._clear_cleaned()

    def _clear_cleaned(self) -> None:
        self.cleaned_edit.clear()
        self.cleaned_status.clear()
        self.review_status.clear()
        self._refresh_enabled()

    def _clear_restored(self) -> None:
        self.restored_edit.clear()
        self.restore_status.clear()
        self._refresh_enabled()

    def start_scan(self) -> None:
        if self.busy:
            return
        text = self.source_edit.toPlainText()
        if not text.strip():
            self.scan_status.setText("Paste some text first.")
            return
        self.session = None
        self.table.show_session(None)
        self._clear_cleaned()
        self.scanned_text = text
        self.scan_status.setText("Scanning on this machine…")
        self._set_busy(True)
        thread = QThread(self)
        worker = TextScanWorker(self.conversation, text)
        worker.moveToThread(thread)
        thread.started.connect(worker.run)
        worker.finished.connect(self._on_scanned)
        worker.failed.connect(self._on_scan_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._on_thread_finished)
        self._thread, self._worker = thread, worker
        thread.start()

    def _on_scanned(self, session: ReviewSession) -> None:
        self.session = session
        self.table.show_session(session)
        count = len(session.detections)
        self.scan_status.setText(f"Found {count} item(s). Check the list, then clean the text.")

    def _on_scan_failed(self, message: str) -> None:
        self.scan_status.setText(f"Scan failed. {message}")

    def _on_thread_finished(self) -> None:
        self._thread = self._worker = None
        self._set_busy(False)

    def _set_busy(self, busy: bool) -> None:
        self.busy = busy
        self._refresh_enabled()
        self.busyChanged.emit(busy)

    def add_missed(self) -> None:
        if self.session is None:
            return
        value = self.missed_edit.text().strip()
        if not value:
            self.review_status.setText("Enter the exact text to replace.")
            return
        count = self.conversation.add_missed(
            self.session, self.scanned_text, value, self.missed_type.currentText()
        )
        self.missed_edit.clear()
        self.table.show_session(self.session)
        self._clear_cleaned()
        self.review_status.setText(
            f"Added. It appears {count} time(s) in the text."
            if count
            else "Added, but the text does not contain it. Check the spelling."
        )

    def clean_text(self) -> None:
        if self.session is None:
            return
        self.table.sync_accepted()
        try:
            cleaned = self.conversation.clean(self.scanned_text, self.session)
        except ExportBlocked as stopped:
            if not self._confirm_blocked(stopped.reasons):
                self._clear_cleaned()
                self.review_status.setText("Stopped. " + " ".join(stopped.reasons))
                return
            cleaned = self.conversation.clean(self.scanned_text, self.session, confirmed=True)
        self.cleaned_edit.setPlainText(cleaned)
        self.table.refresh_placeholders()
        self.review_status.setText("Cleaned. Read the text below before you share it.")
        self.cleaned_status.clear()
        self._refresh_enabled()

    def copy_cleaned(self) -> None:
        QGuiApplication.clipboard().setText(self.cleaned_edit.toPlainText())
        self.cleaned_status.setText("Copied. Paste it into your AI assistant, then bring back the answer.")

    def restore_answer(self) -> None:
        answer = self.answer_edit.toPlainText()
        if not answer.strip():
            self.restore_status.setText("Paste the answer first.")
            return
        restored, notes = self.conversation.restore(answer)
        self.restored_edit.setPlainText(restored)
        self.restore_status.setText("\n".join(["Restored.", *notes]))
        self._refresh_enabled()

    def copy_restored(self) -> None:
        QGuiApplication.clipboard().setText(self.restored_edit.toPlainText())
        self.restore_status.setText("Copied. The clipboard now holds personal data.")

    def confirm_forget(self) -> bool:
        """True when nothing would be lost, or when a person agrees to it."""
        if not self.conversation.has_entries:
            return True
        if self._confirm_forget is not None:
            return bool(self._confirm_forget())
        answer = QMessageBox.question(
            self,
            "Forget this conversation?",
            "PII Vault will forget the originals of this conversation. "
            "Answers that still have placeholders cannot be restored afterwards. Continue?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        return answer == QMessageBox.StandardButton.Yes

    def start_new(self) -> None:
        if self.busy or not self.confirm_forget():
            return
        self.conversation = Conversation()
        self.session = None
        self.scanned_text = ""
        self.table.show_session(None)
        self.source_edit.clear()
        self.answer_edit.clear()
        self._clear_cleaned()
        self._clear_restored()
        self.scan_status.setText("Started a new conversation.")
        self.source_edit.setFocus()
