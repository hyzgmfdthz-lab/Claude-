"""Lokaler Webserver. Lauscht nur auf 127.0.0.1 und baut keine Verbindungen nach außen auf."""
import argparse
import base64
import json
import tempfile
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from .erkennung import analysiere
from .lage import tischlage, vernetze
from .step_import import LadeFehler, lade_step

WEB = Path(__file__).parent / "web"
DATEIEN = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/app.js": ("app.js", "text/javascript; charset=utf-8"),
    "/stil.css": ("stil.css", "text/css; charset=utf-8"),
    "/lib/three.module.min.js": ("lib/three.module.min.js", "text/javascript; charset=utf-8"),
    "/lib/OrbitControls.js": ("lib/OrbitControls.js", "text/javascript; charset=utf-8"),
}
MAX_BYTES = 300 * 1024 * 1024
SPERRE = threading.Lock()   # der CAD-Kern rechnet immer nur an einer Datei


def _b64(feld, typ):
    return base64.b64encode(np.asarray(feld, typ).tobytes()).decode()


def _liste(v):
    return [round(float(x), 4) for x in v]


def auswerten(pfad):
    teile, stoesse, hinweise = analysiere(lade_step(pfad))
    netze = [vernetze(t.form) for t in teile]
    alle = np.concatenate([p for p, _ in netze])
    return {
        "teile": [{
            "nr": t.nr, "name": t.name, "art": t.art, "aussen": round(t.aussen, 2), "innen": round(t.innen, 2),
            "laenge": round(t.laenge, 1), "hinweise": t.hinweise,
            "verlauf": [{"art": s.art, "laenge": round(s.laenge, 1), "radius": round(s.radius, 1),
                         "winkel": round(float(np.degrees(s.winkel)), 1)} for s in t.verlauf],
            "linie": [_liste(p) for s in t.verlauf for p in s.punkte()],
            "punkte": _b64(p, "<f4"), "dreiecke": _b64(d, "<u4"),
        } for t, (p, d) in zip(teile, netze)],
        "stoesse": [{**s, "ort": _liste(s["ort"]), "richtung": _liste(s["richtung"]),
                     "spalt": round(s["spalt"], 2)} for s in stoesse],
        "hinweise": hinweise,
        "lage": [_liste(z) for z in tischlage(alle, teile)],
    }


class Anfrage(BaseHTTPRequestHandler):
    server_version = "Heftlehre"

    def _antwort(self, code, inhalt, typ):
        self.send_response(code)
        self.send_header("Content-Type", typ)
        self.send_header("Content-Length", str(len(inhalt)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        # Der Browser darf ausschließlich mit diesem lokalen Programm sprechen.
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; img-src 'self' data: blob:; object-src 'none'; "
                         "base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
        self.end_headers()
        self.wfile.write(inhalt)

    def _json(self, code, daten):
        self._antwort(code, json.dumps(daten).encode(), "application/json")

    def _lokal(self):
        port = self.server.server_port
        if self.headers.get("Host") in (f"127.0.0.1:{port}", f"localhost:{port}"):
            return True
        self._json(403, {"fehler": "Nur lokaler Zugriff erlaubt."})
        return False

    def do_GET(self):
        if not self._lokal():
            return
        eintrag = DATEIEN.get(self.path)
        if eintrag is None:
            return self._json(404, {"fehler": "Nicht gefunden."})
        self._antwort(200, (WEB / eintrag[0]).read_bytes(), eintrag[1])

    def do_POST(self):
        self.close_connection = True
        if not self._lokal():
            return
        # Eigener Header: fremde Webseiten können ihn nicht ohne Freigabe senden.
        if self.path != "/api/laden" or self.headers.get("X-Heftlehre") != "1":
            return self._json(403, {"fehler": "Anfrage nicht erlaubt."})
        try:
            laenge = int(self.headers.get("Content-Length", 0))
        except ValueError:
            laenge = 0
        if not 0 < laenge <= MAX_BYTES:
            return self._json(413, {"fehler": "Datei ist leer oder größer als 300 MB."})
        daten = self.rfile.read(laenge)
        try:
            # Die Kopie wird direkt nach dem Einlesen wieder gelöscht.
            with SPERRE, tempfile.TemporaryDirectory(prefix="heftlehre-") as ordner:
                pfad = Path(ordner) / "modell.step"
                pfad.write_bytes(daten)
                ergebnis = auswerten(pfad)
            self._json(200, ergebnis)
        except LadeFehler as fehler:
            self._json(422, {"fehler": str(fehler)})
        except Exception:
            traceback.print_exc()
            self._json(500, {"fehler": "Die Datei konnte nicht ausgewertet werden. Details stehen im Programmfenster."})

    def log_message(self, *_):
        pass


def main():
    argumente = argparse.ArgumentParser(description="Heftlehre – lokales Werkzeug für Heftvorrichtungen")
    argumente.add_argument("--port", type=int, default=0, help="fester Port (Standard: freier Port)")
    argumente.add_argument("--kein-browser", action="store_true")
    a = argumente.parse_args()
    server = ThreadingHTTPServer(("127.0.0.1", a.port), Anfrage)
    adresse = f"http://127.0.0.1:{server.server_port}/"
    print(f"Heftlehre läuft lokal: {adresse}\nZum Beenden dieses Fenster schließen.", flush=True)
    if not a.kein_browser:
        webbrowser.open(adresse)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
