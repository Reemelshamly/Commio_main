@echo off
cd /d "%~dp0backend"

REM Install dependencies
pip install -r ..\..\requirements.txt

REM Start persistent TIPS server
uvicorn server:app --host 0.0.0.0 --port 8000
