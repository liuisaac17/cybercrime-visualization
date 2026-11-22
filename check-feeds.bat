@echo off
rem Double-click to check that every news feed URL in backend\app\data\news_feeds.json works. Options: see check-feeds.ps1.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0check-feeds.ps1" %*
pause
