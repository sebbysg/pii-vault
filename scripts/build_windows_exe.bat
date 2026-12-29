@echo off
setlocal
cd /d "%~dp0\.."
if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
)
call ".venv\Scripts\activate.bat"
python -m pip install -e ".[gui]" pyinstaller
pyinstaller --noconfirm scripts\pii_vault_gui.spec
echo.
echo Built dist\PIIVault.exe
echo Unsigned binaries may trigger Windows SmartScreen. That warning is expected until the file is signed.
