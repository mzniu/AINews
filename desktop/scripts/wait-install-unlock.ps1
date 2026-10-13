# Called from NSIS PREINSTALL: wait until main exe is not locked.
param(
    [Parameter(Mandatory = $true)]
    [string]$InstallDir,
    [int]$MaxWaitSeconds = 90
)

$ErrorActionPreference = "SilentlyContinue"
$exe = Join-Path $InstallDir "ainews-desktop.exe"
if (-not (Test-Path $exe)) { exit 0 }

$deadline = (Get-Date).AddSeconds($MaxWaitSeconds)
while ((Get-Date) -lt $deadline) {
    try {
        $fs = [System.IO.File]::Open(
            $exe,
            [System.IO.FileMode]::Open,
            [System.IO.FileAccess]::ReadWrite,
            [System.IO.FileShare]::None
        )
        $fs.Close()
        exit 0
    } catch {
        Start-Sleep -Seconds 1
    }
}
exit 1
