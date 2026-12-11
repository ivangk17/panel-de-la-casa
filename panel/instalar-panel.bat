@echo off
rem Pone el panel a andar y hace que arranque solo al entrar a Windows.
title Panel de la casa - instalar
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0herramientas\panel.ps1" instalar
echo.
pause
