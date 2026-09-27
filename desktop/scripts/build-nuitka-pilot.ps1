# Re-compile Nuitka into an existing bundle-resources/app (manual / CI).
param(
    [string]$AppDir = "",
    [switch]$SkipCopy
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"

if (-not $AppDir) {
    $AppDir = Join-Path $TauriDir "bundle-resources\app"
}

if (-not $SkipCopy) {
    if (Test-Path $AppDir) { Remove-Item -Recurse -Force $AppDir }
    New-Item -ItemType Directory -Force -Path $AppDir | Out-Null
    & (Join-Path $PSScriptRoot "stage-app-bundle-copy.ps1") -RepoRoot $RepoRoot -AppDst $AppDir
}

& (Join-Path $PSScriptRoot "invoke-app-nuitka-build.ps1") `
    -AppDir $AppDir -RepoRoot $RepoRoot
