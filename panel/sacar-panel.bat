@echo off
rem Apaga el panel y hace que ya no arranque con Windows. No borra nada.
title Panel de la casa - sacar
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\panel.ps1" sacar
echo.
pause
