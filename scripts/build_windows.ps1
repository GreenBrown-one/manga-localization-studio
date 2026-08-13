$ErrorActionPreference = "Stop"

Set-Location (Split-Path -Parent $PSScriptRoot)
python -m pip install --upgrade pip
python -m pip install -c requirements-tested.txt ".[build]"
python -m PyInstaller --clean --noconfirm MangaLocalizationStudio.spec

Write-Host "Build complete: dist/MangaLocalizationStudio.exe"
