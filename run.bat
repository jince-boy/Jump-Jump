@echo off
cd /d "%~dp0"
if exist .venv\Scripts\python.exe (
    .venv\Scripts\python.exe jump_helper.py
) else (
    python jump_helper.py
)
pause
