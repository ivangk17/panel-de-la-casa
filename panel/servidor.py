#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Panel de la casa - servidor (corre en una compu de la casa).

Que hace:
  - Pregunta al router quien esta conectado, usando la herramienta que ya existe (router\\router.ps1).
    Nunca ve ni guarda la clave del router: la herramienta la lee del Administrador de credenciales.
  - Mide la velocidad de internet una vez por dia (Cloudflare) y guarda el historial.
  - Reinicia el router solo si se confirma desde el panel.
  - Sirve la pagina del panel (instalable como app en el celu y en la compu).
  - Solo responde a equipos de la red de casa.

Archivos que usa (carpeta datos): dispositivos.json, nombres.json, vistos.json, velocidad.json,
estado-servidor.json, panel.log, panel.pid
"""
import base64
import datetime
import html
import http.client
import http.server
import ipaddress
import json
import os
import re
import shlex
import socket
import socketserver
import ssl
import statistics
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.parse
import urllib.request

VERSION = "1.0"
BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(BASE, "web")
DATOS = os.path.join(BASE, "datos")
CONFIG_PATH = os.path.join(BASE, "config.json")
os.makedirs(DATOS, exist_ok=True)

CONFIG_BASE = {
    "puerto": 8765,
    "router_script": "%USERPROFILE%\\router\\router.ps1",
    "router_url": "https://192.168.0.1",
    "minutos_entre_consultas": 5,
    "hora_speedtest": 0,
    "segundos_por_prueba": 6,
    "speedtest_base": "https://speed.cloudflare.com",
    "red_permitida": "auto",
    "acciones": [],
    "plan_mbps": 100,               # lo contratado, para el informe del mes
    "umbral_informe": 80,           # en el informe se cuentan los dias por debajo de este % del plan
    "avisar_equipos_nuevos": True,  # notificacion de Windows cuando aparece un equipo nunca visto
}
# Para mostrar notificaciones de Windows sin instalar nada: se usa la identidad de PowerShell.
AUMID = r"{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe"
CREATE_NO_WINDOW = 0x08000000 if os.name == "nt" else 0
SIN_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # los equipos de casa, siempre directo
LOCK_LOG = threading.Lock()
HISTORIAL = None  # historial de conexiones (se arma en main)


def ahora():
    return datetime.datetime.now()


def iso(dt=None):
    # con la zona horaria de la compu, para que el celu muestre bien la hora
    return (dt or ahora()).astimezone().isoformat(timespec="seconds")


def log(msg):
    linea = "[%s] %s\n" % (ahora().strftime("%Y-%m-%d %H:%M:%S"), msg)
    with LOCK_LOG:
        ruta = os.path.join(DATOS, "panel.log")
        try:
            if os.path.exists(ruta) and os.path.getsize(ruta) > 512 * 1024:
                with open(ruta, "rb") as f:
                    f.seek(-256 * 1024, os.SEEK_END)
                    cola = f.read()
                with open(ruta, "wb") as f:
                    f.write(cola)
            with open(ruta, "a", encoding="utf-8") as f:
                f.write(linea)
        except OSError:
            pass
    if sys.stdout and not sys.executable.lower().endswith("pythonw.exe"):
        try:
            print(linea, end="", flush=True)
        except Exception:
            pass


def local(texto):
    """Fecha guardada (con o sin zona) a hora local sin zona, para comparar."""
    d = datetime.datetime.fromisoformat(texto)
    return d.astimezone().replace(tzinfo=None) if d.tzinfo else d


def leer_json(nombre, defecto):
    ruta = os.path.join(DATOS, nombre)
    try:
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return defecto


def guardar_json(nombre, datos):
    ruta = os.path.join(DATOS, nombre)
    tmp = ruta + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=1)
    os.replace(tmp, ruta)


def cargar_config():
    cfg = dict(CONFIG_BASE)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg.update(json.load(f))
    except (OSError, ValueError) as e:
        log("No pude leer config.json (%s); uso valores por defecto." % e)
    cfg["router_script"] = os.path.expandvars(cfg["router_script"])
    return cfg


CFG = cargar_config()


# --------------------------------------------------------------------------------------------
# Red de casa: solo se responde a la compu misma y a equipos de la misma red
# --------------------------------------------------------------------------------------------
def ip_de_la_compu():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        host = re.sub(r"^https?://", "", CFG["router_url"]).split("/")[0].split(":")[0]
        s.connect((host, 80))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def redes_permitidas():
    redes = [ipaddress.ip_network("127.0.0.0/8"), ipaddress.ip_network("::1/128")]
    if CFG.get("red_permitida") and CFG["red_permitida"] != "auto":
        redes.append(ipaddress.ip_network(CFG["red_permitida"], strict=False))
    else:
        ip = ip_de_la_compu()
        if ip and ipaddress.ip_address(ip).is_private:
            redes.append(ipaddress.ip_network(ip + "/24", strict=False))
    return redes


# Solo para las pruebas automáticas: IPs que el panel trata como "otro equipo de la casa" aunque sean locales.
IPS_AJENAS = {x.strip() for x in os.environ.get("PANEL_IPS_AJENAS", "").split(",") if x.strip()}

REDES = redes_permitidas()
IP_COMPU = ip_de_la_compu()
RED_REVISADA = time.time()


def actualizar_red():
    """Al prender la compu la red puede tardar en estar lista (o el router le da otra IP): se vuelve a mirar."""
    global REDES, IP_COMPU, RED_REVISADA
    RED_REVISADA = time.time()
    redes, ip = redes_permitidas(), ip_de_la_compu()
    if ip != IP_COMPU:
        log("Red: la compu ahora es %s (antes %s)." % (ip, IP_COMPU))
    REDES, IP_COMPU = redes, ip


def permitido(ip_cliente):
    try:
        ip = ipaddress.ip_address(ip_cliente.split("%")[0])
        if ip.version == 6 and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if not any(ip in r for r in REDES if r.version == ip.version) and time.time() - RED_REVISADA > 15:
            actualizar_red()
        return any(ip in r for r in REDES if r.version == ip.version)
    except ValueError:
        return False


# --------------------------------------------------------------------------------------------
# Router: usa la herramienta existente router.ps1 (sin modificarla)
# --------------------------------------------------------------------------------------------
# ---------------------------------------------------------------- vigilante: avisos de equipos nuevos
CONEXIONES = {"Wi-Fi 2.4G": "Wi‑Fi 2,4 GHz", "Wi-Fi 5G": "Wi‑Fi 5 GHz", "Ethernet": "cable", "MoCA": "cable coaxil"}


def nombre_legible(d):
    n = (d.get("nombre_router") or "").strip()
    if not n or re.match(r"^[0-9a-fA-F]{2}([:-][0-9a-fA-F]{2}){5}$", n):
        return "Sin nombre (termina en %s)" % d["mac"][-5:]
    return n


def notificar(titulo, texto):
    """Notificacion de Windows; al tocarla se abre el panel. Devuelve True si se pudo mostrar."""
    archivo = os.environ.get("PANEL_NOTIFICAR_ARCHIVO")  # pruebas: se anota en vez de mostrarse
    if archivo:
        with open(archivo, "a", encoding="utf-8") as f:
            f.write(json.dumps({"titulo": titulo, "texto": texto}, ensure_ascii=False) + "\n")
        return True
    if os.name != "nt":
        return False
    url = "http://localhost:%d/" % CFG["puerto"]
    xml = ('<toast activationType="protocol" launch="%s"><visual><binding template="ToastGeneric">'
           "<text>%s</text><text>%s</text></binding></visual></toast>") % (html.escape(url), html.escape(titulo), html.escape(texto))
    b64 = base64.b64encode(xml.encode("utf-8")).decode("ascii")
    script = ("$ErrorActionPreference = 'Stop'; "
              "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null; "
              "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null; "
              "$x = New-Object Windows.Data.Xml.Dom.XmlDocument; "
              "$x.LoadXml([Text.Encoding]::UTF8.GetString([Convert]::FromBase64String('%s'))); "
              "$t = New-Object Windows.UI.Notifications.ToastNotification $x; "
              "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('%s').Show($t)") % (b64, AUMID)
    try:
        subprocess.Popen(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                         creationflags=CREATE_NO_WINDOW, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return True
    except OSError as e:
        log("No pude mostrar la notificación: %s" % e)
        return False


def avisar_nuevos(nuevos):
    avisos = leer_json("avisos.json", [])
    for d in nuevos:
        avisos.append({"fecha": iso(), "mac": d["mac"], "nombre_router": d["nombre_router"], "ip": d["ip"],
                       "conexion": d["conexion"]})
        log("Vigilante: equipo nuevo %s (%s, %s)" % (nombre_legible(d), d["ip"], d["conexion"]))
    guardar_json("avisos.json", avisos[-200:])
    if not CFG.get("avisar_equipos_nuevos", True):
        return
    if len(nuevos) == 1:
        d = nuevos[0]
        titulo = "Se conectó un equipo nuevo"
        texto = "%s, por %s. Tocá para verlo en el panel." % (nombre_legible(d), CONEXIONES.get(d["conexion"], "la red"))
    else:
        titulo = "Se conectaron %d equipos nuevos" % len(nuevos)
        texto = ", ".join(nombre_legible(d) for d in nuevos[:3]) + (" y otros" if len(nuevos) > 3 else "") + ". Tocá para verlos."
    notificar(titulo, texto)


# ---------------------------------------------------------------- mapa del wi-fi
RELLENO = os.urandom(65536)  # para la prueba de velocidad del Wi-Fi (celu <-> compu)


def archivo_plano():
    """El plano propio de la casa va en plano.local.json (no se sube al repo); si no está, se usa el de ejemplo."""
    return "plano.local.json" if os.path.isfile(os.path.join(WEB, "plano.local.json")) else "plano.json"


def plano():
    try:
        with open(os.path.join(WEB, archivo_plano()), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {"ambientes": []}


def guardar_medicion_mapa(m):
    ids = {a["id"] for a in plano().get("ambientes", [])}
    if m.get("ambiente") not in ids or m.get("banda") not in ("2,4 GHz", "5 GHz"):
        return False
    limpio = {"ambiente": m["ambiente"], "banda": m["banda"], "fecha": str(m.get("fecha") or iso())[:40]}
    for k in ("rssi", "enlace_mbps", "frecuencia_mhz", "lan_mbps", "demora_ms"):
        v = m.get(k)
        limpio[k] = round(float(v), 1) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    datos = leer_json("mapa.json", {"ambientes": {}, "historial": []})
    datos.setdefault("ambientes", {}).setdefault(limpio["ambiente"], {})[limpio["banda"]] = limpio
    datos.setdefault("historial", []).append(limpio)
    datos["historial"] = datos["historial"][-300:]
    guardar_json("mapa.json", datos)
    log("Mapa: %s (%s) señal %s dBm, Wi-Fi hasta la compu %s Mbps" % (limpio["ambiente"], limpio["banda"], limpio["rssi"], limpio["lan_mbps"]))
    return True


def datos_informe(historial, mes=None):
    """Mediciones de un mes (a hora de la compu), para el informe que se compara con el plan."""
    por_mes = {}
    for h in historial:
        try:
            m = local(h["fecha"]).strftime("%Y-%m")
        except (KeyError, ValueError):
            continue
        por_mes.setdefault(m, []).append(h)
    meses = sorted(por_mes)
    if not mes or mes not in por_mes:
        mes = meses[-1] if meses else ahora().strftime("%Y-%m")
    mediciones = sorted((dict(h, dia=local(h["fecha"]).date().isoformat()) for h in por_mes.get(mes, [])),
                        key=lambda h: local(h["fecha"]))
    return {"mes": mes, "meses": meses, "plan_mbps": CFG.get("plan_mbps"), "umbral": CFG.get("umbral_informe", 80),
            "mediciones": mediciones, "origen": "compu", "generado": iso()}


class Router:
    def __init__(self):
        self.lock = threading.Lock()
        self.datos = leer_json("dispositivos.json", {"lista": [], "actualizado": None})
        self.error = None
        self.consultando = False
        self.bloqueado_hasta = 0.0
        self.reiniciando_hasta = 0.0
        self.pausado_hasta = 0.0  # mientras alguien usa la pagina del router
        self.ultima_consulta = 0.0
        self.pedido = threading.Event()

    def _comando(self, argumentos):
        """Arma el comando. Format-Table se reemplaza por JSON para leer la lista sin parsear texto."""
        prueba = os.environ.get("PANEL_ROUTER_CMD")  # solo para pruebas
        if prueba:
            return shlex.split(prueba) + argumentos.split()
        ruta = CFG["router_script"].replace("'", "''")
        script = ("[Console]::OutputEncoding = New-Object System.Text.UTF8Encoding($false); "
                  "function global:Format-Table { param([switch]$AutoSize) "
                  "ConvertTo-Json -InputObject @($input) -Compress -Depth 3 }; "
                  "& '%s' %s" % (ruta, argumentos))
        return ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script]

    def _correr(self, argumentos, timeout=120):
        p = subprocess.run(self._comando(argumentos), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           timeout=timeout, creationflags=CREATE_NO_WINDOW, cwd=BASE)
        out = p.stdout.decode("utf-8", "replace")
        err = p.stderr.decode("utf-8", "replace")
        return p.returncode, out, err

    @staticmethod
    def _mensaje_error(rc, out, err):
        txt = out + "\n" + err
        if "rechazo el login" in txt:
            return "login", "El router rechazó el login. Revisá la clave guardada (no reintento por 15 minutos para no bloquearte)."
        if "No encontre la credencial" in txt:
            return "credencial", "No está guardada la clave del router en esta compu."
        if re.search(r"timed out|tiempo de espera|Unable to connect|No se puede conectar|actively refused", txt, re.I):
            return "red", "No pude comunicarme con el router."
        return "otro", "No pude consultar el router (código %s)." % rc

    def consultar(self, motivo="programada"):
        if time.time() < max(self.bloqueado_hasta, self.reiniciando_hasta, self.pausado_hasta):
            return
        with self.lock:
            self.consultando = True
            try:
                rc, out, err = self._correr("dispositivos")
                lineas = [l.strip() for l in out.splitlines() if l.strip().startswith("[")]
                if rc != 0 or not lineas:
                    tipo, msg = self._mensaje_error(rc, out, err)
                    self.error = msg
                    if tipo == "login":
                        self.bloqueado_hasta = time.time() + 15 * 60
                    log("Router: error al consultar (%s): %s" % (motivo, msg))
                    return
                crudo = json.loads(lineas[-1])
                if isinstance(crudo, dict):
                    crudo = [crudo]
                lista = []
                for d in crudo:
                    mac = str(d.get("MAC", "")).upper()
                    if not re.match(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$", mac):
                        continue
                    lista.append({"mac": mac, "nombre_router": str(d.get("Nombre", "")).strip(),
                                  "ip": str(d.get("IP", "")), "conexion": str(d.get("Conexion", "")),
                                  "senal": str(d.get("Senal", "")), "conectado": str(d.get("Estado", "")) == "Conectado",
                                  "bloqueado": d.get("Bloqueado") is True})
                vistos = leer_json("vistos.json", {})
                if "equipos" not in vistos:
                    vistos = {"desde": iso(), "equipos": {}}
                nuevos = []
                for d in lista:
                    if d["conectado"]:
                        if d["mac"] not in vistos["equipos"]:
                            nuevos.append(d)
                        v = vistos["equipos"].setdefault(d["mac"], {"primera_vez": iso()})
                        v["ultima_vez"] = iso()
                guardar_json("vistos.json", vistos)
                # vigilante: la primera vez (y las 2 horas siguientes) todo es "nuevo", asi que no se avisa
                if nuevos and ahora() - local(vistos["desde"]) > datetime.timedelta(hours=2):
                    avisar_nuevos(nuevos)
                self.datos = {"lista": lista, "actualizado": iso()}
                guardar_json("dispositivos.json", self.datos)
                if HISTORIAL:
                    try:
                        HISTORIAL.registrar(lista, ahora().astimezone())
                    except Exception as e:
                        log("Historial: no se pudo anotar (%s)" % e)
                self.error = None
                log("Router: %d equipos (%d conectados) [%s]" % (len(lista), sum(1 for d in lista if d["conectado"]), motivo))
            except subprocess.TimeoutExpired:
                self.error = "El router tardó demasiado en responder."
                log("Router: tiempo agotado")
            except Exception as e:
                self.error = "No pude consultar el router."
                log("Router: error inesperado: %s\n%s" % (e, traceback.format_exc()))
            finally:
                self.ultima_consulta = time.time()
                self.consultando = False

    def reiniciar(self):
        if time.time() < self.reiniciando_hasta:
            return False, "El router ya se está reiniciando."
        with self.lock:
            try:
                rc, out, err = self._correr("reiniciar -Confirmar", timeout=90)
            except subprocess.TimeoutExpired:
                return False, "El router no respondió. No sé si se reinició: esperá 5 minutos antes de volver a intentar."
            if rc == 0 and "Pedido de reinicio enviado" in out:
                self.reiniciando_hasta = time.time() + 5 * 60
                log("Router: reinicio pedido desde el panel")
                return True, "Listo: el router se está reiniciando. Internet vuelve en 3 a 5 minutos."
            tipo, msg = self._mensaje_error(rc, out, err)
            if tipo == "login":
                self.bloqueado_hasta = time.time() + 15 * 60
            log("Router: no se pudo reiniciar: %s" % msg)
            return False, "No se reinició. " + msg

    def bloquear(self, mac, nombre, bloquear):
        """Le corta (o le devuelve) internet a un equipo con el control parental del router."""
        if time.time() < self.reiniciando_hasta:
            return False, "El router se está reiniciando. Probá en unos minutos."
        if time.time() < self.bloqueado_hasta:
            return False, "El router rechazó el login hace poco. Esperá unos minutos."
        limpio = re.sub(r"[^A-Za-z0-9 _.\-]", "", nombre or "").strip()[:30] or "Equipo"
        with self.lock:
            orden = ("bloquear -Mac %s -Nombre '%s' -Confirmar" % (mac, limpio)) if bloquear else ("desbloquear -Mac %s" % mac)
            try:
                rc, out, err = self._correr(orden, timeout=90)
            except subprocess.TimeoutExpired:
                return False, "El router no respondió. Fijate en un rato si quedó como querías."
            esperado = ("Bloqueado: " if bloquear else "Desbloqueado: ") + mac
            if rc == 0 and esperado in out:
                for d in self.datos.get("lista", []):
                    if d["mac"] == mac:
                        d["bloqueado"] = bloquear
                guardar_json("dispositivos.json", self.datos)
                log("Router: %s %s" % ("bloqueado" if bloquear else "desbloqueado", mac))
                return True, None
            tipo, msg = self._mensaje_error(rc, out, err)
            if tipo == "login":
                self.bloqueado_hasta = time.time() + 15 * 60
            elif tipo == "otro":
                # el motivo que explica router.ps1 (por ejemplo, el modo del control parental)
                m = re.search(r"(El (control|router)[^\r\n]*)", out + "\n" + err)
                if m:
                    msg = m.group(1).strip()
            log("Router: no se pudo %s %s: %s" % ("bloquear" if bloquear else "desbloquear", mac, msg))
            return False, msg

    def bucle(self):
        while True:
            espera = max(60, int(CFG["minutos_entre_consultas"]) * 60)
            if time.time() - self.ultima_consulta >= espera:
                self.consultar()
            self.pedido.wait(timeout=20)
            if self.pedido.is_set():
                self.pedido.clear()
                if time.time() - self.ultima_consulta >= 30:
                    self.consultar("pedida desde el panel")


# --------------------------------------------------------------------------------------------
# Speed test diario (Cloudflare)
# --------------------------------------------------------------------------------------------
CIUDADES = {"EZE": "Buenos Aires (Ezeiza)", "COR": "Córdoba", "ROS": "Rosario", "SCL": "Santiago de Chile",
            "GRU": "San Pablo", "MVD": "Montevideo", "ASU": "Asunción", "LIM": "Lima"}


class Velocidad:
    def __init__(self):
        self.lock = threading.Lock()
        self.midiendo = False
        self.historial = leer_json("velocidad.json", [])
        self.vivo = {}  # lo que muestra el velocimetro mientras se mide

    CABECERAS = {"User-Agent": "PanelDeLaCasa/%s" % VERSION}

    @staticmethod
    def _conexion(base):
        u = urllib.parse.urlparse(base)
        if u.scheme == "https":
            return http.client.HTTPSConnection(u.hostname, u.port or 443, timeout=20, context=ssl.create_default_context())
        return http.client.HTTPConnection(u.hostname, u.port or 80, timeout=20)

    def _latencia(self, base):
        conn = self._conexion(base)
        colo = None

        def una():
            t0 = time.perf_counter()
            conn.request("GET", "/__down?bytes=0", headers=self.CABECERAS)
            r = conn.getresponse()
            r.read()
            # el centro de Cloudflare: en cf-meta-colo, o al final de cf-ray ("8a1b...-EZE")
            ray = (r.getheader("cf-ray") or "").rpartition("-")[2]
            colo = r.getheader("cf-meta-colo") or (ray if re.fullmatch(r"[A-Z]{3}", ray) else None)
            return (time.perf_counter() - t0) * 1000, colo

        try:
            una()  # la primera incluye el saludo de la conexion: no cuenta
            tiempos = []
            for _ in range(10):
                t, c = una()
                tiempos.append(t)
                self.vivo["ping"] = round(statistics.median(tiempos), 1)
                colo = colo or c
        finally:
            conn.close()
        jitter = statistics.mean(abs(a - b) for a, b in zip(tiempos, tiempos[1:]))
        return statistics.median(tiempos), jitter, colo

    def _carga(self, base, subida, segundos, hilos=4):
        contador = [0]
        lock = threading.Lock()
        inicio = time.perf_counter()
        fin = inicio + segundos + 1.5
        muestras = []
        cuerpo = os.urandom(2 * 1024 * 1024)

        def bajar():
            conn = None
            while time.perf_counter() < fin:
                try:
                    conn = conn or self._conexion(base)
                    conn.request("GET", "/__down?bytes=25000000", headers=self.CABECERAS)
                    r = conn.getresponse()
                    while time.perf_counter() < fin:
                        bloque = r.read(65536)
                        if not bloque:
                            break
                        with lock:
                            contador[0] += len(bloque)
                except (OSError, http.client.HTTPException):
                    conn = None
                    time.sleep(0.2)
            if conn:
                conn.close()

        def subir():
            conn = None
            cab = dict(self.CABECERAS, **{"Content-Type": "application/octet-stream"})
            while time.perf_counter() < fin:
                try:
                    conn = conn or self._conexion(base)
                    conn.request("POST", "/__up", body=cuerpo, headers=cab)
                    conn.getresponse().read()
                    with lock:
                        contador[0] += len(cuerpo)
                except (OSError, http.client.HTTPException):
                    conn = None
                    time.sleep(0.2)
            if conn:
                conn.close()

        hs = [threading.Thread(target=subir if subida else bajar, daemon=True) for _ in range(hilos)]
        for h in hs:
            h.start()
        while time.perf_counter() < fin:
            time.sleep(0.25)
            with lock:
                muestras.append((time.perf_counter(), contador[0]))
            # velocidad del ultimo segundo, para la aguja del velocimetro
            t1, b1 = muestras[-1]
            t0, b0 = next((m for m in reversed(muestras) if t1 - m[0] >= 1.0), muestras[0])
            if t1 > t0:
                self.vivo.update(fase="subida" if subida else "bajada", valor=round((b1 - b0) * 8 / (t1 - t0) / 1e6, 1))
        for h in hs:
            h.join(timeout=25)
        # se descarta el primer segundo y medio (arranque de las conexiones)
        utiles = [m for m in muestras if m[0] - inicio >= 1.5]
        if len(utiles) < 2:
            return 0.0
        (t0, b0), (t1, b1) = utiles[0], utiles[-1]
        return (b1 - b0) * 8 / (t1 - t0) / 1e6

    def medir(self, motivo="diaria"):
        if not self.lock.acquire(blocking=False):
            return False, "Ya se está midiendo la velocidad."
        self.midiendo = True
        self.vivo = {"n": int(time.time() * 1000), "fase": "ping"}
        try:
            base = CFG["speedtest_base"].rstrip("/")
            seg = float(CFG["segundos_por_prueba"])
            log("Velocidad: midiendo (%s)..." % motivo)
            try:
                ping, jitter, colo = self._latencia(base)
                self.vivo.update(ping=round(ping, 1), jitter=round(jitter, 1), fase="bajada", valor=0.0)
                bajada = self._carga(base, False, seg)
                self.vivo.update(bajada=round(bajada, 1), fase="subida", valor=0.0)
                subida = self._carga(base, True, seg)
                r = {"fecha": iso(), "bajada": round(bajada, 1), "subida": round(subida, 1), "ping": round(ping, 1),
                     "jitter": round(jitter, 1), "servidor": CIUDADES.get(colo, colo or ""), "motivo": motivo}
                if bajada <= 0:
                    r["error"] = "No pude medir la bajada."
            except (OSError, http.client.HTTPException, statistics.StatisticsError) as e:
                r = {"fecha": iso(), "error": "Sin conexión a internet", "motivo": motivo}
                log("Velocidad: sin conexión (%s)" % e)
            self.historial.append(r)
            self.historial = self.historial[-400:]
            guardar_json("velocidad.json", self.historial)
            self.vivo.update(fase="error" if "error" in r else "listo", resultado=r)
            log("Velocidad: %s" % json.dumps(r, ensure_ascii=False))
            return True, ("Bajada %.0f Mbps, subida %.0f Mbps." % (r.get("bajada", 0), r.get("subida", 0))) if "error" not in r else r["error"]
        finally:
            self.midiendo = False
            self.lock.release()

    def hoy_hecha(self):
        hoy = ahora().date()
        return any("error" not in h and h.get("motivo") == "diaria" and local(h["fecha"]).date() == hoy for h in self.historial)

    def bucle(self, router):
        time.sleep(int(os.environ.get("PANEL_ESPERA_INICIAL", 300)))  # deja que la compu termine de arrancar
        while True:
            try:
                if (ahora().hour >= int(CFG["hora_speedtest"]) and not self.hoy_hecha()
                        and time.time() > router.reiniciando_hasta + 120):
                    self.medir("diaria")
            except Exception as e:
                log("Velocidad: error inesperado: %s\n%s" % (e, traceback.format_exc()))
            time.sleep(300)


# --------------------------------------------------------------------------------------------
# Acciones (botones). Para sumar mas, se agregan en config.json (ver LEEME.txt)
# --------------------------------------------------------------------------------------------
ACCIONES_FIJAS = [
    {"id": "reiniciar-router", "titulo": "Reiniciar router", "tipo": "router-reiniciar", "icono": "power",
     "confirmar": "¿Reiniciar el router? Internet se corta en toda la casa durante 3 a 5 minutos.", "peligro": True},
    {"id": "medir-velocidad", "titulo": "Medir velocidad ahora", "tipo": "velocidad", "icono": "speed",
     "confirmar": "¿Medir la velocidad ahora? Tarda unos 20 segundos y usa unos 150 MB de internet."},
    {"id": "abrir-router", "titulo": "Abrir el router", "tipo": "enlace", "icono": "link", "url": None,
     "detalle": "La página del router de siempre (te pide la clave)."},
]


def acciones():
    lista = []
    for a in ACCIONES_FIJAS + list(CFG.get("acciones") or []):
        a = dict(a)
        if a["tipo"] == "enlace" and not a.get("url"):
            a["url"] = CFG["router_url"]
        lista.append(a)
    return lista


def ejecutar_accion(acc, router, velocidad):
    t = acc["tipo"]
    if t == "router-reiniciar":
        return router.reiniciar()
    if t == "velocidad":
        if velocidad.midiendo:
            return False, "Ya se está midiendo la velocidad."
        velocidad.vivo = {"n": int(time.time() * 1000), "fase": "ping"}  # que el velocimetro no muestre la anterior
        threading.Thread(target=velocidad.medir, args=("a pedido",), daemon=True).start()
        return True, "Midiendo… el resultado aparece en unos 20 segundos."
    if t == "http":
        url = acc.get("url", "")
        host = re.sub(r"^https?://", "", url).split("/")[0].split(":")[0]
        if not permitido(host):  # solo equipos de la casa (ESP32, deco...)
            return False, "La dirección de esta acción no es de la red de casa."
        try:
            datos = json.dumps(acc.get("cuerpo")).encode() if acc.get("cuerpo") is not None else (b"" if acc.get("metodo", "GET") == "POST" else None)
            req = urllib.request.Request(url, data=datos, method=acc.get("metodo", "GET"))
            with SIN_PROXY.open(req, timeout=10) as r:
                return True, acc.get("mensaje_ok") or "Hecho (%s)." % r.status
        except Exception as e:
            return False, "El equipo no respondió (%s)." % e
    if t == "comando":
        try:
            p = subprocess.run(acc["comando"], stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60,
                               creationflags=CREATE_NO_WINDOW)
            return p.returncode == 0, acc.get("mensaje_ok") or ("Hecho." if p.returncode == 0 else "Falló (código %s)." % p.returncode)
        except Exception as e:
            return False, "No se pudo ejecutar (%s)." % e
    return False, "Acción desconocida."


# --------------------------------------------------------------------------------------------
# Estado para la pagina
# --------------------------------------------------------------------------------------------
def estado(router, velocidad, cliente=None):
    nombres = leer_json("nombres.json", {})
    vistos = leer_json("vistos.json", {})
    hace_un_dia = ahora() - datetime.timedelta(days=1)
    desde = local(vistos["desde"]) if vistos.get("desde") else ahora()
    lista = []
    for d in router.datos.get("lista", []):
        e = dict(d)
        e["nombre"] = nombres.get(d["mac"]) or d["nombre_router"] or d["mac"]
        e["nombre_propio"] = d["mac"] in nombres
        # la compu del panel y el equipo que lo esta usando no se pueden bloquear (para no quedarte afuera)
        e["protegido"] = d.get("ip") in (IP_COMPU, cliente)
        pv = vistos.get("equipos", {}).get(d["mac"], {}).get("primera_vez")
        pv = local(pv) if pv else None
        # "nuevo" = aparecio por primera vez en las ultimas 24 h (y no el dia que se instalo el panel)
        e["nuevo"] = bool(pv and pv > hace_un_dia and pv > desde + datetime.timedelta(hours=2))
        lista.append(e)
    hist = [h for h in velocidad.historial if "error" not in h]
    por_dia = {}
    for h in hist:  # un valor por dia (en hora de la compu): la medicion diaria, o la ultima del dia
        dia = local(h["fecha"]).date().isoformat()
        if dia not in por_dia or h.get("motivo") == "diaria" or por_dia[dia].get("motivo") != "diaria":
            por_dia[dia] = dict(h, dia=dia)
    dias = [por_dia[k] for k in sorted(por_dia)][-30:]
    hoy = ahora().date().isoformat()
    proxima = None
    if not velocidad.hoy_hecha():
        proxima = ("hoy, desde las %d h" % CFG["hora_speedtest"]) if ahora().hour < CFG["hora_speedtest"] else "hoy, en unos minutos"
    return {
        "version": VERSION, "hora": iso(), "url_lan": "http://%s:%s" % (IP_COMPU, CFG["puerto"]) if IP_COMPU else None,
        "dispositivos": {"lista": lista, "actualizado": router.datos.get("actualizado"), "error": router.error,
                         "consultando": router.consultando,
                         "minutos_entre_consultas": CFG["minutos_entre_consultas"]},
        "velocidad": {"ultima": velocidad.historial[-1] if velocidad.historial else None,
                      "ultima_ok": hist[-1] if hist else None, "por_dia": dias,
                      "midiendo": velocidad.midiendo, "hoy": por_dia.get(hoy), "proxima": proxima,
                      "plan_mbps": CFG.get("plan_mbps")},
        "router": {"reiniciando_hasta": iso(datetime.datetime.fromtimestamp(router.reiniciando_hasta))
                   if router.reiniciando_hasta > time.time() else None},
        "acciones": [{k: a.get(k) for k in ("id", "titulo", "tipo", "icono", "confirmar", "url", "detalle", "peligro")}
                     for a in acciones()],
        "puede_bloquear": True,
        "avisos": list(reversed(leer_json("avisos.json", [])[-10:])),
    }


# --------------------------------------------------------------------------------------------
# Servidor web
# --------------------------------------------------------------------------------------------
TIPOS = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".json": "application/json; charset=utf-8", ".webmanifest": "application/manifest+json; charset=utf-8",
         ".png": "image/png", ".svg": "image/svg+xml", ".ico": "image/x-icon", ".woff2": "font/woff2"}
ESTATICOS = {"/": "index.html", "/index.html": "index.html", "/app.js": "app.js", "/estilo.css": "estilo.css",
             "/sw.js": "sw.js", "/manifest.webmanifest": "manifest.webmanifest", "/icono.svg": "icono.svg",
             "/icono-192.png": "icono-192.png", "/icono-512.png": "icono-512.png",
             "/icono-mascara-512.png": "icono-mascara-512.png",
             "/fuentes/atkinson-400.woff2": "fuentes/atkinson-400.woff2",
             "/fuentes/atkinson-700.woff2": "fuentes/atkinson-700.woff2",
             "/informe.html": "informe.html", "/informe.js": "informe.js", "/informe.css": "informe.css",
             "/historial.html": "historial.html", "/historial.js": "historial.js", "/historial.css": "historial.css",
             "/seguridad.html": "seguridad.html", "/seguridad.js": "seguridad.js", "/seguridad.css": "seguridad.css",
             "/mapa.html": "mapa.html", "/mapa.js": "mapa.js", "/mapa.css": "mapa.css", "/plano.json": "plano.json"}
CSP = ("default-src 'self'; img-src 'self' data:; style-src 'self'; font-src 'self'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'none'")


class Manejador(http.server.BaseHTTPRequestHandler):
    server_version = "PanelDeLaCasa/" + VERSION
    sys_version = ""
    router = None
    velocidad = None
    auditor = None
    acceso = None
    rechazados = {}

    def log_message(self, formato, *args):
        pass

    def _cabeceras(self, codigo, tipo, largo, cache="no-store"):
        self.send_response(codigo)
        self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(largo))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Content-Security-Policy", CSP)
        self.end_headers()

    def _json(self, codigo, datos):
        cuerpo = json.dumps(datos, ensure_ascii=False).encode("utf-8")
        self._cabeceras(codigo, TIPOS[".json"], len(cuerpo))
        self.wfile.write(cuerpo)

    def _permitido(self):
        ip = self.client_address[0]
        if permitido(ip):
            return True
        if ip not in Manejador.rechazados:
            log("Rechazado un pedido desde %s (no es de la red de casa)" % ip)
        Manejador.rechazados[ip] = Manejador.rechazados.get(ip, 0) + 1
        cuerpo = "Este panel solo se puede abrir desde la red de casa.".encode("utf-8")
        self._cabeceras(403, "text/plain; charset=utf-8", len(cuerpo))
        self.wfile.write(cuerpo)
        return False

    def _es_la_compu(self):
        ip = self.client_address[0]
        if ip in IPS_AJENAS:
            return False
        try:
            return ipaddress.ip_address(ip).is_loopback or ip == IP_COMPU
        except ValueError:
            return False

    def _autorizado(self):
        """Puede tocar botones: la compu del panel, o un equipo autorizado con el PIN."""
        if self._es_la_compu():
            return True
        return self.acceso.equipo_de(self.headers.get("X-Panel-Llave"), self.client_address[0]) is not None

    def _info_acceso(self):
        info = {"autorizado": self._autorizado(), "es_la_compu": self._es_la_compu(), "hay_pin": self.acceso.hay_pin()}
        if info["es_la_compu"]:
            info["equipos"] = self.acceso.lista()
        return info

    def do_GET(self):
        if not self._permitido():
            return
        ruta = self.path.split("?")[0]
        if ruta == "/api/estado":
            e = estado(self.router, self.velocidad, self.client_address[0])
            e["acceso"] = self._info_acceso()
            return self._json(200, e)
        if ruta == "/api/acceso":
            return self._json(200, self._info_acceso())
        if ruta == "/api/prueba-red":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            try:
                n = max(0, min(50_000_000, int((q.get("bytes") or ["0"])[0])))
            except ValueError:
                return self._json(400, {"error": "bytes inválido"})
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(n))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                while n > 0:
                    trozo = RELLENO if n >= len(RELLENO) else RELLENO[:n]
                    self.wfile.write(trozo)
                    n -= len(trozo)
            except (BrokenPipeError, ConnectionResetError):
                pass  # el celu corta cuando ya midio lo suficiente
            return None
        if ruta == "/api/mapa":
            return self._json(200, {"plano": plano(), "mediciones": leer_json("mapa.json", {"ambientes": {}, "historial": []})})
        if ruta == "/api/historial":
            return self._json(200, datos_historial(self.router))
        if ruta == "/api/seguridad":
            return self._json(200, self.auditor.estado())
        if ruta == "/api/velocimetro":
            return self._json(200, dict(self.velocidad.vivo, midiendo=self.velocidad.midiendo, donde="compu"))
        if ruta == "/api/velocidad":
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            mes = (q.get("mes") or [""])[0]
            if mes and not re.match(r"^\d{4}-\d{2}$", mes):
                return self._json(400, {"error": "mes inválido"})
            return self._json(200, datos_informe(self.velocidad.historial, mes))
        archivo = ESTATICOS.get(ruta)
        if archivo == "plano.json":
            archivo = archivo_plano()
        if not archivo:
            return self._json(404, {"error": "no existe"})
        try:
            with open(os.path.join(WEB, archivo), "rb") as f:
                cuerpo = f.read()
        except OSError:
            return self._json(404, {"error": "no existe"})
        ext = os.path.splitext(archivo)[1]
        cache = "no-cache" if ext in (".html", ".js", ".css", ".webmanifest") else "max-age=86400"
        self._cabeceras(200, TIPOS.get(ext, "application/octet-stream"), len(cuerpo), cache)
        self.wfile.write(cuerpo)

    def do_HEAD(self):
        self.do_GET()

    def do_POST(self):
        if not self._permitido():
            return
        # Defensa contra pedidos de otras paginas: header propio + mismo origen
        origen = self.headers.get("Origin")
        if self.headers.get("X-Panel") != "1" or (origen and origen.split("://")[-1] != self.headers.get("Host")):
            return self._json(403, {"error": "pedido no permitido"})
        try:
            largo = min(int(self.headers.get("Content-Length") or 0), 10000)
            datos = json.loads(self.rfile.read(largo) or b"{}")
        except (ValueError, OSError):
            return self._json(400, {"error": "pedido inválido"})
        ruta = self.path.split("?")[0]
        # ---- quién puede tocar: la compu, o un equipo autorizado con el PIN
        if ruta == "/api/acceso/entrar":
            ok, msg, llave = self.acceso.entrar(self.client_address[0], datos.get("pin"), datos.get("nombre"))
            return self._json(200 if ok else 403, {"ok": ok, "mensaje": msg, "llave": llave} if ok else {"ok": False, "mensaje": msg})
        if ruta in ("/api/acceso/pin", "/api/acceso/quitar"):
            if not self._es_la_compu():
                return self._json(403, {"ok": False, "mensaje": "Esto solo se puede hacer desde la compu del panel."})
            if ruta == "/api/acceso/pin":
                ok, msg = self.acceso.poner_pin(datos.get("pin"))
            else:
                ok, msg = self.acceso.quitar(str(datos.get("id", "")))
            return self._json(200 if ok else 400, {"ok": ok, "mensaje": msg, "acceso": self._info_acceso()})
        if not self._autorizado():
            return self._json(403, {"ok": False, "necesita_pin": True, "hay_pin": self.acceso.hay_pin(),
                                    "mensaje": "Para usar los botones desde este equipo hace falta el PIN de la casa."})
        if ruta == "/api/nombre":
            mac = str(datos.get("mac", "")).upper()
            nombre = re.sub(r"\s+", " ", str(datos.get("nombre", ""))).strip()[:40]
            if not re.match(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$", mac):
                return self._json(400, {"error": "equipo inválido"})
            nombres = leer_json("nombres.json", {})
            if nombre:
                nombres[mac] = nombre
            else:
                nombres.pop(mac, None)  # vacio = volver al nombre del router
            guardar_json("nombres.json", nombres)
            log("Nombre: %s -> %s" % (mac, nombre or "(nombre del router)"))
            return self._json(200, {"ok": True})
        if ruta == "/api/actualizar":
            self.router.pausado_hasta = 0.0  # pedirlo a mano termina la pausa
            self.router.pedido.set()
            return self._json(200, {"ok": True})
        if ruta == "/api/seguridad/revisar":
            ok = self.auditor.empezar("a pedido")
            return self._json(200, {"ok": True, "mensaje": "Revisando…" if ok else "Ya se está revisando."})
        if ruta == "/api/pausa-router":
            self.router.pausado_hasta = time.time() + 15 * 60
            log("Router: pausa de 15 minutos (abrieron la página del router).")
            return self._json(200, {"ok": True})
        if ruta == "/api/mapa":
            ok = guardar_medicion_mapa(datos)
            return self._json(200 if ok else 400, {"ok": ok} if ok else {"error": "medición inválida"})
        if ruta == "/api/probar-aviso":
            ok = notificar("Prueba del vigilante", "Así vas a ver el aviso cuando se conecte un equipo nuevo.")
            log("Vigilante: aviso de prueba (%s)" % ("mostrado" if ok else "no se pudo"))
            return self._json(200, {"ok": ok, "mensaje": "Listo: fijate abajo a la derecha de la pantalla." if ok
                                    else "No pude mostrar la notificación en esta compu."})
        if ruta == "/api/bloquear":
            mac = str(datos.get("mac", "")).upper()
            if not re.match(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$", mac):
                return self._json(400, {"error": "equipo inválido"})
            bloquear = datos.get("bloquear") is True
            equipo = next((d for d in self.router.datos.get("lista", []) if d["mac"] == mac), None)
            if bloquear and equipo and equipo.get("ip") in (IP_COMPU, self.client_address[0]):
                return self._json(200, {"ok": False, "mensaje": "No te dejo bloquear este equipo: es la compu o el equipo desde el que estás usando el panel."})
            nombres = leer_json("nombres.json", {})
            quien = nombres.get(mac) or (equipo or {}).get("nombre_router") or mac
            ok, msg = self.router.bloquear(mac, quien, bloquear)
            if ok:
                self.router.pedido.set()
                msg = ("Listo: %s quedó sin internet." if bloquear else "Listo: %s tiene internet de nuevo.") % quien
            log("Bloquear %s (%s): %s" % (mac, bloquear, msg))
            return self._json(200, {"ok": ok, "mensaje": msg})
        if ruta == "/api/accion":
            acc = next((a for a in acciones() if a["id"] == datos.get("id")), None)
            if not acc or acc["tipo"] == "enlace":
                return self._json(400, {"error": "acción inválida"})
            if acc.get("confirmar") and datos.get("confirmado") is not True:
                return self._json(400, {"error": "falta confirmar"})
            ok, msg = ejecutar_accion(acc, self.router, self.velocidad)
            log("Acción %s: %s" % (acc["id"], msg))
            return self._json(200, {"ok": ok, "mensaje": msg})
        return self._json(404, {"error": "no existe"})


class Servidor(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    # En Windows, SO_REUSEADDR dejaria que dos paneles usen el mismo puerto: ahi va sin esa opcion.
    allow_reuse_address = os.name != "nt"


def ya_corriendo(puerto):
    try:
        with SIN_PROXY.open("http://127.0.0.1:%s/api/estado" % puerto, timeout=4) as r:
            return "version" in json.loads(r.read().decode("utf-8"))
    except Exception:
        return False


def escribir_estado_servidor(router, velocidad, inicio):
    while True:
        try:
            actualizar_red()
            guardar_json("estado-servidor.json", {
                "version": VERSION, "inicio": inicio, "hora": iso(), "pid": os.getpid(), "ip": IP_COMPU,
                "puerto": CFG["puerto"], "redes_permitidas": [str(r) for r in REDES],
                "router": {"actualizado": router.datos.get("actualizado"), "error": router.error,
                           "equipos": len(router.datos.get("lista", []))},
                "velocidad": velocidad.historial[-1] if velocidad.historial else None,
                "pedidos_rechazados": Manejador.rechazados})
        except Exception:
            pass
        time.sleep(60)


def nombre_por_ip(router):
    def buscar(ip):
        nombres = leer_json("nombres.json", {})
        for d in router.datos.get("lista", []):
            if d.get("ip") == ip:
                return nombres.get(d["mac"]) or nombre_legible(d)
        return "un equipo de la casa" if ip else "?"
    return buscar


def datos_historial(router):
    nombres = leer_json("nombres.json", {})
    vistos = leer_json("vistos.json", {}).get("equipos", {})
    sesiones = HISTORIAL.todo() if HISTORIAL else []
    equipos = {}
    por_mac = {d["mac"]: d for d in router.datos.get("lista", [])}
    for mac in {x["mac"] for x in sesiones}:
        d = por_mac.get(mac)
        equipos[mac] = {"nombre": nombres.get(mac) or (nombre_legible(d) if d else "Sin nombre (termina en %s)" % mac[-5:]),
                        "primera_vez": (vistos.get(mac) or {}).get("primera_vez"),
                        "conectado": bool(d and d.get("conectado"))}
    return {"sesiones": sesiones, "equipos": equipos, "ahora": iso()}


def main():
    global HISTORIAL
    inicio = iso()
    import historial as modulo_historial
    HISTORIAL = modulo_historial.Historial(leer_json, guardar_json)
    router, velocidad = Router(), Velocidad()
    import seguridad as modulo_seguridad
    auditor = modulo_seguridad.Auditor(router, CFG, log, notificar, iso, leer_json, guardar_json, nombre_por_ip(router))
    import acceso as modulo_acceso
    Manejador.router, Manejador.velocidad, Manejador.auditor = router, velocidad, auditor
    Manejador.acceso = modulo_acceso.Acceso(leer_json, guardar_json, log, iso)
    if ya_corriendo(CFG["puerto"]):
        log("El panel ya estaba corriendo; no abro otro.")
        return 0
    srv = None
    error = None
    for intento in range(90):  # al reiniciar, Windows puede tardar hasta 2 minutos en liberar el puerto
        try:
            srv = Servidor(("0.0.0.0", int(CFG["puerto"])), Manejador)
            break
        except OSError as e:
            if error is None:
                log("El puerto %s está ocupado (%s); reintento durante 3 minutos." % (CFG["puerto"], e))
            error = e
            time.sleep(2)
    if srv is None:
        log("No pude abrir el puerto %s (%s). ¿Ya hay otro panel corriendo?" % (CFG["puerto"], error))
        return 1
    with open(os.path.join(DATOS, "panel.pid"), "w") as f:
        f.write(str(os.getpid()))
    log("Panel de la casa %s iniciado en http://%s:%s (red permitida: %s)" % (
        VERSION, IP_COMPU, CFG["puerto"], ", ".join(str(r) for r in REDES[2:]) or "solo esta compu"))
    threading.Thread(target=router.bucle, daemon=True).start()
    threading.Thread(target=velocidad.bucle, args=(router,), daemon=True).start()
    threading.Thread(target=auditor.bucle, daemon=True).start()
    threading.Thread(target=escribir_estado_servidor, args=(router, velocidad, inicio), daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    sys.exit(main())
