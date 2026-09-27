# AINews release build: stage Python app + venv, then cargo tauri build (NSIS installer).
param(
    [switch]$SkipPython,
    [switch]$SkipPlaywright,
    [switch]$SkipNuitka
)

$ErrorActionPreference = "Stop"
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
$BundleRoot = Join-Path $TauriDir "bundle-resources"
$AppDst = Join-Path $BundleRoot "app"
$PythonDst = Join-Path $BundleRoot "python"
$PlaywrightDst = Join-Path $BundleRoot "playwright-browsers"

Write-Host "==> AINews release build 1.0.14"
Write-Host "    Repo: $RepoRoot"

if (Test-Path $BundleRoot) {
    Remove-Item -Recurse -Force $BundleRoot
}
New-Item -ItemType Directory -Force -Path $AppDst | Out-Null

& (Join-Path $PSScriptRoot "stage-app-bundle-copy.ps1") -RepoRoot $RepoRoot -AppDst $AppDst

if (-not $SkipPython) {
    Write-Host "==> Creating bundled Python venv (this may take several minutes)..."
    if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
        throw "python not found on PATH; install Python 3.11+ or pass -SkipPython"
    }
    python -m venv $PythonDst
    $pip = Join-Path $PythonDst "Scripts\pip.exe"
    $python = Join-Path $PythonDst "Scripts\python.exe"
    & $pip install --upgrade pip wheel
    & $pip install -r (Join-Path $RepoRoot "requirements-desktop-bundle.txt")
    & $pip uninstall -y simple-lama-inpainting torch torchvision 2>$null | Out-Null
    Copy-Item (Join-Path $RepoRoot "requirements-desktop-extras.txt") (Join-Path $AppDst "requirements-desktop-extras.txt") -Force
    if (Test-Path $PlaywrightDst) {
        Remove-Item -Recurse -Force $PlaywrightDst
        Write-Host "==> Skipped bundling Playwright browsers (first-run download)"
    }
    & (Join-Path $PSScriptRoot "relocate-bundled-python.ps1") -PythonRoot $PythonDst
    & (Join-Path $PSScriptRoot "prune-bundled-payload.ps1") -BundleRoot $BundleRoot

    if (-not $SkipNuitka) {
        & (Join-Path $PSScriptRoot "invoke-app-nuitka-build.ps1") `
            -AppDir $AppDst -RepoRoot $RepoRoot
    }
} else {
    Write-Host "==> Skipping Python bundle (-SkipPython)"
    if (-not $SkipNuitka) {
        throw "Use -SkipNuitka when using -SkipPython, or run a full release build first."
    }
}

Write-Host "==> Building Tauri NSIS installer..."
Push-Location $TauriDir
try {
    cargo tauri build
} finally {
    Pop-Location
}

$BundleDir = Join-Path $TauriDir "target\release\bundle\nsis"
if (Test-Path $BundleDir) {
    Write-Host ""
    Write-Host "==> Build complete. Installers:"
    Get-ChildItem $BundleDir -Filter "*.exe" | ForEach-Object {
        Write-Host "    $($_.FullName)"
        Write-Host "    Silent install: $($_.Name) /S"
    }
} else {
    Write-Host "==> Build finished; check target\release\bundle for outputs."
}
