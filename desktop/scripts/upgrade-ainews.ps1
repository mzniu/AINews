# One-click upgrade: stop app (tray + backend), verify files unlocked, install latest dist build.
param(
    [string]$AppVersion = ""
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot

Write-Host "==> AINews upgrade (stop processes, then install)"
Write-Host "    If UAC appears, choose Yes so the installer can update Program Files."
Write-Host ""

& (Join-Path $here "ensure-ainews-stopped-for-install.ps1")

& (Join-Path $here "install-dist-once.ps1") -AppVersion $AppVersion
