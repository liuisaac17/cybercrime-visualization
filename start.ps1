# Ransomware dashboard - Windows quick start (needs only Python 3.10+).
# First run installs packages (about 1 minute); later runs start in seconds.
# Uses the bundled database db\cti.sqlite unless DATABASE_URL is set.
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scripts\runtime.ps1")

$rt = Resolve-Runtime
if (-not $rt) { exit 1 }

foreach ($k in $rt.Env.Keys) { Set-Item -Path ("Env:" + $k) -Value $rt.Env[$k] }
Set-Location -LiteralPath $Backend
$port = Get-FreePort 8000
$url = "http://localhost:$port"

Write-Host ""
Write-Host "Dashboard:  $url" -ForegroundColor Green
Write-Host "API docs:   $url/docs"
Write-Host "Keep this window open while you use the dashboard. Press Ctrl+C to stop."
Write-Host ""
Start-Job -ScriptBlock { param($u) Start-Sleep -Seconds 3; Start-Process $u } -ArgumentList $url | Out-Null
& $rt.Exe -m uvicorn app.api:app --host 127.0.0.1 --port $port
