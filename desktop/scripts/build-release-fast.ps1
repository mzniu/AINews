param(
    [string]$AppVersion = "1.0.18"
)

$ErrorActionPreference = "Stop"

$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")

$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"

$BundleRoot = Join-Path $TauriDir "bundle-resources"

$AppDst = Join-Path $BundleRoot "app"

$PythonExe = Join-Path $BundleRoot "python\Scripts\python.exe"

$PipExe = Join-Path $BundleRoot "python\Scripts\pip.exe"

Write-Host "==> AINews fast release build $AppVersion"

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

& $PipExe install -r (Join-Path $RepoRoot "requirements-desktop-bundle.txt")

if ($LASTEXITCODE -ne 0) { throw "pip install requirements failed" }

cmd /c "`"$PipExe`" uninstall -y simple-lama-inpainting torch torchvision >nul 2>nul"

Copy-Item (Join-Path $RepoRoot "requirements-desktop-extras.txt") (Join-Path $AppDst "requirements-desktop-extras.txt") -Force

$PlaywrightBrowsers = Join-Path $BundleRoot "playwright-browsers"

if (Test-Path $PlaywrightBrowsers) {

    Remove-Item -Recurse -Force $PlaywrightBrowsers

    Write-Host "==> Removed bundled playwright-browsers (first-run download)"

}

$PythonRoot = Split-Path (Split-Path $PythonExe -Parent) -Parent

& (Join-Path $PSScriptRoot "relocate-bundled-python.ps1") -PythonRoot $PythonRoot

Write-Host "==> Pruning bundled python __pycache__ / .pyc (smaller NSIS script)..."
Get-ChildItem -Path $PythonRoot -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $PythonRoot -Recurse -File -Filter "*.pyc" -ErrorAction SilentlyContinue |
    Remove-Item -Force -ErrorAction SilentlyContinue

& (Join-Path $PSScriptRoot "prune-bundled-payload.ps1") -BundleRoot $BundleRoot

& (Join-Path $PSScriptRoot "invoke-app-nuitka-build.ps1") `
    -AppDir $AppDst -RepoRoot $RepoRoot

Write-Host "==> Building Tauri (release)..."

Push-Location $TauriDir

try {

    cargo build --release

    if ($LASTEXITCODE -ne 0) { throw "cargo build failed" }

    Write-Host "==> NSIS installer..."

    cargo tauri bundle --bundles nsis

    $nsisOk = ($LASTEXITCODE -eq 0)

} finally {

    Pop-Location

}



$DistDir = Join-Path $PSScriptRoot "..\dist"

New-Item -ItemType Directory -Force -Path $DistDir | Out-Null

$Installer = Join-Path $TauriDir "target\release\bundle\nsis\AINews_${AppVersion}_x64-setup.exe"

$DistInstaller = Join-Path $DistDir "AINews_${AppVersion}_x64-setup.exe"



if ($nsisOk -and (Test-Path $Installer)) {

    Copy-Item $Installer $DistInstaller -Force

    Write-Host "==> Installer: $Installer"

    Write-Host "==> Copied to: $DistInstaller"

} else {

    Write-Warning "NSIS bundle failed (payload >2GB uncompressed); portable zip + 7z SFX setup..."

    & (Join-Path $PSScriptRoot "package-portable.ps1") -AppVersion $AppVersion -SkipCargoBuild

    & (Join-Path $PSScriptRoot "build-setup-sfx.ps1") -AppVersion $AppVersion -SkipPortableBuild

}


