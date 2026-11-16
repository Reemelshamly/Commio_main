#!/usr/bin/env pwsh
# Start all Commio backends in separate windows

Write-Host "Starting TIPS Analysis Backend (port 8002)..." -ForegroundColor Green
Start-Process pwsh -ArgumentList "-NoExit", "-Command", "cd 'D:\DELL\Desktop\main_commio\commio\backend-tips\backend'; python server.py" -WindowStyle Normal

Start-Sleep -Seconds 3

Write-Host "Starting FastAPI Main Backend (port 8000)..." -ForegroundColor Green
Start-Process pwsh -ArgumentList "-NoExit", "-Command", "cd 'D:\DELL\Desktop\main_commio\commio\backend'; python main.py" -WindowStyle Normal

Start-Sleep -Seconds 3

Write-Host "Starting Next.js Frontend (port 3000)..." -ForegroundColor Green
Start-Process pwsh -ArgumentList "-NoExit", "-Command", "cd 'D:\DELL\Desktop\main_commio\commio'; npm run dev" -WindowStyle Normal

Write-Host ""
Write-Host "All services started in separate windows." -ForegroundColor Cyan
Write-Host "TIPS Backend:    http://localhost:8002/health"
Write-Host "FastAPI Backend: http://localhost:8000/api/health"
Write-Host "Frontend:        http://localhost:3000"
Write-Host ""
Read-Host "Press Enter to close this window"