"""Prueba de la app del celu contra el panel: compila el motor de la app (la parte en Java que no depende
de Android) y lo hace hablar con un panel de prueba. Así se comprueba que la app y el panel se entienden
(por ejemplo, que el celu pide el PIN y después lo recuerda)."""
import glob
import json
import os
import shutil
import subprocess
import tempfile
import unittest

import ayudas
import acceso

PIN = "2468"
FUENTES = os.path.join(ayudas.RAIZ, "app-celu", "app", "src", "main", "java", "ar", "casa", "panel")
SIN_ANDROID = ["Json.java", "Http.java", "RouterSagemcom.java", "Velocidad.java", "Entorno.java", "Motor.java"]


def elegir_pin(panel):
    """Antes de arrancar el panel: deja elegido el PIN de la casa (como si lo hubieran puesto desde la compu)."""
    def leer(nombre, defecto):
        ruta = os.path.join(panel.datos, nombre)
        if not os.path.exists(ruta):
            return defecto
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)

    def guardar(nombre, datos):
        with open(os.path.join(panel.datos, nombre), "w", encoding="utf-8") as f:
            json.dump(datos, f)
    acceso.Acceso(leer, guardar, lambda *_: None, lambda: "2026-12-10T12:00:00-03:00").poner_pin(PIN)


@unittest.skipUnless(shutil.which("javac") and shutil.which("java"), "hace falta Java (javac) para esta prueba")
class PruebasAppCelu(unittest.TestCase):
    def test_la_app_y_el_panel_se_entienden(self):
        clases = tempfile.mkdtemp(prefix="app-celu-clases-")
        try:
            fuentes = [os.path.join(FUENTES, f) for f in SIN_ANDROID]
            fuentes += glob.glob(os.path.join(ayudas.PRUEBAS, "java", "ar", "casa", "panel", "*.java"))
            c = subprocess.run(["javac", "-nowarn", "-encoding", "UTF-8", "-d", clases] + fuentes,
                               stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            self.assertEqual(c.returncode, 0, "no compila el motor de la app:\n" + c.stdout)
            # Para el panel, todo lo que viene de esta máquina es "otro equipo" (como el celu).
            panel = ayudas.PanelDePrueba(ips_ajenas="127.0.0.1", antes_de_arrancar=elegir_pin)
            try:
                panel.esperar(lambda: panel.pedir("GET", "/api/estado")[1]["dispositivos"]["lista"], que="la lista del router")
                r = subprocess.run(["java", "-cp", clases, "ar.casa.panel.PruebaMotor", "127.0.0.1:%d" % panel.puerto, PIN],
                                   stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=180)
            finally:
                panel.cerrar()
            self.assertEqual(r.returncode, 0, "la prueba de la app falló:\n" + r.stdout)
        finally:
            shutil.rmtree(clases, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
