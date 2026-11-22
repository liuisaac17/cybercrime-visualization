# Check every news, research, social and LinkedIn feed URL (backend\app\data\news_feeds.json) and say which work.
#   check-feeds.bat                     every enabled feed
#   check-feeds.bat --all               disabled feeds too
#   check-feeds.bat --only sophos       one feed (repeatable)
# Reads the network only; the database is not touched. Exit code 1 when any URL does not work.
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scripts\runtime.ps1")

$rt = Resolve-Runtime -NoSetup
if (-not $rt) { Write-Host "Run start.bat once first to set things up." -ForegroundColor Red; exit 1 }
foreach ($k in $rt.Env.Keys) { Set-Item -Path ("Env:" + $k) -Value $rt.Env[$k] }
Set-Location -LiteralPath $Backend
& $rt.Exe -m app.news check @args
exit $LASTEXITCODE
