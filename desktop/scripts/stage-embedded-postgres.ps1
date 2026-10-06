# Download PostgreSQL Windows binaries into bundle-resources/pgsql (for embedded PG).
param(
    [string]$PgVersion = "16.6-1",
    [string]$BundleRoot = (Join-Path $PSScriptRoot "..\src-tauri\bundle-resources"),
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$zipName = "postgresql-$PgVersion-windows-x64-binaries.zip"
$url = "https://get.enterprisedb.com/postgresql/$zipName"
$dest = Join-Path $BundleRoot "pgsql"
$tools = Join-Path $PSScriptRoot "tools"
$zipPath = Join-Path $tools $zipName
$pgCtl = Join-Path $dest "bin\pg_ctl.exe"

if ((Test-Path $pgCtl) -and -not $Force) {
    Write-Host "==> Embedded PostgreSQL already staged: $dest"
    return
}

New-Item -ItemType Directory -Force -Path $tools | Out-Null
if (-not (Test-Path $zipPath)) {
    Write-Host "==> Downloading $url"
    Invoke-WebRequest -Uri $url -OutFile $zipPath -UseBasicParsing
}

$stage = Join-Path $env:TEMP ("ainews-pgsql-stage-" + [guid]::NewGuid().ToString("n"))
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Expand-Archive -Path $zipPath -DestinationPath $stage -Force

$pgRoot = Get-ChildItem $stage -Directory -Recurse -ErrorAction SilentlyContinue |
    Where-Object { Test-Path (Join-Path $_.FullName "bin\pg_ctl.exe") } |
    Select-Object -First 1
if (-not $pgRoot) { throw "No bin/pg_ctl.exe found under $stage" }

$dirsToCopy = @("bin", "lib", "share")
if (Test-Path $dest) {
    Write-Host "==> Replacing $dest"
    Remove-Item -Recurse -Force $dest -ErrorAction SilentlyContinue
}
New-Item -ItemType Directory -Force -Path $dest | Out-Null
foreach ($name in $dirsToCopy) {
    $src = Join-Path $pgRoot.FullName $name
    if (-not (Test-Path $src)) { throw "Missing $name under $($pgRoot.FullName)" }
    Copy-Item -Path $src -Destination (Join-Path $dest $name) -Recurse -Force
}

Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue

if (-not (Test-Path $pgCtl)) { throw "pg_ctl not found after extract: $pgCtl" }
Write-Host "==> Embedded PostgreSQL ready: $dest (bin/lib/share only, no pgAdmin)"
