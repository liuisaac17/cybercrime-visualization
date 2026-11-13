# Registers (or removes) a Windows Task Scheduler job that runs refresh.ps1 in the background whenever you log on,
# so the database keeps updating without a console window.
#   powershell -ExecutionPolicy Bypass -File scripts\install-refresh-task.ps1                 (defaults: posts 10m, full 24h)
#   powershell -ExecutionPolicy Bypass -File scripts\install-refresh-task.ps1 -PostsEvery 5m -FullEvery 12h
#   powershell -ExecutionPolicy Bypass -File scripts\install-refresh-task.ps1 -Remove
param([string]$PostsEvery = "10m", [string]$FullEvery = "24h", [string]$Extra = "", [switch]$Remove)
$Name = "Cybercrime dashboard refresh"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if ($Remove) {
    Unregister-ScheduledTask -TaskName $Name -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed task '$Name'."; exit 0
}
$script = Join-Path $Root "refresh.ps1"
$argLine = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" --posts-every $PostsEvery --full-every $FullEvery $Extra"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argLine -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable
Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName $Name
Write-Host "Task '$Name' registered and started: posts every $PostsEvery, full refresh every $FullEvery."
Write-Host "Status: db\refresh-status.json (and the header of the dashboard). Remove with -Remove."
