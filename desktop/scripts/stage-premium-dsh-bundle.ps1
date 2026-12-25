# Stage ainews-premium DSH profile + tool patch into bundle-resources/dsh for desktop installs.
param(
    [string]$BundleRoot = "",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
if (-not $BundleRoot) {
    $BundleRoot = Join-Path $PSScriptRoot "..\src-tauri\bundle-resources"
}
$BundleRoot = Resolve-Path $BundleRoot

$DshRoot = Join-Path $BundleRoot "dsh"
$PatchesSrc = Join-Path $PSScriptRoot "..\dsh-patches"
$ProfileDest = Join-Path $DshRoot "profiles\ainews-premium"
$PatchesDest = Join-Path $DshRoot "patches"

New-Item -ItemType Directory -Force -Path $PatchesDest | Out-Null
Copy-Item (Join-Path $PatchesSrc "*") $PatchesDest -Force

if ($Force -and (Test-Path $ProfileDest)) {
    Remove-Item -Recurse -Force $ProfileDest
}
if (-not (Test-Path (Join-Path $ProfileDest "cordis.yml"))) {
    $stagingHome = Join-Path $env:TEMP "ainews-dsh-profile-stage"
    Remove-Item -Recurse -Force $stagingHome -ErrorAction SilentlyContinue
    New-Item -ItemType Directory -Force -Path $stagingHome | Out-Null
    $env:DSH_HOME = $stagingHome
    $BundledPy = Join-Path $BundleRoot "python\Scripts\python.exe"
    if (-not (Test-Path $BundledPy)) {
        throw "Bundled python not found at $BundledPy (run Python bundle step first)"
    }
    $exe = & $BundledPy -c "from deepseek_harness_runtime import resolve_bundled_launch_args; print(resolve_bundled_launch_args()[0])"
    if ($LASTEXITCODE -ne 0) { throw "deepseek_harness_runtime not available" }
    Push-Location $env:TEMP
    & $exe --profile ainews-premium --from-default-profile sdk-minimal | Out-Null
    if ($LASTEXITCODE -ne 0) { throw "dsh profile materialize failed" }
    Pop-Location
    New-Item -ItemType Directory -Force -Path $ProfileDest | Out-Null
    Copy-Item (Join-Path $stagingHome "profiles\ainews-premium\*") $ProfileDest -Recurse -Force
}

Write-Host "Staged premium DSH bundle at $DshRoot"
