# Stage pgvector extension files into bundle-resources/pgsql (Windows PG 16.x).
param(
    [string]$BundleRoot = (Join-Path $PSScriptRoot "..\src-tauri\bundle-resources"),
    [string]$PgVectorVersion = "0.8.0",
    [string]$ExpectedSha256 = ""
)

$ErrorActionPreference = "Stop"

$dest = Join-Path $BundleRoot "pgsql"
$pgCtl = Join-Path $dest "bin\pg_ctl.exe"
if (-not (Test-Path $pgCtl)) {
    throw "Bundled PostgreSQL not found at $dest — run stage-embedded-postgres.ps1 first."
}

$tools = Join-Path $PSScriptRoot "tools"
$zipName = "pgvector-v$PgVectorVersion-pg16-windows-amd64.zip"
$zipPath = Join-Path $tools $zipName

if (-not (Test-Path $zipPath)) {
    throw @"
Missing pgvector bundle: $zipPath

Place a Windows amd64 pgvector build for PostgreSQL 16 matching EDB binaries, e.g.:
  - Build from https://github.com/pgvector/pgvector (tag v$PgVectorVersion) against PG 16
  - Or copy a prebuilt zip into desktop/scripts/tools/$zipName

Expected layout inside zip:
  lib/vector.dll
  share/extension/vector.control
  share/extension/vector--*.sql
"@
}

if ($ExpectedSha256) {
    $hash = (Get-FileHash -Algorithm SHA256 -Path $zipPath).Hash.ToLowerInvariant()
    if ($hash -ne $ExpectedSha256.ToLowerInvariant()) {
        throw "pgvector zip SHA256 mismatch (got $hash)"
    }
}

$stage = Join-Path $env:TEMP ("ainews-pgvector-stage-" + [guid]::NewGuid().ToString("n"))
New-Item -ItemType Directory -Force -Path $stage | Out-Null
Expand-Archive -Path $zipPath -DestinationPath $stage -Force

function Find-First([string]$root, [string]$pattern) {
    Get-ChildItem -Path $root -Recurse -Filter $pattern -ErrorAction SilentlyContinue | Select-Object -First 1
}

$dll = Find-First $stage "vector.dll"
$control = Find-First $stage "vector.control"
if (-not $dll -or -not $control) {
    Remove-Item -Recurse -Force $stage
    throw "pgvector zip missing vector.dll or vector.control"
}

$libDir = Join-Path $dest "lib"
$extDir = Join-Path $dest "share\extension"
New-Item -ItemType Directory -Force -Path $libDir, $extDir | Out-Null

Copy-Item -LiteralPath $dll.FullName -Destination (Join-Path $libDir "vector.dll") -Force
Copy-Item -LiteralPath $control.FullName -Destination (Join-Path $extDir "vector.control") -Force
Get-ChildItem -Path $control.DirectoryName -Filter "vector--*.sql" | ForEach-Object {
    Copy-Item -LiteralPath $_.FullName -Destination (Join-Path $extDir $_.Name) -Force
}

Remove-Item -Recurse -Force $stage
Write-Host "==> pgvector staged for embedded PostgreSQL (v$PgVectorVersion)"
