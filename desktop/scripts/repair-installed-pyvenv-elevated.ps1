param(
    [string]$PythonRoot = (Join-Path ${env:ProgramFiles} "AINews\bundle-resources\python")
)
$ErrorActionPreference = "Stop"
$script = Join-Path $PSScriptRoot "repair-installed-pyvenv.ps1"
if (-not (Test-Path $script)) { throw "missing $script" }
Start-Process powershell -ArgumentList @(
    "-NoProfile",
    "-ExecutionPolicy", "Bypass",
    "-File", $script,
    "-PythonRoot", $PythonRoot
) -Verb RunAs -Wait
Write-Host "repair-installed-pyvenv OK"