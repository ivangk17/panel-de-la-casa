@echo off
rem Muestra una notificacion de prueba del vigilante (asi ves como llega el aviso de un equipo nuevo).
title Panel de la casa - probar aviso
powershell.exe -NoProfile -Command "try { $r=[Net.HttpWebRequest]::Create('http://127.0.0.1:8765/api/probar-aviso'); $r.Method='POST'; $r.Proxy=$null; $r.Headers.Add('X-Panel','1'); $r.ContentType='application/json'; $b=[Text.Encoding]::UTF8.GetBytes('{}'); $r.ContentLength=$b.Length; $s=$r.GetRequestStream(); $s.Write($b,0,$b.Length); $s.Close(); $x=$r.GetResponse(); $t=(New-Object IO.StreamReader($x.GetResponseStream())).ReadToEnd(); $x.Close(); if ($t -match 'ok.: true') { 'Listo: tiene que aparecer una notificacion abajo a la derecha.' } else { 'No se pudo mostrar la notificacion.' } } catch { 'El panel no respondio. Reinicialo con reiniciar-panel.bat.' }"
echo.
pause
