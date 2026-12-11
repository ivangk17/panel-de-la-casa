"""Quién puede usar los botones del panel.

Mirar el panel lo puede cualquiera conectado a la red de casa. Tocar (reiniciar el router,
cortarle internet a un equipo, cambiar nombres, medir, revisar...) solo:
  - la compu donde corre el panel, o
  - un equipo autorizado con el PIN de la casa. El PIN se pide una sola vez: después el
    equipo queda recordado con una llave al azar.

El PIN se elige desde la compu y se guarda como hash (PBKDF2 con sal), nunca en texto.
De cada llave se guarda solo su hash (SHA-256): con el archivo no se puede entrar.
Para que no se pueda adivinar el PIN probando, hay un límite de intentos por equipo y en total.
"""
import hashlib
import hmac
import re
import secrets
import threading
import time

ARCHIVO = "acceso.json"
ITERACIONES = 200_000
VENTANA = 15 * 60          # segundos en los que se cuentan los intentos fallidos
INTENTOS_POR_IP = 5        # un equipo que falla 5 veces queda 15 minutos sin poder probar
INTENTOS_TOTALES = 15      # si fallan 15 en total (cambiando de equipo), nadie puede probar por 15 minutos
PIN_VALIDO = re.compile(r"^\d{4,8}$")


def _hash_pin(pin, sal, iteraciones):
    return hashlib.pbkdf2_hmac("sha256", pin.encode("utf-8"), bytes.fromhex(sal), iteraciones).hex()


def _hash_llave(llave):
    return hashlib.sha256(llave.encode("utf-8")).hexdigest()


class Acceso:
    def __init__(self, leer_json, guardar_json, log, iso, reloj=time.time):
        self.leer_json, self.guardar_json, self.log, self.iso, self.reloj = leer_json, guardar_json, log, iso, reloj
        self.lock = threading.Lock()
        self.datos = leer_json(ARCHIVO, {"pin": None, "equipos": []})
        self.datos.setdefault("pin", None)
        self.datos.setdefault("equipos", [])
        self.fallos = []  # (momento, ip) de los intentos con PIN equivocado
        self._escrito = 0.0  # cuándo se anotó por última vez el uso de una llave

    def _guardar(self):
        self.guardar_json(ARCHIVO, self.datos)

    # ------------------------------------------------------------ PIN
    def hay_pin(self):
        return bool(self.datos.get("pin"))

    def poner_pin(self, pin):
        """Elige o cambia el PIN (solo desde la compu: eso lo controla el servidor). Devuelve (ok, mensaje)."""
        pin = str(pin or "").strip()
        if not PIN_VALIDO.match(pin):
            return False, "El PIN tiene que tener de 4 a 8 números."
        sal = secrets.token_hex(16)
        with self.lock:
            habia = self.hay_pin()
            self.datos["pin"] = {"sal": sal, "hash": _hash_pin(pin, sal, ITERACIONES),
                                 "iteraciones": ITERACIONES, "fecha": self.iso()}
            self.fallos = []
            self._guardar()
        self.log("Acceso: PIN %s." % ("cambiado" if habia else "elegido"))
        return True, ("Listo: PIN cambiado. Los equipos que ya estaban autorizados siguen autorizados."
                      if habia else "Listo: PIN elegido. Ahora otros equipos pueden usar los botones poniéndolo una vez.")

    def _pin_correcto(self, pin):
        p = self.datos.get("pin")
        if not p:
            return False
        return hmac.compare_digest(_hash_pin(pin, p["sal"], int(p.get("iteraciones", ITERACIONES))), p["hash"])

    def _bloqueado(self, ip):
        ahora = self.reloj()
        self.fallos = [(t, i) for t, i in self.fallos if ahora - t < VENTANA]
        return (sum(1 for _, i in self.fallos if i == ip) >= INTENTOS_POR_IP
                or len(self.fallos) >= INTENTOS_TOTALES)

    # ------------------------------------------------------------ equipos
    def entrar(self, ip, pin, nombre=""):
        """Autoriza este equipo si el PIN es correcto. Devuelve (ok, mensaje, llave o None)."""
        pin = str(pin or "").strip()
        nombre = re.sub(r"\s+", " ", str(nombre or "")).strip()[:30] or "Equipo sin nombre"
        with self.lock:
            if not self.hay_pin():
                return False, "Todavía no hay PIN: elegilo desde la compu del panel.", None
            if self._bloqueado(ip):
                return False, "Demasiados intentos con el PIN equivocado. Probá de nuevo en 15 minutos.", None
            if not PIN_VALIDO.match(pin) or not self._pin_correcto(pin):
                self.fallos.append((self.reloj(), ip))
                self.log("Acceso: PIN equivocado desde %s." % ip)
                quedan = max(0, INTENTOS_POR_IP - sum(1 for _, i in self.fallos if i == ip))
                return False, ("PIN equivocado." + (" Te quedan %d intentos." % quedan if quedan else
                               " Esperá 15 minutos para volver a probar.")), None
            llave = secrets.token_urlsafe(32)
            self.datos["equipos"].append({"id": secrets.token_hex(4), "hash": _hash_llave(llave), "nombre": nombre,
                                          "desde": self.iso(), "ultimo": self.iso(), "ip": ip})
            self._guardar()
        self.log("Acceso: autorizado \"%s\" (%s)." % (nombre, ip))
        return True, "Listo: este equipo ya puede usar los botones.", llave

    def equipo_de(self, llave, ip=None):
        """El equipo autorizado con esa llave, o None."""
        if not llave or len(llave) > 200:
            return None
        h = _hash_llave(llave)
        with self.lock:
            for e in self.datos["equipos"]:
                if hmac.compare_digest(e["hash"], h):
                    # se anota el último uso, pero sin escribir el archivo a cada rato
                    if ip and (e.get("ip") != ip or self.reloj() - self._escrito > 3600):
                        e["ultimo"], e["ip"] = self.iso(), ip
                        self._escrito = self.reloj()
                        self._guardar()
                    return e
        return None

    def quitar(self, id_):
        with self.lock:
            antes = len(self.datos["equipos"])
            quitado = next((e for e in self.datos["equipos"] if e["id"] == id_), None)
            self.datos["equipos"] = [e for e in self.datos["equipos"] if e["id"] != id_]
            if len(self.datos["equipos"]) == antes:
                return False, "Ese equipo ya no estaba autorizado."
            self._guardar()
        self.log("Acceso: quitado \"%s\"." % quitado["nombre"])
        return True, "Listo: %s ya no puede usar los botones (si lo intenta, le pide el PIN)." % quitado["nombre"]

    def lista(self):
        with self.lock:
            return [{"id": e["id"], "nombre": e["nombre"], "desde": e["desde"], "ultimo": e.get("ultimo")}
                    for e in self.datos["equipos"]]
