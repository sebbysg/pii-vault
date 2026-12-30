"""The review list: tick what to replace, for documents and pasted text."""

from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QAbstractItemView, QHeaderView, QTableWidget, QTableWidgetItem, QWidget

from pii_vault.review import ReviewSession

PII_TYPES = ["CUSTOM", "PERSON", "EMAIL", "PHONE", "NRIC", "ADDRESS", "POSTAL", "DOB", "ACCOUNT"]
COL_ACCEPT = 0
COL_TYPE = 1
COL_VALUE = 2
COL_PLACEHOLDER = 3
COL_LOCATION = 4


class ReviewTable(QTableWidget):
    acceptedChanged = Signal()

    def __init__(
        self, placeholders: Callable[[], dict[tuple[str, str], str]], parent: QWidget | None = None
    ) -> None:
        super().__init__(0, 5, parent)
        self._placeholders = placeholders
        self._session: ReviewSession | None = None
        self.setHorizontalHeaderLabels(
            ["Accept", "Type", "Original value", "Placeholder", "Location / context"]
        )
        self.verticalHeader().setVisible(False)
        self.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.setAlternatingRowColors(True)
        # Tab leaves the list. The arrow keys move inside it.
        self.setTabKeyNavigation(False)
        header = self.horizontalHeader()
        header.setSectionResizeMode(COL_ACCEPT, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_TYPE, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_VALUE, QHeaderView.ResizeMode.Stretch)
        header.setSectionResizeMode(COL_PLACEHOLDER, QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(COL_LOCATION, QHeaderView.ResizeMode.Stretch)
        self.setMinimumHeight(240)
        self.setWordWrap(True)
        self.itemChanged.connect(self._on_item_changed)

    def show_session(self, session: ReviewSession | None) -> None:
        self._session = session
        self.blockSignals(True)
        self.setRowCount(0)
        if session is None:
            self.blockSignals(False)
            return
        placeholders = self._placeholders()
        for item in session.detections:
            row = self.rowCount()
            self.insertRow(row)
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
            accept.setData(Qt.ItemDataRole.AccessibleTextRole, f"Replace {item.value}")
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
            self.setItem(row, COL_ACCEPT, accept)
            self.setItem(row, COL_TYPE, type_item)
            self.setItem(row, COL_VALUE, value_item)
            self.setItem(row, COL_PLACEHOLDER, placeholder_item)
            self.setItem(row, COL_LOCATION, location_item)
        self.blockSignals(False)

    def refresh_placeholders(self) -> None:
        if self._session is None:
            return
        placeholders = self._placeholders()
        self.blockSignals(True)
        for row, item in enumerate(self._session.detections):
            placeholder = placeholders.get((item.type, item.value), "—") if item.accepted else "—"
            cell = self.item(row, COL_PLACEHOLDER)
            if cell is not None:
                cell.setText(placeholder)
        self.blockSignals(False)

    def set_all_accepted(self, accepted: bool) -> None:
        if self._session is None:
            return
        for item in self._session.detections:
            item.accepted = accepted
        self.show_session(self._session)
        self.acceptedChanged.emit()

    def sync_accepted(self) -> None:
        """Copy the ticks back to the review list."""
        if self._session is None:
            return
        by_id = {item.id: item for item in self._session.detections}
        for row in range(self.rowCount()):
            cell = self.item(row, COL_ACCEPT)
            item = by_id.get(cell.data(Qt.ItemDataRole.UserRole)) if cell is not None else None
            if item is not None:
                item.accepted = cell.checkState() == Qt.CheckState.Checked

    def _on_item_changed(self, cell: QTableWidgetItem) -> None:
        if self._session is None or cell.column() != COL_ACCEPT:
            return
        self.sync_accepted()
        self.refresh_placeholders()
        self.acceptedChanged.emit()
