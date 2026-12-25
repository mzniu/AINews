# Load TAURI_SIGNING_PRIVATE_KEY for `cargo tauri bundle` (updater .sig).
# Used by build-release-fast.ps1 and bundle-nsis-clean.ps1.
param(
    [string]$KeyPath = (Join-Path $PSScriptRoot "..\signing\ainews.key"),
    [string]$KeyPassword = ""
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

$localEnv = Join-Path $PSScriptRoot "oss-upload.local.env"
Import-DotEnvFile -Path $localEnv
if (-not $KeyPassword) { $KeyPassword = $env:AINEWS_TAURI_SIGNING_KEY_PASSWORD }

if (-not (Test-Path $KeyPath)) {
    return $false
}

$priv = (Get-Content $KeyPath -Raw).Trim()
Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY -ErrorAction SilentlyContinue
Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY_PATH -ErrorAction SilentlyContinue
Remove-Item Env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD -ErrorAction SilentlyContinue
$env:TAURI_SIGNING_PRIVATE_KEY = $priv
$encryptedFormat = Test-TauriEncryptedKeyFormat -KeyText $priv
if ($KeyPassword -or $encryptedFormat) {
    if (-not $KeyPassword) { $KeyPassword = "" }
    $env:TAURI_SIGNING_PRIVATE_KEY_PASSWORD = $KeyPassword
}
Write-Host "==> TAURI_SIGNING_PRIVATE_KEY loaded from $KeyPath"
return $true
