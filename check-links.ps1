# Check every link the dashboard shows (ThreatCluster stories, articles, reports, references) and say which still work.
#   check-links.bat                          every link (resumes if interrupted; a full run takes about an hour)
#   check-links.bat --site threatcluster.io  one site
#   check-links.bat --sample 20              a quick survey: 20 links per site
# Results: db\link-report.csv, and the dashboard marks pages that no longer exist. Stop the dashboard first or not: both work.
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scripts\runtime.ps1")

$rt = Resolve-Runtime -NoSetup
if (-not $rt) { Write-Host "Run start.bat once first to set things up." -ForegroundColor Red; exit 1 }
foreach ($k in $rt.Env.Keys) { Set-Item -Path ("Env:" + $k) -Value $rt.Env[$k] }
Set-Location -LiteralPath $Backend
& $rt.Exe -m app.linkcheck @args
exit $LASTEXITCODE
