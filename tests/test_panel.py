"""Pruebas del panel completo: arranca servidor.py con el router y el speed test de mentira y le pide cosas
como lo haría la página (desde la compu y desde "otro equipo de la casa")."""
import os
import re
import time
import unittest

import ayudas
import speedtest_falso

OTRO = "127.0.0.2"  # el panel de prueba lo trata como otro equipo de la casa (no la compu)
TELE = "AA:BB:CC:00:00:03"


@unittest.skipUnless(ayudas.se_puede_usar(OTRO), "esta máquina no tiene 127.0.0.2")
class PruebasPanel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.speed, base = speedtest_falso.arrancar()
        cls.p = ayudas.PanelDePrueba(config={"speedtest_base": base})
        cls.p.esperar(lambda: cls.p.pedir("GET", "/api/estado")[1]["dispositivos"]["lista"], que="la lista del router")

    @classmethod
    def tearDownClass(cls):
        cls.p.cerrar()
        cls.speed.shutdown()

    # ---------------------------------------------------------------- mirar
    def test_estado_con_los_equipos_del_router(self):
        st, e = self.p.pedir("GET", "/api/estado")
        self.assertEqual(st, 200)
        macs = {d["mac"] for d in e["dispositivos"]["lista"]}
        self.assertEqual(len(macs), 4)
        self.assertTrue(e["acceso"]["es_la_compu"])
        self.assertTrue(e["acceso"]["autorizado"])

    def test_otro_equipo_puede_mirar_pero_no_esta_autorizado(self):
        st, e = self.p.pedir("GET", "/api/estado", desde=OTRO)
        self.assertEqual(st, 200)
        self.assertEqual(len(e["dispositivos"]["lista"]), 4)
        self.assertFalse(e["acceso"]["es_la_compu"])
        self.assertFalse(e["acceso"]["autorizado"])
        self.assertNotIn("equipos", e["acceso"], "la lista de equipos autorizados solo la ve la compu")

    def test_todas_las_paginas_se_sirven(self):
        web = os.path.join(ayudas.PANEL, "web")
        for raiz, _, archivos in os.walk(web):
            for a in archivos:
                if a.endswith((".txt", ".map")):
                    continue
                ruta = "/" + os.path.relpath(os.path.join(raiz, a), web).replace(os.sep, "/")
                st, _ = self.p.pedir("GET", ruta)
                self.assertEqual(st, 200, "no se sirve " + ruta + " (falta en ESTATICOS de servidor.py)")
        self.assertEqual(self.p.pedir("GET", "/")[0], 200)

    def test_historial_anota_a_los_conectados(self):
        st, h = self.p.pedir("GET", "/api/historial")
        self.assertEqual(st, 200)
        macs = {s["mac"] for s in h["sesiones"]}
        self.assertIn(TELE, macs)
        self.assertNotIn("AA:BB:CC:00:00:04", macs, "el desconectado no tiene que aparecer")

    # ---------------------------------------------------------------- protecciones
    def test_un_pedido_sin_la_cabecera_del_panel_se_rechaza(self):
        st, _ = self.p.pedir("POST", "/api/actualizar", {}, cabecera_panel=False)
        self.assertEqual(st, 403)

    def test_otro_equipo_sin_pin_no_puede_tocar_nada(self):
        for ruta, datos in (("/api/nombre", {"mac": TELE, "nombre": "Tele"}),
                            ("/api/bloquear", {"mac": TELE, "bloquear": True}),
                            ("/api/accion", {"id": "reiniciar-router", "confirmado": True}),
                            ("/api/actualizar", {}),
                            ("/api/seguridad/revisar", {})):
            st, r = self.p.pedir("POST", ruta, datos, desde=OTRO)
            self.assertEqual(st, 403, ruta)
            self.assertTrue(r["necesita_pin"], ruta)
        self.assertNotIn("Pedido de reinicio", self.p.log())

    def test_el_pin_solo_se_elige_desde_la_compu(self):
        st, r = self.p.pedir("POST", "/api/acceso/pin", {"pin": "1111"}, desde=OTRO)
        self.assertEqual(st, 403)
        self.assertIn("compu", r["mensaje"])

    def test_flujo_completo_del_pin(self):
        st, r = self.p.pedir("POST", "/api/acceso/pin", {"pin": "2468"})
        self.assertEqual(st, 200, r)
        st, r = self.p.pedir("POST", "/api/acceso/entrar", {"pin": "9999", "nombre": "Celu"}, desde=OTRO)
        self.assertEqual(st, 403)
        self.assertNotIn("llave", r)
        st, r = self.p.pedir("POST", "/api/acceso/entrar", {"pin": "2468", "nombre": "Celu de prueba"}, desde=OTRO)
        self.assertEqual(st, 200, r)
        llave = r["llave"]
        st, e = self.p.pedir("GET", "/api/estado", desde=OTRO, llave=llave)
        self.assertTrue(e["acceso"]["autorizado"])
        st, r = self.p.pedir("POST", "/api/nombre", {"mac": TELE, "nombre": "Tele del living"}, desde=OTRO, llave=llave)
        self.assertEqual(st, 200, r)
        st, e = self.p.pedir("GET", "/api/estado")
        self.assertIn("Tele del living", [d["nombre"] for d in e["dispositivos"]["lista"]])
        # la compu ve el equipo autorizado y lo puede quitar
        st, info = self.p.pedir("GET", "/api/acceso")
        nombres = [x["nombre"] for x in info["equipos"]]
        self.assertIn("Celu de prueba", nombres)
        eid = next(x["id"] for x in info["equipos"] if x["nombre"] == "Celu de prueba")
        st, r = self.p.pedir("POST", "/api/acceso/quitar", {"id": eid})
        self.assertEqual(st, 200, r)
        st, r = self.p.pedir("POST", "/api/nombre", {"mac": TELE, "nombre": ""}, desde=OTRO, llave=llave)
        self.assertEqual(st, 403, "con la llave quitada vuelve a pedir el PIN")
        # en los datos guardados no queda ni el PIN ni la llave
        with open(os.path.join(self.p.datos, "acceso.json"), encoding="utf-8") as f:
            guardado = f.read()
        self.assertNotIn("2468", guardado)
        self.assertNotIn(llave, guardado)

    # ---------------------------------------------------------------- acciones (desde la compu)
    def test_cortar_y_devolver_internet(self):
        st, r = self.p.pedir("POST", "/api/bloquear", {"mac": TELE, "bloquear": True})
        self.assertTrue(r["ok"], r)
        e = self.p.esperar(lambda: next(d for d in self.p.pedir("GET", "/api/estado")[1]["dispositivos"]["lista"]
                                        if d["mac"] == TELE)["bloqueado"], que="que la tele figure bloqueada")
        self.assertTrue(e)
        st, r = self.p.pedir("POST", "/api/bloquear", {"mac": TELE, "bloquear": False})
        self.assertTrue(r["ok"], r)

    def test_no_deja_bloquear_un_equipo_invalido(self):
        st, _ = self.p.pedir("POST", "/api/bloquear", {"mac": "no-es-una-mac", "bloquear": True})
        self.assertEqual(st, 400)

    def test_velocidad_en_vivo(self):
        st, r = self.p.pedir("POST", "/api/accion", {"id": "medir-velocidad", "confirmado": True})
        self.assertTrue(r["ok"], r)
        v = self.p.esperar(lambda: (lambda x: x if x.get("fase") in ("listo", "error") and not x["midiendo"] else None)(
            self.p.pedir("GET", "/api/velocimetro")[1]), segundos=40, que="que termine la medición")
        self.assertEqual(v["fase"], "listo", v)
        self.assertGreater(v["resultado"]["bajada"], 1)
        self.assertGreater(v["resultado"]["subida"], 1)
        self.assertEqual(v["resultado"]["servidor"], "Buenos Aires (Ezeiza)")

    def test_revision_de_seguridad(self):
        st, r = self.p.pedir("POST", "/api/seguridad/revisar", {})
        self.assertTrue(r["ok"], r)
        a = self.p.esperar(lambda: (lambda e: e["actual"] if e["actual"] and not e["revisando"] else None)(
            self.p.pedir("GET", "/api/seguridad")[1]), segundos=60, que="que termine la revisión")
        self.assertEqual(a["version_router"], "ROUTER-DE-PRUEBA-1.0")
        estados = {c["id"]: c["estado"] for c in a["chequeos"]}
        self.assertEqual(estados["remoto"], "bien")
        self.assertEqual(estados["upnp"], "atencion")
        self.assertIsNotNone(a["puntaje"])


