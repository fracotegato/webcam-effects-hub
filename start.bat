@echo off
rem Opens the Webcam Effects Hub panel (same as the Desktop shortcut).
cd /d "%~dp0"
if not exist ".venvs\vanish\Scripts\python.exe" (
    echo Not installed yet: run setup.bat first.
    pause
    exit /b 1
)
".venvs\vanish\Scripts\python.exe" core\hub_main.py
