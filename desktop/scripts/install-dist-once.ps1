# Install latest dist NSIS build for the current user. No administrator prompt.
param(
    [string]$AppVersion = ""
)

$ErrorActionPreference = "Stop"
if (-not $AppVersion) {
    $verFile = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..\..")) "config\app_version.txt"
    $AppVersion = (Get-Content $verFile -Raw).Trim()
}
$InstallerPath = Join-Path $PSScriptRoot "..\dist\AINews_${AppVersion}_x64-setup.exe"
$InstallDir = Join-Path $env:LOCALAPPDATA "AINews"

if (-not (Test-Path $InstallerPath)) {
    throw "Installer not found: $InstallerPath"
}

& (Join-Path $PSScriptRoot "stop-ainews.ps1") -Aggressive -Quiet

$launchExe = Join-Path $InstallDir "ainews-desktop.exe"

Write-Host "Installing AINews $AppVersion to $InstallDir ..."
$proc = Start-Process -FilePath $InstallerPath -ArgumentList "/S", "/D=$InstallDir" -Wait -PassThru
if ($null -eq $proc) {
    throw "Installer was not started."
}
if ($proc.ExitCode -ne 0) {
    throw "Installer exited with code $($proc.ExitCode)"
}

$pyRoot = Join-Path $InstallDir "bundle-resources\python"
if (Test-Path (Join-Path $pyRoot "pyvenv.cfg")) {
    & (Join-Path $PSScriptRoot "repair-installed-pyvenv.ps1") -PythonRoot $pyRoot
}

$launchExe = Join-Path $InstallDir "ainews-desktop.exe"
if (-not (Test-Path $launchExe)) {
    throw "Install finished but executable not found: $launchExe"
}

Write-Host "Install OK. Launching $launchExe"
Start-Process -FilePath $launchExe
