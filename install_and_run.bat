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
rem Install the universal CPU build first so pip does not pull a multi-gigabyte CUDA stack.
python -m pip install torch --index-url https://download.pytorch.org/whl/cpu
if errorlevel 1 (
  echo PyTorch CPU installation failed. See the error above.
  pause
  exit /b 1
)
python -m pip install -c requirements-tested.txt -e ".[ocr]"
if errorlevel 1 (
  echo Installation failed. See the error above.
  pause
  exit /b 1
)

start "" manga-localization-studio
