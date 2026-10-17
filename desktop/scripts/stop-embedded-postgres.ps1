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
if ((Test-Path $pgCtl) -and (Test-Path (Join-Path $cluster "PG_VERSION"))) {
    & $pgCtl stop -D $cluster -m fast -w -t 30 2>$null | Out-Null
}

# pg_ctl can fail when the postmaster was started by another integrity level.
# Only stop processes that belong to this embedded cluster.
$clusterNorm = [regex]::Escape($cluster)
Get-CimInstance Win32_Process -Filter "Name='postgres.exe'" -ErrorAction SilentlyContinue |
    Where-Object {
        ($_.CommandLine -and ($_.CommandLine -match $clusterNorm)) -or
        ($_.ExecutablePath -and ($_.ExecutablePath -match '(?i)\\AINews\\bundle-resources\\pgsql\\'))
    } |
    ForEach-Object {
        taskkill /F /T /PID $_.ProcessId 2>$null | Out-Null
    }
