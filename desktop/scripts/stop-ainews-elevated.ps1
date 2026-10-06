# Stop AINews with UAC elevation (kills all web_server.exe on the machine).
param([switch]$Quiet)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$inner = Join-Path $here "stop-ainews.ps1"
if (-not (Test-Path $inner)) { throw "missing $inner" }

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Test-InstallExeUnlocked {
    $exe = Join-Path ${env:ProgramFiles} "AINews\ainews-desktop.exe"
    if (-not (Test-Path $exe)) { return $true }
    try {
        $fs = [System.IO.File]::Open($exe, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
        $fs.Close()
        return $true
    } catch {
        return $false
    }
}

$argList = @(
    "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", $inner,
    "-Aggressive"
)
if ($Quiet) { $argList += "-Quiet" }

if (Test-IsAdmin) {
    if ($Quiet) {
        & $inner -Aggressive -Quiet
    } else {
        & $inner -Aggressive
    }
    $code = $LASTEXITCODE
} else {
    $proc = Start-Process powershell -ArgumentList $argList -Verb RunAs -Wait -PassThru
    if ($null -eq $proc) {
        throw "UAC cancelled — cannot stop protected backend processes."
    }
    $code = $proc.ExitCode
}

if ($code -ne 0) {
    if (Test-InstallExeUnlocked) {
        Write-Warning "Some processes may still be listed, but ainews-desktop.exe is unlocked — safe to install."
        exit 0
    }
    throw @"
Could not stop AINews backend (exit $code) and C:\Program Files\AINews\ainews-desktop.exe is still locked.

1) Task Manager (Ctrl+Shift+Esc) -> Details -> End web_server.exe (all rows)
2) If End task is greyed out: File -> Run new task -> taskkill /F /T /IM web_server.exe (check Create with admin)
3) Reboot, then run: .\install-dist-once.ps1
"@
}

if (-not $Quiet) { Write-Host "Stop OK." }
