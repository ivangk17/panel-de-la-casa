"""Router de mentira para las pruebas: reemplaza a router.ps1 (el panel lo usa con PANEL_ROUTER_CMD).

Contesta igual que router.ps1: la lista de equipos en JSON, "Bloqueado: MAC", "Pedido de reinicio enviado", etc.
Los equipos bloqueados se recuerdan en el archivo de ROUTER_FALSO_ESTADO.
Con ROUTER_FALSO_FALLA=login simula que el router rechaza la clave.
"""
import json
import os
import sys

EQUIPOS = [
    {"MAC": "AA:BB:CC:00:00:01", "Nombre": "compu-de-la-casa", "IP": "192.168.0.10", "Conexion": "Ethernet", "Senal": "", "Estado": "Conectado"},
    {"MAC": "AA:BB:CC:00:00:02", "Nombre": "celu-1", "IP": "192.168.0.20", "Conexion": "Wi-Fi 5G", "Senal": "-45 dBm", "Estado": "Conectado"},
    {"MAC": "AA:BB:CC:00:00:03", "Nombre": "tele", "IP": "192.168.0.30", "Conexion": "Wi-Fi 2.4G", "Senal": "-62 dBm", "Estado": "Conectado"},
    {"MAC": "AA:BB:CC:00:00:04", "Nombre": "notebook", "IP": "192.168.0.40", "Conexion": "Wi-Fi 5G", "Senal": "-70 dBm", "Estado": "Desconectado"},
]
SEGURIDAD = {"acceso_remoto": {"http": False, "https": False}, "upnp": True, "dmz": False, "reenvio_puertos": 0,
             "firewall": "medium", "wps": True, "wps_pin": False,
             "redes": [{"banda": "2,4 GHz", "seguridad": "WPA2_PSK_AES", "canal": "6", "ancho": "20MHz"},
                       {"banda": "5 GHz", "seguridad": "WPA2_PSK_AES", "canal": "52", "ancho": "80MHz"}],
             "invitados": [False], "version": "ROUTER-DE-PRUEBA-1.0"}


def estado():
    ruta = os.environ.get("ROUTER_FALSO_ESTADO")
    if ruta and os.path.exists(ruta):
        with open(ruta, encoding="utf-8") as f:
            return json.load(f)
    return {"bloqueados": []}


def guardar(e):
    ruta = os.environ.get("ROUTER_FALSO_ESTADO")
    if ruta:
        with open(ruta, "w", encoding="utf-8") as f:
            json.dump(e, f)


def valor(args, nombre):
    if nombre in args and args.index(nombre) + 1 < len(args):
        return args[args.index(nombre) + 1]
    return ""


def main(args):
    if os.environ.get("ROUTER_FALSO_FALLA") == "login":
        print("El router rechazo el login. No reintento para no bloquearte.", file=sys.stderr)
        return 1
    orden = args[0] if args else ""
    e = estado()
    if orden == "dispositivos":
        lista = [dict(d, Bloqueado=d["MAC"] in e["bloqueados"]) for d in EQUIPOS]
        print(json.dumps(lista))
        return 0
    if orden == "reiniciar" and "-Confirmar" in args:
        print("Pedido de reinicio enviado.")
        return 0
    if orden == "bloquear" and "-Confirmar" in args:
        mac = valor(args, "-Mac").upper()
        if mac not in e["bloqueados"]:
            e["bloqueados"].append(mac)
        guardar(e)
        print("Bloqueado: " + mac)
        return 0
    if orden == "desbloquear":
        mac = valor(args, "-Mac").upper()
        e["bloqueados"] = [m for m in e["bloqueados"] if m != mac]
        guardar(e)
        print("Desbloqueado: " + mac)
        return 0
    if orden == "seguridad":
        print("SEGURIDAD " + json.dumps(SEGURIDAD))
        return 0
    print("orden desconocida: %s" % " ".join(args), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
