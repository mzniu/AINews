# Verify pgvector files are staged and extension loads in a throwaway cluster.
param(
    [string]$BundleRoot = (Join-Path $PSScriptRoot "..\src-tauri\bundle-resources")
)

$ErrorActionPreference = "Stop"

$pgsql = Join-Path $BundleRoot "pgsql"
$pgCtl = Join-Path $pgsql "bin\pg_ctl.exe"
$initdb = Join-Path $pgsql "bin\initdb.exe"
$psql = Join-Path $pgsql "bin\psql.exe"
$vectorDll = Join-Path $pgsql "lib\vector.dll"
$vectorCtl = Join-Path $pgsql "share\extension\vector.control"

foreach ($path in @($pgCtl, $vectorDll, $vectorCtl)) {
    if (-not (Test-Path $path)) {
        throw "pgvector smoke: missing $path"
    }
}

$data = Join-Path $env:TEMP ("ainews-pgvector-smoke-" + [guid]::NewGuid().ToString("n"))
New-Item -ItemType Directory -Force -Path $data | Out-Null

& $initdb -D $data -U postgres -E UTF8 -A trust --locale=C --lc-collate=C --lc-ctype=C 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { throw "initdb failed" }

$port = 55000 + (Get-Random -Maximum 999)
Add-Content -Path (Join-Path $data "postgresql.conf") -Value "port = $port"
$hba = Join-Path $data "pg_hba.conf"
Add-Content -Path $hba -Value "host all all 127.0.0.1/32 trust"
Add-Content -Path $hba -Value "host all all ::1/128 trust"

$log = Join-Path $env:TEMP ("ainews-pgvector-smoke-" + [guid]::NewGuid().ToString("n") + ".log")
& $pgCtl start -D $data -l $log -w -o "-p $port"
if ($LASTEXITCODE -ne 0) { throw "pg_ctl start failed; see $log" }

$sqlFile = Join-Path $env:TEMP ("ainews-pgvector-smoke-" + [guid]::NewGuid().ToString("n") + ".sql")
@"
CREATE EXTENSION vector;
SELECT '[1,2,3]'::vector <=> '[1,2,4]'::vector AS dist;
"@ | Set-Content -Path $sqlFile -Encoding UTF8

try {
    & $psql -h 127.0.0.1 -p $port -U postgres -d postgres -q -t -v ON_ERROR_STOP=1 -f $sqlFile
    if ($LASTEXITCODE -ne 0) {
        throw "psql vector smoke failed (see $log)"
    }
    Write-Host "==> pgvector smoke OK"
}
finally {
    & $pgCtl stop -D $data -m fast -w 2>&1 | Out-Null
    Remove-Item -Recurse -Force $data -ErrorAction SilentlyContinue
    Remove-Item -Force $sqlFile -ErrorAction SilentlyContinue
}
