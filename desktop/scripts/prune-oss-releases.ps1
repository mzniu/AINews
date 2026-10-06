# Remove old AINews_*_x64-setup.exe(.sig) from OSS release prefix; keep specified versions.
param(
    [string[]]$KeepVersions = @("1.0.28"),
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
$bucket = $env:AINEWS_RELEASE_OSS_BUCKET
if (-not $bucket) { $bucket = "ainews-release" }
$prefix = $env:AINEWS_RELEASE_OSS_PREFIX
if (-not $prefix) { $prefix = "ainews/releases/stable/windows/" }
if (-not $prefix.EndsWith("/")) { $prefix += "/" }

$endpoint = $env:AWS_ENDPOINT_URL
if (-not $endpoint) { $endpoint = "https://oss-cn-beijing.aliyuncs.com" }
$ak = $env:AWS_ACCESS_KEY_ID
$sk = $env:AWS_SECRET_ACCESS_KEY
if (-not $ak -or -not $sk) { throw "Missing OSS credentials in $LocalEnvFile" }

$ossutil = Join-Path $PSScriptRoot "tools\ossutil64.exe"
if (-not (Test-Path $ossutil)) { throw "ossutil not found: $ossutil" }

$configIni = Join-Path $PSScriptRoot "tools\ossutil-upload.ini"
@"
[Credentials]
language=CH
endpoint=$endpoint
accessKeyID=$ak
accessKeySecret=$sk
"@ | Set-Content $configIni -Encoding ASCII

$ossPrefix = "oss://$bucket/$prefix"
Write-Host "==> Listing $ossPrefix"
$listing = & $ossutil ls $ossPrefix --config-file $configIni 2>&1 | Out-String
$keepSet = @{}
foreach ($v in $KeepVersions) { $keepSet[$v] = $true }

$toDelete = @()
foreach ($line in $listing -split "`n") {
    if ($line -notmatch 'AINews_(\d+\.\d+\.\d+)_x64-setup\.exe') { continue }
    $ver = $Matches[1]
    $name = "AINews_${ver}_x64-setup.exe"
    if ($keepSet.ContainsKey($ver)) {
        Write-Host "  keep $name"
        continue
    }
    $toDelete += $name
    $toDelete += "$name.sig"
}

foreach ($name in $toDelete | Select-Object -Unique) {
    $key = "$ossPrefix$name"
    Write-Host "==> Deleting $key"
    & $ossutil rm $key -f --config-file $configIni | Out-Host
    if ($LASTEXITCODE -ne 0) { throw "ossutil rm failed for $name" }
}

Write-Host "==> OSS prune done (kept: $($KeepVersions -join ', '))"
