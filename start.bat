@echo off
rem Double-click this file to start the dashboard and its live refresh (runs start.ps1 without changing your
rem PowerShell policy). Options: start.bat -NoRefresh, start.bat -Background. See start.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start.ps1" %*
pause
