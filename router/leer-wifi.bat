@echo off
title Router - leer el Wi-Fi (solo lectura)
rem Guarda las paginas del Wi-Fi del router (potencia, canal, redes vecinas, extensores) para revisarlas.
rem No cambia nada en el router; las claves quedan tapadas.
rem Antes le pide al panel que no consulte el router, para no pisar la sesion, y al final lo deja seguir.
powershell.exe -NoProfile -Command "try { $r=[Net.HttpWebRequest]::Create('http://127.0.0.1:8765/api/pausa-router'); $r.Method='POST'; $r.Proxy=$null; $r.Headers.Add('X-Panel','1'); $r.ContentType='application/json'; $b=[Text.Encoding]::UTF8.GetBytes('{}'); $r.ContentLength=$b.Length; $s=$r.GetRequestStream(); $s.Write($b,0,$b.Length); $s.Close(); $r.GetResponse().Close(); 'Panel en pausa mientras leo el router.' } catch { 'El panel no respondio (sigo igual).' }"
timeout /t 8 /nobreak >nul
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0router.ps1" paginas -Paginas "wireless_network_configuration.php,wireless_network_configuration_edit.php?id=1,wireless_network_configuration_edit.php?id=2,wifi.php,connection_status.php,range_extenders.php,wifi_mesh.php"
powershell.exe -NoProfile -Command "try { $r=[Net.HttpWebRequest]::Create('http://127.0.0.1:8765/api/actualizar'); $r.Method='POST'; $r.Proxy=$null; $r.Headers.Add('X-Panel','1'); $r.ContentType='application/json'; $b=[Text.Encoding]::UTF8.GetBytes('{}'); $r.ContentLength=$b.Length; $s=$r.GetRequestStream(); $s.Write($b,0,$b.Length); $s.Close(); $r.GetResponse().Close(); 'Panel: vuelve a consultar el router.' } catch { 'El panel no respondio.' }"
echo.
echo Listo. Ya podes cerrar esta ventana.
pause
