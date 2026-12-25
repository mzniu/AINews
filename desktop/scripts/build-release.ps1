# AINews release build: stage Python app + venv, then cargo tauri build (NSIS installer).
param(
    [switch]$SkipPython,
    [switch]$SkipPlaywright,
    [switch]$SkipNuitka,
    [switch]$IncludeEmbeddedPostgres
)

$ErrorActionPreference = "Stop"
foreach ($name in @("PYTHONHOME", "PYTHONPATH", "VIRTUAL_ENV", "PYTHONUTF8")) {
    if (Test-Path "Env:$name") { Remove-Item "Env:$name" }
}
$RepoRoot = Resolve-Path (Join-Path $PSScriptRoot "..\..")
$TauriDir = Join-Path $PSScriptRoot "..\src-tauri"
$BundleRoot = Join-Path $TauriDir "bundle-resources"
$AppDst = Join-Path $BundleRoot "app"
$PythonDst = Join-Path $BundleRoot "python"
$PlaywrightDst = Join-Path $BundleRoot "playwright-browsers"

function Resolve-BuildPythonExe {
    if ($env:AINEWS_BUILD_PYTHON -and (Test-Path $env:AINEWS_BUILD_PYTHON)) {
        return (Resolve-Path $env:AINEWS_BUILD_PYTHON).Path
    }
    $onPath = Get-Command python -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Source -ErrorAction SilentlyContinue
    if ($onPath -and $onPath -notmatch '\\WindowsApps\\') {
        return $onPath
    }
    foreach ($ver in @("311", "312", "313")) {
        $candidate = Join-Path $env:LOCALAPPDATA "Programs\Python\Python$ver\python.exe"
        if (Test-Path $candidate) { return $candidate }
    }
    throw "python not found (avoid Windows Store stub); install Python 3.11+ or set AINEWS_BUILD_PYTHON"
}
$BuildPython = Resolve-BuildPythonExe

Write-Host "==> AINews release build 1.0.14"
Write-Host "    Python: $BuildPython"
Write-Host "    Repo: $RepoRoot"

if (Test-Path $BundleRoot) {
    Remove-Item -Recurse -Force $BundleRoot
}
New-Item -ItemType Directory -Force -Path $AppDst | Out-Null

& (Join-Path $PSScriptRoot "stage-app-bundle-copy.ps1") -RepoRoot $RepoRoot -AppDst $AppDst
& $BuildPython (Join-Path $PSScriptRoot "verify-wechat-decrypt-assets.py") --app-dir $AppDst
if ($LASTEXITCODE -ne 0) { throw "verify-wechat-decrypt-assets.py failed: WeChat decrypt worker page missing or WASM binaries bundled" }

if (-not $SkipPython) {
    Write-Host "==> Creating bundled Python venv (this may take several minutes)..."
    & $BuildPython -m venv $PythonDst
    $pip = Join-Path $PythonDst "Scripts\pip.exe"
    $python = Join-Path $PythonDst "Scripts\python.exe"
    # Avoid pip self-upgrade lock on Windows; slow networks need long timeouts (PyPI).
    $env:PIP_DEFAULT_TIMEOUT = "600"
    $prevEap = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    & $python -m pip install --upgrade pip wheel
    if ($LASTEXITCODE -ne 0) { throw "pip upgrade failed with exit code $LASTEXITCODE" }
    & $python -m pip install --default-timeout=600 -r (Join-Path $RepoRoot "requirements-desktop-bundle.txt")
    if ($LASTEXITCODE -ne 0) { throw "pip install requirements-desktop-bundle failed with exit code $LASTEXITCODE" }
    $ErrorActionPreference = $prevEap
    # pip prints WARNING to stderr when packages are missing; PowerShell would treat that as error
    cmd /c "`"$python`" -m pip uninstall -y simple-lama-inpainting torch torchvision >nul 2>nul"
    Copy-Item (Join-Path $RepoRoot "requirements-desktop-extras.txt") (Join-Path $AppDst "requirements-desktop-extras.txt") -Force
    Copy-Item (Join-Path $RepoRoot "requirements-desktop-bundle.txt") (Join-Path $AppDst "requirements-desktop-bundle.txt") -Force
    Copy-Item (Join-Path $PSScriptRoot "verify-bundled-python-deps.py") (Join-Path $BundleRoot "verify-bundled-python-deps.py") -Force
    Write-Host "==> Verifying bundled Python dependencies..."
    & $python (Join-Path $PSScriptRoot "verify-bundled-python-deps.py") --requirements (Join-Path $RepoRoot "requirements-desktop-bundle.txt")
    if ($LASTEXITCODE -ne 0) { throw "verify-bundled-python-deps.py failed: bundled venv is incomplete" }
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

& (Join-Path $PSScriptRoot "stage-premium-dsh-bundle.ps1") -BundleRoot $BundleRoot
& (Join-Path $PSScriptRoot "stage-huashu-art-motion.ps1") -BundleRoot $BundleRoot
$HuashuRender = Join-Path $BundleRoot "third_party\huashu-art-motion\scripts\engine\render.py"
if (-not (Test-Path $HuashuRender)) {
    throw "Huashu motion engine missing after stage (insert_motion needs it): $HuashuRender"
}

if ($IncludeEmbeddedPostgres) {
    & (Join-Path $PSScriptRoot "stage-embedded-postgres.ps1") -BundleRoot $BundleRoot
    & (Join-Path $PSScriptRoot "stage-pgvector.ps1") -BundleRoot $BundleRoot
} else {
    $PgCtl = Join-Path $BundleRoot "pgsql\bin\pg_ctl.exe"
    if (-not (Test-Path $PgCtl)) {
        Write-Host "==> No bundled PostgreSQL (pass -IncludeEmbeddedPostgres for desktop Postgres)"
    }
}

Write-Host "==> Building Tauri NSIS installer..."
Push-Location $TauriDir
try {
    $tauriArgs = @("tauri", "build")
    if (-not $env:TAURI_SIGNING_PRIVATE_KEY) {
        Write-Host "    (no TAURI_SIGNING_PRIVATE_KEY: merging bundle.createUpdaterArtifacts=false so build does not fail on updater signing)"
        $mergeCfg = Join-Path $env:TEMP "ainews-tauri-build-merge.json"
        $utf8NoBom = New-Object System.Text.UTF8Encoding $false
        [System.IO.File]::WriteAllText($mergeCfg, '{"bundle":{"createUpdaterArtifacts":false}}', $utf8NoBom)
        $tauriArgs += @("--config", $mergeCfg)
    }
    & cargo @tauriArgs
    if ($LASTEXITCODE -ne 0) {
        throw "cargo tauri build failed with exit code $LASTEXITCODE"
    }
} finally {
    Pop-Location
}

$BundleDir = Join-Path $TauriDir "target\release\bundle\nsis"
if (Test-Path $BundleDir) {
    Write-Host ""
    Write-Host "==> Build complete. Installers (newest first):"
    Get-ChildItem $BundleDir -Filter "*.exe" | Sort-Object LastWriteTime -Descending | ForEach-Object {
        Write-Host "    $($_.FullName)"
        Write-Host "    Silent install: $($_.Name) /S"
    }
} else {
    Write-Host "==> Build finished; check target\release\bundle for outputs."
}
