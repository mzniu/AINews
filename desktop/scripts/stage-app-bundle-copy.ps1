# Copy repo application tree into bundle-resources/app (excludes dev/tests; keeps web_server.py for Nuitka).
param(
    [Parameter(Mandatory = $true)]
    [string]$RepoRoot,
    [Parameter(Mandatory = $true)]
    [string]$AppDst
)

$ErrorActionPreference = "Stop"

$ExcludeDirs = @(
    ".git", ".venv", "venv", "data", "desktop", "cloud", "node_modules",
    "third_party", "models", ".cache", "test_outputs", "__pycache__", ".pytest_cache",
    "tmp", "tests", "scripts", "docs", "build"
)

Write-Host "==> Copying application files to $AppDst ..."
Get-ChildItem -Path $RepoRoot -Force | ForEach-Object {
    $name = $_.Name
    if ($ExcludeDirs -contains $name) { return }
    if ($name -like ".*" -and $name -ne ".env.example") { return }
    if (-not $_.PSIsContainer -and $_.Extension -eq ".py" -and $name -ne "web_server.py") {
        return
    }
    $dest = Join-Path $AppDst $name
    if ($_.PSIsContainer) {
        Copy-Item -Path $_.FullName -Destination $dest -Recurse -Force
    } else {
        Copy-Item -Path $_.FullName -Destination $dest -Force
    }
}

Get-ChildItem -Path $AppDst -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $AppDst -Recurse -Directory -Filter ".pytest_cache" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
