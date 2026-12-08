#!/usr/bin/env pwsh
# MetaNova Startup Script
# Backend + Frontend run as child processes of THIS terminal.
# Closing the terminal (or Ctrl+C) kills everything automatically.

param()
$ErrorActionPreference = "Continue"

$PID_FILE = "$PSScriptRoot\.pids"
$MONITOR_PID_FILE = "$PSScriptRoot\.monitor.pid"
$backendDir = "$PSScriptRoot\backend"
$pythonExe = "$backendDir\.venv\Scripts\python.exe"
$frontendDir = "$PSScriptRoot\frontend"

# ── Pre-flight ─────────────────────────────────────────────────────────────────

Write-Host "[START] Starting MetaNova Platform..." -ForegroundColor Cyan

if (-not (Test-Path $pythonExe)) {
    Write-Host "   [FAIL] Python venv not found at: $pythonExe" -ForegroundColor Red
    exit 1
}

# ── Clean up any previous session ─────────────────────────────────────────────

& "$PSScriptRoot\stop.ps1" -Quiet

# Save this monitor process PID so stop.ps1 can kill it
$PID | Set-Content $MONITOR_PID_FILE

# ── Start Backend ──────────────────────────────────────────────────────────────
# -NoNewWindow: process inherits this console → dies when terminal closes
# -PassThru: returns the Process object so we can track its PID

Write-Host "`n[BACKEND] Starting FastAPI on port 8000..." -ForegroundColor Yellow

# Ensure port 8000 is free before starting
$staleConn = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
if ($staleConn) {
    $staleConn | ForEach-Object {
        $opid = $_.OwningProcess
        Write-Host "   Killing stale process on port 8000 (PID $opid)..." -ForegroundColor DarkYellow
        Stop-Process -Id $opid -Force -ErrorAction SilentlyContinue
        & taskkill /PID $opid /F /T 2>$null | Out-Null
    }
    # Wait for port to release
    $w = 0; while ($w -lt 10) {
        if (-not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)) { break }
        Start-Sleep -Seconds 1; $w++
    }
}

$backendProc = Start-Process -FilePath $pythonExe `
    -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8000" `
    -WorkingDirectory $backendDir `
    -NoNewWindow -PassThru

Write-Host "   PID: $($backendProc.Id)" -ForegroundColor Gray

# ── Start Frontend ─────────────────────────────────────────────────────────────

Write-Host "[FRONTEND] Starting Vite on port 5173..." -ForegroundColor Yellow

$frontendProc = Start-Process -FilePath "npm.cmd" `
    -ArgumentList "run", "dev" `
    -WorkingDirectory $frontendDir `
    -NoNewWindow -PassThru

Write-Host "   PID: $($frontendProc.Id)" -ForegroundColor Gray

# ── Save PIDs ──────────────────────────────────────────────────────────────────

@($backendProc.Id, $frontendProc.Id) -join "`n" | Set-Content $PID_FILE

# ── Wait for backend health check ─────────────────────────────────────────────

Write-Host "   Waiting for backend health check..." -ForegroundColor Gray

$maxAttempts = 45
$attempt = 0
$backendReady = $false

while ($attempt -lt $maxAttempts -and -not $backendReady) {
    Start-Sleep -Seconds 1
    $attempt++

    if ($backendProc.HasExited) {
        Write-Host "`n   [FAIL] Backend exited (code $($backendProc.ExitCode))" -ForegroundColor Red
        & "$PSScriptRoot\stop.ps1" -Quiet
        exit 1
    }

    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/health" -Method GET -TimeoutSec 2 -UseBasicParsing -ErrorAction Stop
        if ($r.StatusCode -eq 200) { $backendReady = $true }
    }
    catch {
        Write-Host -NoNewline "." -ForegroundColor DarkGray
    }
}

if (-not $backendReady) {
    Write-Host "`n   [FAIL] Backend failed to start within ${maxAttempts}s" -ForegroundColor Red
    & "$PSScriptRoot\stop.ps1" -Quiet
    exit 1
}

Write-Host "`n   [OK] Backend ready! (${attempt}s)" -ForegroundColor Green

# ── Ready ──────────────────────────────────────────────────────────────────────

