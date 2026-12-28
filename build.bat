@echo off
REM Builds dist\SCDataLink.exe (single file, no console window).
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
  python -m venv .venv || exit /b 1
)
.venv\Scripts\python.exe -m pip install --quiet --disable-pip-version-check -r requirements.txt || exit /b 1
REM PyInstaller's launcher is compiled from source on this PC (tools\build_bootloader.bat). The stock,
REM pre-built launcher is shared with lots of malware, so antivirus ML flags anything built with it.
REM Don't let pip replace it with the stock wheel: only install PyInstaller if it's missing.
.venv\Scripts\python.exe -c "import PyInstaller" 2>nul || call "%~dp0tools\build_bootloader.bat" || exit /b 1
.venv\Scripts\python.exe "%~dp0tools\check_bootloader.py" || exit /b 1
.venv\Scripts\python.exe -m unittest discover -s tests -t . || exit /b 1
.venv\Scripts\python.exe "%~dp0tools\version_info.py" || exit /b 1
.venv\Scripts\python.exe -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name SCDataLink ^
  --icon branding\sc-datalink.ico ^
  --version-file build\version_info.txt ^
  --add-data "app\static;app\static" ^
  --add-data "app\data;app\data" ^
  --add-data "app\sctelemetry;app\sctelemetry" ^
  --add-binary "vendor\PresentMon.exe;vendor" ^
  --add-data "vendor\PresentMon-LICENSE.txt;vendor" ^
  --add-data "LICENSE;." ^
  --add-data "NOTICE;." ^
  --add-data "THIRD-PARTY-NOTICES.md;." ^
  --add-data "README.md;." ^
  --add-data "docs;docs" ^
  --uac-admin ^
  --hidden-import psutil ^
  --hidden-import mss ^
  --hidden-import websocket ^
  --hidden-import grpc ^
  --hidden-import segno ^
  --hidden-import comtypes.client ^
  --hidden-import app.sctelemetry.api_pb2 ^
  --collect-all winrt ^
  run.py || exit /b 1
echo.
echo Built: %~dp0dist\SCDataLink.exe
