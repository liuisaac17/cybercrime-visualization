# Ransomware dashboard - Windows quick start (needs only Python 3.10+).
# First run installs packages (about 1 minute); later runs start in seconds.
# Uses the bundled database db\cti.sqlite unless DATABASE_URL is set; builds it from data\raw if it is missing.
#   start.bat                 the dashboard, plus the live refresh in the background (new posts every 10 min,
#                             news every 30 min); the browser opens as soon as the dashboard answers
#   start.bat -NoRefresh      the dashboard only, on the data as it is
#   start.bat -Background     no browser, no prompts (what the sign-in task runs; see autostart.bat)
# If the dashboard is already running, start.bat just opens it.
param([switch]$NoRefresh, [switch]$Background)
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scripts\runtime.ps1")

function Test-Dashboard([string]$u) {
    try {
        $r = Invoke-WebRequest -UseBasicParsing -Uri "$u/api/meta" -TimeoutSec 2
        return ($r.StatusCode -eq 200 -and $r.Content -match '"claims"')
    } catch { return $false }
}

# Already running (a second double-click, or the sign-in task): open it instead of starting another copy.
if (Test-Dashboard "http://127.0.0.1:8000") {
    if (-not $Background) {
        Write-Host "The dashboard is already running: http://localhost:8000" -ForegroundColor Green
        Start-Process "http://localhost:8000"
    }
    exit 0
}

$rt = Resolve-Runtime
if (-not $rt) { exit 1 }

foreach ($k in $rt.Env.Keys) { Set-Item -Path ("Env:" + $k) -Value $rt.Env[$k] }
Set-Location -LiteralPath $Backend
# The database is not in git: app.dbsetup downloads the published one (db\DATABASE.json, checked by SHA-256)
# when there is none, or builds one from data\raw without network (a few minutes, once).
& $rt.Exe -m app.dbsetup
if ($LASTEXITCODE -ne 0) { Write-Host "The database could not be prepared; see the messages above." -ForegroundColor Red; exit 1 }
$port = Get-FreePort 8000
$url = "http://localhost:$port"

# The live refresh, in a hidden window. It stops by itself when this window closes (--exit-with-pid), and it
# doesn't start if another refresh already keeps the database updating (refresh.bat or the sign-in task).
if (-not $NoRefresh) {
    $log = Join-Path $Backend "refresh.log"
    Start-Process -FilePath $rt.Exe -WorkingDirectory $Backend -WindowStyle Hidden `
        -ArgumentList "-m app.scheduler --exit-with-pid $PID --log `"$log`""
}

if (-not $Background) {
    Write-Host ""
    Write-Host "Dashboard:  $url" -ForegroundColor Green
    Write-Host "API docs:   $url/docs"
    if ($NoRefresh) { Write-Host "Live refresh: off (-NoRefresh)." }
    else { Write-Host "Live refresh: on (new posts every 10 min, news every 30 min; log in backend\refresh.log)." }
    Write-Host "Keep this window open while you use the dashboard. Press Ctrl+C to stop."
    Write-Host ""
    # Open the browser the moment the dashboard answers, instead of after a fixed wait (at most a minute). Ask
    # 127.0.0.1, where the server listens: on many PCs "localhost" means the IPv6 address ::1 first, and PowerShell
    # doesn't fall back to IPv4, so every check would time out. Browsers do fall back, so they open localhost.
    Start-Job -ScriptBlock {
        param($open, $probe)
        $until = (Get-Date).AddSeconds(60)
        while ((Get-Date) -lt $until) {
            try { if ((Invoke-WebRequest -UseBasicParsing -Uri "$probe/api/meta" -TimeoutSec 2).StatusCode -eq 200) { break } } catch {}
            Start-Sleep -Milliseconds 250
        }
        Start-Process $open
    } -ArgumentList $url, "http://127.0.0.1:$port" | Out-Null
}
& $rt.Exe -m uvicorn app.api:app --host 127.0.0.1 --port $port
