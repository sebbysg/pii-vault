"""Understated stylesheet matching the existing local interface palette."""

APP_STYLESHEET = """
QMainWindow, QWidget#centralRoot, QDialog#permanentMaskDialog {
    background: #f4f1ea;
    color: #1d2430;
    font-family: "Segoe UI", "Noto Sans", "DejaVu Sans", sans-serif;
    font-size: 13px;
}
QLabel#appTitle {
    font-size: 26px;
    font-weight: 700;
    color: #1d2430;
}
QLabel#appSubtitle, QLabel.muted, QLabel#scanStatus, QLabel#restoreStatus {
    color: #5c6570;
}
QFrame#statusBanner {
    background: #e7efe9;
    border: 1px solid #b7cfc0;
    border-radius: 10px;
}
QLabel#statusBadge {
    background: #1f4d3a;
    color: white;
    border-radius: 8px;
    padding: 4px 10px;
    font-weight: 700;
    font-size: 11px;
}
QLabel#statusBannerText {
    color: #1f4d3a;
}
QFrame.card, QGroupBox {
    background: #fffdf8;
    border: 1px solid #d9d1c3;
    border-radius: 12px;
}
QGroupBox {
    margin-top: 12px;
    padding: 16px 12px 12px 12px;
    font-weight: 600;
}
QGroupBox::title {
    subcontrol-origin: margin;
    left: 12px;
    padding: 0 6px;
    color: #1d2430;
}
QFrame#dropArea {
    background: #f7f4ee;
    border: 2px dashed #c9bfb0;
    border-radius: 10px;
}
QFrame#dropArea[dragActive="true"] {
    border-color: #1f4d3a;
    background: #eef5f0;
}
QLineEdit, QComboBox, QPlainTextEdit {
    background: white;
    border: 1px solid #d9d1c3;
    border-radius: 8px;
    padding: 6px 8px;
    min-height: 22px;
}
QLineEdit:disabled, QComboBox:disabled {
    background: #efeae2;
    color: #8a8175;
}
QPushButton {
    background: #1f4d3a;
    color: white;
    border: 0;
    border-radius: 8px;
    padding: 8px 14px;
    font-weight: 600;
}
QPushButton:hover { background: #27634a; }
QPushButton:disabled { background: #9aab9f; }
QPushButton#secondaryButton, QPushButton#browseButton {
    background: #3d4a5c;
}
QPushButton#secondaryButton:hover, QPushButton#browseButton:hover { background: #4b5a6e; }
QPushButton#warnButton {
    background: #c45c26;
}
QPushButton#warnButton:hover { background: #d56a32; }
QTableWidget {
    background: white;
    border: 1px solid #d9d1c3;
    border-radius: 8px;
    gridline-color: #ece4d8;
    selection-background-color: #e7efe9;
    selection-color: #1d2430;
}
QHeaderView::section {
    background: #f4f1ea;
    color: #1d2430;
    border: 0;
    border-bottom: 1px solid #d9d1c3;
    padding: 6px;
    font-weight: 600;
}
QTabWidget::pane {
    border: 1px solid #d9d1c3;
    border-radius: 10px;
    background: #f4f1ea;
    top: -1px;
}
QTabBar::tab {
    background: #ebe4d8;
    color: #1d2430;
    padding: 8px 16px;
    margin-right: 4px;
    border-top-left-radius: 8px;
    border-top-right-radius: 8px;
}
QTabBar::tab:selected {
    background: #fffdf8;
    font-weight: 600;
}
QLabel.warnbox, QPlainTextEdit#scanWarnings, QPlainTextEdit#exportSummary, QPlainTextEdit#restoreMessages {
    background: #fff4e5;
    color: #7a4b12;
    border-radius: 8px;
    padding: 8px;
}
QPlainTextEdit#exportSummary[ok="true"] {
    background: #e7efe9;
    color: #1f4d3a;
}
QPlainTextEdit#restoreMessages[ok="true"] {
    background: #e7efe9;
    color: #1f4d3a;
}
QPlainTextEdit#restoreMessages[error="true"] {
    background: #fdecea;
    color: #8a2b22;
}
QCheckBox { spacing: 8px; }
QProgressBar {
    border: 1px solid #d9d1c3;
    border-radius: 6px;
    background: white;
    text-align: center;
    max-height: 12px;
}
QProgressBar::chunk { background: #1f4d3a; border-radius: 5px; }
QScrollArea { border: 0; background: transparent; }
"""
