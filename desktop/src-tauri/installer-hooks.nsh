; Kill running AINews before overwrite (upgrade / reinstall).
; Prevents: "Error opening file for writing: ...\ainews-desktop.exe"

!macro _AinewsTaskkill
  nsExec::Exec 'taskkill /F /T /IM ainews-desktop.exe'
  Pop $0
  nsExec::Exec 'taskkill /F /T /IM AINews.exe'
  Pop $0
  nsExec::Exec 'taskkill /F /T /IM web_server.exe'
  Pop $0
  nsExec::Exec 'taskkill /F /T /IM web_server.bin'
  Pop $0
!macroend

!macro _AinewsRunStopScript
  Exch $0
  IfFileExists "$0" 0 +3
    DetailPrint "Running stop script: $0"
    nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$0" -Quiet -Aggressive'
    Pop $1
  Pop $0
!macroend

!macro _AinewsWaitForUnlock
  DetailPrint "Waiting for ainews-desktop.exe to be unlocked..."
  IfFileExists "$INSTDIR\bundle-resources\wait-install-unlock.ps1" 0 wait_skip
    nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\bundle-resources\wait-install-unlock.ps1" -InstallDir "$INSTDIR"'
    Pop $0
    IntCmp $0 0 wait_skip 0 wait_abort
wait_abort:
  MessageBox MB_OK|MB_ICONEXCLAMATION "AINews is still running (system tray -> Quit).$\n$\nClose the app and run Setup again, or use desktop\scripts\upgrade-ainews.ps1."
  Abort
wait_skip:
!macroend

!macro NSIS_HOOK_PREINSTALL
  DetailPrint "Stopping any running AINews instances..."
  Push "$INSTDIR\bundle-resources\stop-ainews.ps1"
  !insertmacro _AinewsRunStopScript
  ReadEnvStr $R8 "LOCALAPPDATA"
  Push "$R8\AINews\bundle-resources\stop-ainews.ps1"
  !insertmacro _AinewsRunStopScript
  Sleep 2000
  !insertmacro _AinewsTaskkill
  Sleep 2000
  !insertmacro _AinewsTaskkill
  Sleep 2000
  !insertmacro _AinewsTaskkill
  Sleep 1000
  !insertmacro _AinewsWaitForUnlock
  SetOverwrite on
!macroend

!macro NSIS_HOOK_PREUNINSTALL
  DetailPrint "Stopping any running AINews instances..."
  !insertmacro _AinewsTaskkill
  Sleep 2000
  !insertmacro _AinewsTaskkill
  Sleep 1000
!macroend

!macro NSIS_HOOK_POSTINSTALL
  DetailPrint "Marking NSIS install for in-app updates..."
  FileOpen $1 "$INSTDIR\.ainews-nsis-install" w
  FileWrite $1 "nsis"
  FileClose $1
  DetailPrint "Repairing bundled Python venv (pyvenv.cfg)..."
  nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\bundle-resources\repair-installed-pyvenv.ps1" -PythonRoot "$INSTDIR\bundle-resources\python"'
  Pop $0
!macroend
