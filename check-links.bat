@echo off
rem Double-click to check that every link the dashboard shows still opens a real page. Options: see check-links.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0check-links.ps1" %*
pause