Write-Host "`n[READY] MetaNova is running!" -ForegroundColor Green
Write-Host "   Backend:  http://localhost:8000" -ForegroundColor Cyan
Write-Host "   API Docs: http://localhost:8000/docs" -ForegroundColor Cyan
Write-Host "   Frontend: http://localhost:5173" -ForegroundColor Cyan
Write-Host "`n   Commands: .\restart.ps1  |  .\stop.ps1  |  Ctrl+C to stop`n" -ForegroundColor Yellow

# ── Resilience Configuration ───────────────────────────────────────────────────

$healthCheckSec = 30
$healthFailMax = 3
$stableAfterSec = 60
$maxRestarts = 5
$crashLogPath = "$backendDir\logs\crashes.log"

$logDir = Split-Path $crashLogPath
if (-not (Test-Path $logDir)) { New-Item -ItemType Directory -Path $logDir -Force | Out-Null }

function Write-CrashLog([string]$service, [int]$exitCode, [int]$restartCount) {
    $ts = Get-Date -Format "yyyy-MM-dd HH:mm:ss"
    $line = "[$ts] $service crashed (exit=$exitCode) restart #$restartCount"
    Add-Content -Path $crashLogPath -Value $line -ErrorAction SilentlyContinue
}

function Start-Backend {
    $proc = Start-Process -FilePath $pythonExe `
        -ArgumentList "-m", "uvicorn", "app.main:app", "--port", "8000" `
        -WorkingDirectory $backendDir `
        -NoNewWindow -PassThru
    return $proc
}

function Start-Frontend {
    $proc = Start-Process -FilePath "npm.cmd" `
        -ArgumentList "run", "dev" `
        -WorkingDirectory $frontendDir `
        -NoNewWindow -PassThru
    return $proc
}

function Test-BackendHealth {
    try {
        $r = Invoke-WebRequest -Uri "http://127.0.0.1:8000/api/health" -Method GET -TimeoutSec 3 -UseBasicParsing -ErrorAction Stop
        return ($r.StatusCode -eq 200)
    }
    catch { return $false }
}

function Save-Pids {
    @($script:backendProc.Id, $script:frontendProc.Id) -join "`n" | Set-Content $PID_FILE
}

# ── Monitor Loop ───────────────────────────────────────────────────────────────

$backendRestarts = 0
$frontendRestarts = 0
$healthFailures = 0
$lastHealthCheck = Get-Date
$backendStart = Get-Date
$frontendStart = Get-Date

