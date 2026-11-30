@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0start-platform.ps1" -Detach
if errorlevel 1 pause
