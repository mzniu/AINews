param(
    [string]$AppVersion = "1.0.24",
    [switch]$IncludeEmbeddedPostgres
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")

$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"

$BundleRoot = Join-Path $TauriDir "bundle-resources"

$AppDst = Join-Path $BundleRoot "app"

$PythonExe = Join-Path $BundleRoot "python\Scripts\python.exe"

$PipExe = Join-Path $BundleRoot "python\Scripts\pip.exe"

Write-Host "==> AINews fast release build $AppVersion"

$PgCtl = Join-Path $BundleRoot "pgsql\bin\pg_ctl.exe"
if ($IncludeEmbeddedPostgres) {
    & (Join-Path $PSScriptRoot "stage-embedded-postgres.ps1") -BundleRoot $BundleRoot
    & (Join-Path $PSScriptRoot "stage-pgvector.ps1") -BundleRoot $BundleRoot
    $smokeScript = Join-Path $PSScriptRoot "smoke-pgvector.ps1"
    $smoke = Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $smokeScript,
        "-BundleRoot", $BundleRoot
    ) -Wait -PassThru -NoNewWindow
    if ($smoke.ExitCode -ne 0) { throw "smoke-pgvector.ps1 failed (exit $($smoke.ExitCode))" }
} elseif (-not (Test-Path $PgCtl)) {
    Write-Host "==> No bundled PostgreSQL (pass -IncludeEmbeddedPostgres to stage pgsql)"
}

python (Join-Path $PSScriptRoot "generate-icons.py")

if ($LASTEXITCODE -ne 0) { throw "icon generation failed" }

if (-not (Test-Path $PythonExe)) {

    throw "Bundled python not found. Run build-release.ps1 once first."

}

if (Test-Path $AppDst) {

    Remove-Item -Recurse -Force $AppDst

}

New-Item -ItemType Directory -Force -Path $AppDst | Out-Null

& (Join-Path $PSScriptRoot "stage-app-bundle-copy.ps1") -RepoRoot $RepoRoot -AppDst $AppDst

$AppVersionFile = Join-Path $AppDst "config\app_version.txt"
New-Item -ItemType Directory -Force -Path (Split-Path $AppVersionFile) | Out-Null
$utf8NoBom = New-Object System.Text.UTF8Encoding $false
[System.IO.File]::WriteAllText($AppVersionFile, $AppVersion, $utf8NoBom)

$RemotionLock = Join-Path $AppDst "remotion\package-lock.json"
if (-not (Test-Path $RemotionLock)) {
    throw "Bundled app missing remotion/package-lock.json (required for desktop Remotion runtime)."
}

$ManifestSrc = Join-Path $TauriDir "remotion-runtime-manifest.json"
$ManifestDst = Join-Path $BundleRoot "remotion-runtime-manifest.json"
if (Test-Path $ManifestSrc) {
    Copy-Item $ManifestSrc $ManifestDst -Force
}

Write-Host "==> Syncing bundled venv (slim desktop bundle, no torch/LaMa)..."

$prevEap = $ErrorActionPreference
$ErrorActionPreference = "Continue"
& $PipExe install -r (Join-Path $RepoRoot "requirements-desktop-bundle.txt") 2>&1 | Out-Host
$pipExit = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($pipExit -ne 0) { throw "pip install requirements failed" }

