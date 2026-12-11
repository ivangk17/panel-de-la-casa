@echo off
title Mi Router - Sagemcom F@ST 3890
set "TOOL=%USERPROFILE%\router\router.ps1"
set "PS=powershell -NoProfile -ExecutionPolicy Bypass -File"

:menu
cls
echo ==========================================
echo              MI ROUTER (Wi-Fi)
echo ==========================================
echo.
echo   1. Ver quien esta conectado
echo   2. Ver ajustes del Wi-Fi
echo   3. Hacer un respaldo del router
echo   4. Verificar la clave guardada
echo   5. Reiniciar el router
echo   6. Abrir la carpeta router
echo   0. Salir
echo.
set "op="
set /p op="Elegi una opcion y apreta Enter: "

if "%op%"=="1" goto dispositivos
if "%op%"=="2" goto wifi
if "%op%"=="3" goto respaldo
if "%op%"=="4" goto verificar
if "%op%"=="5" goto reiniciar
if "%op%"=="6" goto carpeta
if "%op%"=="0" exit /b
goto menu

:dispositivos
echo.
echo Consultando el router...
%PS% "%TOOL%" dispositivos
goto fin

:wifi
echo.
echo Consultando el router...
%PS% "%TOOL%" wifi
goto fin

:respaldo
echo.
echo Guardando respaldo...
%PS% "%TOOL%" respaldo
goto fin

:verificar
echo.
%PS% "%TOOL%" verificar
goto fin

:reiniciar
echo.
echo ATENCION: internet se corta en toda la casa durante 3 a 5 minutos.
set "conf="
set /p conf="Escribi SI (en mayusculas) para reiniciar, o Enter para cancelar: "
if not "%conf%"=="SI" (
  echo Cancelado. No se reinicio nada.
  goto fin
)
%PS% "%TOOL%" reiniciar -Confirmar
goto fin

:carpeta
start "" "%USERPROFILE%\router"
goto menu

:fin
echo.
pause
goto menu
