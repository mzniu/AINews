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
  nsExec::Exec 'taskkill /F /T /IM postgres.exe'
  Pop $0
!macroend

!macro NSIS_HOOK_PREINSTALL
  DetailPrint "Stopping any running AINews instances..."
  IfFileExists "$INSTDIR\bundle-resources\stop-ainews.ps1" 0 +2
    nsExec::ExecToLog 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$INSTDIR\bundle-resources\stop-ainews.ps1" -Quiet -Aggressive'
  Pop $0
  Sleep 3000
  !insertmacro _AinewsTaskkill
  Sleep 2000
  !insertmacro _AinewsTaskkill
  Sleep 2000
  !insertmacro _AinewsTaskkill
  Sleep 2000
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