cmd /c "`"$PipExe`" uninstall -y simple-lama-inpainting torch torchvision >nul 2>nul"

Copy-Item (Join-Path $RepoRoot "requirements-desktop-extras.txt") (Join-Path $AppDst "requirements-desktop-extras.txt") -Force

$PlaywrightBrowsers = Join-Path $BundleRoot "playwright-browsers"

if (Test-Path $PlaywrightBrowsers) {

    Remove-Item -Recurse -Force $PlaywrightBrowsers

    Write-Host "==> Removed bundled playwright-browsers (first-run download)"

}

$PythonRoot = Split-Path (Split-Path $PythonExe -Parent) -Parent

& (Join-Path $PSScriptRoot "relocate-bundled-python.ps1") -PythonRoot $PythonRoot

Copy-Item (Join-Path $PSScriptRoot "repair-installed-pyvenv.ps1") (Join-Path $BundleRoot "repair-installed-pyvenv.ps1") -Force
Copy-Item (Join-Path $PSScriptRoot "stop-ainews.ps1") (Join-Path $BundleRoot "stop-ainews.ps1") -Force

Write-Host "==> Pruning bundled python __pycache__ / .pyc (smaller NSIS script)..."
Get-ChildItem -Path $PythonRoot -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $PythonRoot -Recurse -File -Filter "*.pyc" -ErrorAction SilentlyContinue |
    Remove-Item -Force -ErrorAction SilentlyContinue

& (Join-Path $PSScriptRoot "prune-bundled-payload.ps1") -BundleRoot $BundleRoot

& (Join-Path $PSScriptRoot "invoke-app-nuitka-build.ps1") `
    -AppDir $AppDst -RepoRoot $RepoRoot

Write-Host "==> Verifying compiled backend loads only bundled runtime (no build-machine paths)..."
python (Join-Path $PSScriptRoot "verify-backend-isolation.py") --app-dir $AppDst 2>&1 | Out-Host
if ($LASTEXITCODE -ne 0) { throw "verify-backend-isolation.py failed: backend loads files outside bundle-resources" }

Write-Host "==> Building Tauri (release)..."

Push-Location $TauriDir

try {

    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    cargo build --release 2>&1 | Out-Host
    $cargoExit = $LASTEXITCODE
    if ($cargoExit -ne 0) { throw "cargo build failed" }

    Write-Host "==> NSIS installer (standard makensis only; no SFX fallback)..."

    $signLoaded = & (Join-Path $PSScriptRoot "import-tauri-signing-env.ps1")
    if (-not $signLoaded) {
        Write-Warning "No signing key at $env:USERPROFILE\.tauri\ainews.key — bundle may fail after NSIS if pubkey is set in tauri.conf.json. Prefer: build-release-update.ps1"
    }

    cargo tauri bundle --bundles nsis 2>&1 | Out-Host
    $bundleExit = $LASTEXITCODE
    $ErrorActionPreference = $prevEap

} finally {

    Pop-Location

}



$DistDir = Join-Path $PSScriptRoot "..\dist"

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

$Installer = Join-Path $TauriDir "target\release\bundle\nsis\AINews_${AppVersion}_x64-setup.exe"

$DistInstaller = Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe"



if (Test-Path $Installer) {

    if ($bundleExit -ne 0) {
        Write-Warning "cargo tauri bundle exited with $bundleExit but NSIS installer exists (often signing-only failure)."
    }

    Copy-Item $Installer $DistInstaller -Force

    $Sig = "$Installer.sig"
    if (Test-Path $Sig) {
        Copy-Item $Sig "$DistInstaller.sig" -Force
    }

    Write-Host "==> NSIS installer: $Installer"
    Write-Host "==> Copied to: $DistInstaller"
    if (-not (Test-Path $Sig)) {
        Write-Warning "Missing $Sig — run sign-release-installer.ps1 before publish-update.ps1"
    }

} else {

    throw @"
Standard NSIS installer was not produced (required for install + auto-update).
  - Keep bundle-resources under 2GB uncompressed (see prune-bundled-payload.ps1).
  - Run: .\desktop\scripts\upgrade-tauri-nsis.ps1
  - Retry: .\desktop\scripts\bundle-nsis-clean.ps1 -AppVersion $AppVersion
  - Release path: .\desktop\scripts\build-release-update.ps1 -AppVersion $AppVersion -IncludeEmbeddedPostgres
Do not ship 7z SFX setup.exe as a substitute for NSIS.
"@

}


