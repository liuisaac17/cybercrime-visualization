@echo off
rem Double-click before publishing: scans files, git history and the database for keys, runs the security tests
rem and audits the npm and Python packages. See scripts\security_check.py and docs\security.md.
set "PY=%~dp0backend\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
"%PY%" "%~dp0scripts\security_check.py" %*
set "RESULT=%ERRORLEVEL%"
pause
exit /b %RESULT%
