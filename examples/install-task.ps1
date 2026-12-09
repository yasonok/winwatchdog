# Register the watchdog as a scheduled task, so it starts at logon and
# restarts itself if it ever dies.
#
# Run it from an elevated PowerShell prompt:
#   powershell -NoProfile -ExecutionPolicy Bypass -File install-task.ps1

param(
    [string]$TaskName = "WinWatchdog",
    [string]$WatchdogScript = "C:\apps\winwatchdog\run_watchdog.py",
    [string]$ConfigFile = "C:\apps\winwatchdog\services.json",
    [string]$Python = "pythonw.exe"
)

$ErrorActionPreference = "Stop"

if (-not (Test-Path $WatchdogScript)) {
    Write-Error "Watchdog script not found: $WatchdogScript"
    exit 1
}
if (-not (Test-Path $ConfigFile)) {
    Write-Error "Config file not found: $ConfigFile"
    exit 1
}

$action = New-ScheduledTaskAction `
    -Execute $Python `
    -Argument ('"' + $WatchdogScript + '" --config "' + $ConfigFile + '"') `
    -WorkingDirectory (Split-Path -Parent $WatchdogScript)

$trigger = New-ScheduledTaskTrigger -AtLogOn

$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

Register-ScheduledTask `
    -TaskName $TaskName `
    -Action $action `
    -Trigger $trigger `
    -Settings $settings `
    -Description "Keep the configured Python services alive." `
    -Force | Out-Null

Write-Output ("scheduled task registered: " + $TaskName)
