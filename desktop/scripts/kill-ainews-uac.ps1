# One UAC prompt, then taskkill as true Administrator (required for elevated web_server.exe).
$ErrorActionPreference = "Stop"
$cmd = @"
@echo off
echo Running as Administrator...
whoami
taskkill /F /T /IM ainews-desktop.exe
taskkill /F /T /IM AINews.exe
taskkill /F /T /IM web_server.exe
taskkill /F /T /IM web_server.bin
timeout /t 2 /nobreak >nul
taskkill /F /T /IM web_server.exe
echo.
echo Remaining web_server:
tasklist /FI "IMAGENAME eq web_server.exe"
pause
"@
$bat = Join-Path $env:TEMP "ainews-kill-elevated.cmd"
Set-Content -Path $bat -Value $cmd -Encoding ASCII
Write-Host "Accept UAC to kill elevated backend processes..."
$p = Start-Process -FilePath $bat -Verb RunAs -Wait -PassThru
if ($null -eq $p) { throw "UAC cancelled." }
Remove-Item $bat -Force -ErrorAction SilentlyContinue
Write-Host "If web_server still listed above, reboot once then run install-dist-once.ps1"
