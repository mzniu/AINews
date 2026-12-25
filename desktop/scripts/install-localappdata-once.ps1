# Silent NSIS install to %LOCALAPPDATA%\AINews (no UAC; per-user install).
param(
    [string]$AppVersion = ""
)

$ErrorActionPreference = "Stop"
if (-not $AppVersion) {
    $verFile = Join-Path (Resolve-Path (Join-Path $PSScriptRoot "..\..")) "config\app_version.txt"
    $AppVersion = (Get-Content $verFile -Raw).Trim()
}
$InstallerPath = Join-Path $PSScriptRoot "..\dist\AINews_${AppVersion}_x64-setup.exe"
$InstallDir = Join-Path $env:LOCALAPPDATA "AINews"

if (-not (Test-Path $InstallerPath)) {
    throw "Installer not found: $InstallerPath"
}

& (Join-Path $PSScriptRoot "stop-embedded-postgres.ps1") -InstallDir $InstallDir -DataDir (Join-Path $env:APPDATA "AINews")
& (Join-Path $PSScriptRoot "stop-ainews.ps1")
Start-Sleep -Seconds 2

$launchExe = Join-Path $InstallDir "ainews-desktop.exe"
if (Test-Path $launchExe) {
    Write-Host "Waiting for $launchExe to be unlocked..."
    for ($i = 0; $i -lt 15; $i++) {
        try {
            $fs = [System.IO.File]::Open($launchExe, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
            $fs.Close()
            break
        } catch {
            Start-Sleep -Seconds 1
        }
    }
}

Write-Host "Installing AINews $AppVersion to $InstallDir (silent)..."
$proc = Start-Process -FilePath $InstallerPath -ArgumentList @("/S", "/D=$InstallDir") -Wait -PassThru
if ($null -eq $proc) {
    throw "Installer was not started."
}
if ($proc.ExitCode -ne 0) {
    throw "Installer exited with code $($proc.ExitCode)"
}

$pyRoot = Join-Path $InstallDir "bundle-resources\python"
if (Test-Path (Join-Path $pyRoot "pyvenv.cfg")) {
    & (Join-Path $PSScriptRoot "repair-installed-pyvenv.ps1") -PythonRoot $pyRoot
}

if (-not (Test-Path $launchExe)) {
    throw "Install finished but executable not found: $launchExe"
}

Write-Host "Install OK: $launchExe"
# A release build points TEMP at desktop\.nsis-tmp. The director runtime can
# only load native modules when its working directory is on C: or V:, so the
# launched app must inherit the real user temp directory.
foreach ($name in @("TEMP", "TMP")) {
    $value = [Environment]::GetEnvironmentVariable($name, "User")
    if (-not $value) {
        $value = [Environment]::GetEnvironmentVariable($name, "Machine")
    }
    if ($value) {
        Set-Item -Path "Env:$name" -Value $value
    }
}
Start-Process -FilePath $launchExe
