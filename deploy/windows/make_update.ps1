# -----------------------------------------------------------------------------
# D-TECT - build a Raspberry Pi update file for a USB stick
#
#   deploy\windows\make_update.ps1                 # writes to .\releases\
#   deploy\windows\make_update.ps1 -OutDir E:\     # straight onto the USB stick
#
# The file is made from the last COMMIT (not from unsaved edits), so every
# version on the bench matches a commit in Git. On the Pi:  dtect update
# -----------------------------------------------------------------------------
param(
    [string]$OutDir = ""
)
$ErrorActionPreference = "Stop"
$Root = (Resolve-Path "$PSScriptRoot\..\..").Path
Set-Location $Root
if (-not $OutDir) { $OutDir = Join-Path $Root "releases" }

# 1. Only committed work goes to the bench
$dirty = git status --porcelain
if ($dirty) {
    Write-Host "Uncommitted changes - commit them first, so the bench version matches Git:" -ForegroundColor Red
    $dirty | ForEach-Object { Write-Host "   $_" }
    exit 1
}

# 2. Warn if the built web app is older than the frontend sources
$webTime = (git log -1 --format=%ct -- backend/dtect/web) -as [long]
$srcTime = (git log -1 --format=%ct -- frontend/src) -as [long]
if ($srcTime -gt $webTime) {
    Write-Host "WARNING: frontend/src changed after the last web build." -ForegroundColor Yellow
    Write-Host "         Run 'npm run build' in frontend\, commit, then make the update again." -ForegroundColor Yellow
}

# 3. Build the file
$hash    = git log -1 --format=%h
$subject = git log -1 --format=%s
$date    = git log -1 --format=%cd --date=format:"%Y-%m-%d %H:%M"
$stamp   = Get-Date -Format "yyyyMMdd-HHmm"
$name    = "dtect-update-$stamp-$hash.tar.gz"
New-Item -ItemType Directory -Force $OutDir | Out-Null
$out = Join-Path $OutDir $name

git archive --format=tar.gz --prefix=dtect/ "--add-virtual-file=dtect/RELEASE:D-TECT $hash - $subject ($date)`n" -o $out HEAD
if ($LASTEXITCODE -ne 0) { throw "git archive failed" }

$kb = [math]::Round((Get-Item $out).Length / 1KB)
Write-Host ""
Write-Host "Update file: $out  ($kb KB)" -ForegroundColor Green
Write-Host "Version    : $hash - $subject ($date)"
Write-Host ""
Write-Host "Next:"
Write-Host "  1. Copy the file to the top folder of a USB stick (FAT32 or exFAT)."
Write-Host "  2. Plug it into the Pi.  App: Service (Maintenance or Admin) -> Exit to Raspberry Pi -> log in."
Write-Host "  3. Type:  dtect update      then:  dtect kiosk"
