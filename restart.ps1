#!/usr/bin/env pwsh
# MetaNova Restart Script — stop then start in one command

Write-Host "`n[RESTART] Restarting MetaNova Platform..." -ForegroundColor Cyan

& "$PSScriptRoot\stop.ps1" -Quiet
Start-Sleep -Seconds 1
& "$PSScriptRoot\start.ps1"
