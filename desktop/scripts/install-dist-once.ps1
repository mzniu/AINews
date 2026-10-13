# Install latest dist NSIS build (elevated). Accept UAC when prompted.
param(
    [string]$AppVersion = ""
)

$ErrorActionPreference = "Stop"
if (-not $AppVersion) {
    $verFile = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..\..")) "config\app_version.txt"
    $AppVersion = (Get-Content $verFile -Raw).Trim()
}
$InstallerPath = Join-Path $PSScriptRoot "..\dist\AINews_${AppVersion}_x64-setup.exe"
$InstallDir = Join-Path ${env:ProgramFiles} "AINews"

if (-not (Test-Path $InstallerPath)) {
    throw "Installer not found: $InstallerPath"
}

& (Join-Path $PSScriptRoot "ensure-ainews-stopped-for-install.ps1") -ExePaths @(
    (Join-Path $InstallDir "ainews-desktop.exe"),
    (Join-Path $env:LOCALAPPDATA "AINews\ainews-desktop.exe")
)

$launchExe = Join-Path $InstallDir "ainews-desktop.exe"

Write-Host "Installing AINews $AppVersion to $InstallDir ..."
$proc = Start-Process -FilePath $InstallerPath -ArgumentList "/S", "/D=$InstallDir" -Verb RunAs -Wait -PassThru
if ($null -eq $proc) {
    throw "Installer was not started (UAC cancelled or elevation denied)."
}
if ($proc.ExitCode -ne 0) {
    throw "Installer exited with code $($proc.ExitCode)"
}

$pyRoot = Join-Path $InstallDir "bundle-resources\python"
if (Test-Path (Join-Path $pyRoot "pyvenv.cfg")) {
    & (Join-Path $PSScriptRoot "repair-installed-pyvenv-elevated.ps1") -PythonRoot $pyRoot
}

$launchExe = Join-Path $InstallDir "ainews-desktop.exe"
if (-not (Test-Path $launchExe)) {
    throw "Install finished but executable not found: $launchExe"
}

Write-Host "Install OK. Launching $launchExe"
Start-Process -FilePath $launchExe

$portableExe = Join-Path $env:LOCALAPPDATA "AINews\ainews-desktop.exe"
if (Test-Path $portableExe) {
    Write-Host "Syncing portable LocalAppData install from Program Files..."
    & (Join-Path $PSScriptRoot "sync-portable-bundle.ps1")
}
