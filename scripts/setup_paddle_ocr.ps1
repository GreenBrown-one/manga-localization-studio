param(
    [string]$RuntimeDir = ''
)

$ErrorActionPreference = 'Stop'
$repoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '..')).Path
if (-not $RuntimeDir) {
    $RuntimeDir = Join-Path (Split-Path -Parent $repoRoot) 'local-paddleocr-runtime'
}
$runtimePath = [System.IO.Path]::GetFullPath($RuntimeDir)
$basePython = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $basePython -PathType Leaf)) {
    throw "Install the main project into .venv before setting up optional PaddleOCR: $basePython"
}
& $basePython -c 'import sys; assert sys.version_info[:2] == (3, 11), "PaddleOCR setup requires Python 3.11"'
if ($LASTEXITCODE -ne 0) { throw 'Python 3.11 is required for this pinned OCR probe.' }

$probePython = Join-Path $runtimePath '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $probePython -PathType Leaf)) {
    & $basePython -m venv (Join-Path $runtimePath '.venv')
    if ($LASTEXITCODE -ne 0) { throw 'Could not create the isolated PaddleOCR environment.' }
}
& $probePython -m pip install --quiet --no-cache-dir --disable-pip-version-check --no-input `
    'paddlepaddle==2.6.2' 'paddleocr==2.10.0'
if ($LASTEXITCODE -ne 0) { throw 'Could not install pinned PaddleOCR dependencies.' }
& $probePython -m pip check
if ($LASTEXITCODE -ne 0) { throw 'The PaddleOCR environment has dependency conflicts.' }
Write-Output "PaddleOCR environment ready: $probePython"
Write-Output "Run scripts/paddle_ocr_review.py with this Python. Model files download from Paddle's official host on first use."
