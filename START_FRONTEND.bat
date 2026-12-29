@echo off
title Predictive Code Assistant - Frontend
cd /d "%~dp0"

where node >nul 2>&1
if errorlevel 1 (
    echo Node.js is not installed or is not in PATH.
    echo Install Node.js LTS, reopen this window, and try again.
    pause
    exit /b 1
)

if not exist "node_modules" (
    echo Installing frontend dependencies...
    call npm install
    if errorlevel 1 (
        echo Frontend dependency installation failed.
        pause
        exit /b 1
    )
)

call npm run dev
pause
