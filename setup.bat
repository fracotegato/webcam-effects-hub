@echo off
rem Webcam Effects Hub - double-click to install everything (first run takes a few minutes).
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup.ps1" %*
echo.
pause
