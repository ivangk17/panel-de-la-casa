"""Historial de conexiones: cuándo estuvo conectado cada equipo (no qué hizo).

Cada consulta al router (cada 5 minutos) estira la sesión abierta de cada equipo conectado
o abre una nueva. Si un equipo deja de aparecer, o la compu estuvo apagada un rato,
la sesión se cierra en la última vez que se lo vio. Guarda 30 días.
"""
import datetime
import threading

ARCHIVO = "conexiones.json"
HUECO_MAXIMO = datetime.timedelta(minutes=16)  # más que esto sin verlo = se fue (o la compu estuvo apagada)
DIAS = 30


class Historial:
    def __init__(self, leer_json, guardar_json):
        self.leer_json, self.guardar_json = leer_json, guardar_json
        self.lock = threading.Lock()
        self.datos = leer_json(ARCHIVO, {"sesiones": []})
        self.datos.setdefault("sesiones", [])

    def registrar(self, lista, ahora):
        """lista: equipos del router; ahora: datetime con zona horaria."""
        conectados = {d["mac"] for d in lista if d.get("conectado")}
        with self.lock:
            abiertas = {s["mac"]: s for s in self.datos["sesiones"] if s.get("abierta")}
            for mac, s in abiertas.items():
                hasta = datetime.datetime.fromisoformat(s["hasta"])
                if mac in conectados and ahora - hasta <= HUECO_MAXIMO:
                    s["hasta"] = ahora.isoformat(timespec="seconds")
                else:
                    s["abierta"] = False  # se fue: queda cerrada en la última vez que se lo vio
            for mac in conectados:
                s = abiertas.get(mac)
                if not s or not s.get("abierta"):
                    t = ahora.isoformat(timespec="seconds")
                    self.datos["sesiones"].append({"mac": mac, "desde": t, "hasta": t, "abierta": True})
            limite = ahora - datetime.timedelta(days=DIAS)
            self.datos["sesiones"] = [s for s in self.datos["sesiones"]
                                      if datetime.datetime.fromisoformat(s["hasta"]) >= limite]
            self.guardar_json(ARCHIVO, self.datos)

    def todo(self):
        with self.lock:
            return [dict(s) for s in self.datos["sesiones"]]
