@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if errorlevel 1 (
  echo Python 3.11-3.13 was not found. Install it from https://www.python.org/downloads/windows/
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  py -3 -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -m pip install --upgrade pip
python -m pip install -c requirements-tested.txt -e .
if errorlevel 1 (
  echo Installation failed. See the error above.
  pause
  exit /b 1
)

start "" manga-localization-studio
