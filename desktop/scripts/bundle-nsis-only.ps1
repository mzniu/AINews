# NSIS bundle only (after cargo build --release). Used when full build hung at makensis.
param(
    [string]$AppVersion = "1.0.29",
    [string]$KeyPath = (Join-Path $PSScriptRoot "..\signing\ainews.key"),
    [string]$LocalEnvFile = (Join-Path $PSScriptRoot "oss-upload.local.env")
)

$ErrorActionPreference = "Stop"

function Import-DotEnvFile {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return }
    Get-Content $Path | ForEach-Object {
        $line = $_.Trim()
        if (-not $line -or $line.StartsWith("#")) { return }
        $eq = $line.IndexOf("=")
        if ($eq -lt 1) { return }
        $name = $line.Substring(0, $eq).Trim()
        $val = $line.Substring($eq + 1).Trim()
        if ($val.StartsWith('"') -and $val.EndsWith('"')) { $val = $val.Substring(1, $val.Length - 2) }
        Set-Item -Path "Env:$name" -Value $val
    }
}

Import-DotEnvFile -Path $LocalEnvFile
$KeyPassword = $env:AINEWS_TAURI_SIGNING_KEY_PASSWORD
if (-not (Test-Path $KeyPath)) { throw "Missing signing key: $KeyPath" }
$env:TAURI_SIGNING_PRIVATE_KEY = (Get-Content $KeyPath -Raw).Trim()
if ($KeyPassword) { $env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD = $KeyPassword }

$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
Push-Location $TauriDir
try {
    Write-Host "==> cargo tauri bundle --bundles nsis (v$AppVersion)"
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    cargo tauri bundle --bundles nsis 2>&1 | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "cargo tauri bundle failed with exit $LASTEXITCODE" }
    $ErrorActionPreference = $prev
} finally {
    Pop-Location
}

$Setup = Join-Path $TauriDir "target\release\bundle\nsis\AINews_${AppVersion}_x64-setup.exe"
if (-not (Test-Path $Setup)) { throw "Installer not found: $Setup" }
$Sig = "$Setup.sig"
if (-not (Test-Path $Sig)) {
    & (Join-Path $PSScriptRoot "sign-release-installer.ps1") -AppVersion $AppVersion -KeyPath $KeyPath -KeyPassword $KeyPassword
}

$DistDir = Join-Path $PSScriptRoot "..\dist"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
Copy-Item $Setup (Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe") -Force
Copy-Item $Sig (Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe.sig") -Force
Write-Host "==> Done: $Setup ($((Get-Item $Setup).Length) bytes)"
