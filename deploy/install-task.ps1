<#
.SYNOPSIS
    Registers (or updates) a Windows scheduled task that starts the bot when you log on.

.DESCRIPTION
    Creates a task named "JobBot" for the current user. At log-on it runs
    deploy\start-jobbot.ps1 in a hidden PowerShell window. If the task itself
    fails, Task Scheduler retries it every minute. Running this script again
    simply replaces the task with the same settings (safe to re-run).

.PARAMETER StartNow
    Also start the task immediately instead of waiting for the next log-on.

.PARAMETER Uninstall
    Stop and remove the task.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File .\deploy\install-task.ps1 -StartNow
#>
param(
    [switch]$StartNow,
    [switch]$Uninstall
)

$ErrorActionPreference = 'Stop'
$TaskName = 'JobBot'

# --- Uninstall mode: remove the task and exit -----------------------------
if ($Uninstall) {
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Stop-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue
        Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
        Write-Host "Removed scheduled task '$TaskName'."
    } else {
        Write-Host "Scheduled task '$TaskName' does not exist; nothing to do."
    }
    exit 0
}

# --- Work out what to run --------------------------------------------------
$StartScript = Join-Path $PSScriptRoot 'start-jobbot.ps1'
$ProjectDir  = Split-Path -Parent $PSScriptRoot
$UserId      = "$env:USERDOMAIN\$env:USERNAME"

if (-not (Test-Path $StartScript)) {
    throw "Cannot find $StartScript"
}

# Windows PowerShell (powershell.exe) is always installed, so use it here.
$Action = New-ScheduledTaskAction `
    -Execute 'powershell.exe' `
    -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$StartScript`"" `
    -WorkingDirectory $ProjectDir

# --- When to run: at log-on of this user ----------------------------------
$Trigger = New-ScheduledTaskTrigger -AtLogOn -User $UserId

# --- Task settings ---------------------------------------------------------
# No time limit, keep running on battery, start late if a log-on was missed,
# retry every minute if the task fails, and never run two copies at once.
$Settings = New-ScheduledTaskSettingsSet `
    -ExecutionTimeLimit ([TimeSpan]::Zero) `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -RestartCount 999 `
    -RestartInterval (New-TimeSpan -Minutes 1) `
    -MultipleInstances IgnoreNew

# Run as the current user, only while logged on, without admin rights.
$Principal = New-ScheduledTaskPrincipal -UserId $UserId -LogonType Interactive -RunLevel Limited

# --- Register (-Force replaces an existing task, so re-running is safe) ---
Register-ScheduledTask `
    -TaskName $TaskName `
    -Description 'Discord job-alert bot (runs deploy\start-jobbot.ps1)' `
    -Action $Action `
    -Trigger $Trigger `
    -Settings $Settings `
    -Principal $Principal `
    -Force | Out-Null

Write-Host "Scheduled task '$TaskName' is registered for $UserId and will start at log-on."

if ($StartNow) {
    Start-ScheduledTask -TaskName $TaskName
    Write-Host "Started '$TaskName'. Log: $(Join-Path $ProjectDir 'logs\jobbot.log')"
}
