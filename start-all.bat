@echo off
REM Start all Commio backends in separate windows
title Commio Backend Launcher

echo Starting TIPS Analysis Backend (port 8002)...
start "TIPS Backend" cmd /k "cd /d D:\DELL\Desktop\main_commio\commio\backend-tips\backend && python server.py"

timeout /t 3 >nul

echo Starting FastAPI Main Backend (port 8000)...
start "FastAPI Backend" cmd /k "cd /d D:\DELL\Desktop\main_commio\commio\backend && python main.py"

timeout /t 3 >nul

echo Starting Next.js Frontend (port 3000)...
start "Next.js Frontend" cmd /k "cd /d D:\DELL\Desktop\main_commio\commio && npm run dev"

echo.
echo All services started in separate windows.
echo TIPS Backend:    http://localhost:8002/health
echo FastAPI Backend: http://localhost:8000/api/health
echo Frontend:        http://localhost:3000
echo.
pause