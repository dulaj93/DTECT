# ATB v5 — start on Windows (double-click start.bat, or run this in PowerShell)
#   First run creates .venv and installs the backend requirements.
#   Add -Simulate to run without the bench hardware.
param([switch]$Simulate, [int]$Port = 8000)

$root = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$py = Join-Path $root ".venv\Scripts\python.exe"

if (-not (Test-Path $py)) {
    Write-Host "First run: creating .venv and installing requirements..." -ForegroundColor Cyan
    python -m venv (Join-Path $root ".venv")
    & $py -m pip install --disable-pip-version-check -q -r (Join-Path $root "backend\requirements.txt")
}
$settings = Join-Path $root "config\settings.json"
if (-not (Test-Path $settings)) {
    Copy-Item (Join-Path $root "config\settings.example.json") $settings
}
if ($Simulate) { $env:ATB_SIMULATE = "1" }

$ip = (Get-NetIPAddress -AddressFamily IPv4 -ErrorAction SilentlyContinue |
       Where-Object { $_.InterfaceAlias -notmatch 'Loopback' -and $_.IPAddress -notmatch '^169' } |
       Select-Object -First 1).IPAddress
Write-Host ""
Write-Host " ATB v5 Test Bench" -ForegroundColor Cyan
Write-Host "   This PC : http://localhost:$Port" -ForegroundColor White
if ($ip) { Write-Host "   Network : http://${ip}:$Port" -ForegroundColor Yellow }
if ($Simulate) { Write-Host "   SIMULATOR MODE (no hardware)" -ForegroundColor Magenta }
Write-Host "   Ctrl+C to stop" -ForegroundColor DarkGray
Write-Host ""
Start-Process "http://localhost:$Port" | Out-Null
& $py -m uvicorn atb.main:app --app-dir (Join-Path $root "backend") --host 0.0.0.0 --port $Port
