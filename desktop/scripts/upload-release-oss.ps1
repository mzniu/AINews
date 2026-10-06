# Upload signed NSIS installer (+ .sig) to Aliyun OSS (ainews-release).
# Credentials: desktop/scripts/oss-upload.local.env (see oss-upload.local.env.example).
# Aligned with KaiMing alading OSS env: AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY, AWS_REGION, AWS_ENDPOINT_URL.
param(
    [string]$AppVersion = "",
    [string]$Channel = "stable",
    [string]$LocalEnvFile = (Join-Path $PSScriptRoot "oss-upload.local.env"),
    [switch]$SkipSig,
    [switch]$DryRun
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
$NsisDir = Join-Path $TauriDir "target\release\bundle\nsis"
$DistDir = Join-Path $PSScriptRoot "..\dist"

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

function Get-OssUtilPath {
    $tools = Join-Path $PSScriptRoot "tools"
    $exe = Join-Path $tools "ossutil64.exe"
    if (Test-Path $exe) { return $exe }
    $onPath = Get-Command ossutil64 -ErrorAction SilentlyContinue
    if ($onPath) { return $onPath.Source }
    $onPath2 = Get-Command ossutil -ErrorAction SilentlyContinue
    if ($onPath2) { return $onPath2.Source }
    New-Item -ItemType Directory -Force -Path $tools | Out-Null
    $zip = Join-Path $tools "ossutil-win.zip"
    $url = "https://gosspublic.alicdn.com/ossutil/1.7.19/ossutil-v1.7.19-windows-amd64.zip"
    Write-Host "==> Downloading ossutil to $tools"
    Invoke-WebRequest -Uri $url -OutFile $zip -UseBasicParsing
    Expand-Archive -Path $zip -DestinationPath $tools -Force
    $found = Get-ChildItem $tools -Recurse -Filter "ossutil64.exe" | Select-Object -First 1
    if (-not $found) { throw "ossutil64.exe not found after extract" }
    Copy-Item $found.FullName $exe -Force
    Remove-Item $zip -Force -ErrorAction SilentlyContinue
    return $exe
}

Import-DotEnvFile -Path $LocalEnvFile

if (-not $AppVersion) {
    $verFile = Join-Path $RepoRoot "config\app_version.txt"
    if (-not (Test-Path $verFile)) { throw "Pass -AppVersion or ensure config/app_version.txt exists" }
    $AppVersion = (Get-Content $verFile -Raw).Trim()
}

$bucket = $env:AINEWS_RELEASE_OSS_BUCKET
if (-not $bucket) { $bucket = "ainews-release" }
$prefix = $env:AINEWS_RELEASE_OSS_PREFIX
if (-not $prefix) { $prefix = "ainews/releases/stable/windows/" }
if (-not $prefix.EndsWith("/")) { $prefix += "/" }

$region = $env:AWS_REGION
if (-not $region) { $region = "oss-cn-beijing" }
$endpoint = $env:AWS_ENDPOINT_URL
if (-not $endpoint) { $endpoint = "https://oss-cn-beijing.aliyuncs.com" }

$ak = $env:AWS_ACCESS_KEY_ID
$sk = $env:AWS_SECRET_ACCESS_KEY
if (-not $ak -or -not $sk) {
    throw @"
Missing AWS_ACCESS_KEY_ID / AWS_SECRET_ACCESS_KEY.
Create $LocalEnvFile from oss-upload.local.env.example (same RAM pattern as alading-seedance-aicc).
"@
}

$setupName = "AINews_${AppVersion}_x64-setup.exe"
$setup = Join-Path $NsisDir $setupName
if (-not (Test-Path $setup)) {
    $setup = Join-Path $DistDir $setupName
}
if (-not (Test-Path $setup)) {
    throw "Installer not found. Build first: .\desktop\scripts\build-release-update.ps1 -AppVersion $AppVersion`n  Tried: $NsisDir and $DistDir"
}

$sig = "$setup.sig"
$objects = @(@{ Local = $setup; Name = $setupName })
if (-not $SkipSig) {
    if (-not (Test-Path $sig)) { throw "Missing signature (UpdateService needs it): $sig" }
    $objects += @{ Local = $sig; Name = "$setupName.sig" }
}

$publicBase = $env:AINEWS_RELEASE_PUBLIC_BASE_URL
if (-not $publicBase) {
    $publicBase = "https://${bucket}.${region}.aliyuncs.com"
}
$publicBase = $publicBase.TrimEnd("/")

$ossutil = Get-OssUtilPath
$configIni = Join-Path $PSScriptRoot "tools\ossutil-upload.ini"
$cfgDir = Split-Path $configIni -Parent
New-Item -ItemType Directory -Force -Path $cfgDir | Out-Null
@"
[Credentials]
language=CH
endpoint=$endpoint
accessKeyID=$ak
accessKeySecret=$sk
"@ | Set-Content $configIni -Encoding ASCII

Write-Host "==> Bucket: $bucket  Region: $region  Prefix: $prefix"
foreach ($obj in $objects) {
    $key = $prefix + $obj.Name
    $dest = "oss://$bucket/$key"
    $url = "$publicBase/$key"
    Write-Host "==> Upload $($obj.Local) -> $dest"
    Write-Host "    Public URL: $url"
    if ($DryRun) { continue }
    & $ossutil cp $obj.Local $dest -f --config-file $configIni | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "ossutil cp failed for $($obj.Name)" }
}

Write-Host ""
Write-Host "==> UpdateService download_url (NSIS):"
Write-Host "    $publicBase/$prefix$setupName"
Write-Host ""
Write-Host "==> Register release:"
Write-Host "    .\desktop\scripts\publish-update.ps1 -AppVersion $AppVersion ``"
Write-Host "      -DownloadUrl `"$publicBase/$prefix$setupName`" ``"
Write-Host "      -RolloutPercentage 10"
