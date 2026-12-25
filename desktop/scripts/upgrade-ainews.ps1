# One-click upgrade: stop app (tray + backend), verify files unlocked, install latest dist build.
param(
    [string]$AppVersion = ""
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot

Write-Host "==> AINews upgrade (stop processes, then install for the current user)"
Write-Host ""

& (Join-Path $here "install-dist-once.ps1") -AppVersion $AppVersion
