"""Revisión de seguridad de la red de la casa (solo lectura).

Mira, sin cambiar nada:
  - Qué puertos del router responden desde adentro de la casa (solo intenta conectarse y corta).
  - Si el router tiene UPnP y qué puertos abrieron los programas solos (lista, no borra).
  - Los ajustes del router que importan (acceso remoto, DMZ, reenvío, Wi-Fi, WPS, firewall), con router.ps1.
  - Qué DNS usa la compu.
Arma un puntaje provisorio: lo que no se pudo revisar queda como "Sin datos", nunca como aprobado.
Los informes no guardan claves, ni nombres de red, ni la IP pública.
"""
import json
import os
import re
import socket
import subprocess
import threading
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET

SIN_PROXY = urllib.request.build_opener(urllib.request.ProxyHandler({}))
PUERTOS = [(23, "Telnet"), (22, "SSH"), (7547, "Gestión del proveedor (TR-069)"), (80, "Página del router sin cifrar"),
           (443, "Página del router"), (8080, "Web alternativa")]

# DNS conocidos que filtran o cifran (los demás se toman como el del proveedor)
DNS_CONOCIDOS = {
    "94.140.14.14": "AdGuard (sin publicidad)", "94.140.15.15": "AdGuard (sin publicidad)",
    "1.1.1.1": "Cloudflare", "1.0.0.1": "Cloudflare", "1.1.1.2": "Cloudflare (sin malware)",
    "9.9.9.9": "Quad9 (sin malware)", "149.112.112.112": "Quad9 (sin malware)",
    "8.8.8.8": "Google", "8.8.4.4": "Google",
}


def chequeo(id_, titulo, estado, detalle, consejo="", peso=1):
    """estado: bien | atencion | riesgo | sin-datos"""
    return {"id": id_, "titulo": titulo, "estado": estado, "detalle": detalle, "consejo": consejo, "peso": peso}


