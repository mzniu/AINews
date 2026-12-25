# Generate minisign keypair for Tauri updater; sync pubkey into tauri.conf.json.
param(
    [string]$KeyPath = (Join-Path $PSScriptRoot "..\signing\ainews.key"),
    [string]$KeyPassword = "",
    [switch]$Force,
    [switch]$Ci,
    [string]$LocalEnvFile = (Join-Path $PSScriptRoot "oss-upload.local.env")
)

$ErrorActionPreference = "Stop"
$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
$Conf = Join-Path $TauriDir "tauri.conf.json"
$PubPath = "$KeyPath.pub"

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

function Install-PubkeyInConf {
    param([string]$PubFile)
    $pub = (Get-Content $PubFile -Raw).Trim() -replace "`r`n", "`n" -replace "`n", "\n"
    $pub = $pub -replace '\\', '\\\\' -replace '"', '\"'
    $raw = Get-Content $Conf -Raw
    if ($raw -notmatch '"pubkey"\s*:') {
        throw "plugins.updater.pubkey not found in tauri.conf.json"
    }
    $new = $raw -replace '"pubkey"\s*:\s*"[^"]*"', ('"pubkey": "' + $pub + '"')
    Set-Content $Conf $new -NoNewline
    Write-Host "==> Updated plugins.updater.pubkey in tauri.conf.json"
}

Import-DotEnvFile -Path $LocalEnvFile
if (-not $KeyPassword) { $KeyPassword = $env:AINEWS_TAURI_SIGNING_KEY_PASSWORD }

if ($Ci) {
    Write-Host "==> Generating passwordless CI key (--ci)"
} elseif (-not $KeyPassword) {
    throw "Set AINEWS_TAURI_SIGNING_KEY_PASSWORD in $LocalEnvFile, pass -KeyPassword, or use -Ci for empty password."
}

if ((Test-Path $KeyPath) -and -not $Force) {
    throw "Key already exists: $KeyPath (use -Force to replace; old key is not deleted automatically)."
}

if ($Force -and (Test-Path $KeyPath)) {
    $ts = Get-Date -Format "yyyyMMdd-HHmmss"
    Copy-Item $KeyPath "$KeyPath.backup-$ts" -Force
    Write-Host "==> Backed up $KeyPath"
    if (Test-Path $PubPath) {
        Copy-Item $PubPath "$PubPath.backup-$ts" -Force
        Write-Host "==> Backed up $PubPath"
    }
}

Write-Host "==> Generating updater signing key"
Write-Host "    Private: $KeyPath"
Push-Location $TauriDir
try {
    if ($Ci) {
        cargo tauri signer generate -w $KeyPath --ci --force 2>&1 | Out-Host
    } else {
        cargo tauri signer generate -w $KeyPath --force --password $KeyPassword 2>&1 | Out-Host
    }
    if ($LASTEXITCODE -ne 0) { throw "tauri signer generate failed" }
} finally {
    Pop-Location
}

if (-not (Test-Path $PubPath)) {
    throw "Expected public key file: $PubPath"
}

Install-PubkeyInConf -PubFile $PubPath
Write-Host ""
Write-Host "==> Done. Sign installers with sign-release-installer.ps1 (reads password from oss-upload.local.env)."
Write-Host "    See docs/desktop/minisign-and-pubkey.md"
