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
    throw "Nuitka requires full CPython in repo venv: $BuildPythonExe (python -m venv venv && pip install -r requirements.txt)"
}
$BuildPythonExe = (Resolve-Path $BuildPythonExe).Path

$bundledPy = Join-Path (Split-Path $AppDir -Parent) "python\Scripts\python.exe"
if (Test-Path $bundledPy) {
    $bv = & $bundledPy -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    $ev = & $BuildPythonExe -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}')"
    if ($bv -ne $ev) {
        throw "Bundled Python $bv must match build venv $ev for Nuitka runtime compatibility"
    }
}

$entry = Join-Path $RepoRoot "web_server.py"
if (-not (Test-Path $entry)) {
    throw "Nuitka build requires web_server.py at $entry"
}

$outputDir = Join-Path $RepoRoot "build\nuitka-release"
$nuitkaReq = Join-Path $RepoRoot "requirements-nuitka-build.txt"
$buildScript = Join-Path $RepoRoot "scripts\nuitka_build_first_party.py"

Write-Host "==> Nuitka compile (no Python sources in install app tree)"
Write-Host "    App:         $AppDir"
Write-Host "    Build Python: $BuildPythonExe"

Remove-Item Env:PYTHONHOME -ErrorAction SilentlyContinue
Remove-Item Env:NUITKA_PYTHONPATH -ErrorAction SilentlyContinue

$prevEap = $ErrorActionPreference
$ErrorActionPreference = 'Continue'
& $BuildPythonExe -m pip install -r $nuitkaReq 2>&1 | Out-Null
$ErrorActionPreference = $prevEap
if ($LASTEXITCODE -ne 0) { throw "pip install nuitka build deps failed" }

& $BuildPythonExe $buildScript `
    --entry $entry `
    --output-dir $outputDir `
    --python $BuildPythonExe `
    --install-to $AppDir `
    --strip-sources `
    --verify `
    --compile-cwd $RepoRoot

if ($LASTEXITCODE -ne 0) { throw "Nuitka build failed" }

Write-Host "==> Nuitka app bundle ready (web_server.exe, no .py under app/)"
