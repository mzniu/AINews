# Sync bundled app payload from Program Files install to LocalAppData portable tree.
param(
    [string]$SourceInstall = "${env:ProgramFiles}\AINews",
    [string]$TargetInstall = "$env:LOCALAPPDATA\AINews"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $SourceInstall)) {
    throw "Source install not found: $SourceInstall"
}
if (-not (Test-Path $TargetInstall)) {
    Write-Host "Target portable install not found, nothing to sync: $TargetInstall"
    exit 0
}

& (Join-Path $PSScriptRoot "stop-ainews.ps1")

$srcApp = Join-Path $SourceInstall "bundle-resources\app"
$dstApp = Join-Path $TargetInstall "bundle-resources\app"
if (-not (Test-Path $srcApp)) {
    throw "Missing source app bundle: $srcApp"
}

$srcStatic = Join-Path $srcApp "static"
$dstStatic = Join-Path $dstApp "static"
if (Test-Path $srcStatic) {
    Write-Host "Syncing static/ (HTML, JS, CSS)..."
    robocopy $srcStatic $dstStatic /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) {
        throw "robocopy static failed with exit code $LASTEXITCODE"
    }
}

Write-Host "Syncing remaining app bundle (may retry locked files)..."
robocopy $srcApp $dstApp /E /NFL /NDL /NJH /NJS /NP /R:2 /W:5 | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "robocopy failed with exit code $LASTEXITCODE"
}

foreach ($name in @("ainews-desktop.exe", "uninstall.exe")) {
    $src = Join-Path $SourceInstall $name
    $dst = Join-Path $TargetInstall $name
    if (Test-Path $src) {
        Copy-Item $src $dst -Force
        Write-Host "Updated $name"
    }
}

$pyRoot = Join-Path $TargetInstall "bundle-resources\python"
if (Test-Path (Join-Path $pyRoot "pyvenv.cfg")) {
    $repair = Join-Path $PSScriptRoot "repair-installed-pyvenv.ps1"
    & $repair -PythonRoot $pyRoot
}

$configDir = Join-Path $env:LOCALAPPDATA "AINews\config"
New-Item -ItemType Directory -Force -Path $configDir | Out-Null
$versionFile = Join-Path $configDir "app_version.txt"
$bundledVersion = Join-Path $srcApp "config\app_version.txt"
if (Test-Path $bundledVersion) {
    Copy-Item $bundledVersion $versionFile -Force
    Write-Host "Wrote $versionFile"
}

Write-Host "Portable sync complete. Launch: $(Join-Path $TargetInstall 'ainews-desktop.exe')"
