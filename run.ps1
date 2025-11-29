<#
run.ps1

Interactive helper to start the agents and web UI.
- Prompts for API keys and sets them for the current session
- Starts `main_new.py` and `web_ui.py` as separate background processes
- Prints PIDs and waits for Enter to stop them

Usage: Right-click -> Run with PowerShell, or from an elevated PowerShell prompt:
  .\run.ps1

Notes:
- This script sets environment variables for the current session only.
- Ensure you installed dependencies (`pip install -r requirements.txt`) and activated a venv if desired.
#>

Set-StrictMode -Version Latest

function Prompt-ForKey($name) {
    $val = Read-Host -Prompt "Enter $name (leave blank to skip)"
    return $val
}

function Load-DotEnv($path) {
    $loaded = @{}
    if (-not (Test-Path $path)) { return $loaded }
    $lines = Get-Content $path -ErrorAction SilentlyContinue
    foreach ($line in $lines) {
        $l = $line.Trim()
        if ($l -eq '' -or $l.StartsWith('#')) { continue }
        if ($l -notmatch '=') { continue }
        $parts = $l.Split('=',2)
        $k = $parts[0].Trim()
        $v = $parts[1].Trim()
        # strip surrounding quotes if present
        if ($v.StartsWith('"') -and $v.EndsWith('"')) { $v = $v.Substring(1,$v.Length-2) }
        if ($v.StartsWith("'") -and $v.EndsWith("'")) { $v = $v.Substring(1,$v.Length-2) }
        # set environment variable dynamically
        Set-Item -Path "Env:$k" -Value $v
        $loaded[$k] = $v
    }
    return $loaded
}

Write-Host "Starting agent environment helper..." -ForegroundColor Cyan

# Ensure python is available
try {
    $py = Get-Command python -ErrorAction Stop
} catch {
    Write-Host "Python not found on PATH. Install Python 3.10+ and ensure 'python' is on PATH." -ForegroundColor Red
    exit 1
}

$scriptDir = Split-Path -Path $MyInvocation.MyCommand.Definition -Parent
Set-Location $scriptDir

Write-Host "Project directory: $scriptDir"

# Auto-load .env if present; do not prompt the user.
$envPath = Join-Path $scriptDir '.env'
if (Test-Path $envPath) {
    Write-Host ".env file found. Loading values..." -ForegroundColor Cyan
    $loaded = Load-DotEnv $envPath
    if ($loaded.Count -gt 0) {
        Write-Host "Loaded keys: $($loaded.Keys -join ', ')" -ForegroundColor Green
    } else {
        Write-Host ".env found but no keys parsed; continuing without API keys." -ForegroundColor Yellow
    }
} else {
    Write-Host ".env not found. Continuing without API keys (the app will use empty values unless you set env vars)." -ForegroundColor Yellow
}

Write-Host "NOTE: These values are set for this PowerShell session only." -ForegroundColor Yellow

# Default: run agents in-process (skip uvicorn)
$env:SKIP_UVICORN = '1'

Write-Host "Starting `main_new.py` (agents) and `web_ui.py` (frontend)..." -ForegroundColor Green

# Start main_new.py
$mainProc = Start-Process -FilePath python -ArgumentList @('.\main_new.py') -WorkingDirectory $scriptDir -PassThru
Write-Host "Started agents: PID $($mainProc.Id)" -ForegroundColor Green

# Start web UI
$uiProc = Start-Process -FilePath python -ArgumentList @('.\web_ui.py') -WorkingDirectory $scriptDir -PassThru
Write-Host "Started web UI: PID $($uiProc.Id)" -ForegroundColor Green

Write-Host "Open http://127.0.0.1:8501 in your browser to use the chat UI." -ForegroundColor Cyan
# Try to open the default browser automatically once the UI is reachable.
Write-Host "Waiting for web UI to become available, then opening browser..." -ForegroundColor Cyan
$maxAttempts = 12
for ($i = 0; $i -lt $maxAttempts; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri 'http://127.0.0.1:8501' -UseBasicParsing -TimeoutSec 1 -ErrorAction Stop
        if ($resp.StatusCode -eq 200 -or $resp.StatusCode -eq 0) {
            Start-Process 'http://127.0.0.1:8501'
            break
        }
    } catch {
        Start-Sleep -Seconds 1
    }
    if ($i -eq ($maxAttempts - 1)) {
        # fallback: open the URL anyway
        Start-Process 'http://127.0.0.1:8501'
    }
}

Write-Host "Press ENTER to stop both processes and exit." -ForegroundColor Yellow
Read-Host | Out-Null

Write-Host "Stopping processes..." -ForegroundColor Cyan
try { Stop-Process -Id $mainProc.Id -ErrorAction SilentlyContinue } catch {}
try { Stop-Process -Id $uiProc.Id -ErrorAction SilentlyContinue } catch {}

Write-Host "All done." -ForegroundColor Green
