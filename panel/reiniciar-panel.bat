@echo off
rem Apaga y vuelve a prender el panel (por si se colgo o cambiaste config.json).
title Panel de la casa - reiniciar
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\panel.ps1" reiniciar
echo.
pause