class PruebasReinicio(unittest.TestCase):
    """Aparte: mientras el router se reinicia, el panel no lo consulta (y eso cambiaría las otras pruebas)."""

    def test_reiniciar_pide_confirmacion_y_despues_no_molesta_al_router(self):
        p = ayudas.PanelDePrueba()
        try:
            st, _ = p.pedir("POST", "/api/accion", {"id": "reiniciar-router"})
            self.assertEqual(st, 400)
            st, r = p.pedir("POST", "/api/accion", {"id": "reiniciar-router", "confirmado": True})
            self.assertTrue(r["ok"], r)
            st, e = p.pedir("GET", "/api/estado")
            self.assertTrue(e["router"]["reiniciando_hasta"])
            st, r = p.pedir("POST", "/api/accion", {"id": "reiniciar-router", "confirmado": True})
            self.assertFalse(r["ok"], "no reinicia dos veces seguidas")
        finally:
            p.cerrar()


@unittest.skipUnless(ayudas.se_puede_usar(OTRO), "esta máquina no tiene 127.0.0.2")
class PruebasRouterQueRechazaLaClave(unittest.TestCase):
    def test_no_insiste_y_avisa(self):
        os.environ["ROUTER_FALSO_FALLA"] = "login"
        try:
            p = ayudas.PanelDePrueba()
        finally:
            del os.environ["ROUTER_FALSO_FALLA"]
        try:
            e = p.esperar(lambda: (lambda x: x if x["dispositivos"].get("error") else None)(p.pedir("GET", "/api/estado")[1]),
                          que="que aparezca el error")
            self.assertIn("rechazó", e["dispositivos"]["error"])
            st, r = p.pedir("POST", "/api/bloquear", {"mac": TELE, "bloquear": True})
            self.assertFalse(r["ok"])
            self.assertTrue(re.search(r"rechazó|Esperá", r["mensaje"]), r["mensaje"])
        finally:
            p.cerrar()


if __name__ == "__main__":
    unittest.main()
