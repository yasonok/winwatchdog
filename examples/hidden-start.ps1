# Start a Python service with no window at all.
#
# pythonw.exe has no console, and DETACHED_PROCESS makes sure the child does
# not inherit one. Run this with:  powershell -NoProfile -File hidden-start.ps1

param(
    [string]$Python = "pythonw.exe",
    [string]$Script = "server.py",
    [string]$WorkingDir = ".",
    [string]$LogFile = "service-stdout.log"
)

$ErrorActionPreference = "Stop"
$detached = 0x00000008   # DETACHED_PROCESS
$noWindow = 0x08000000  # CREATE_NO_WINDOW

if (-not (Test-Path $WorkingDir)) {
    Write-Error "Working directory not found: $WorkingDir"
    exit 1
}

$logPath = Join-Path $WorkingDir $LogFile
$process = Start-Process -FilePath $Python `
    -ArgumentList $Script `
    -WorkingDirectory $WorkingDir `
    -WindowStyle Hidden `
    -RedirectStandardOutput $logPath `
    -RedirectStandardError $logPath `
    -PassThru

Write-Output ("started pid=" + $process.Id)
