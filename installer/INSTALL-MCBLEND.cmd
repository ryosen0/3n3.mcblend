@echo off
chcp 65001 >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-MCBlend.ps1"
if errorlevel 1 echo Installation not completed. See the message above.
pause
