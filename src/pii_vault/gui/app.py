"""Launch the native PII Vault desktop window."""

from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from pii_vault.gui.style import APP_STYLESHEET
from pii_vault.gui.window import MainWindow


def run_gui(argv: list[str] | None = None) -> int:
    app = QApplication.instance() or QApplication(argv if argv is not None else sys.argv)
    app.setApplicationName("PII Vault")
    app.setOrganizationName("PII Vault")
    app.setStyleSheet(APP_STYLESHEET)
    window = MainWindow()
    window.show()
    return app.exec()
