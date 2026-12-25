# Stop AINews desktop shell and bundled backend. Use -Aggressive when elevated (kills all web_server.exe).
param(
    [switch]$Quiet,
    [switch]$Aggressive
)

$ErrorActionPreference = "SilentlyContinue"

function Write-StopMsg {
    param([string]$Text)
    if (-not $Quiet) { Write-Host $Text }
}

function Test-IsAdmin {
    $id = [Security.Principal.WindowsIdentity]::GetCurrent()
    $p = New-Object Security.Principal.WindowsPrincipal($id)
    return $p.IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
}

function Test-AinewsInstallPath {
    param([string]$Path)
    if (-not $Path) { return $false }
    return ($Path -match '(?i)(\\Program Files\\AINews\\|\\AppData\\Local\\AINews\\|\\AppData\\Roaming\\AINews\\|\\git\\AINews\\)')
}

function Stop-ProcessCim {
    param([uint32]$ProcessId)
    if ($ProcessId -eq 0) { return }
    $proc = Get-CimInstance Win32_Process -Filter "ProcessId=$ProcessId" -ErrorAction SilentlyContinue
    if ($proc) {
        $null = Invoke-CimMethod -InputObject $proc -MethodName Terminate -ErrorAction SilentlyContinue
    }
    Stop-Process -Id $ProcessId -Force -ErrorAction SilentlyContinue
    taskkill /F /T /PID $ProcessId 2>$null | Out-Null
}

function Stop-NamedProcesses {
    param(
        [string[]]$Names,
        [switch]$AnyInstance
    )
    foreach ($name in $Names) {
        Get-Process -Name $name -ErrorAction SilentlyContinue | ForEach-Object {
            $path = $_.Path
            if (-not $AnyInstance -and $name -in @("ainews-desktop", "AINews")) {
                if ($path -and -not (Test-AinewsInstallPath -Path $path)) { return }
            }
            if (-not $AnyInstance -and $name -in @("web_server", "web_server.bin")) {
                if ($path -and -not (Test-AinewsInstallPath -Path $path)) { return }
            }
            Write-StopMsg "  stop $($_.ProcessName) pid $($_.Id)"
            Stop-ProcessCim -ProcessId $_.Id
        }
    }
}

Write-StopMsg "Stopping AINews processes... (admin=$([bool](Test-IsAdmin)), aggressive=$Aggressive)"

$webServerAny = $Aggressive -or (Test-IsAdmin)

foreach ($round in 1..4) {
    taskkill /F /T /IM ainews-desktop.exe 2>$null | Out-Null
    taskkill /F /T /IM AINews.exe 2>$null | Out-Null
    taskkill /F /T /IM web_server.exe 2>$null | Out-Null
    taskkill /F /T /IM web_server.bin 2>$null | Out-Null
    # Do not taskkill postgres.exe globally — use pg_ctl via stop-embedded-postgres.ps1

    Stop-NamedProcesses -Names @("ainews-desktop", "AINews")
    if ($webServerAny) {
        Stop-NamedProcesses -Names @("web_server", "web_server.bin") -AnyInstance
        Get-CimInstance Win32_Process -Filter "Name='web_server.exe' OR Name='web_server.bin'" -ErrorAction SilentlyContinue |
            ForEach-Object {
                Write-StopMsg "  terminate $($_.Name) pid $($_.ProcessId) (cim)"
                Stop-ProcessCim -ProcessId $_.ProcessId
            }
    } else {
        Stop-NamedProcesses -Names @("web_server", "web_server.bin")
    }

    Get-CimInstance Win32_Process -Filter "Name='python.exe'" -ErrorAction SilentlyContinue |
        Where-Object {
            $_.CommandLine -match '(?i)(\\Program Files\\AINews\\|\\AppData\\Local\\AINews\\|\\AppData\\Roaming\\AINews\\|web_server\.(py|exe|bin))' -and
            $_.CommandLine -notmatch '(?i)local_vl_image_score_backfill'
        } |
        ForEach-Object {
            Write-StopMsg "  stop python pid $($_.ProcessId)"
            Stop-ProcessCim -ProcessId $_.ProcessId
        }

    Start-Sleep -Seconds 2
}

$still = @()
Get-Process -Name ainews-desktop, AINews, web_server, web_server.bin -ErrorAction SilentlyContinue | ForEach-Object {
    if ($_.Name -in @("web_server", "web_server.bin") -and $webServerAny) {
        $still += $_
    } elseif ($_.Path -and (Test-AinewsInstallPath -Path $_.Path)) {
        $still += $_
    } elseif ($_.Name -in @("web_server", "web_server.bin") -and -not $_.Path) {
        $still += $_
    } elseif ($_.Name -in @("ainews-desktop", "AINews")) {
        $still += $_
    }
}

if ($still.Count -gt 0) {
    if (-not $Quiet) {
        Write-Warning "Still running: $(($still | ForEach-Object { "$($_.ProcessName) pid $($_.Id)" }) -join ', ')"
    }
    exit 1
}

Write-StopMsg "No ainews-desktop / web_server processes remain."
& (Join-Path $PSScriptRoot "stop-embedded-postgres.ps1")
Write-StopMsg "Done."
exit 0
