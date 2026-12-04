# D-TECT — start on Windows (double-click start.bat, or run this in PowerShell)
#   First run creates .venv and installs the backend requirements.
#   Add -Simulate to run without the bench hardware.
param([switch]$Simulate, [int]$Port = 8000)

$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$py = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "First run: creating .venv..." -ForegroundColor Cyan
    python -m venv (Join-Path $root ".venv")
    if ($LASTEXITCODE -ne 0) { throw "Could not create the Python environment" }
}
& $py -c "import argon2, fastapi, uvicorn, serial, hid" 2>$null
if ($LASTEXITCODE -ne 0) {
    $pipSource = @()
    $wheelhouse = Join-Path $root "wheelhouse"
    if (Test-Path $wheelhouse -PathType Container) { $pipSource = @("--no-index", "--find-links", $wheelhouse) }
    & $py -m pip install @pipSource --disable-pip-version-check -q -r (Join-Path $root "backend\requirements.txt")
    if ($LASTEXITCODE -ne 0) { throw "Could not install D-TECT dependencies" }
}
$settings = Join-Path $root "config\settings.json"
if (-not (Test-Path $settings)) {
    Copy-Item (Join-Path $root "config\settings.example.json") $settings
}
if ($Simulate) { $env:DTECT_SIMULATE = "1" }

Write-Host ""
Write-Host " D-TECT" -ForegroundColor Cyan
Write-Host "   This PC : http://localhost:$Port" -ForegroundColor White
if ($Simulate) { Write-Host "   SIMULATOR MODE (no hardware)" -ForegroundColor Magenta }
Write-Host "   Ctrl+C to stop" -ForegroundColor DarkGray
Write-Host ""
Start-Process "http://localhost:$Port" | Out-Null
& $py -m uvicorn dtect.main:app --app-dir (Join-Path $root "backend") --host 127.0.0.1 --port $Port
