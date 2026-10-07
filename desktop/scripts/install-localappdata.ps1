# Silent deploy of built release to %LOCALAPPDATA%\AINews (no NSIS / no UAC).
param(
    [string]$AppVersion = "",
    [switch]$Launch
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
if (-not $AppVersion) {
    $AppVersion = (Get-Content (Join-Path $RepoRoot "config\app_version.txt") -Raw).Trim()
}

$TauriDir = Join-Path $RepoRoot "desktop\src-tauri"
$ReleaseExe = Join-Path $TauriDir "target\release\ainews-desktop.exe"
$BundleSrc = Join-Path $TauriDir "bundle-resources"
$InstallDir = Join-Path $env:LOCALAPPDATA "AINews"

if (-not (Test-Path $ReleaseExe)) {
    throw "Release exe not found. Run build-release-fast.ps1 first: $ReleaseExe"
}
if (-not (Test-Path $BundleSrc)) {
    throw "Missing bundle-resources: $BundleSrc"
}

& (Join-Path $PSScriptRoot "stop-embedded-postgres.ps1") -InstallDir $InstallDir -DataDir (Join-Path $env:APPDATA "AINews")
& (Join-Path $PSScriptRoot "stop-ainews.ps1") -Quiet
Start-Sleep -Seconds 2

New-Item -ItemType Directory -Force -Path $InstallDir | Out-Null
Copy-Item $ReleaseExe (Join-Path $InstallDir "ainews-desktop.exe") -Force

$dstBundle = Join-Path $InstallDir "bundle-resources"
Write-Host "Syncing bundle-resources -> $dstBundle"
robocopy $BundleSrc $dstBundle /E /NFL /NDL /NJH /NJS /NP /R:2 /W:3 | Out-Null
if ($LASTEXITCODE -ge 8) {
    throw "robocopy bundle-resources failed with exit code $LASTEXITCODE"
}

$pyRoot = Join-Path $dstBundle "python"
if (Test-Path (Join-Path $pyRoot "pyvenv.cfg")) {
    & (Join-Path $PSScriptRoot "repair-installed-pyvenv.ps1") -PythonRoot $pyRoot
}

$configDir = Join-Path $env:LOCALAPPDATA "AINews\config"
New-Item -ItemType Directory -Force -Path $configDir | Out-Null
$verSrc = Join-Path $BundleSrc "app\config\app_version.txt"
if (Test-Path $verSrc) {
    Copy-Item $verSrc (Join-Path $configDir "app_version.txt") -Force
}

Write-Host "Installed AINews $AppVersion to $InstallDir"
if ($Launch) {
    Start-Process (Join-Path $InstallDir "ainews-desktop.exe")
}
