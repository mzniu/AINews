# P2: Copy SQLite data into PostgreSQL with pgloader, then verify schema parity.
param(
    [Parameter(Mandatory = $true)]
    [string]$SqlitePath,
    [Parameter(Mandatory = $true)]
    [string]$PostgresUrl,
    [switch]$DryRun,
    [switch]$SkipBootstrap
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..")

if (-not (Test-Path $SqlitePath)) {
    throw "SQLite database not found: $SqlitePath"
}
if ($PostgresUrl -notmatch "^postgresql") {
    throw "PostgresUrl must start with postgresql:// or postgresql+psycopg://"
}

# pgloader expects postgresql:// without +psycopg driver suffix
$PgLoaderTarget = $PostgresUrl -replace "^postgresql\+psycopg", "postgresql"
$SqliteUri = "sqlite:///$($SqlitePath -replace '\\','/')"

$py = Join-Path $RepoRoot "venv\Scripts\python.exe"
if (-not (Test-Path $py)) { $py = "python" }

Write-Host "==> Source: $SqlitePath"
Write-Host "==> Target: $PostgresUrl"

$pgloader = Get-Command pgloader -ErrorAction SilentlyContinue
if ($pgloader -and -not $DryRun) {
    Write-Host "==> Using pgloader ..."
    & pgloader $SqliteUri $PgLoaderTarget
    if ($LASTEXITCODE -ne 0) { throw "pgloader failed with exit code $LASTEXITCODE" }
} else {
    if ($DryRun) {
        & $py (Join-Path $RepoRoot "scripts\migrate_sqlite_to_postgres.py") `
            --sqlite-path $SqlitePath --postgres-url $PostgresUrl --dry-run
        exit $LASTEXITCODE
    }
    Write-Host "==> Using Python migrator (pgloader not on PATH) ..."
    & $py (Join-Path $RepoRoot "scripts\migrate_sqlite_to_postgres.py") `
        --sqlite-path $SqlitePath --postgres-url $PostgresUrl
    if ($LASTEXITCODE -ne 0) { throw "Python migration failed with exit code $LASTEXITCODE" }
}

if (-not $SkipBootstrap) {
    Write-Host "==> Verifying ORM parity on PostgreSQL..."
    $env:INGESTION_DATABASE_URL = $PostgresUrl
    $py = Join-Path $RepoRoot "venv\Scripts\python.exe"
    if (-not (Test-Path $py)) { $py = "python" }
    & $py (Join-Path $RepoRoot "scripts\check_postgres_schema_parity.py")
    if ($LASTEXITCODE -ne 0) {
        throw "Schema parity check failed after pgloader (see output above)"
    }
}

Write-Host "==> Migration complete. Keep AINEWS_DATA_DIR pointing at your media files."
