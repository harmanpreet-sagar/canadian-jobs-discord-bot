<#
.SYNOPSIS
    Runs the job-alert bot forever, restarting it after a crash.

.DESCRIPTION
    Uses the virtual environment in <project>\.venv, runs `python -m jobbot`
    from the project folder, and appends everything the bot prints to
    <project>\logs\jobbot.log. If the bot exits for any reason it waits
    30 seconds and starts it again. Stop it with Ctrl+C (or end the
    scheduled task in Task Scheduler).

    This script lives in <project>\deploy; the project folder is its parent.
#>

$ErrorActionPreference = 'Continue'

# --- Locate the project, its Python and the log file ----------------------
$ProjectDir = Split-Path -Parent $PSScriptRoot
$Python     = Join-Path $ProjectDir '.venv\Scripts\python.exe'
$LogDir     = Join-Path $ProjectDir 'logs'
$LogFile    = Join-Path $LogDir 'jobbot.log'
$MaxLogMB   = 10      # rotate the log when it grows past this size
$RestartSec = 30      # pause before restarting after the bot exits

if (-not (Test-Path $Python)) {
    Write-Error "Virtual environment not found at $Python. Follow 'First run on Windows' in README.md first."
    exit 1
}
New-Item -ItemType Directory -Force -Path $LogDir | Out-Null

# Make Python write UTF-8 and flush output immediately so the log is current.
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUNBUFFERED = '1'
try { [Console]::OutputEncoding = [System.Text.Encoding]::UTF8 } catch { }

# Writes one timestamped line to the console and the log.
function Write-JobbotLog([string]$Message) {
    $line = '{0}  [start-jobbot] {1}' -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $Message
    Write-Host $line
    Add-Content -Path $LogFile -Value $line -Encoding utf8
}

# --- Main loop: run, log, restart -----------------------------------------
Set-Location $ProjectDir
while ($true) {
    # Keep one old log (jobbot.log.old) so the file never grows without limit.
    if ((Test-Path $LogFile) -and ((Get-Item $LogFile).Length -gt $MaxLogMB * 1MB)) {
        Move-Item -Force $LogFile "$LogFile.old"
    }

    Write-JobbotLog 'Starting jobbot'

    # Run the bot; merge stderr into stdout and append each line to the log.
    & $Python -m jobbot 2>&1 | ForEach-Object {
        $text = "$_"
        Write-Host $text
        Add-Content -Path $LogFile -Value $text -Encoding utf8
    }
    $code = $LASTEXITCODE

    Write-JobbotLog "jobbot exited with code $code; restarting in $RestartSec seconds"
    Start-Sleep -Seconds $RestartSec
}
