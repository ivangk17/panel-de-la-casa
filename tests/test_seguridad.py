"""Pruebas de la revisión de seguridad (panel/seguridad.py): cómo se califica cada cosa y el puntaje."""
import copy
import unittest

import ayudas  # noqa: F401
import seguridad
from router_falso import SEGURIDAD


def auditor():
    return seguridad.Auditor(router=None, cfg={"router_url": "https://192.168.0.1"}, log=lambda *_: None,
                             notificar=lambda *_: True, iso=lambda: "2026-12-10T12:00:00-03:00",
                             leer_json=lambda n, d: d, guardar_json=lambda *_: None, nombres=lambda ip: "la compu")


def evaluar(ajustes=SEGURIDAD, puertos=((443, "Página del router"),), upnp_ok=True, upnp_lista=(), dns=("192.168.0.1",)):
    chequeos = auditor()._evaluar(list(puertos) if puertos is not None else None, upnp_ok,
                                  list(upnp_lista) if upnp_lista is not None else None,
                                  copy.deepcopy(ajustes) if ajustes is not None else None,
                                  None if ajustes is not None else "El router no respondió.",
                                  list(dns) if dns is not None else None)
    return {c["id"]: c for c in chequeos}


class PruebasSeguridad(unittest.TestCase):
    def test_un_router_bien_configurado(self):
        c = evaluar()
        for id_ in ("remoto", "wifi", "dmz", "reenvio", "firewall", "puertos", "canal"):
            self.assertEqual(c[id_]["estado"], "bien", id_)
        self.assertEqual(c["wps"]["estado"], "atencion")   # prendido solo con el botón
        self.assertEqual(c["upnp"]["estado"], "atencion")  # prendido
        self.assertEqual(c["dns"]["estado"], "atencion")   # el del router

    def test_puntaje_y_cobertura(self):
        a = auditor()
        puntaje, cobertura = a._puntaje(list(evaluar().values()))
        self.assertEqual(cobertura, 100)
        self.assertTrue(80 <= puntaje < 100, puntaje)

    def test_lo_que_no_se_pudo_revisar_nunca_cuenta_como_bien(self):
        c = evaluar(ajustes=None, puertos=None, upnp_ok=False, upnp_lista=None, dns=None)
        for id_ in ("remoto", "wifi", "wps", "dmz", "reenvio", "firewall", "canal", "puertos", "dns"):
            self.assertEqual(c[id_]["estado"], "sin-datos", id_)
        puntaje, cobertura = auditor()._puntaje(list(c.values()))
        self.assertLess(cobertura, 100)

    def test_sin_respuesta_del_router_ni_de_sus_puertos_es_sin_datos(self):
        self.assertEqual(evaluar(puertos=[])["puertos"]["estado"], "sin-datos")

    def test_riesgos(self):
        malo = copy.deepcopy(SEGURIDAD)
        malo["acceso_remoto"]["https"] = True
        malo["dmz"] = True
        malo["wps_pin"] = True
        malo["redes"][0]["seguridad"] = "WEP_64"
        c = evaluar(ajustes=malo, puertos=[(23, "Telnet"), (443, "Página del router")])
        for id_ in ("remoto", "dmz", "wps", "wifi", "puertos"):
            self.assertEqual(c[id_]["estado"], "riesgo", id_)
            self.assertTrue(c[id_]["consejo"], "un riesgo siempre dice qué hacer: " + id_)

    def test_upnp_con_puertos_abiertos_los_lista(self):
        lista = [{"puerto": "51930", "protocolo": "UDP", "equipo": "la compu", "programa": "un-programa"}]
        c = evaluar(upnp_lista=lista)
        self.assertIn("51930/UDP", c["upnp"]["detalle"])

    def test_dns_que_filtra(self):
        self.assertEqual(evaluar(dns=["94.140.14.14", "94.140.15.15"])["dns"]["estado"], "bien")

    def test_canal_que_se_pisa(self):
        raro = copy.deepcopy(SEGURIDAD)
        raro["redes"][0]["canal"] = "9"
        self.assertEqual(evaluar(ajustes=raro)["canal"]["estado"], "atencion")


if __name__ == "__main__":
    unittest.main()
