@echo off
rem Solo mira (no cambia nada) si Windows deja que el celu llegue al panel.
title Panel de la casa - revisar red
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\revisar-red.ps1"
echo.
pause
