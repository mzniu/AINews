# Stop AINews embedded PostgreSQL only (pg_ctl), without killing other postgres.exe instances.
param(
    [string]$DataDir = (Join-Path $env:APPDATA "AINews"),
    [string]$InstallDir = (Join-Path ${env:ProgramFiles} "AINews")
)

$ErrorActionPreference = "SilentlyContinue"
$pgCtl = Join-Path $InstallDir "bundle-resources\pgsql\bin\pg_ctl.exe"
$cluster = Join-Path $DataDir "pgsql\data"
if (-not (Test-Path $pgCtl)) {
    $local = Join-Path $env:LOCALAPPDATA "AINews\bundle-resources\pgsql\bin\pg_ctl.exe"
    if (Test-Path $local) { $pgCtl = $local }
}
if (-not (Test-Path $pgCtl)) { exit 0 }
if (-not (Test-Path (Join-Path $cluster "PG_VERSION"))) { exit 0 }
& $pgCtl stop -D $cluster -m fast -w -t 30 2>$null | Out-Null
