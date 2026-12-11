# Panel de la casa

Un panel siempre prendido para la red de casa: quién está conectado al Wi‑Fi, la velocidad del día, el historial de conexiones, una revisión de seguridad del router y botones para reiniciarlo o cortarle internet a un equipo. Corre en una compu de la casa y se abre desde el navegador o desde una app Android.

Está hecho para el router **Sagemcom F@ST 3890** que da Personal/Fibertel en Argentina (firmware RDK-B). Con otro router, la parte que habla con el router (`router/router.ps1`) hay que adaptarla.

## Qué hace

- **Equipos conectados**, con nombres que podés editar, y aviso en la compu cuando aparece uno nuevo.
- **Botones protegidos con un PIN**: mirar lo puede cualquiera de la casa; reiniciar, cortar internet o cambiar nombres, solo la compu del panel y los equipos autorizados con el PIN (se pide una sola vez).
- **Cortarle internet** a un equipo (usa el control parental del router).
- **Reiniciar el router**, con confirmación.
- **Velocidad**: un speed test diario (Cloudflare) con gráfico e informe del mes comparado con el plan. Desde el celu, un velocímetro en vivo que mide el Wi‑Fi donde estás.
- **Mapa del Wi‑Fi**: un plano de la casa pintado según cómo llega la señal a cada ambiente (se mide desde la app del celu). El plano de tu casa va en `panel/web/plano.local.json`, que no se sube al repo; si no está, se usa uno de ejemplo.
- **Historial de conexiones**: cuándo estuvo conectado cada equipo, día por día (30 días).
- **Seguridad de la red**: revisa sin cambiar nada el acceso remoto, el cifrado del Wi‑Fi, el WPS, el UPnP (y qué puertos abrió), la DMZ, el reenvío de puertos, el firewall, los puertos del router y el DNS. Da un puntaje provisorio y se revisa sola cada 2 horas.

## Cómo está armado

```
panel/       servidor en Python (solo biblioteca estándar) + la página web (HTML/CSS/JS sin dependencias)
router/      router.ps1: login, lista de equipos, reinicio, bloqueo y lectura de ajustes del router (PowerShell)
app-celu/    app Android (Java, sin AndroidX) que muestra la misma página y, con la compu apagada, habla directo con el router
             (la página no está copiada adentro: Gradle la toma de panel/web al compilar)
tests/       pruebas automáticas: router y speed test de mentira, el panel completo y la app contra el panel
```

## Instalación (Windows)

1. Instalá **Python 3** (desde python.org).
2. Copiá `router/` a `%USERPROFILE%\router` y `panel/` a donde quieras.
3. Guardá la clave del router en el Administrador de credenciales de Windows (no queda escrita en ningún archivo):
   ```
   cmdkey /generic:router-sagemcom /user:custadmin /pass
   ```
4. Copiá `panel/config.ejemplo.json` como `panel/config.json` y ajustá el plan (`plan_mbps`) si hace falta.
5. Doble clic en `panel/instalar-panel.bat`: lo deja arrancando solo con Windows. Si Windows pregunta por el firewall, permití el acceso solo en redes privadas.
6. Abrilo en `http://localhost:8765` (o con `crear-icono.bat`, un acceso directo en el escritorio).
7. Para usar los botones desde el celu u otra compu: en el panel de la compu, en Acciones, tocá **Elegir PIN para otros equipos**. Cada equipo lo pone una vez.

Más detalles, cómo reiniciarlo y cómo sacarlo: `panel/LEEME.txt`.

### App del celu

Abrí `app-celu/` con Android Studio, cambiá en `Motor.java` la IP de la compu (`String compu = ...`) y tocá Run con el celu conectado por USB.

## Pruebas

```
python -m unittest discover -s tests -v
```

Arrancan un panel de prueba en una carpeta temporal, con un router y un speed test de mentira (no tocan tu router ni gastan internet). Si hay Java instalado, también compilan el motor de la app del celu y lo hacen hablar con el panel. En GitHub corren solas en cada cambio, y además se compila la app Android.

## Seguridad

- El panel solo responde a equipos de la red de casa y no muestra claves en ningún lado.
- Mirar lo puede cualquiera de la casa; los botones solo la compu del panel y los equipos autorizados con el PIN. El PIN se guarda con hash (PBKDF2) y cada equipo recibe una llave al azar, de la que se guarda solo el hash. Después de 5 intentos equivocados desde un equipo (o 15 en total), no deja probar por 15 minutos.
- Las acciones (reiniciar, cortar internet) piden confirmación y un encabezado propio, para que otra página no las pueda disparar.
- La app del celu guarda la clave del router en su almacenamiento privado (sin cifrar) y verifica la huella del certificado del router antes de mandarla.
- Los datos de cada casa (`panel/datos/`, `panel/config.json`) no se suben al repo.
