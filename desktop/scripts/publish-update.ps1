# Register a signed NSIS build with UpdateService (run after build-release-fast.ps1).
param(
    [Parameter(Mandatory = $true)]
    [string]$AppVersion,
    [string]$Channel = "stable",
    [string]$UpdateBaseUrl = "https://update.jiamenkou.online",
    [string]$LocalEnvFile = (Join-Path $PSScriptRoot "oss-upload.local.env"),
    [string]$AdminToken = $env:AINEWS_UPDATE_ADMIN_TOKEN,
    [string]$DownloadUrl = "",
    [string]$Notes = "",
    [int]$RolloutPercentage = 100,
    [switch]$ForceUpdate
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
if (-not $AdminToken) { $AdminToken = $env:AINEWS_UPDATE_ADMIN_TOKEN }

$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
$NsisDir = Join-Path $TauriDir "target\release\bundle\nsis"
$Setup = Join-Path $NsisDir "AINews_${AppVersion}_x64-setup.exe"
$SigFile = "$Setup.sig"

if (-not (Test-Path $Setup)) {
    throw "NSIS installer missing (portable builds must NOT be registered): $Setup"
}
if (-not (Test-Path $SigFile)) {
    throw "Missing minisign signature file: $SigFile (set TAURI_SIGNING_PRIVATE_KEY and createUpdaterArtifacts)"
}
if (-not $AdminToken) {
    throw "Set AINEWS_UPDATE_ADMIN_TOKEN for POST /v1/admin/releases"
}
if (-not $DownloadUrl) {
    throw "Pass -DownloadUrl (HTTPS URL on CDN whitelist)"
}

$signature = (Get-Content $SigFile -Raw).Trim()
$body = @{
    app_id                 = "app_ai_news"
    channel_name           = $Channel
    version                = $AppVersion
    platform               = "windows"
    arch                   = "x86_64"
    download_url           = $DownloadUrl
    signature              = $signature
    notes                  = $Notes
    rollout_percentage     = $RolloutPercentage
    force_update           = [bool]$ForceUpdate
    min_supported_version  = $null
    is_active              = $true
} | ConvertTo-Json -Depth 6

$uri = "$($UpdateBaseUrl.TrimEnd('/'))/v1/admin/releases"
Write-Host "==> POST $uri (AINews $AppVersion)"
$bodyBytes = [System.Text.Encoding]::UTF8.GetBytes($body)
Invoke-RestMethod -Method Post -Uri $uri -Headers @{
    Authorization  = "Bearer $AdminToken"
    "Content-Type" = "application/json; charset=utf-8"
} -Body $bodyBytes | ConvertTo-Json -Depth 6
