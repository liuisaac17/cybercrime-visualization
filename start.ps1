# Ransomware dashboard - Windows quick start (needs only Python 3.10+).
# First run installs packages (about 1 minute); later runs start in seconds.
# Uses the bundled database db\cti.sqlite unless DATABASE_URL is set; builds it from data\raw if it is missing.
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scripts\runtime.ps1")

$rt = Resolve-Runtime
if (-not $rt) { exit 1 }

foreach ($k in $rt.Env.Keys) { Set-Item -Path ("Env:" + $k) -Value $rt.Env[$k] }
Set-Location -LiteralPath $Backend
# The database is stored with Git LFS: a ZIP download or a clone without Git LFS has a 134-byte pointer instead.
# app.dbsetup checks the file and, if it isn't a database, builds one from data\raw (a few minutes, once).
& $rt.Exe -m app.dbsetup
if ($LASTEXITCODE -ne 0) { Write-Host "The database could not be prepared; see the messages above." -ForegroundColor Red; exit 1 }
$port = Get-FreePort 8000
$url = "http://localhost:$port"

Write-Host ""
Write-Host "Dashboard:  $url" -ForegroundColor Green
Write-Host "API docs:   $url/docs"
Write-Host "Keep this window open while you use the dashboard. Press Ctrl+C to stop."
Write-Host ""
Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 3; Start-Process $u } -ArgumentList $url | Out-Null
& $rt.Exe -m uvicorn app.api:app --host 127.0.0.1 --port $port
