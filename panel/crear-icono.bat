@echo off
rem Pone en el escritorio el icono "Casa", que abre el panel en su propia ventana.
title Panel de la casa - icono en el escritorio
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\panel.ps1" icono
echo.
pause
