# Keep the database fresh while the dashboard is running (no need to close it).
#   refresh.bat                                 posts every 10 min, news feeds every 30 min, full rebuild every 24 h
#   refresh.bat --news-every 15m                read the news, blog, social and LinkedIn feeds more often
#   refresh.bat --posts-every 2m --full-every 6h
#   refresh.bat --once posts                    one incremental pull, then exit
#   refresh.bat --once full                     one full refresh (like update.bat) without stopping the dashboard
#   refresh.bat --full-every 0                  posts only, never the full rebuild
# Options after the interval flags are passed to the full refresh: --no-opendata, --skip ledger-btc, ...
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scripts\runtime.ps1")

$rt = Resolve-Runtime -NoSetup
if (-not $rt) { Write-Host "Run start.bat once first to set things up." -ForegroundColor Red; exit 1 }
foreach ($k in $rt.Env.Keys) { Set-Item -Path ("Env:" + $k) -Value $rt.Env[$k] }
Set-Location -LiteralPath $Backend
& $rt.Exe -m app.scheduler @args
exit $LASTEXITCODE
