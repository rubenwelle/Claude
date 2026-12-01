#!/usr/bin/env python3
"""Kleine webserver voor de Baby Speeltuin op je eigen netwerk.

Start met:  python3 server.py   (of: python3 server.py 8080)

Stuurt "niet onthouden"-headers mee, zodat telefoons altijd de nieuwste
versie laden na een git pull (anders blijft Safari oude bestanden gebruiken).
"""
import http.server
import os
import socket
import sys

POORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8080
MAP = os.path.dirname(os.path.abspath(__file__))


class GeenCacheHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=MAP, **kwargs)

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, must-revalidate")
        self.send_header("Pragma", "no-cache")
        self.send_header("Expires", "0")
        super().end_headers()


def lokaal_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.0.1", 80))  # er wordt niets verstuurd
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


if __name__ == "__main__":
    server = http.server.ThreadingHTTPServer(("0.0.0.0", POORT), GeenCacheHandler)
    print(f"Baby Speeltuin draait op:")
    print(f"  deze pc:   http://localhost:{POORT}")
    print(f"  telefoon:  http://{lokaal_ip()}:{POORT}")
    print("Stoppen: Ctrl+C")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
