"""Background workers so scan, export, and restore do not freeze the window."""

from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, Signal, Slot

from pii_vault.engine import (
    ExportBlocked,
    add_missed_item,
    export_file,
    refresh_manual_counts,
    restore_file,
    scan_file,
)
from pii_vault.mapping import MappingFile
from pii_vault.review import ReviewSession


class ScanWorker(QObject):
    finished = Signal(object)
    failed = Signal(str)

    def __init__(self, source: Path) -> None:
        super().__init__()
        self.source = source

    @Slot()
    def run(self) -> None:
        try:
            session = scan_file(self.source)
            self.finished.emit(session)
        except Exception as exc:  # noqa: BLE001 - GUI surface
            self.failed.emit(str(exc))


class ExportWorker(QObject):
    finished = Signal(object, object, object)
    failed = Signal(str)
    # Nothing was written. A person has to read the reasons first.
    blocked = Signal(object)

    def __init__(
        self,
        source: Path,
        destination: Path,
        mapping_path: Path | None,
        session: ReviewSession,
        passphrase: str | None,
        permanent: bool,
        missed: list[tuple[str, str]],
        confirmed: bool = False,
    ) -> None:
        super().__init__()
        self.source = source
        self.destination = destination
        self.mapping_path = mapping_path
        self.session = session
        self.passphrase = passphrase
        self.permanent = permanent
        self.missed = missed
        self.confirmed = confirmed

    @Slot()
    def run(self) -> None:
        try:
            for value, pii_type in self.missed:
                add_missed_item(self.session, value, pii_type)
            if self.missed:
                refresh_manual_counts(self.session, self.source)
            mapping: MappingFile | None = export_file(
                self.source,
                self.destination,
                self.mapping_path,
                self.session,
                self.passphrase,
                mode="permanent-mask" if self.permanent else "pseudonymise",
                confirmed=self.confirmed,
            )
            self.finished.emit(self.destination, self.mapping_path, mapping)
        except ExportBlocked as stopped:
            self.blocked.emit(list(stopped.reasons))
        except Exception as exc:  # noqa: BLE001 - GUI surface
            self.failed.emit(str(exc))


class RestoreWorker(QObject):
    finished = Signal(object, object)
    failed = Signal(str)

    def __init__(
        self,
        source: Path,
        destination: Path,
        mapping_path: Path | None,
        passphrase: str | None,
    ) -> None:
        super().__init__()
        self.source = source
        self.destination = destination
        self.mapping_path = mapping_path
        self.passphrase = passphrase

    @Slot()
    def run(self) -> None:
        try:
            mapping = restore_file(
                self.source,
                self.destination,
                self.mapping_path,
                self.passphrase,
            )
            self.finished.emit(self.destination, mapping)
        except Exception as exc:  # noqa: BLE001 - GUI surface
            self.failed.emit(str(exc))