try {
    while ($true) {
        $now = Get-Date

        # ── Backend crash detection ──
        if ($backendProc.HasExited) {
            $exitCode = $backendProc.ExitCode
            # -1073741510 = Windows CTRL_C_EVENT (intentional stop)
            # 0, 3 = Uvicorn watchfiles graceful reload (NOT a crash)
            if ($exitCode -eq -1073741510 -or $exitCode -eq -1) {
                Write-Host "`n[INFO] Backend stopped (exit: $exitCode — planned stop/terminal close)" -ForegroundColor DarkYellow
            }
            elseif ($exitCode -eq 0 -or $exitCode -eq 3) {
                Write-Host "`n[RELOAD] Backend hot-reload (exit: $exitCode) — restarting quickly..." -ForegroundColor Cyan
                # Uvicorn reload = quick restart, no crash counter, no backoff
                Start-Sleep -Seconds 2
                $backendProc = Start-Backend
                $backendStart = Get-Date
                $healthFailures = 0
                Save-Pids
                Write-Host "   [OK] Backend reloaded (PID: $($backendProc.Id))" -ForegroundColor Green
                continue
            }
            else {
                $backendRestarts++
                Write-Host "`n[CRASH] Backend stopped (exit: $exitCode) — restart $backendRestarts/$maxRestarts" -ForegroundColor Red
                Write-CrashLog "backend" $exitCode $backendRestarts
            }

            if ($backendRestarts -ge $maxRestarts) {
                Write-Host "[FATAL] Backend crash loop - $maxRestarts restarts reached. Stopping all." -ForegroundColor Magenta
                break
            }

            $backoff = [math]::Min(30, [math]::Pow(2, $backendRestarts))
            Write-Host "   Restarting backend in ${backoff}s..." -ForegroundColor Yellow
            Start-Sleep -Seconds $backoff

            Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue |
            ForEach-Object {
                $opid = $_.OwningProcess
                # Kill child processes first (uvicorn workers hold the socket)
                Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
                    Where-Object { $_.ParentProcessId -eq $opid } |
                    ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }
                Stop-Process -Id $opid -Force -ErrorAction SilentlyContinue
                & taskkill /PID $opid /F /T 2>$null | Out-Null
            }
            # Wait for port to release
            $w = 0; while ($w -lt 5) {
                if (-not (Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue)) { break }
                Start-Sleep -Seconds 1; $w++
            }

            $backendProc = Start-Backend
            $backendStart = Get-Date
            $healthFailures = 0
            Save-Pids
            Write-Host "   [OK] Backend restarted (PID: $($backendProc.Id))" -ForegroundColor Green
        }

        # ── Frontend crash detection ──
        if ($frontendProc.HasExited) {
            $exitCode = $frontendProc.ExitCode
            # -1073741510 = Windows CTRL_C_EVENT (intentional kill/terminal close) — not a real crash
            if ($exitCode -eq -1073741510 -or $exitCode -eq -1) {
                Write-Host "`n[INFO] Frontend stopped (exit: $exitCode — likely terminal close or planned stop)" -ForegroundColor DarkYellow
                # Still restart it, but don't increment crash counter
            }
            else {
                $frontendRestarts++
                Write-Host "`n[CRASH] Frontend stopped (exit: $exitCode) — restart $frontendRestarts/$maxRestarts" -ForegroundColor Red
                Write-CrashLog "frontend" $exitCode $frontendRestarts

                if ($frontendRestarts -ge $maxRestarts) {
                    Write-Host "[FATAL] Frontend crash loop. Stopping all." -ForegroundColor Magenta
                    break
                }
            }

            $backoff = if ($frontendRestarts -gt 0) { [math]::Min(30, [math]::Pow(2, $frontendRestarts)) } else { 2 }
            Start-Sleep -Seconds $backoff

            # Kill anything still on port 5173 (causes exit=255 if port is busy on restart)
            Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue |
            ForEach-Object {
                $opid = $_.OwningProcess
                Stop-Process -Id $opid -Force -ErrorAction SilentlyContinue
                & taskkill /PID $opid /F /T 2>$null | Out-Null
            }
            # Wait for port to release
            $w = 0; while ($w -lt 5) {
                if (-not (Get-NetTCPConnection -LocalPort 5173 -State Listen -ErrorAction SilentlyContinue)) { break }
                Start-Sleep -Seconds 1; $w++
            }

            $frontendProc = Start-Frontend
            $frontendStart = Get-Date
            Save-Pids
            Write-Host "   [OK] Frontend restarted (PID: $($frontendProc.Id))" -ForegroundColor Green
        }

        # ── Periodic health check ──
        if (($now - $lastHealthCheck).TotalSeconds -ge $healthCheckSec) {
            $lastHealthCheck = $now
            if (-not (Test-BackendHealth)) {
                $healthFailures++
                Write-Host "[HEALTH] Backend check failed ($healthFailures/$healthFailMax)" -ForegroundColor DarkYellow
                if ($healthFailures -ge $healthFailMax -and -not $backendProc.HasExited) {
                    Write-Host "[HEALTH] Force-restarting unresponsive backend..." -ForegroundColor Red
                    Stop-Process -Id $backendProc.Id -Force -ErrorAction SilentlyContinue
                }
            }
            else {
                if ($healthFailures -gt 0) { Write-Host "[HEALTH] Backend recovered" -ForegroundColor Green }
                $healthFailures = 0
            }
        }

        # ── Reset restart counters after stable uptime ──
        if ($backendRestarts -gt 0 -and ($now - $backendStart).TotalSeconds -ge $stableAfterSec) { $backendRestarts = 0 }
        if ($frontendRestarts -gt 0 -and ($now - $frontendStart).TotalSeconds -ge $stableAfterSec) { $frontendRestarts = 0 }

        Start-Sleep -Seconds 2
    }
}
finally {
    Write-Host "`n[STOP] Stopping services..." -ForegroundColor Yellow
    Remove-Item $MONITOR_PID_FILE -Force -ErrorAction SilentlyContinue
    & "$PSScriptRoot\stop.ps1" -Quiet
    Write-Host "[OK] All services stopped." -ForegroundColor Green
}
