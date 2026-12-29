"""Main PII Vault desktop window: scan, review, export, and restore."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QMimeData, QObject, Qt, QThread, Signal
from PySide6.QtGui import QDragEnterEvent, QDropEvent
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMainWindow,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from pii_vault.engine import add_missed_item, refresh_manual_counts
from pii_vault.gui.paths import (
    default_map_path,
    default_output_path,
    default_restore_path,
    is_supported_document,
)
from pii_vault.gui.workers import ExportWorker, RestoreWorker, ScanWorker
from pii_vault.mapping import build_mapping
from pii_vault.maskmode import is_permanently_masked
from pii_vault.review import ReviewSession

DOCUMENT_FILTER = "Documents (*.docx *.pdf *.txt);;All files (*)"
MAPPING_FILTER = "Mapping files (*.json);;All files (*)"
PII_TYPES = ["CUSTOM", "PERSON", "EMAIL", "PHONE", "NRIC", "ADDRESS", "POSTAL", "DOB", "ACCOUNT"]
COL_ACCEPT = 0
COL_TYPE = 1
COL_VALUE = 2
COL_PLACEHOLDER = 3
COL_LOCATION = 4


def _first_dropped_path(mime: QMimeData) -> Path | None:
    if not mime.hasUrls():
        return None
    for url in mime.urls():
        if url.isLocalFile():
            path = Path(url.toLocalFile())
            if path.is_file():
                return path
    return None


class PermanentMaskDialog(QDialog):
    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("permanentMaskDialog")
        self.setWindowTitle("Permanent mask cannot be undone")
        self.setModal(True)
        layout = QVBoxLayout(self)
        title = QLabel("Permanent-mask mode cannot be undone.")
        title.setWordWrap(True)
        title.setStyleSheet("font-weight: 700; font-size: 15px;")
        body = QLabel(
            "Accepted values will be replaced with [[MASK_…]] markers. "
            "No mapping file will be written, and the originals cannot be restored. Continue?"
        )
        body.setWordWrap(True)
        row = QHBoxLayout()
        row.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setObjectName("secondaryButton")
        cancel.setDefault(True)
        cancel.clicked.connect(self.reject)
        confirm = QPushButton("Yes, permanently mask")
        confirm.setObjectName("warnButton")
        confirm.clicked.connect(self.accept)
        row.addWidget(cancel)
        row.addWidget(confirm)
        layout.addWidget(title)
        layout.addWidget(body)
        layout.addLayout(row)
        self.resize(480, 180)


class ExportBlockedDialog(QDialog):
    """Ask a person to decide when personal data may remain in the export."""

    def __init__(self, reasons: list[str], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("exportBlockedDialog")
        self.setWindowTitle("Export stopped: personal data may remain")
        self.setModal(True)
        layout = QVBoxLayout(self)
        title = QLabel("Export stopped. No file was written, because personal data may remain.")
        title.setWordWrap(True)
        title.setStyleSheet("font-weight: 700; font-size: 15px;")
        self.reasons = QPlainTextEdit("\n".join(f"{n}. {text}" for n, text in enumerate(reasons, 1)))
        self.reasons.setObjectName("blockedReasons")
        self.reasons.setAccessibleName("What to check before exporting")
        self.reasons.setReadOnly(True)
        self.reasons.setTabChangesFocus(True)
        body = QLabel("Check the document for these points. Export only if you are satisfied.")
        body.setWordWrap(True)
        row = QHBoxLayout()
        row.addStretch(1)
        self.back_button = QPushButton("Go back")
        self.back_button.setObjectName("secondaryButton")
        self.back_button.setDefault(True)
        self.back_button.clicked.connect(self.reject)
        self.export_button = QPushButton("Export anyway")
        self.export_button.setObjectName("warnButton")
        self.export_button.setAutoDefault(False)
        self.export_button.clicked.connect(self.accept)
        row.addWidget(self.back_button)
        row.addWidget(self.export_button)
        layout.addWidget(title)
        layout.addWidget(self.reasons)
        layout.addWidget(body)
        layout.addLayout(row)
        self.resize(560, 300)


class DropArea(QFrame):
    fileDropped = Signal(str)

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("dropArea")
        self.setAcceptDrops(True)
        self.setProperty("dragActive", False)
        layout = QVBoxLayout(self)
        self.hint = QLabel("Drop a .docx, .pdf, or .txt file here, or choose a file from disk.")
        self.hint.setObjectName("dropHint")
        self.hint.setWordWrap(True)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.path_label = QLabel("No file selected.")
        self.path_label.setObjectName("sourcePathLabel")
        self.path_label.setWordWrap(True)
        self.path_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.path_label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        layout.addWidget(self.hint)
        layout.addWidget(self.path_label)

    def set_path(self, path: Path | None) -> None:
        if path is None:
            self.path_label.setText("No file selected.")
        else:
            self.path_label.setText(str(path))

    def dragEnterEvent(self, event: QDragEnterEvent) -> None:  # noqa: N802
        path = _first_dropped_path(event.mimeData())
        if path is not None and is_supported_document(path):
            event.acceptProposedAction()
            self.setProperty("dragActive", True)
            self.style().unpolish(self)
            self.style().polish(self)
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:  # noqa: N802
        self.setProperty("dragActive", False)
        self.style().unpolish(self)
        self.style().polish(self)
        super().dragLeaveEvent(event)

    def dropEvent(self, event: QDropEvent) -> None:  # noqa: N802
        self.setProperty("dragActive", False)
        self.style().unpolish(self)
        self.style().polish(self)
        path = _first_dropped_path(event.mimeData())
        if path is None or not is_supported_document(path):
            event.ignore()
            return
        event.acceptProposedAction()
        self.fileDropped.emit(str(path))


class MainWindow(QMainWindow):
    def __init__(self, confirm_permanent=None, confirm_blocked=None) -> None:
        super().__init__()
        self.setWindowTitle("PII Vault")
        self.resize(1120, 820)
        self.setMinimumSize(920, 680)
        self._confirm_permanent = confirm_permanent
        self._confirm_blocked = confirm_blocked
        self._pending_export: tuple | None = None
        self._blocked_reasons: list[str] | None = None
        self.busy = False
        self.source_path: Path | None = None
        self.session: ReviewSession | None = None
        self._thread: QThread | None = None
        self._worker: QObject | None = None

        root = QWidget()
        root.setObjectName("centralRoot")
        self.setCentralWidget(root)
        layout = QVBoxLayout(root)
        layout.setContentsMargins(20, 16, 20, 16)
        layout.setSpacing(12)

        title = QLabel("PII Vault")
        title.setObjectName("appTitle")
        subtitle = QLabel(
            "Pseudonymise personal data on this computer before you share a document "
            "or give it to an AI assistant. Restore reversible exports from a local mapping file."
        )
        subtitle.setObjectName("appSubtitle")
        subtitle.setWordWrap(True)
        layout.addWidget(title)
        layout.addWidget(subtitle)
        layout.addWidget(self._build_status_banner())

        self.progress = QProgressBar()
        self.progress.setObjectName("busyProgress")
        self.progress.setRange(0, 0)
        self.progress.setVisible(False)
        self.progress.setTextVisible(False)
        layout.addWidget(self.progress)

        self.tabs = QTabWidget()
        self.tabs.setObjectName("mainTabs")
        self.tabs.addTab(self._build_scan_tab(), "Scan & Review")
        self.tabs.addTab(self._build_restore_tab(), "Restore")
        layout.addWidget(self.tabs, 1)

    def _build_status_banner(self) -> QFrame:
        banner = QFrame()
        banner.setObjectName("statusBanner")
        row = QHBoxLayout(banner)
        row.setContentsMargins(12, 10, 12, 10)
        badge = QLabel("LOCAL · OFFLINE")
        badge.setObjectName("statusBadge")
        text = QLabel(
            "Processing stays on this computer. No network calls, no AI, rule-based detection. "
            "Review every detection before you share the exported document."
        )
        text.setObjectName("statusBannerText")
        text.setWordWrap(True)
        row.addWidget(badge, 0, Qt.AlignmentFlag.AlignTop)
        row.addWidget(text, 1)
        return banner

    def _build_scan_tab(self) -> QWidget:
        page = QWidget()
        outer = QVBoxLayout(page)
        outer.setContentsMargins(0, 0, 0, 0)
        scroll = QScrollArea()
        scroll.setObjectName("scanScroll")
        scroll.setWidgetResizable(True)
        self.scan_scroll = scroll
        inner = QWidget()
        layout = QVBoxLayout(inner)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(12)

        file_card = QGroupBox("1. Choose a document")
        file_layout = QVBoxLayout(file_card)
        note = QLabel(
            "Supports .docx, .pdf, and .txt. The original file is read from its path on disk. "
            "Detection is incomplete. Check the review list and the exported file before sharing."
        )
        note.setWordWrap(True)
        note.setProperty("class", "muted")
        self.drop_area = DropArea()
        self.drop_area.fileDropped.connect(self._on_file_dropped)
        buttons = QHBoxLayout()
        self.browse_button = QPushButton("Choose file…")
        self.browse_button.setObjectName("browseButton")
        self.browse_button.clicked.connect(self.choose_source_file)
        self.scan_button = QPushButton("Scan locally")
        self.scan_button.setObjectName("scanButton")
        self.scan_button.clicked.connect(self.start_scan)
        buttons.addWidget(self.browse_button)
        buttons.addWidget(self.scan_button)
        buttons.addStretch(1)
        self.scan_status = QLabel("")
        self.scan_status.setObjectName("scanStatus")
        self.scan_status.setWordWrap(True)
        file_layout.addWidget(note)
        file_layout.addWidget(self.drop_area)
        file_layout.addLayout(buttons)
        file_layout.addWidget(self.scan_status)
        layout.addWidget(file_card)

        review_card = QGroupBox("2. Review detections")
        review_layout = QVBoxLayout(review_card)
        self.scan_warnings = QPlainTextEdit()
        self.scan_warnings.setObjectName("scanWarnings")
        self.scan_warnings.setReadOnly(True)
        self.scan_warnings.setMaximumHeight(110)
        self.scan_warnings.setVisible(False)
        review_layout.addWidget(self.scan_warnings)

        select_row = QHBoxLayout()
        self.select_all_button = QPushButton("Select all")
        self.select_all_button.setObjectName("secondaryButton")
        self.select_all_button.clicked.connect(lambda: self.set_all_accepted(True))
        self.deselect_all_button = QPushButton("Deselect all")
        self.deselect_all_button.setObjectName("secondaryButton")
        self.deselect_all_button.clicked.connect(lambda: self.set_all_accepted(False))
        select_row.addWidget(self.select_all_button)
        select_row.addWidget(self.deselect_all_button)
        select_row.addStretch(1)
        review_layout.addLayout(select_row)

        self.table = QTableWidget(0, 5)
        self.table.setObjectName("reviewTable")
        self.table.setHorizontalHeaderLabels(
            ["Accept", "Type", "Original value", "Placeholder", "Location / context"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(COL_ACCEPT, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_TYPE, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_VALUE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_PLACEHOLDER, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_LOCATION, QHeaderView.ResizeMode.Stretch)
        self.table.setMinimumHeight(240)
        self.table.setWordWrap(True)
        self.table.itemChanged.connect(self._on_table_item_changed)
        review_layout.addWidget(self.table)

        add_row = QHBoxLayout()
        self.custom_value = QLineEdit()
        self.custom_value.setObjectName("customValue")
        self.custom_value.setPlaceholderText("Exact text to pseudonymise")
        self.custom_type = QComboBox()
        self.custom_type.setObjectName("customType")
        self.custom_type.addItems(PII_TYPES)
        self.add_custom_button = QPushButton("Add custom term")
        self.add_custom_button.setObjectName("secondaryButton")
        self.add_custom_button.clicked.connect(self.add_custom_term)
        add_row.addWidget(QLabel("Add a missed item"))
        add_row.addWidget(self.custom_value, 1)
        add_row.addWidget(self.custom_type)
        add_row.addWidget(self.add_custom_button)
        review_layout.addLayout(add_row)
        layout.addWidget(review_card)

        export_card = QGroupBox("3. Export")
        export_card.setObjectName("exportCard")
        self.export_card = export_card
        export_layout = QGridLayout(export_card)
        self.permanent_check = QCheckBox("Permanent mask (cannot be undone)")
        self.permanent_check.setObjectName("permanentCheck")
        self.permanent_check.toggled.connect(self._on_permanent_toggled)
        permanent_note = QLabel(
            "Permanent-mask mode replaces personal data with consistent [[MASK_…]] markers "
            "and writes no mapping file. It cannot be reversed. Reversible pseudonymisation is the default."
        )
        permanent_note.setObjectName("permanentNote")
        permanent_note.setWordWrap(True)
        permanent_note.setProperty("class", "warnbox")
        self.passphrase_edit = QLineEdit()
        self.passphrase_edit.setObjectName("exportPassphrase")
        self.passphrase_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.passphrase_edit.setPlaceholderText("Required for reversible export")
        self.confirm_edit = QLineEdit()
        self.confirm_edit.setObjectName("exportPassphraseConfirm")
        self.confirm_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.confirm_edit.setPlaceholderText("Re-enter the same passphrase")
        self.output_edit = QLineEdit()
        self.output_edit.setObjectName("exportOutputPath")
        self.map_edit = QLineEdit()
        self.map_edit.setObjectName("exportMapPath")
        output_browse = QPushButton("Browse…")
        output_browse.setObjectName("secondaryButton")
        output_browse.clicked.connect(self.choose_export_output)
        map_browse = QPushButton("Browse…")
        map_browse.setObjectName("secondaryButton")
        map_browse.clicked.connect(self.choose_export_mapping)
        self.export_button = QPushButton("Export document")
        self.export_button.setObjectName("warnButton")
        self.export_button.clicked.connect(self.start_export)
        self.export_summary = QPlainTextEdit()
        self.export_summary.setObjectName("exportSummary")
        self.export_summary.setReadOnly(True)
        self.export_summary.setMaximumHeight(120)
        self.export_summary.setVisible(False)

        export_layout.addWidget(self.permanent_check, 0, 0, 1, 3)
        export_layout.addWidget(permanent_note, 1, 0, 1, 3)
        export_layout.addWidget(QLabel("Passphrase"), 2, 0)
        export_layout.addWidget(self.passphrase_edit, 2, 1, 1, 2)
        export_layout.addWidget(QLabel("Confirm passphrase"), 3, 0)
        export_layout.addWidget(self.confirm_edit, 3, 1, 1, 2)
        export_layout.addWidget(QLabel("Output document"), 4, 0)
        export_layout.addWidget(self.output_edit, 4, 1)
        export_layout.addWidget(output_browse, 4, 2)
        export_layout.addWidget(QLabel("Mapping file"), 5, 0)
        export_layout.addWidget(self.map_edit, 5, 1)
        export_layout.addWidget(map_browse, 5, 2)
        export_layout.addWidget(self.export_button, 6, 0, 1, 3)
        export_layout.addWidget(self.export_summary, 7, 0, 1, 3)
        layout.addWidget(export_card)
        layout.addStretch(1)

        scroll.setWidget(inner)
        outer.addWidget(scroll)
        self._set_review_enabled(False)
        return page

    def _build_restore_tab(self) -> QWidget:
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(12, 12, 12, 12)
        card = QGroupBox("Restore originals")
        form = QGridLayout(card)
        note = QLabel(
            "The mapping file contains the original personal data. Keep it on this machine. "
            "A permanently masked document cannot be restored."
        )
        note.setWordWrap(True)
        self.restore_doc_edit = QLineEdit()
        self.restore_doc_edit.setObjectName("restoreDocPath")
        self.restore_map_edit = QLineEdit()
        self.restore_map_edit.setObjectName("restoreMapPath")
        self.restore_pass_edit = QLineEdit()
        self.restore_pass_edit.setObjectName("restorePassphrase")
        self.restore_pass_edit.setEchoMode(QLineEdit.EchoMode.Password)
        self.restore_out_edit = QLineEdit()
        self.restore_out_edit.setObjectName("restoreOutputPath")
        doc_browse = QPushButton("Browse…")
        doc_browse.setObjectName("secondaryButton")
        doc_browse.clicked.connect(self.choose_restore_document)
        map_browse = QPushButton("Browse…")
        map_browse.setObjectName("secondaryButton")
        map_browse.clicked.connect(self.choose_restore_mapping)
        out_browse = QPushButton("Browse…")
        out_browse.setObjectName("secondaryButton")
        out_browse.clicked.connect(self.choose_restore_output)
        self.restore_button = QPushButton("Restore locally")
        self.restore_button.setObjectName("restoreButton")
        self.restore_button.clicked.connect(self.start_restore)
        self.restore_messages = QPlainTextEdit()
        self.restore_messages.setObjectName("restoreMessages")
        self.restore_messages.setReadOnly(True)
        self.restore_messages.setMaximumHeight(120)
        self.restore_messages.setVisible(False)

        form.addWidget(note, 0, 0, 1, 3)
        form.addWidget(QLabel("Pseudonymised document"), 1, 0)
        form.addWidget(self.restore_doc_edit, 1, 1)
        form.addWidget(doc_browse, 1, 2)
        form.addWidget(QLabel("Mapping file"), 2, 0)
        form.addWidget(self.restore_map_edit, 2, 1)
        form.addWidget(map_browse, 2, 2)
        form.addWidget(QLabel("Passphrase"), 3, 0)
        form.addWidget(self.restore_pass_edit, 3, 1, 1, 2)
        form.addWidget(QLabel("Restored document"), 4, 0)
        form.addWidget(self.restore_out_edit, 4, 1)
        form.addWidget(out_browse, 4, 2)
        form.addWidget(self.restore_button, 5, 0, 1, 3)
        form.addWidget(self.restore_messages, 6, 0, 1, 3)
        layout.addWidget(card)
        layout.addStretch(1)
        return page

    def _set_review_enabled(self, enabled: bool) -> None:
        for widget in (
            self.select_all_button,
            self.deselect_all_button,
            self.table,
            self.custom_value,
            self.custom_type,
            self.add_custom_button,
            self.permanent_check,
            self.passphrase_edit,
            self.confirm_edit,
            self.output_edit,
            self.map_edit,
            self.export_button,
        ):
            widget.setEnabled(enabled and not self.busy)
        if enabled:
            self._on_permanent_toggled(self.permanent_check.isChecked())

    def _set_busy(self, busy: bool, message: str = "") -> None:
        self.busy = busy
        self.progress.setVisible(busy)
        self.browse_button.setEnabled(not busy)
        self.scan_button.setEnabled(not busy)
        self.restore_button.setEnabled(not busy)
        self._set_review_enabled(self.session is not None)
        if message:
            if self.tabs.currentIndex() == 1:
                self._show_restore_message(message, ok=False, error=False)
            else:
                self.scan_status.setText(message)

    def choose_source_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose a document", "", DOCUMENT_FILTER)
        if path:
            self.set_source_path(Path(path))

    def set_source_path(self, path: Path) -> None:
        self.source_path = Path(path)
        self.drop_area.set_path(self.source_path)
        self._refresh_default_export_paths()

    def _on_file_dropped(self, path: str) -> None:
        self.set_source_path(Path(path))
        self.start_scan()

    def start_scan(self) -> None:
        if self.busy:
            return
        if self.source_path is None:
            self.scan_status.setText("Choose a .docx, .pdf, or .txt file first.")
            return
        if not self.source_path.is_file():
            self.scan_status.setText("That file could not be found.")
            return
        if not is_supported_document(self.source_path):
            self.scan_status.setText("Use a .docx, .pdf, or .txt file.")
            return
        self.session = None
        self.table.setRowCount(0)
        self.scan_warnings.clear()
        self.scan_warnings.setVisible(False)
        self.export_summary.clear()
        self.export_summary.setVisible(False)
        self._set_review_enabled(False)
        self._set_busy(True, "Scanning on this machine…")
        worker = ScanWorker(self.source_path)
        self._start_worker(worker, worker.run, self._on_scan_finished, self._on_scan_failed)

    def _on_scan_finished(self, session: ReviewSession) -> None:
        self.session = session
        self._populate_table()
        self._show_scan_warnings(session.warnings)
        count = len(session.detections)
        self.scan_status.setText(f"Found {count} unique item(s) in {session.source_name}.")
        self._refresh_default_export_paths()
        self._set_busy(False)
        self._set_review_enabled(True)

    def _on_scan_failed(self, message: str) -> None:
        self.session = None
        self.scan_status.setText(f"Scan failed. {message}")
        self._set_busy(False)
        self._set_review_enabled(False)

    def _show_scan_warnings(self, warnings: list[str]) -> None:
        if warnings:
            self.scan_warnings.setPlainText("\n".join(warnings))
            self.scan_warnings.setVisible(True)
        else:
            self.scan_warnings.clear()
            self.scan_warnings.setVisible(False)

    def _placeholder_map(self) -> dict[tuple[str, str], str]:
        if self.session is None:
            return {}
        accepted = [(item.type, item.value) for item in self.session.accepted_items()]
        mapping = build_mapping(accepted, permanent=self.permanent_check.isChecked())
        return {(entry.type, entry.original): entry.placeholder for entry in mapping.entries}

    def _populate_table(self) -> None:
        self.table.blockSignals(True)
        self.table.setRowCount(0)
        if self.session is None:
            self.table.blockSignals(False)
            return
        placeholders = self._placeholder_map()
        for item in self.session.detections:
            row = self.table.rowCount()
            self.table.insertRow(row)
            accept = QTableWidgetItem()
            accept.setFlags(
                Qt.ItemFlag.ItemIsEnabled
                | Qt.ItemFlag.ItemIsUserCheckable
                | Qt.ItemFlag.ItemIsSelectable
            )
            accept.setCheckState(
                Qt.CheckState.Checked if item.accepted else Qt.CheckState.Unchecked
            )
            accept.setData(Qt.ItemDataRole.UserRole, item.id)
            type_item = QTableWidgetItem(item.type)
            value_item = QTableWidgetItem(item.value)
            placeholder = placeholders.get((item.type, item.value), "—") if item.accepted else "—"
            placeholder_item = QTableWidgetItem(placeholder)
            location = ", ".join(item.locations)
            context = item.contexts[0] if item.contexts else ""
            location_text = location if not context else f"{location} — {context}" if location else context
            location_item = QTableWidgetItem(location_text)
            for cell in (type_item, value_item, placeholder_item, location_item):
                cell.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table.setItem(row, COL_ACCEPT, accept)
            self.table.setItem(row, COL_TYPE, type_item)
            self.table.setItem(row, COL_VALUE, value_item)
            self.table.setItem(row, COL_PLACEHOLDER, placeholder_item)
            self.table.setItem(row, COL_LOCATION, location_item)
        self.table.blockSignals(False)

    def _refresh_placeholders(self) -> None:
        if self.session is None:
            return
        placeholders = self._placeholder_map()
        self.table.blockSignals(True)
        for row, item in enumerate(self.session.detections):
            placeholder = placeholders.get((item.type, item.value), "—") if item.accepted else "—"
            cell = self.table.item(row, COL_PLACEHOLDER)
            if cell is not None:
                cell.setText(placeholder)
        self.table.blockSignals(False)

    def _on_table_item_changed(self, cell: QTableWidgetItem) -> None:
        if self.session is None or cell.column() != COL_ACCEPT:
            return
        detection_id = cell.data(Qt.ItemDataRole.UserRole)
        accepted = cell.checkState() == Qt.CheckState.Checked
        for item in self.session.detections:
            if item.id == detection_id:
                item.accepted = accepted
                break
        self._refresh_placeholders()

    def set_all_accepted(self, accepted: bool) -> None:
        if self.session is None:
            return
        for item in self.session.detections:
            item.accepted = accepted
        self._populate_table()

    def add_custom_term(self) -> None:
        if self.session is None or self.source_path is None:
            self.scan_status.setText("Scan a document before adding a custom term.")
            return
        value = self.custom_value.text().strip()
        if not value:
            self.scan_status.setText("Enter the exact text to pseudonymise.")
            return
        try:
            add_missed_item(self.session, value, self.custom_type.currentText())
            refresh_manual_counts(self.session, self.source_path)
        except ValueError as exc:
            self.scan_status.setText(str(exc))
            return
        self.custom_value.clear()
        self._populate_table()
        self.scan_status.setText(f"Added custom term. {len(self.session.detections)} item(s) in review.")

    def _on_permanent_toggled(self, checked: bool) -> None:
        reversible = not checked
        self.passphrase_edit.setEnabled(reversible and not self.busy and self.session is not None)
        self.confirm_edit.setEnabled(reversible and not self.busy and self.session is not None)
        self.map_edit.setEnabled(reversible and not self.busy and self.session is not None)
        if checked:
            self.passphrase_edit.clear()
            self.confirm_edit.clear()
        self._refresh_default_export_paths()
        self._refresh_placeholders()

    def _refresh_default_export_paths(self) -> None:
        if self.source_path is None:
            return
        permanent = self.permanent_check.isChecked()
        current_out = self.output_edit.text().strip()
        current_map = self.map_edit.text().strip()
        defaults = {
            str(default_output_path(self.source_path, False)),
            str(default_output_path(self.source_path, True)),
            "",
        }
        if current_out in defaults:
            self.output_edit.setText(str(default_output_path(self.source_path, permanent)))
        if not current_map or current_map == str(default_map_path(self.source_path)):
            self.map_edit.setText("" if permanent else str(default_map_path(self.source_path)))
        elif permanent:
            self.map_edit.setText("")

    def choose_export_output(self) -> None:
        start = self.output_edit.text() or ""
        path, _ = QFileDialog.getSaveFileName(self, "Save pseudonymised document", start, DOCUMENT_FILTER)
        if path:
            self.output_edit.setText(path)

    def choose_export_mapping(self) -> None:
        start = self.map_edit.text() or ""
        path, _ = QFileDialog.getSaveFileName(self, "Save mapping file", start, MAPPING_FILTER)
        if path:
            self.map_edit.setText(path)

    def confirm_permanent_export(self) -> bool:
        if self._confirm_permanent is not None:
            return bool(self._confirm_permanent())
        dialog = PermanentMaskDialog(self)
        return dialog.exec() == QDialog.DialogCode.Accepted

    def start_export(self) -> None:
        if self.busy:
            return
        if self.session is None or self.source_path is None:
            self._show_export_summary("Scan and review a document before exporting.", ok=False)
            return
        self._sync_accepted_from_table()
        permanent = self.permanent_check.isChecked()
        destination_text = self.output_edit.text().strip()
        if not destination_text:
            self._show_export_summary("Choose an output path for the exported document.", ok=False)
            return
        destination = Path(destination_text)
        mapping_path = None
        passphrase = None
        if permanent:
            if not self.confirm_permanent_export():
                self._show_export_summary("Export cancelled.", ok=False)
                return
        else:
            passphrase = self.passphrase_edit.text()
            confirm = self.confirm_edit.text()
            if not passphrase.strip() or not confirm.strip():
                self._show_export_summary(
                    "Enter a passphrase and confirm it before exporting.",
                    ok=False,
                )
                return
            if passphrase != confirm:
                self._show_export_summary("Passphrases do not match.", ok=False)
                return
            mapping_text = self.map_edit.text().strip()
            if not mapping_text:
                self._show_export_summary("Choose a mapping file path.", ok=False)
                return
            mapping_path = Path(mapping_text)
        self._pending_export = (
            self.source_path,
            destination,
            mapping_path,
            self.session,
            passphrase,
            permanent,
            [],
        )
        self._run_export(confirmed=False)

    def _run_export(self, confirmed: bool) -> None:
        self._set_busy(True, "Exporting on this machine…")
        worker = ExportWorker(*self._pending_export, confirmed=confirmed)
        worker.blocked.connect(self._on_export_blocked)
        self._start_worker(worker, worker.run, self._on_export_finished, self._on_export_failed)

    def _on_export_blocked(self, reasons: list[str]) -> None:
        # The question waits until this worker's thread has ended. The window
        # stays busy, so nobody can change the review list in between.
        self._blocked_reasons = list(reasons)

    def confirm_blocked_export(self, reasons: list[str]) -> bool:
        if self._confirm_blocked is not None:
            return bool(self._confirm_blocked(reasons))
        return ExportBlockedDialog(reasons, self).exec() == QDialog.DialogCode.Accepted

    def _decide_blocked_export(self) -> None:
        reasons, self._blocked_reasons = self._blocked_reasons, None
        if self.confirm_blocked_export(reasons):
            self._run_export(confirmed=True)
            return
        self._pending_export = None
        self._show_export_summary(
            "Export stopped. No file was written, because personal data may remain:\n"
            + "\n".join(f"- {reason}" for reason in reasons),
            ok=False,
        )
        self.scan_status.setText("Export stopped.")
        self._set_busy(False)

    def _sync_accepted_from_table(self) -> None:
        if self.session is None:
            return
        by_id = {item.id: item for item in self.session.detections}
        for row in range(self.table.rowCount()):
            cell = self.table.item(row, COL_ACCEPT)
            if cell is None:
                continue
            detection_id = cell.data(Qt.ItemDataRole.UserRole)
            item = by_id.get(detection_id)
            if item is not None:
                item.accepted = cell.checkState() == Qt.CheckState.Checked

    def _on_export_finished(self, destination: Path, mapping_path: Path | None, mapping) -> None:
        self._pending_export = None
        lines = [f"Wrote {destination}"]
        if mapping is None:
            lines.append("Permanent-mask export complete. The originals cannot be restored.")
        else:
            lines.append(
                f"Wrote encrypted mapping file {mapping_path} ({len(mapping.entries)} entries). "
                "Keep this file local."
            )
        leftover = [
            warning
            for warning in (self.session.warnings if self.session else [])
            if warning.startswith("After export,")
        ]
        other = [
            warning
            for warning in (self.session.warnings if self.session else [])
            if warning not in leftover
        ]
        if leftover:
            lines.extend(leftover)
        if other:
            lines.append("Export notes:")
            lines.extend(other)
        lines.append("Check the exported document before sharing.")
        self._show_export_summary("\n".join(lines), ok=True)
        self.scan_status.setText("Export complete.")
        self._show_scan_warnings(self.session.warnings if self.session else [])
        self._set_busy(False)

    def _on_export_failed(self, message: str) -> None:
        self._pending_export = None
        self._show_export_summary(f"Export failed. {message}", ok=False)
        self._set_busy(False)

    def _show_export_summary(self, text: str, ok: bool) -> None:
        self.export_summary.setPlainText(text)
        self.export_summary.setVisible(True)
        self.export_summary.setProperty("ok", ok)
        self.export_summary.style().unpolish(self.export_summary)
        self.export_summary.style().polish(self.export_summary)

    def choose_restore_document(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Choose the pseudonymised document", "", DOCUMENT_FILTER
        )
        if path:
            self.set_restore_document(Path(path))

    def set_restore_document(self, path: Path) -> None:
        self.restore_doc_edit.setText(str(path))
        if not self.restore_out_edit.text().strip():
            self.restore_out_edit.setText(str(default_restore_path(path)))
        stem = path.stem.replace(".pseudonymised", "").replace(".masked", "")
        guessed_map = path.with_name(f"{stem}.pii-map.json")
        if guessed_map.is_file() and not self.restore_map_edit.text().strip():
            self.restore_map_edit.setText(str(guessed_map))

    def choose_restore_mapping(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Choose the mapping file", "", MAPPING_FILTER)
        if path:
            self.restore_map_edit.setText(path)

    def choose_restore_output(self) -> None:
        start = self.restore_out_edit.text() or ""
        path, _ = QFileDialog.getSaveFileName(self, "Save restored document", start, DOCUMENT_FILTER)
        if path:
            self.restore_out_edit.setText(path)

    def start_restore(self) -> None:
        if self.busy:
            return
        source_text = self.restore_doc_edit.text().strip()
        if not source_text:
            self._show_restore_message("Choose the pseudonymised document.", ok=False, error=True)
            return
        source = Path(source_text)
        mapping_text = self.restore_map_edit.text().strip()
        mapping_path = Path(mapping_text) if mapping_text else None
        if is_permanently_masked(source, mapping_path):
            from pii_vault.maskmode import MASK_MESSAGE

            self._show_restore_message(MASK_MESSAGE, ok=False, error=True)
            return
        if mapping_path is None:
            self._show_restore_message(
                "Choose both the pseudonymised document and the mapping file.",
                ok=False,
                error=True,
            )
            return
        destination_text = self.restore_out_edit.text().strip()
        destination = Path(destination_text) if destination_text else default_restore_path(source)
        self.restore_out_edit.setText(str(destination))
        passphrase = self.restore_pass_edit.text() or None
        self._set_busy(True)
        self._show_restore_message("Restoring on this machine…", ok=False, error=False)
        worker = RestoreWorker(source, destination, mapping_path, passphrase)
        self._start_worker(worker, worker.run, self._on_restore_finished, self._on_restore_failed)

    def _on_restore_finished(self, destination: Path, mapping) -> None:
        lines = []
        if mapping.plaintext_warning:
            lines.append(mapping.plaintext_warning)
        lines.append(f"Wrote {destination}")
        lines.extend(mapping.restore_warnings)
        self._show_restore_message("\n".join(lines), ok=True, error=False)
        self._set_busy(False)

    def _on_restore_failed(self, message: str) -> None:
        self._show_restore_message(message, ok=False, error=True)
        self._set_busy(False)

    def _show_restore_message(self, text: str, ok: bool, error: bool) -> None:
        self.restore_messages.setPlainText(text)
        self.restore_messages.setVisible(bool(text))
        self.restore_messages.setProperty("ok", ok)
        self.restore_messages.setProperty("error", error)
        self.restore_messages.style().unpolish(self.restore_messages)
        self.restore_messages.style().polish(self.restore_messages)

    def _start_worker(self, worker, slot, on_finished, on_failed) -> None:
        thread = QThread(self)
        worker.moveToThread(thread)
        thread.started.connect(slot)
        worker.finished.connect(on_finished)
        worker.failed.connect(on_failed)
        worker.finished.connect(thread.quit)
        worker.failed.connect(thread.quit)
        if isinstance(worker, ExportWorker):
            worker.blocked.connect(thread.quit)
        thread.finished.connect(worker.deleteLater)
        thread.finished.connect(thread.deleteLater)
        thread.finished.connect(self._clear_worker)
        self._thread = thread
        self._worker = worker
        thread.start()

    def _clear_worker(self) -> None:
        self._thread = None
        self._worker = None
        if self._blocked_reasons is not None:
            self._decide_blocked_export()
