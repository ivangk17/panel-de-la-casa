@echo off
title Router - leer paginas (solo lectura)
rem Guarda algunas paginas del router para revisarlas (no cambia nada; las claves quedan tapadas).
rem Antes le pide al panel que no consulte el router por 15 minutos, para no pisar la sesion.
powershell.exe -NoProfile -Command "try { $r=[Net.HttpWebRequest]::Create('http://127.0.0.1:8765/api/pausa-router'); $r.Method='POST'; $r.Proxy=$null; $r.Headers.Add('X-Panel','1'); $r.ContentType='application/json'; $b=[Text.Encoding]::UTF8.GetBytes('{}'); $r.ContentLength=$b.Length; $s=$r.GetRequestStream(); $s.Write($b,0,$b.Length); $s.Close(); $r.GetResponse().Close(); 'Panel en pausa 15 minutos.' } catch { 'El panel no respondio (sigo igual).' }"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0router.ps1" paginas -Paginas "managed_devices_add_computer_blocked.php,managed_devices_add_computer_allowed.php,managed_devices.php"
echo.
pause
