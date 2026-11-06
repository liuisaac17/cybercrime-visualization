# Refresh everything: re-download the open GitHub datasets, pull live sources (RansomLook posts and
# wallets, Ransomwhere, the Bitcoin ledger for known ransom wallets, ThreatFox if ABUSECH_AUTH_KEY is set),
# then rebuild the derived layers (entity resolution, extraction, STIX 2.1 / TAXII, knowledge graph).
# Needs internet. Safe to re-run. Run start.bat once first so Python packages are installed.
#   update.bat                     everything
#   update.bat --no-opendata       skip the GitHub datasets (faster)
#   update.bat --skip ledger-btc   skip one live step (ransomlook, ransomwhere, ransomlook-crypto, threatfox, ledger-btc)
. (Join-Path (Split-Path -Parent $MyInvocation.MyCommand.Path) "scripts\runtime.ps1")

$rt = Resolve-Runtime -NoSetup
if (-not $rt) { Write-Host "Run start.bat once first to set things up." -ForegroundColor Red; exit 1 }
foreach ($k in $rt.Env.Keys) { Set-Item -Path ("Env:" + $k) -Value $rt.Env[$k] }
Set-Location -LiteralPath $Backend
Write-Host "Updating. This takes a few minutes; close the dashboard first if it is running." -ForegroundColor Cyan
& $rt.Exe -m app.pipeline update @args
if ($LASTEXITCODE -ne 0) { Write-Host "Update failed - see the messages above (is the internet connection up?)." -ForegroundColor Red; exit 1 }
Write-Host "Done. Start the dashboard again (start.bat) to see the new data." -ForegroundColor Green
