@echo off
rem Double-click to refresh all sources and rebuild the database. Options: see update.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0update.ps1" %*
pause
