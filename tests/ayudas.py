"""Herramientas para las pruebas: arrancar un panel de prueba en una carpeta temporal y pedirle cosas.

El panel de prueba usa el router de mentira (router_falso.py) en vez de router.ps1, no muestra
notificaciones (las anota en un archivo) y no hace el speed test diario solo.
"""
import http.client
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PANEL = os.path.join(RAIZ, "panel")
PRUEBAS = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PANEL)  # para importar acceso, historial y seguridad en las pruebas de unidad


def puerto_libre():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def se_puede_usar(ip):
    """En algunas máquinas (macOS) solo existe 127.0.0.1: ahí se saltean las pruebas de "otro equipo"."""
    s = socket.socket()
    try:
        s.bind((ip, 0))
        return True
    except OSError:
        return False
    finally:
        s.close()


class PanelDePrueba:
    def __init__(self, config=None, ips_ajenas="127.0.0.2", antes_de_arrancar=None):
        self.dir = tempfile.mkdtemp(prefix="panel-prueba-")
        self.base = os.path.join(self.dir, "panel")
        shutil.copytree(PANEL, self.base, ignore=shutil.ignore_patterns("datos", "__pycache__", "config.json"))
        self.datos = os.path.join(self.base, "datos")
        os.makedirs(self.datos)
        self.puerto = puerto_libre()
        cfg = {"puerto": self.puerto, "router_url": "https://127.0.0.1:9", "segundos_por_prueba": 1,
               "speedtest_base": "http://127.0.0.1:9", "avisar_equipos_nuevos": True}
        cfg.update(config or {})
        with open(os.path.join(self.base, "config.json"), "w", encoding="utf-8") as f:
            json.dump(cfg, f)
        if antes_de_arrancar:
            antes_de_arrancar(self)
        self.avisos = os.path.join(self.dir, "avisos.txt")
        router = os.path.join(PRUEBAS, "router_falso.py").replace("\\", "/")
        env = dict(os.environ,
                   PANEL_ROUTER_CMD='"%s" "%s"' % (sys.executable.replace("\\", "/"), router),
                   PANEL_NOTIFICAR_ARCHIVO=self.avisos,
                   PANEL_ESPERA_INICIAL="100000",
                   PANEL_IPS_AJENAS=ips_ajenas,
                   ROUTER_FALSO_ESTADO=os.path.join(self.dir, "router.json"))
        self.proc = subprocess.Popen([sys.executable, os.path.join(self.base, "servidor.py")], cwd=self.base, env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        fin = time.time() + 30
        while time.time() < fin:
            try:
                if self.pedir("GET", "/api/estado")[0] == 200:
                    return
            except OSError:
                time.sleep(0.2)
        self.cerrar()
        raise RuntimeError("el panel de prueba no arrancó")

    def pedir(self, metodo, ruta, datos=None, desde="127.0.0.1", llave=None, cabecera_panel=True):
        """Devuelve (código, json o None). desde: la IP desde la que se pide (127.0.0.2 = otro equipo)."""
        conn = http.client.HTTPConnection("127.0.0.1", self.puerto, timeout=60, source_address=(desde, 0))
        cab, cuerpo = {}, None
        if metodo == "POST":
            cuerpo = json.dumps(datos or {}).encode("utf-8")
            cab["Content-Type"] = "application/json"
            if cabecera_panel:
                cab["X-Panel"] = "1"
        if llave:
            cab["X-Panel-Llave"] = llave
        try:
            conn.request(metodo, ruta, body=cuerpo, headers=cab)
            r = conn.getresponse()
            texto = r.read()
        finally:
            conn.close()
        try:
            return r.status, json.loads(texto.decode("utf-8"))
        except ValueError:
            return r.status, None

    def esperar(self, condicion, segundos=30, que="la condición"):
        fin = time.time() + segundos
        while time.time() < fin:
            v = condicion()
            if v:
                return v
            time.sleep(0.3)
        raise AssertionError("no se cumplió %s en %d segundos" % (que, segundos))

    def log(self):
        try:
            with open(os.path.join(self.datos, "panel.log"), encoding="utf-8") as f:
                return f.read()
        except OSError:
            return ""

    def cerrar(self):
        if self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.proc.stderr:
            self.proc.stderr.close()
        shutil.rmtree(self.dir, ignore_errors=True)
