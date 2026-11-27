# Registers (or removes) a Windows Task Scheduler job that starts the dashboard and its live refresh, hidden,
# whenever you sign in. The dashboard is then always at http://localhost:8000 and its data keeps updating;
# start.bat just opens the browser. Runs as you, only while you are signed in; nothing is installed system-wide.
#   powershell -ExecutionPolicy Bypass -File scripts\install-dashboard-task.ps1            (or: autostart.bat)
#   powershell -ExecutionPolicy Bypass -File scripts\install-dashboard-task.ps1 -Remove    (or: autostart.bat off)
param([switch]$Remove)
$Name = "Cybercrime dashboard"
$Old = "Cybercrime dashboard refresh"        # the refresh-only task from install-refresh-task.ps1
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
if ($Remove) {
    Unregister-ScheduledTask -TaskName $Name -Confirm:$false -ErrorAction SilentlyContinue
    Write-Host "Removed task '$Name'. The dashboard no longer starts when you sign in; a running copy keeps running until you sign out."
    exit 0
}
$script = Join-Path $Root "start.ps1"
$argLine = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$script`" -Background"
$action = New-ScheduledTaskAction -Execute "powershell.exe" -Argument $argLine -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 `
    -RestartInterval (New-TimeSpan -Minutes 5) -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
Register-ScheduledTask -TaskName $Name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
if (Get-ScheduledTask -TaskName $Old -ErrorAction SilentlyContinue) {
    # this task runs the refresh too; two would only stand aside for each other
    Unregister-ScheduledTask -TaskName $Old -Confirm:$false
    Write-Host "Replaced the older refresh-only task '$Old'."
}
Start-ScheduledTask -TaskName $Name
Write-Host "Task '$Name' registered and started: the dashboard runs at http://localhost:8000 whenever you are signed in,"
Write-Host "with new posts every 10 minutes and news every 30. Turn it off with: autostart.bat off"
