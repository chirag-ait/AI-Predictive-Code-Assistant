@echo off
title Predictive Code Assistant - Backend
cd /d "%~dp0backend"

if not exist ".venv\Scripts\python.exe" (
    echo Creating Python virtual environment...
    py -m venv .venv
    if errorlevel 1 python -m venv .venv
)

call ".venv\Scripts\activate.bat"
python -c "import fastapi, uvicorn, multipart" >nul 2>&1
if errorlevel 1 (
    echo Installing backend requirements...
    python -m pip install --upgrade pip
    python -m pip install -r requirements.txt
    if errorlevel 1 (
        echo Backend dependency installation failed.
        pause
        exit /b 1
    )
)

python -m uvicorn main:app --reload --host 127.0.0.1 --port 8000
pause
