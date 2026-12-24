"""PyInstaller entry point for the native desktop GUI."""

from pii_vault.gui import run_gui

if __name__ == "__main__":
    raise SystemExit(run_gui())
