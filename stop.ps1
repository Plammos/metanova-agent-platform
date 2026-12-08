#!/usr/bin/env pwsh
# MetaNova Stop Script - kills backend + frontend cleanly

param([switch]$Quiet)

$PID_FILE = "$PSScriptRoot\.pids"
$MONITOR_PID_FILE = "$PSScriptRoot\.monitor.pid"

function Write-Status([string]$msg, [string]$color = "Yellow") {
    if (-not $Quiet) { Write-Host $msg -ForegroundColor $color }
}

Write-Status "`n[STOP] Stopping MetaNova services..." "Yellow"

# ── Kill monitor process (start.ps1 loop) ─────────────────────────────────────
if (Test-Path $MONITOR_PID_FILE) {
    $monitorPid = (Get-Content $MONITOR_PID_FILE -ErrorAction SilentlyContinue).Trim()
    if ($monitorPid -match '^\d+$' -and [int]$monitorPid -ne $PID) {
        $proc = Get-Process -Id $monitorPid -ErrorAction SilentlyContinue
        if ($proc) {
            Write-Status "   Stopping monitor loop (PID $monitorPid)..." "DarkYellow"
            Stop-Process -Id $monitorPid -Force -ErrorAction SilentlyContinue
        }
    }
    Remove-Item $MONITOR_PID_FILE -Force -ErrorAction SilentlyContinue
}

# ── Kill tracked PIDs ──────────────────────────────────────────────────────────
if (Test-Path $PID_FILE) {
    $pidEntries = Get-Content $PID_FILE -ErrorAction SilentlyContinue
    foreach ($pidEntry in $pidEntries) {
        $pidEntry = $pidEntry.Trim()
        if ($pidEntry -match '^\d+$') {
            $proc = Get-Process -Id $pidEntry -ErrorAction SilentlyContinue
            if ($proc) {
                Write-Status "   Stopping PID $pidEntry ($($proc.ProcessName))..." "DarkYellow"
                Stop-Process -Id $pidEntry -Force -ErrorAction SilentlyContinue
            }
        }
    }
    Remove-Item $PID_FILE -Force -ErrorAction SilentlyContinue
    Write-Status "   PID file removed." "DarkGray"
}
else {
    Write-Status "   No .pids file found — scanning ports directly." "DarkGray"
}

# ── Kill any orphans on our ports (safety net) ─────────────────────────────────
$ports = @(8000, 5173)
foreach ($port in $ports) {
    $conn = Get-NetTCPConnection -LocalPort $port -State Listen -ErrorAction SilentlyContinue
    if ($conn) {
        $conn | ForEach-Object {
            $opid = $_.OwningProcess
            Write-Status "   Killing orphan on port $port (PID $opid)..." "DarkYellow"
            # Kill child processes first (uvicorn spawns worker children that hold the socket)
            Get-CimInstance Win32_Process -ErrorAction SilentlyContinue |
                Where-Object { $_.ParentProcessId -eq $opid } |
                ForEach-Object {
                    Write-Status "   Killing child process $($_.ProcessId) ($($_.Name))..." "DarkGray"
                    Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue
                }
            Stop-Process -Id $opid -Force -ErrorAction SilentlyContinue
            & taskkill /PID $opid /F /T 2>$null | Out-Null
        }
    }
}

# ── Wait for ports to actually release (Windows can hold sockets briefly) ────
$maxWait = 10
$waited = 0
while ($waited -lt $maxWait) {
    $stillBound = Get-NetTCPConnection -LocalPort 8000 -State Listen -ErrorAction SilentlyContinue
    if (-not $stillBound) { break }
    Start-Sleep -Seconds 1
    $waited++
    if ($waited -eq 1) { Write-Status "   Waiting for port 8000 to release..." "DarkGray" }
}
if ($waited -ge $maxWait) {
    Write-Status "   [WARN] Port 8000 still held after ${maxWait}s — may need manual cleanup" "Red"
}

# ── Stop any lingering PowerShell background jobs ─────────────────────────────
$jobs = Get-Job -ErrorAction SilentlyContinue | Where-Object { $_.Name -like "MetaNova*" }
if ($jobs) {
    $jobs | Stop-Job -ErrorAction SilentlyContinue
    $jobs | Remove-Job -Force -ErrorAction SilentlyContinue
    Write-Status "   Background jobs cleaned up." "DarkGray"
}

Start-Sleep -Milliseconds 500

Write-Status "[OK] All MetaNova services stopped.`n" "Green"
