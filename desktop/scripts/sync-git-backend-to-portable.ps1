# Copy current git checkout backend + static into LocalAppData portable install.
# Desktop launches python web_server.py from bundle-resources/app when web_server.bin exists.
param(
    [string]$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..")).Path,
    [string]$TargetApp = "$env:LOCALAPPDATA\AINews\bundle-resources\app"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $TargetApp)) {
    throw "Portable app dir not found: $TargetApp (install or run AINews once)"
}

$dirs = @("api", "static", "services", "src", "config", "utils")
foreach ($name in $dirs) {
    $src = Join-Path $RepoRoot $name
    $dst = Join-Path $TargetApp $name
    if (-not (Test-Path $src)) {
        throw "Missing source: $src"
    }
    Write-Host "Syncing $name/ ..."
    robocopy $src $dst /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy $name failed with exit code $LASTEXITCODE"
    }
}

$ws = Join-Path $RepoRoot "web_server.py"
if (Test-Path $ws) {
    Copy-Item $ws (Join-Path $TargetApp "web_server.py") -Force
    Write-Host "Updated web_server.py"
}

Write-Host ""
Write-Host "Done. Restart AINews (or run stop-ainews.ps1 then open the app) so 8088 loads the new code."
