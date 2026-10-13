# Shrink bundle-resources for NSIS (<2GB uncompressed) and remove known junk.
param(
    [Parameter(Mandatory = $true)]
    [string]$BundleRoot
)

$ErrorActionPreference = "Stop"
$PythonRoot = Join-Path $BundleRoot "python"
$AppRoot = Join-Path $BundleRoot "app"

$nestedSite = Join-Path $PythonRoot "Lib\site-packages\site-packages"
if (Test-Path $nestedSite) {
    Write-Host "==> Removing mistaken nested site-packages: $nestedSite"
    Remove-Item -LiteralPath $nestedSite -Recurse -Force
}

Get-ChildItem -Path $PythonRoot -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $PythonRoot -Recurse -File -Filter "*.pyc" -ErrorAction SilentlyContinue |
    Remove-Item -Force -ErrorAction SilentlyContinue

$docs = Join-Path $AppRoot "docs"
if (Test-Path $docs) {
    Write-Host "==> Removing bundled docs/ (not needed in desktop runtime)"
    Remove-Item -LiteralPath $docs -Recurse -Force
}

# Remotion deps are installed on first run (npm ci -> %APPDATA%\AINews\runtime\remotion-project).
$remotionNodeModules = Join-Path $AppRoot "remotion\node_modules"
if (Test-Path $remotionNodeModules) {
    Write-Host "==> Removing app/remotion/node_modules (saves ~1GB; not used from install bundle)"
    Remove-Item -LiteralPath $remotionNodeModules -Recurse -Force
}
$remotionCache = Join-Path $AppRoot "remotion\.remotion"
if (Test-Path $remotionCache) {
    Remove-Item -LiteralPath $remotionCache -Recurse -Force -ErrorAction SilentlyContinue
}

$total = (Get-ChildItem $BundleRoot -Recurse -File -ErrorAction SilentlyContinue | Measure-Object Length -Sum).Sum
Write-Host ("==> Bundle uncompressed size: {0:N2} GB" -f ($total / 1GB))

$nsisLimitBytes = 2GB
if ($total -gt $nsisLimitBytes) {
    throw @"
bundle-resources uncompressed size exceeds NSIS 2 GiB limit ($([math]::Round($total / 1GB, 2)) GB).
  - Ensure prune-bundled-payload.ps1 removed remotion/node_modules
  - See desktop/README.md (NSIS size limit)
"@
}