class Auditor:
    def __init__(self, router, cfg, log, notificar, iso, leer_json, guardar_json, nombres):
        self.router, self.cfg, self.log, self.notificar, self.iso = router, cfg, log, notificar, iso
        self.leer_json, self.guardar_json, self.nombres = leer_json, guardar_json, nombres
        self.datos = leer_json("seguridad.json", {"actual": None, "anterior": None})
        self.revisando = False
        self.lock = threading.Lock()

    # ------------------------------------------------------------ partes
    def _gateway(self):
        return re.sub(r"^https?://", "", self.cfg["router_url"]).split("/")[0].split(":")[0]

    def _puertos(self, host):
        abiertos = []
        for p, nombre in PUERTOS:
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(1.5)
            try:
                if s.connect_ex((host, p)) == 0:
                    abiertos.append((p, nombre))
            except OSError:
                pass
            finally:
                s.close()
        return abiertos

    def _upnp(self):
        """Busca el router por UPnP y lista los puertos que tiene abiertos. Devuelve (encontrado, lista|None)."""
        msg = ("M-SEARCH * HTTP/1.1\r\nHOST: 239.255.255.250:1900\r\nMAN: \"ssdp:discover\"\r\nMX: 2\r\n"
               "ST: urn:schemas-upnp-org:device:InternetGatewayDevice:1\r\n\r\n").encode()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        s.settimeout(3)
        ubicacion = None
        try:
            s.sendto(msg, ("239.255.255.250", 1900))
            fin = time.time() + 3
            while time.time() < fin and not ubicacion:
                datos, _ = s.recvfrom(4096)
                m = re.search(rb"(?im)^location:\s*(\S+)", datos)
                if m:
                    ubicacion = m.group(1).decode("latin-1")
        except OSError:
            pass
        finally:
            s.close()
        if not ubicacion:
            return False, None
        try:
            xml = SIN_PROXY.open(ubicacion, timeout=5).read()
            raiz = ET.fromstring(xml)
            control, tipo = None, None
            for srv in raiz.iter():
                if srv.tag.endswith("service"):
                    t = next((c.text for c in srv if c.tag.endswith("serviceType")), "") or ""
                    u = next((c.text for c in srv if c.tag.endswith("controlURL")), "") or ""
                    if "WANIPConnection" in t or "WANPPPConnection" in t:
                        control, tipo = urllib.parse.urljoin(ubicacion, u), t
                        break
            if not control:
                return True, None
            lista = []
            for i in range(64):
                cuerpo = ('<?xml version="1.0"?><s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" '
                          's:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/"><s:Body>'
                          '<u:GetGenericPortMappingEntry xmlns:u="%s"><NewPortMappingIndex>%d</NewPortMappingIndex>'
                          '</u:GetGenericPortMappingEntry></s:Body></s:Envelope>' % (tipo, i)).encode()
                req = urllib.request.Request(control, data=cuerpo, headers={
                    "Content-Type": 'text/xml; charset="utf-8"',
                    "SOAPAction": '"%s#GetGenericPortMappingEntry"' % tipo})
                try:
                    r = SIN_PROXY.open(req, timeout=5).read().decode("utf-8", "replace")
                except Exception:
                    break  # sin más entradas (el router contesta con error)

                def campo(n):
                    m = re.search(r"<%s>([^<]*)</%s>" % (n, n), r)
                    return m.group(1) if m else ""
                lista.append({"puerto": campo("NewExternalPort"), "protocolo": campo("NewProtocol"),
                              "equipo": self.nombres(campo("NewInternalClient")),
                              "programa": campo("NewPortMappingDescription")[:40]})
            return True, lista
        except Exception as e:
            self.log("Seguridad: UPnP no se pudo leer: %s" % e)
            return True, None

    def _dns_compu(self):
        try:
            p = subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                                "Get-DnsClientServerAddress -AddressFamily IPv4 | Where-Object { $_.ServerAddresses } | "
                                "ForEach-Object { $_.ServerAddresses }"],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=30,
                               creationflags=0x08000000 if os.name == "nt" else 0)
            ips = []
            for l in p.stdout.decode("utf-8", "replace").split():
                if re.match(r"^\d+\.\d+\.\d+\.\d+$", l) and l not in ips:
                    ips.append(l)
            return ips or None
        except Exception:
            return None

    def _router(self):
        """Ajustes del router con router.ps1 seguridad (solo lectura). None si no se pudo."""
        r = self.router
        if time.time() < max(r.bloqueado_hasta, r.reiniciando_hasta, r.pausado_hasta):
            return None, "El router está ocupado (pausado, reiniciando o con login rechazado)."
        with r.lock:
            try:
                rc, out, err = r._correr("seguridad", timeout=150)
            except subprocess.TimeoutExpired:
                return None, "El router no respondió a tiempo."
        lineas = [l for l in out.splitlines() if l.startswith("SEGURIDAD ")]
        if rc != 0 or not lineas:
            tipo, msg = r._mensaje_error(rc, out, err)
            if tipo == "login":
                r.bloqueado_hasta = time.time() + 15 * 60
            return None, msg
        return json.loads(lineas[-1][len("SEGURIDAD "):]), None

    # ------------------------------------------------------------ armar el informe
    def _evaluar(self, puertos, upnp_ok, upnp_lista, ajustes, error_router, dns):
        c = []
        sin = "No se pudo revisar: " + (error_router or "el router no contestó.")
        a = ajustes or {}

        # acceso remoto
        ar = a.get("acceso_remoto")
        if not ajustes or ar is None or ar.get("http") is None:
            c.append(chequeo("remoto", "Entrar al router desde internet", "sin-datos", sin, peso=3))
        elif ar.get("http") or ar.get("https"):
            c.append(chequeo("remoto", "Entrar al router desde internet", "riesgo",
                             "La gestión remota está prendida: la página del router se puede abrir desde internet.",
                             "Apagala en Avanzado → Gestión Remota.", 3))
        else:
            c.append(chequeo("remoto", "Entrar al router desde internet", "bien",
                             "Apagado: la página del router solo se abre desde tu casa.", peso=3))

        # Wi-Fi
        redes = a.get("redes") or []
        if not redes:
            c.append(chequeo("wifi", "Cifrado del Wi‑Fi", "sin-datos", sin, peso=3))
        else:
            peor, partes = "bien", []
            for red in redes:
                sec = red.get("seguridad") or ""
                if re.search(r"None|WEP", sec, re.I):
                    est, txt = "riesgo", "abierta o con WEP"
                elif re.search(r"WPA3", sec, re.I) or sec == "WPA2_PSK_AES":
                    est, txt = "bien", "WPA3" if "WPA3" in sec else "WPA2 (AES)"
                elif sec:
                    est, txt = "atencion", "WPA mezclado o TKIP"
                else:
                    est, txt = "sin-datos", "sin datos"
                partes.append("%s: %s" % (red.get("banda"), txt))
                orden = {"riesgo": 3, "atencion": 2, "sin-datos": 1, "bien": 0}
                if orden[est] > orden[peor]:
                    peor = est
            c.append(chequeo("wifi", "Cifrado del Wi‑Fi", peor, ". ".join(partes) + ".",
                             "" if peor == "bien" else "Poné WPA2-PSK (AES) o WPA3 en las dos redes.", 3))

        # WPS
        if a.get("wps") is None:
            c.append(chequeo("wps", "WPS (conectar con el botón)", "sin-datos", sin))
        elif a.get("wps") and a.get("wps_pin"):
            c.append(chequeo("wps", "WPS (conectar con el botón)", "riesgo",
                             "Prendido con PIN: el PIN de 8 números se puede adivinar en pocas horas.",
                             "Apagá el WPS (o al menos el PIN) en Gateway → Conexión → Wi‑Fi.", 2))
        elif a.get("wps"):
            c.append(chequeo("wps", "WPS (conectar con el botón)", "atencion",
                             "Prendido solo con el botón (sin PIN). Es poco riesgo: hay que tocar el router.",
                             "Si nadie lo usa, apagalo en Gateway → Conexión → Wi‑Fi.", 1))
        else:
            c.append(chequeo("wps", "WPS (conectar con el botón)", "bien", "Apagado.", peso=1))

        # UPnP
        if ajustes is None and not upnp_ok:
            c.append(chequeo("upnp", "UPnP (programas que abren puertos solos)", "sin-datos", sin, peso=2))
        else:
            prendido = a.get("upnp") if ajustes else upnp_ok
            if not prendido and not upnp_ok:
                c.append(chequeo("upnp", "UPnP (programas que abren puertos solos)", "bien", "Apagado.", peso=2))
            else:
                if upnp_lista is None:
                    det = "Prendido. No pude leer qué puertos abrió."
                elif not upnp_lista:
                    det = "Prendido, pero hoy ningún programa abrió puertos."
                else:
                    det = "Prendido, con %d puerto(s) abierto(s) hacia internet: %s." % (len(upnp_lista), "; ".join(
                        "%s/%s → %s%s" % (m["puerto"], m["protocolo"], m["equipo"],
                                          " (" + m["programa"] + ")" if m["programa"] else "") for m in upnp_lista[:8]))
                c.append(chequeo("upnp", "UPnP (programas que abren puertos solos)", "atencion", det,
                                 "Si no jugás online ni usás programas que lo necesiten, apagalo en Avanzado → "
                                 "Detección de dispositivos. Si lo usás, dejalo y revisá la lista de vez en cuando.", 2))

        # DMZ y reenvío
        if a.get("dmz") is None:
            c.append(chequeo("dmz", "DMZ (un equipo expuesto a internet)", "sin-datos", sin, peso=3))
        elif a.get("dmz"):
            c.append(chequeo("dmz", "DMZ (un equipo expuesto a internet)", "riesgo",
                             "Prendida: un equipo de la casa recibe todo lo que llega de internet.",
                             "Apagala en Avanzado → DMZ, salvo que sepas para qué está.", 3))
        else:
            c.append(chequeo("dmz", "DMZ (un equipo expuesto a internet)", "bien", "Apagada.", peso=3))
        n = a.get("reenvio_puertos")
        if n is None:
            c.append(chequeo("reenvio", "Puertos abiertos a mano", "sin-datos", sin, peso=2))
        elif n:
            c.append(chequeo("reenvio", "Puertos abiertos a mano", "atencion", "Hay %d regla(s) de reenvío de puertos." % n,
                             "Revisá en Avanzado → Reenvío de Puertos que sean todas tuyas y sigan haciendo falta.", 2))
        else:
            c.append(chequeo("reenvio", "Puertos abiertos a mano", "bien", "No hay ninguna regla.", peso=2))

        # firewall
        fw = a.get("firewall")
        nombres_fw = {"high": "Alta", "medium": "Media", "low": "Mínima", "custom": "Personalizada"}
        if fw is None:
            c.append(chequeo("firewall", "Firewall del router", "sin-datos", sin))
        elif fw == "low":
            c.append(chequeo("firewall", "Firewall del router", "atencion", "En seguridad mínima: no bloquea nada.",
                             "Pasalo a Media en Gateway → Firewall → IPv4.", 1))
        else:
            c.append(chequeo("firewall", "Firewall del router", "bien", "Seguridad " + nombres_fw.get(fw, fw) + ".", peso=1))

        # puertos del router vistos desde la casa
        if not puertos:  # ni siquiera responde la página del router: no se llegó al router
            c.append(chequeo("puertos", "Puertas del router abiertas a la casa", "sin-datos", "No pude llegar al router para probar.", peso=2))
        else:
            graves = [x for x in puertos if x[0] == 23]
            medios = [x for x in puertos if x[0] in (22, 7547)]
            lista = ", ".join("%d (%s)" % x for x in puertos) or "ninguna de las que pruebo"
            if graves:
                est, cons = "riesgo", "Telnet manda todo sin cifrar. Pedile a Personal que lo desactive."
            elif medios:
                est, cons = "atencion", "Son de mantenimiento: no las podés cerrar vos, pero conviene que la clave del router no sea la de fábrica."
            else:
                est, cons = "bien", ""
            c.append(chequeo("puertos", "Puertas del router abiertas a la casa", est, "Responden: " + lista + ".", cons, 2))

        # canales
        r24 = next((r for r in redes if r.get("banda", "").startswith("2")), None)
        if not r24:
            c.append(chequeo("canal", "Canal del Wi‑Fi 2,4 GHz", "sin-datos", sin))
        elif str(r24.get("canal")) in ("1", "6", "11") and str(r24.get("ancho", "")).startswith("20"):
            c.append(chequeo("canal", "Canal del Wi‑Fi 2,4 GHz", "bien",
                             "Canal %s con 20 MHz: no se pisa con los vecinos." % r24.get("canal"), peso=1))
        else:
            c.append(chequeo("canal", "Canal del Wi‑Fi 2,4 GHz", "atencion",
                             "Canal %s, ancho %s." % (r24.get("canal"), r24.get("ancho")),
                             "Usá el canal 1, 6 u 11 con 20 MHz.", 1))

        # DNS
        if dns is None:
            c.append(chequeo("dns", "DNS de la compu", "sin-datos", "No se pudo leer."))
        else:
            conocidos = [DNS_CONOCIDOS[d] for d in dns if d in DNS_CONOCIDOS]
            if conocidos:
                c.append(chequeo("dns", "DNS de la compu", "bien", "Usa " + ", ".join(sorted(set(conocidos))) + ".", peso=1))
            else:
                c.append(chequeo("dns", "DNS de la compu", "atencion",
                                 "Usa el del router, que pregunta al de Personal sin cifrar y sin filtrar publicidad.",
                                 "El router no deja cambiarlo para toda la casa: ponelo en cada equipo "
                                 "(en el celu: DNS privado → dns.adguard-dns.com).", 1))
        return c

    @staticmethod
    def _puntaje(chequeos):
        total = sum(x["peso"] for x in chequeos)
        conocidos = [x for x in chequeos if x["estado"] != "sin-datos"]
        posible = sum(x["peso"] for x in conocidos)
        valor = {"bien": 1.0, "atencion": 0.5, "riesgo": 0.0}
        logrado = sum(x["peso"] * valor[x["estado"]] for x in conocidos)
        return (round(100 * logrado / posible) if posible else None), (round(100 * posible / total) if total else 0)

    # ------------------------------------------------------------ revisar
    def revisar(self, motivo="a pedido"):
        if not self.lock.acquire(blocking=False):
            return
        self.revisando = True
        try:
            gw = self._gateway()
            try:
                puertos = self._puertos(gw)
            except Exception:
                puertos = None
            upnp_ok, upnp_lista = self._upnp()
            try:
                ajustes, error_router = self._router()
            except Exception as e:
                ajustes, error_router = None, "No pude consultar el router (%s)." % e.__class__.__name__
            dns = self._dns_compu()
            chequeos = self._evaluar(puertos, upnp_ok, upnp_lista, ajustes, error_router, dns)
            puntaje, cobertura = self._puntaje(chequeos)
            informe = {"fecha": self.iso(), "motivo": motivo, "puntaje": puntaje, "cobertura": cobertura,
                       "version_router": (ajustes or {}).get("version"), "chequeos": chequeos}
            anterior = self.datos.get("actual")
            cambios = []
            if anterior:
                antes = {x["id"]: x["estado"] for x in anterior.get("chequeos", [])}
                for x in chequeos:
                    if x["id"] in antes and antes[x["id"]] != x["estado"] and "sin-datos" not in (antes[x["id"]], x["estado"]):
                        cambios.append({"id": x["id"], "titulo": x["titulo"], "antes": antes[x["id"]], "ahora": x["estado"]})
            informe["cambios"] = cambios
            self.datos = {"actual": informe, "anterior": anterior}
            self.guardar_json("seguridad.json", self.datos)
            self.log("Seguridad: puntaje %s, revisado %s%%, %d cambio(s) (%s)" % (puntaje, cobertura, len(cambios), motivo))
            if cambios and motivo == "vigilancia":
                peores = [x for x in cambios if x["ahora"] in ("riesgo", "atencion")]
                self.notificar("Seguridad de la red: algo cambió",
                               "; ".join(x["titulo"] for x in (peores or cambios))[:200])
        finally:
            self.revisando = False
            self.lock.release()

    def empezar(self, motivo="a pedido"):
        if self.revisando:
            return False
        threading.Thread(target=self.revisar, args=(motivo,), daemon=True).start()
        return True

    def bucle(self, cada_minutos=120):
        """Vigilancia: revisa cada 2 horas y avisa solo si algo cambió."""
        time.sleep(300)
        while True:
            self.revisar("vigilancia")
            time.sleep(cada_minutos * 60)

    def estado(self):
        return {"revisando": self.revisando, "actual": self.datos.get("actual"),
                "anterior_fecha": (self.datos.get("anterior") or {}).get("fecha"),
                "anterior_puntaje": (self.datos.get("anterior") or {}).get("puntaje")}
