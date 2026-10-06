@echo off
REM Run: right-click -> Run as administrator
echo Stopping AINews...
taskkill /F /T /IM ainews-desktop.exe 2>nul
taskkill /F /T /IM AINews.exe 2>nul
taskkill /F /T /IM web_server.exe 2>nul
taskkill /F /T /IM web_server.bin 2>nul
timeout /t 3 /nobreak >nul
taskkill /F /T /IM web_server.exe 2>nul
echo Done. If web_server.exe remains, reboot once then install.
pause
