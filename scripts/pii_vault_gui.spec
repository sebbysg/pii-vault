# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller spec for a standalone Windows PII Vault desktop window.

Build from the repository root:

    pyinstaller scripts/pii_vault_gui.spec
"""

from pathlib import Path

from PyInstaller.utils.hooks import collect_data_files, collect_submodules

ROOT = Path(SPECPATH).resolve().parent
ENTRY = ROOT / "scripts" / "pii_vault_gui_entry.py"

datas = collect_data_files("pii_vault")
hiddenimports = collect_submodules("pii_vault")

a = Analysis(
    [str(ENTRY)],
    pathex=[str(ROOT / "src")],
    binaries=[],
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PIIVault",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
)
