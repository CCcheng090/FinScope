@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not "%~1"=="" (
    if not exist ".venv\Scripts\python.exe" (
        echo [FinScope] Missing .venv\Scripts\python.exe
        exit /b 1
    )
    ".venv\Scripts\python.exe" "scripts\control_portal.py" %*
    exit /b %ERRORLEVEL%
)

if not exist ".venv\Scripts\pythonw.exe" (
    echo [FinScope] Missing .venv\Scripts\pythonw.exe
    pause
    exit /b 1
)

start "" ".venv\Scripts\pythonw.exe" "scripts\control_portal.py"
exit /b 0
