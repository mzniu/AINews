# Stop all AINews instances and wait until install targets are writable (used before NSIS overwrite).
param(
    [string[]]$ExePaths = @(),
    [int]$MaxWaitSeconds = 90
)

$ErrorActionPreference = "Stop"
$here = $PSScriptRoot

if ($ExePaths.Count -eq 0) {
    $ExePaths = @(
        (Join-Path ${env:ProgramFiles} "AINews\ainews-desktop.exe"),
        (Join-Path $env:LOCALAPPDATA "AINews\ainews-desktop.exe")
    )
}

function Test-ExeUnlocked {
    param([string]$Path)
    if (-not (Test-Path $Path)) { return $true }
    try {
        $fs = [System.IO.File]::Open(
            $Path,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::ReadWrite,
            [System.IO.FileShare]::None
        )
        $fs.Close()
        return $true
    } catch {
        return $false
    }
}

function Get-LockingHint {
    param([string]$Path)
    $hints = @()
    Get-Process -Name ainews-desktop, AINews, web_server, web_server.bin -ErrorAction SilentlyContinue |
        ForEach-Object {
            $hints += "$($_.ProcessName) pid $($_.Id) path=$($_.Path)"
        }
    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object { $_.CommandLine -match '(?i)AINews|web_server' } |
        ForEach-Object {
            $hints += "python pid $($_.ProcessId)"
        }
    if ($hints.Count -eq 0) {
        return "File still locked: $Path (close AINews from system tray -> Quit, or reboot)."
    }
    return ($hints -join "; ")
}

# Kill the app first. taskkill does not run the process Drop hook, so a
# pg_ctl stop issued while AINews is still up can be undone, and a stop
# issued before the kill is skipped entirely once the process is forced down.
& (Join-Path $here "stop-ainews.ps1") -Aggressive -Quiet
& (Join-Path $here "stop-ainews-elevated.ps1") -Quiet
& (Join-Path $here "stop-embedded-postgres.ps1")

$deadline = (Get-Date).AddSeconds($MaxWaitSeconds)
$targets = $ExePaths | Where-Object { $_ } | Select-Object -Unique

while ((Get-Date) -lt $deadline) {
    $locked = @($targets | Where-Object { -not (Test-ExeUnlocked $_) })
    if ($locked.Count -eq 0) {
        Write-Host "Install targets unlocked."
        exit 0
    }
    Start-Sleep -Seconds 1
}

$msg = Get-LockingHint -Path $locked[0]
throw @"
Cannot install: AINews is still running or $($locked[0]) is locked.

$msg

Fix:
  1) Right-click system tray AINews icon -> Quit (do not only close the window)
  2) Run: powershell -ExecutionPolicy Bypass -File "$here\stop-ainews-elevated.ps1"
  3) Or use: powershell -ExecutionPolicy Bypass -File "$here\upgrade-ainews.ps1"
  4) Reboot, then install again
"@
