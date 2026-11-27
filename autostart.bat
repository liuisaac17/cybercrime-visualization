@echo off
rem Start the dashboard (and its live refresh) hidden every time you sign in to Windows.
rem   autostart.bat        turn it on (and start it now)
rem   autostart.bat off    turn it off
if /I "%~1"=="off" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-dashboard-task.ps1" -Remove
) else (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\install-dashboard-task.ps1"
)
pause
