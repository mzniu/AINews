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
    "tmp", "tests", "scripts", "docs", "build", "agent-tools"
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
        # remotion/node_modules is first-run npm ci; copying it can fill the disk.
        $xd = @("node_modules", "__pycache__", ".pytest_cache")
        if ($name -eq "remotion") {
            $xd += @(
                (Join-Path $_.FullName "build"),
                (Join-Path $_.FullName "data"),
                (Join-Path $_.FullName "out"),
                (Join-Path $_.FullName "public\runtime"),
                (Join-Path $_.FullName "qa-artifacts")
            )
        }
        New-Item -ItemType Directory -Force -Path $dest | Out-Null
        $robolog = & robocopy $_.FullName $dest /E /NFL /NDL /NJH /NJS /XD @xd
        if ($LASTEXITCODE -ge 8) {
            throw "robocopy failed for $name (exit $LASTEXITCODE): $robolog"
        }
        $global:LASTEXITCODE = 0
    } else {
        Copy-Item -Path $_.FullName -Destination $dest -Force
    }
}

Get-ChildItem -Path $AppDst -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $AppDst -Recurse -Directory -Filter ".pytest_cache" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue

$bundledRemotionModules = Join-Path $AppDst "remotion\node_modules"
if (Test-Path $bundledRemotionModules) {
    Write-Host "==> Stripping remotion/node_modules from app bundle (first-run npm ci)"
    Remove-Item -LiteralPath $bundledRemotionModules -Recurse -Force
}
