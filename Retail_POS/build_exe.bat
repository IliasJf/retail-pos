@echo off
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe python -m venv .venv
.venv\Scripts\python.exe -m pip install --upgrade pip
.venv\Scripts\python.exe -m pip install -r requirements.txt pyinstaller
.venv\Scripts\pyinstaller --noconfirm --windowed --name RetailPOS --icon installer\retailpos.ico --collect-all cv2 --collect-all barcode main.py
echo Build output: dist\RetailPOS
set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if exist "%ISCC%" (
  "%ISCC%" /Qp installer\RetailPOS.iss
  echo Installer: dist-installer
) else (
  echo To also build the installer, install Inno Setup 6 from https://jrsoftware.org/isdl.php and run this again.
)
pause
