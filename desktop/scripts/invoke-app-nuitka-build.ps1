# Compile staged app with Nuitka; install web_server.exe and remove all app .py sources.
param(
    [Parameter(Mandatory = $true)]
    [string]$AppDir,
    [Parameter(Mandatory = $true)]
    [string]$RepoRoot,
    [string]$BuildPythonExe = ""
)

$ErrorActionPreference = "Stop"
$AppDir = (Resolve-Path $AppDir).Path
$RepoRoot = (Resolve-Path $RepoRoot).Path

if (-not $BuildPythonExe) {
    $BuildPythonExe = Join-Path $RepoRoot "venv\Scripts\python.exe"
}
if (-not (Test-Path $BuildPythonExe)) {
    $fallback = Join-Path $env:LOCALAPPDATA "Programs\Python\Python311\python.exe"
    if (Test-Path $fallback) {
        $BuildPythonExe = $fallback
    } else {
        throw "Build Python not found (repo venv or $fallback). Install Python 3.11+ or pass -BuildPythonExe"
    }
}
$BuildPythonExe = (Resolve-Path $BuildPythonExe).Path

$bundledPy = Join-Path (Split-Path $AppDir -Parent) "python\Scripts\python.exe"
if (Test-Path $bundledPy) {
    $bv = & $bundledPy -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    $ev = & $BuildPythonExe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($bv -ne $ev) {
        throw "Bundled Python $bv must match build venv $ev for Nuitka runtime compatibility"
    }
    # The compiled binary drives Playwright with the build venv's version, which decides the
    # chromium-<rev> folder it looks for; it must match the browsers staged with the bundle.
    $pwVersionCmd = "from importlib.metadata import version; print(version('playwright'))"
    $bundledPw = & $bundledPy -c $pwVersionCmd
    $buildPw = & $BuildPythonExe -c $pwVersionCmd
    if ($bundledPw -and $bundledPw -ne $buildPw) {
        Write-Host "==> Aligning build venv playwright $buildPw -> $bundledPw (bundled)"
        $prevEap = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        & $BuildPythonExe -m pip install "playwright==$bundledPw" 2>&1 | Out-Host
        $ErrorActionPreference = $prevEap
        $buildPw = & $BuildPythonExe -c $pwVersionCmd
        if ($buildPw -ne $bundledPw) {
            throw "Build venv playwright $buildPw must match bundled playwright $bundledPw"
        }
    }
}

$entry = Join-Path $RepoRoot "web_server.py"
if (-not (Test-Path $entry)) {
    throw "Nuitka build requires web_server.py at $entry"
}

$outputDir = Join-Path $RepoRoot "build\nuitka-release"
$nuitkaReq = Join-Path $RepoRoot "requirements-nuitka-build.txt"
$buildScript = Join-Path $RepoRoot "scripts\nuitka_build_first_party.py"

Write-Host "==> Pack interpreter backend (bundled CPython + web_server_entry.py; no Nuitka accelerated)"
Write-Host "    App:         $AppDir"
Write-Host "    Build Python: $BuildPythonExe"

Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Remove-Item Env:NUITKA_PYTHONPATH -ErrorAction SilentlyContinue

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $BuildPythonExe -m pip install -r $nuitkaReq 2>&1 | Out-Null
$ErrorActionPreference = $prevEap
if ($LASTEXITCODE -ne 0) { throw "pip install nuitka build deps failed" }

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $BuildPythonExe $buildScript `
    --interpreter-backend `
    --entry $entry `
    --output-dir $outputDir `
    --python $BuildPythonExe `
    --install-to $AppDir `
    --strip-sources `
    --verify `
    --compile-cwd $RepoRoot 2>&1 | Out-Host
$nuitkaExit = $LASTEXITCODE
$ErrorActionPreference = $prevEap
if ($nuitkaExit -ne 0) { throw "Interpreter backend packaging failed" }

Write-Host "==> App bundle ready (web_server.py launcher + web_server_entry.py)"
