# Fantasy Streams watchdog (Windows) - see docs/SELF_HOST.md, "Keep it running".
#
# Run every 5 minutes by a scheduled task. If the web app stops answering on
# 127.0.0.1:5000 while Docker itself is up, recreate the web container. That
# is the fix for Docker's port forward breaking after WSL or Docker Desktop
# restarts (seen 12/11/2026 after a Windows Update to WSL): the containers
# look healthy but nothing reaches them. It touches no data or volumes.
#
# Author - Jason Druckenmiller
# Created - 12/11/2026
# Updated - 12/11/2026

$ErrorActionPreference = 'Continue'
$Repo = Split-Path -Parent $PSScriptRoot
$Log = Join-Path $PSScriptRoot 'watchdog.log'
$Stamp = Join-Path $PSScriptRoot 'watchdog.last'
$Url = 'http://127.0.0.1:5000/'
$Cooldown = New-TimeSpan -Minutes 10

function Write-Log($msg) {
    "$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss') $msg" | Add-Content -Path $Log
    # Keep the log small
    if ((Get-Item $Log).Length -gt 200KB) {
        Get-Content $Log -Tail 500 | Set-Content $Log
    }
}

function Test-Site {
    try {
        $r = Invoke-WebRequest -Uri $Url -UseBasicParsing -TimeoutSec 15
        return $r.StatusCode -eq 200
    } catch {
        return $false
    }
}

if (Test-Site) { exit 0 }
Start-Sleep -Seconds 20
if (Test-Site) { exit 0 }

# Docker not up yet (starting after sign-in, or restarting): leave it alone.
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Log 'Site down, but the Docker engine is not running - waiting for it.'
    exit 0
}

# At most one recreate per cooldown, so a real fault isn't hammered.
if (Test-Path $Stamp) {
    $last = (Get-Item $Stamp).LastWriteTime
    if ((Get-Date) - $last -lt $Cooldown) {
        Write-Log 'Site still down; recreated recently, waiting.'
        exit 0
    }
}

Write-Log 'Site not answering on 127.0.0.1:5000 - recreating the web container.'
Set-Content -Path $Stamp -Value (Get-Date -Format o)
Push-Location $Repo
try {
    # Through cmd so Windows PowerShell 5.1 doesn't wrap Docker's progress
    # output (stderr) as red error records in the log.
    $out = cmd /c "docker compose up -d --force-recreate web 2>&1" | Out-String
    Write-Log ("docker compose: " + $out.Trim())
} finally {
    Pop-Location
}

Start-Sleep -Seconds 30
if (Test-Site) { Write-Log 'Back up.' } else { Write-Log 'Still down after recreate - needs a look.' }
