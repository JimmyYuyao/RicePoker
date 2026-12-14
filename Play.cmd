@echo off
setlocal
cd /d "%~dp0" || exit /b 1
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -B -m rice_poker.guandan_play %*
) else (
    python -B -m rice_poker.guandan_play %*
)
if errorlevel 1 (
    echo Please check the Python installation and requirements.txt.
    pause
    exit /b 1
)
