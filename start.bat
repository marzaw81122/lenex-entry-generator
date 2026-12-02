@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Brak srodowiska .venv. Najpierw wykonaj: python -m venv .venv oraz pip install -r requirements.txt
    pause
    exit /b 1
)
".venv\Scripts\python.exe" "%~dp0gui_launcher.py"
pause