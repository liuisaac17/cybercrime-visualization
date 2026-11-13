@echo off
rem Double-click to keep the database updating while the dashboard runs. Options: see refresh.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0refresh.ps1" %*
pause
