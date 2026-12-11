"""Pruebas del PIN de la casa y las llaves de los equipos (panel/acceso.py)."""
import json
import unittest

import ayudas  # noqa: F401  (agrega panel/ al camino de importación)
import acceso


class Memoria:
    """Reemplaza a leer_json/guardar_json: guarda en un diccionario (como JSON, igual que el panel)."""
    def __init__(self):
        self.archivos = {}

    def leer(self, nombre, defecto):
        return json.loads(self.archivos[nombre]) if nombre in self.archivos else defecto

    def guardar(self, nombre, datos):
        self.archivos[nombre] = json.dumps(datos)


class Reloj:
    def __init__(self):
        self.t = 1_000_000.0

    def __call__(self):
        return self.t


def nuevo(memoria=None, reloj=None):
    m = memoria or Memoria()
    return acceso.Acceso(m.leer, m.guardar, lambda *_: None, lambda: "2026-12-10T12:00:00-03:00", reloj or Reloj()), m


class PruebasPin(unittest.TestCase):
    def test_sin_pin_nadie_entra(self):
        a, _ = nuevo()
        self.assertFalse(a.hay_pin())
        ok, msg, llave = a.entrar("192.168.0.20", "1234")
        self.assertFalse(ok)
        self.assertIsNone(llave)
        self.assertIn("Todavía no hay PIN", msg)

    def test_el_pin_tiene_que_ser_de_4_a_8_numeros(self):
        a, _ = nuevo()
        for malo in ("", "123", "123456789", "12ab", "12 34"):
            self.assertFalse(a.poner_pin(malo)[0], malo)
        self.assertTrue(a.poner_pin("1234")[0])
        self.assertTrue(a.poner_pin("12345678")[0])

    def test_el_pin_no_se_guarda_en_texto(self):
        a, m = nuevo()
        a.poner_pin("482913")
        self.assertNotIn("482913", m.archivos[acceso.ARCHIVO])

    def test_pin_correcto_da_una_llave_que_sirve(self):
        a, m = nuevo()
        a.poner_pin("2468")
        ok, _, llave = a.entrar("192.168.0.20", "2468", "Celu de prueba")
        self.assertTrue(ok)
        self.assertTrue(llave and len(llave) > 20)
        self.assertNotIn(llave, m.archivos[acceso.ARCHIVO])  # de la llave se guarda solo el hash
        self.assertEqual(a.equipo_de(llave)["nombre"], "Celu de prueba")
        self.assertIsNone(a.equipo_de("otra-llave"))
        self.assertIsNone(a.equipo_de(""))
        self.assertIsNone(a.equipo_de(None))

    def test_pin_equivocado(self):
        a, _ = nuevo()
        a.poner_pin("2468")
        ok, msg, llave = a.entrar("192.168.0.20", "1111")
        self.assertFalse(ok)
        self.assertIsNone(llave)
        self.assertIn("equivocado", msg)

    def test_limite_de_intentos_por_equipo(self):
        reloj = Reloj()
        a, _ = nuevo(reloj=reloj)
        a.poner_pin("2468")
        for _ in range(acceso.INTENTOS_POR_IP):
            self.assertFalse(a.entrar("192.168.0.20", "1111")[0])
        ok, msg, _ = a.entrar("192.168.0.20", "2468")
        self.assertFalse(ok, "bloqueado aunque ahora ponga el PIN bien")
        self.assertIn("15 minutos", msg)
        self.assertTrue(a.entrar("192.168.0.21", "2468")[0], "otro equipo todavía puede")
        reloj.t += acceso.VENTANA + 1
        self.assertTrue(a.entrar("192.168.0.20", "2468")[0], "pasados los 15 minutos vuelve a poder")

    def test_limite_de_intentos_en_total(self):
        reloj = Reloj()
        a, _ = nuevo(reloj=reloj)
        a.poner_pin("2468")
        for i in range(acceso.INTENTOS_TOTALES):
            a.entrar("192.168.0.%d" % (100 + i), "1111")  # cambiando de equipo en cada intento
        self.assertFalse(a.entrar("192.168.0.99", "2468")[0], "con muchos intentos en total, nadie puede probar")
        reloj.t += acceso.VENTANA + 1
        self.assertTrue(a.entrar("192.168.0.99", "2468")[0])

    def test_quitar_un_equipo(self):
        a, _ = nuevo()
        a.poner_pin("2468")
        _, _, llave = a.entrar("192.168.0.20", "2468", "Celu")
        eid = a.lista()[0]["id"]
        self.assertTrue(a.quitar(eid)[0])
        self.assertIsNone(a.equipo_de(llave))
        self.assertFalse(a.quitar(eid)[0])

    def test_cambiar_el_pin_no_desautoriza_a_nadie(self):
        a, _ = nuevo()
        a.poner_pin("2468")
        _, _, llave = a.entrar("192.168.0.20", "2468")
        a.poner_pin("13579")
        self.assertIsNotNone(a.equipo_de(llave))
        self.assertFalse(a.entrar("192.168.0.21", "2468")[0], "el PIN viejo ya no sirve")
        self.assertTrue(a.entrar("192.168.0.21", "13579")[0])

    def test_se_recuerda_al_reiniciar(self):
        m = Memoria()
        a, _ = nuevo(m)
        a.poner_pin("2468")
        _, _, llave = a.entrar("192.168.0.20", "2468", "Celu")
        otra, _ = nuevo(m)  # como si se reiniciara el panel
        self.assertTrue(otra.hay_pin())
        self.assertIsNotNone(otra.equipo_de(llave))

    def test_la_lista_no_muestra_hashes(self):
        a, _ = nuevo()
        a.poner_pin("2468")
        a.entrar("192.168.0.20", "2468", "Celu")
        self.assertEqual(set(a.lista()[0]), {"id", "nombre", "desde", "ultimo"})


if __name__ == "__main__":
    unittest.main()
