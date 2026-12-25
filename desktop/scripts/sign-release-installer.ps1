# Minisign the NSIS installer for UpdateService (see docs/desktop/minisign-and-pubkey.md).
param(
    [string]$AppVersion = "",
    [string]$KeyPath = (Join-Path $PSScriptRoot "..\signing\ainews.key"),
    [string]$KeyPassword = "",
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
if (-not $KeyPassword) { $KeyPassword = $env:AINEWS_TAURI_SIGNING_KEY_PASSWORD }
if (-not $AppVersion) {
    $verFile = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..\..")) "config\app_version.txt"
    $AppVersion = (Get-Content $verFile -Raw).Trim()
}

$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
$Setup = Join-Path $TauriDir "target\release\bundle\nsis\AINews_${AppVersion}_x64-setup.exe"
$Sig = "$Setup.sig"

if (-not (Test-Path $Setup)) { throw "Installer not found: $Setup" }
if (-not (Test-Path $KeyPath)) { throw "Private key not found: $KeyPath" }

$priv = (Get-Content $KeyPath -Raw).Trim()
function Test-TauriEncryptedKeyFormat {
    param([string]$KeyText)
    $firstLine = ($KeyText -split "[\r\n]+")[0].Trim()
    try {
        $comment = [Text.Encoding]::UTF8.GetString([Convert]::FromBase64String($firstLine))
        return ($comment -match "rsign encrypted secret key")
    } catch {
        return ($KeyText -match "rsign encrypted secret key")
    }
}
$encryptedFormat = Test-TauriEncryptedKeyFormat -KeyText $priv
if ($encryptedFormat -and -not $KeyPassword -and $null -eq $env:AINEWS_TAURI_SIGNING_KEY_PASSWORD) {
    Write-Host "==> Encrypted-format key with no password in env; using empty password (CI / --ci key)."
    $KeyPassword = ""
}

Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY -ErrorAction SilentlyContinue
Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY_PATH -ErrorAction SilentlyContinue
Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD -ErrorAction SilentlyContinue

Write-Host "==> Signing $Setup"
$setupRel = "target\release\bundle\nsis\AINews_${AppVersion}_x64-setup.exe"
Push-Location $TauriDir
try {
    if ($encryptedFormat) {
        if ($KeyPassword -eq "") {
            cmd /c "cargo tauri signer sign -f `"$KeyPath`" --password= $setupRel" 2>&1 | Out-Host
        } else {
            & cargo tauri signer sign -f $KeyPath -p $KeyPassword $setupRel 2>&1 | Out-Host
        }
    } else {
        $env:TAURI_SIGNING_PRIVATE_KEY = $priv
        cargo tauri signer sign $setupRel 2>&1 | Out-Host
    }
    if ($LASTEXITCODE -ne 0) { throw "cargo tauri signer sign failed" }
} finally {
    Pop-Location
}

if (-not (Test-Path $Sig)) { throw "Expected signature file: $Sig" }
Write-Host "==> Wrote $Sig"

$DistDir = Join-Path $PSScriptRoot "..\dist"
New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
Copy-Item $Setup (Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe") -Force
Copy-Item $Sig (Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe.sig") -Force
Write-Host "==> Copied installer + sig to $DistDir"
