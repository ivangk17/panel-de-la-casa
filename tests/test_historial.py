"""Pruebas del historial de conexiones (panel/historial.py)."""
import datetime
import json
import unittest

import ayudas  # noqa: F401
import historial

ZONA = datetime.timezone(datetime.timedelta(hours=-3))
T0 = datetime.datetime(2026, 12, 10, 8, 0, tzinfo=ZONA)


def minutos(n):
    return T0 + datetime.timedelta(minutes=n)


def equipos(*conectados):
    return [{"mac": m, "conectado": True} for m in conectados] + [{"mac": "AA:00:00:00:00:99", "conectado": False}]


class Memoria:
    def __init__(self):
        self.archivos = {}

    def leer(self, nombre, defecto):
        return json.loads(self.archivos[nombre]) if nombre in self.archivos else defecto

    def guardar(self, nombre, datos):
        self.archivos[nombre] = json.dumps(datos)


class PruebasHistorial(unittest.TestCase):
    def setUp(self):
        self.m = Memoria()
        self.h = historial.Historial(self.m.leer, self.m.guardar)

    def sesiones(self, mac):
        return [s for s in self.h.todo() if s["mac"] == mac]

    def test_conectado_seguido_es_una_sola_sesion(self):
        for n in (0, 5, 10, 15):
            self.h.registrar(equipos("A"), minutos(n))
        s = self.sesiones("A")
        self.assertEqual(len(s), 1)
        self.assertEqual(s[0]["desde"], minutos(0).isoformat(timespec="seconds"))
        self.assertEqual(s[0]["hasta"], minutos(15).isoformat(timespec="seconds"))
        self.assertTrue(s[0]["abierta"])

    def test_los_desconectados_no_se_anotan(self):
        self.h.registrar(equipos("A"), minutos(0))
        self.assertEqual(self.sesiones("AA:00:00:00:00:99"), [])

    def test_cuando_se_va_la_sesion_se_cierra_donde_se_lo_vio_por_ultima_vez(self):
        self.h.registrar(equipos("A", "B"), minutos(0))
        self.h.registrar(equipos("A", "B"), minutos(5))
        self.h.registrar(equipos("A"), minutos(10))
        b = self.sesiones("B")
        self.assertEqual(len(b), 1)
        self.assertFalse(b[0]["abierta"])
        self.assertEqual(b[0]["hasta"], minutos(5).isoformat(timespec="seconds"))

    def test_si_vuelve_es_otra_sesion(self):
        self.h.registrar(equipos("A"), minutos(0))
        self.h.registrar(equipos(), minutos(5))
        self.h.registrar(equipos("A"), minutos(10))
        self.assertEqual(len(self.sesiones("A")), 2)

    def test_con_la_compu_apagada_no_se_inventa_que_estuvo(self):
        self.h.registrar(equipos("A"), minutos(0))
        self.h.registrar(equipos("A"), minutos(60))  # una hora sin datos (compu apagada)
        s = self.sesiones("A")
        self.assertEqual(len(s), 2)
        self.assertEqual(s[0]["hasta"], minutos(0).isoformat(timespec="seconds"))

    def test_borra_lo_de_hace_mas_de_30_dias(self):
        self.h.registrar(equipos("A"), minutos(0))
        self.h.registrar(equipos("B"), T0 + datetime.timedelta(days=31))
        self.assertEqual(self.sesiones("A"), [])
        self.assertEqual(len(self.sesiones("B")), 1)

    def test_se_guarda_y_se_recupera(self):
        self.h.registrar(equipos("A"), minutos(0))
        otro = historial.Historial(self.m.leer, self.m.guardar)
        self.assertEqual(len([s for s in otro.todo() if s["mac"] == "A"]), 1)


if __name__ == "__main__":
    unittest.main()
