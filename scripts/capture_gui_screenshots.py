"""Render desktop GUI screenshots with synthetic documents only."""

from __future__ import annotations

import os
import sys
import time
from pathlib import Path

from PySide6.QtWidgets import QApplication

from pii_vault.gui.style import APP_STYLESHEET
from pii_vault.gui.window import MainWindow, PermanentMaskDialog

ROOT = Path(__file__).resolve().parents[1]
SAMPLES = ROOT / "samples"
DEFAULT_OUT = Path("/opt/cursor/artifacts")


def wait_idle(window: MainWindow, app: QApplication, timeout: float = 20.0) -> None:
    deadline = time.time() + timeout
    while window.busy and time.time() < deadline:
        app.processEvents()
        time.sleep(0.01)
    app.processEvents()
    if window.busy:
        raise RuntimeError("GUI operation did not finish in time")


def save_grab(widget, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pixmap = widget.grab()
    if pixmap.isNull() or not pixmap.save(str(path)):
        raise RuntimeError(f"Could not save screenshot {path}")


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT_OUT
    app = QApplication.instance() or QApplication([])
    app.setStyleSheet(APP_STYLESHEET)

    window = MainWindow()
    window.resize(1120, 860)
    window.show()
    app.processEvents()

    source = SAMPLES / "synthetic_note.txt"
    window.set_source_path(source)
    window.start_scan()
    wait_idle(window, app)
    window.scan_scroll.verticalScrollBar().setValue(0)
    app.processEvents()
    save_grab(window, out_dir / "gui_scan_review_detections.png")

    window.permanent_check.setChecked(True)
    window.scan_scroll.ensureWidgetVisible(window.export_card)
    app.processEvents()
    save_grab(window, out_dir / "gui_export_permanent_mask.png")

    dialog = PermanentMaskDialog(window)
    dialog.show()
    app.processEvents()
    save_grab(dialog, out_dir / "gui_permanent_mask_warning.png")
    dialog.close()

    window.permanent_check.setChecked(False)
    window.tabs.setCurrentIndex(1)
    window.restore_doc_edit.setText(str(source.with_name("synthetic_note.pseudonymised.txt")))
    window.restore_map_edit.setText(str(source.with_name("synthetic_note.pii-map.json")))
    window.restore_out_edit.setText(str(source.with_name("synthetic_note.restored.txt")))
    app.processEvents()
    save_grab(window, out_dir / "gui_restore_tab.png")
    window.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
