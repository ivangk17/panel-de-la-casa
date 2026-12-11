"""Speed test de mentira (imita los dos caminos de speed.cloudflare.com que usa el panel)."""
import http.server
import socketserver
import threading

RELLENO = b"\0" * 65536


class Manejador(http.server.BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):
        pass

    def do_GET(self):
        if not self.path.startswith("/__down"):
            self.send_error(404)
            return
        try:
            n = int(self.path.split("bytes=")[1].split("&")[0])
        except (IndexError, ValueError):
            n = 0
        n = min(n, 5_000_000)
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Content-Length", str(n))
        self.send_header("cf-ray", "0123456789abcdef-EZE")
        self.end_headers()
        try:
            while n > 0:
                trozo = RELLENO[:min(n, len(RELLENO))]
                self.wfile.write(trozo)
                n -= len(trozo)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def do_POST(self):
        largo = int(self.headers.get("Content-Length") or 0)
        while largo > 0:
            leido = self.rfile.read(min(largo, 65536))
            if not leido:
                break
            largo -= len(leido)
        self.send_response(200)
        self.send_header("Content-Length", "0")
        self.end_headers()


class Servidor(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass  # el panel corta las descargas cuando ya midió lo suficiente: no es un error


def arrancar():
    """Arranca el speed test de mentira en un puerto libre. Devuelve (servidor, url_base)."""
    srv = Servidor(("127.0.0.1", 0), Manejador)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv, "http://127.0.0.1:%d" % srv.server_address[1]
