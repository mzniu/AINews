# Bump-aligned release build: minisign + NSIS + dist copy (see docs/desktop/minisign-and-pubkey.md).
param(
    [string]$AppVersion = "1.0.24",
    [string]$KeyPath = (Join-Path $PSScriptRoot "..\signing\ainews.key"),
    [string]$KeyPassword = "",
    [switch]$SkipKeyGenerate,
    [switch]$SkipBuild,
    [switch]$IncludeEmbeddedPostgres
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$LocalEnvFile = Join-Path $PSScriptRoot "oss-upload.local.env"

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
$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
$Conf = Join-Path $TauriDir "tauri.conf.json"
$PubPath = "$KeyPath.pub"

function Sync-VersionFiles {
    param([string]$Version)
    $utf8NoBom = New-Object System.Text.UTF8Encoding $false
    [System.IO.File]::WriteAllText((Join-Path $RepoRoot "config\app_version.txt"), $Version, $utf8NoBom)
    $cargo = Join-Path $TauriDir "Cargo.toml"
    (Get-Content $cargo -Raw) -replace '(?m)^version = ".*"$', "version = `"$Version`"" | Set-Content $cargo -NoNewline
    $confRaw = Get-Content $Conf -Raw
    $confRaw = $confRaw -replace '(?m)^  "version": "[^"]+",', "  `"version`": `"$Version`","
    Set-Content $Conf $confRaw -NoNewline
    Write-Host "==> Synced version $Version (config, Cargo.toml, tauri.conf.json)"
}

function Install-PubkeyInConf {
    param([string]$PubPath)
    $pub = (Get-Content $PubPath -Raw).Trim() -replace "`r`n", "`n" -replace "`n", "\n"
    $pub = $pub -replace '\\', '\\\\' -replace '"', '\"'
    $raw = Get-Content $Conf -Raw
    if ($raw -notmatch '"pubkey"\s*:') {
        throw "plugins.updater.pubkey not found in tauri.conf.json"
    }
    $new = $raw -replace '"pubkey"\s*:\s*"[^"]*"', ('"pubkey": "' + $pub + '"')
    Set-Content $Conf $new -NoNewline
    Write-Host "==> Updated plugins.updater.pubkey from $PubPath"
}

Sync-VersionFiles -Version $AppVersion

if (-not $SkipKeyGenerate) {
    if (-not (Test-Path $KeyPath)) {
        Write-Host "==> Generating updater signing key at $KeyPath"
        & (Join-Path $PSScriptRoot "generate-updater-signing-key.ps1") -KeyPath $KeyPath -KeyPassword $KeyPassword
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } elseif (-not (Test-Path $PubPath)) {
        throw "Missing public key: $PubPath"
    } else {
        Install-PubkeyInConf -PubPath $PubPath
    }
}

if (-not (Test-Path $KeyPath)) {
    throw "Signing private key not found: $KeyPath (run without -SkipKeyGenerate)"
}

$loaded = & (Join-Path $PSScriptRoot "import-tauri-signing-env.ps1") -KeyPath $KeyPath -KeyPassword $KeyPassword
if (-not $loaded) {
    throw "Signing private key not found: $KeyPath (run without -SkipKeyGenerate)"
}

if ($SkipBuild) {
    Write-Host "==> SkipBuild: version + pubkey ready; run build-release-fast.ps1 -AppVersion $AppVersion"
    exit 0
}

$fastArgs = @{ AppVersion = $AppVersion }
if ($IncludeEmbeddedPostgres) { $fastArgs.IncludeEmbeddedPostgres = $true }
& (Join-Path $PSScriptRoot "build-release-fast.ps1") @fastArgs
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

$Setup = Join-Path $TauriDir "target\release\bundle\nsis\AINews_${AppVersion}_x64-setup.exe"
$Sig = "$Setup.sig"
if (Test-Path $Setup) {
    Write-Host ""
    Write-Host "==> Next (UpdateService): upload installer + register release"
    Write-Host "    .\desktop\scripts\publish-update.ps1 ``"
    Write-Host "      -AppVersion $AppVersion ``"
    Write-Host "      -DownloadUrl https://<cdn>/AINews_${AppVersion}_x64-setup.exe ``"
    Write-Host "      -Notes '## $AppVersion' ``"
    Write-Host "      -RolloutPercentage 10"
    if (-not (Test-Path $Sig)) {
        & (Join-Path $PSScriptRoot "sign-release-installer.ps1") -AppVersion $AppVersion -KeyPath $KeyPath -KeyPassword $KeyPassword
    } else {
        $DistDir = Join-Path $PSScriptRoot "..\dist"
        New-Item -ItemType Directory -Force -Path $DistDir | Out-Null
        Copy-Item $Setup (Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe") -Force
        Copy-Item $Sig (Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe.sig") -Force
    }
} else {
    Write-Warning "NSIS setup not found; do not run publish-update.ps1 (portable fallback is not auto-update safe)"
}
