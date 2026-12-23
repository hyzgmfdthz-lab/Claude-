"""Lokaler Webserver. Lauscht nur auf 127.0.0.1 und baut keine Verbindungen nach außen auf."""
import argparse
import base64
import json
import secrets
import tempfile
import threading
import traceback
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import numpy as np

from .ausgabe import loecher, paket
from .erkennung import analysiere
from .lage import tischlage, vernetze
from .negativ import Negativ
from .schrift import saeubern
from .step_import import LadeFehler, lade_step
from .vorrichtung import EingabeFehler, Einstellung, Planer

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
MODELL = {}                 # zuletzt geladene Baugruppe, nur im Arbeitsspeicher
LOSE_NAMEN = ("mutter", "schraube", "nut_", "screw")


def _b64(feld, typ):
    return base64.b64encode(np.asarray(feld, typ).tobytes()).decode()


def _liste(v):
    return [round(float(x), 4) for x in v]


def auswerten(pfad):
    teile, stoesse, hinweise = analysiere(lade_step(pfad))
    netze = [(vernetze(t.form) if t.art == "rohr" else vernetze(t.form, 0.02, 0.1)) for t in teile]
    alle = np.concatenate([p for p, _ in netze])
    MODELL.clear()
    MODELL.update(id=secrets.token_hex(8), teile=teile, netze=netze, stoesse=stoesse, planer=None, speicher={})
    return {
        "id": MODELL["id"],
        "teile": [{
            "nr": t.nr, "name": t.name, "art": t.art, "aussen": round(t.aussen, 2), "innen": round(t.innen, 2),
            "laenge": round(t.laenge, 1), "hinweise": t.hinweise,
            "lose": t.art == "formteil" and any(w in t.name.lower() for w in LOSE_NAMEN),
            "verlauf": [{"art": s.art, "laenge": round(s.laenge, 1), "radius": round(s.radius, 1),
                         "winkel": round(float(np.degrees(s.winkel)), 1)} for s in t.verlauf],
            "linie": [_liste(p) for s in t.verlauf for p in s.punkte()],
            "punkte": _b64(p, "<f4"), "dreiecke": _b64(d, "<u4"),
        } for t, (p, d) in zip(teile, netze)],
        "stoesse": [{**s, "ort": _liste(s["ort"]), "richtung": _liste(s["richtung"]),
                     "spalt": round(s["spalt"], 2)} for s in stoesse],
        "hinweise": hinweise,
        "lage": tischlage(alle, teile).tolist(),
    }


def _modell(daten):
    if not MODELL or daten.get("id") != MODELL["id"]:
        raise EingabeFehler("Die Baugruppe ist nicht mehr geladen. Bitte die STEP-Datei neu öffnen.")
    return MODELL


def planen(daten):
    m = _modell(daten)
    m["planer"] = None
    kopf = [saeubern(str(daten.get(k, ""))) for k in ("artikel", "revision")]
    bauart, vorgabe, spanner = daten.get("bauart", "auto"), daten.get("bloecke"), bool(daten.get("spanner", True))
    if len(m["speicher"]) > 400:
        m["speicher"].clear()

    def neu(klasse):
        return klasse(m["teile"], m["netze"], m["stoesse"], daten["matrix"], Einstellung.aus(daten.get("einstellung", {})),
                      set(daten.get("lose", [])))

    def fertig(planer):
        if vorgabe is not None:
            planer.uebernimm(vorgabe)
        else:
            planer.plane(spanner)
        planer.baue(kopf, m["speicher"])
        return planer

    if vorgabe is not None:
        planer = fertig(neu(Planer))
    else:
        probe = neu(Planer)
        groesse = np.ptp(np.concatenate([probe.punkte[t.nr] for t in probe.fest]), axis=0)[:2]
        negativ = bauart == "negativ" or bauart == "auto" and (groesse <= 2 * probe.e.druck_xy).all()
        planer = fertig(neu(Negativ if negativ else Planer))
        if negativ and bauart == "auto" and any(b.fehler for b in planer.bloecke):
            planer = fertig(neu(Planer))
            planer.hinweise.append("Ein geschlossenes Negativ war hier nicht möglich, deshalb einzelne Blöcke.")
    m["planer"], m["kopf"] = planer, kopf
    bloecke = []
    for b in planer.bloecke:
        eintrag = {"nr": b.nr, "art": b.art, "teil": b.teil, "s": b.s, "schluessel": b.schluessel, "mulde": b.mulde,
                   "seite": b.seite, "spanner": bool(b.seite), "schmal": b.art == "auflage" and b.laenge < planer.e.blocklaenge, "fehler": b.fehler}
        if b.form is not None:
            punkte, dreiecke = vernetze(b.form)
            eintrag |= {"punkte": _b64(punkte, "<f4"), "dreiecke": _b64(dreiecke, "<u4"), "loecher": loecher(b), "raster": b.loecher,
                        "bolzen": [_liste(planer._loch(*l)) for l in b.loecher], "marke": _liste((*b.saeule_mitte[:2], b.oben)),
                        "spannerlage": [{k: _liste(v) for k, v in s.items()} for s in b.spanner],
                        "material": "ASA" if b.nah_an_naht else "PETG", "masse": [round(float(w)) for w in np.ptp(punkte, axis=0)]}
        bloecke.append(eintrag)
    return {"bloecke": bloecke, "hinweise": planer.hinweise, "negativ": isinstance(planer, Negativ),
            "moeglich": [*planer.moegliche_anschlaege(), *planer.formteile()]}


def exportieren(daten):
    m = _modell(daten)
    if m["planer"] is None or not any(not b.fehler for b in m["planer"].bloecke):
        raise EingabeFehler("Es gibt noch keine druckbaren Blöcke.")
    if any(b.fehler for b in m["planer"].bloecke):
        raise EingabeFehler("Mindestens ein Block hat einen Fehler. Bitte verschieben oder löschen.")
    return paket(m["planer"], *m["kopf"])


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
        if self.path not in ("/api/laden", "/api/planen", "/api/export") or self.headers.get("X-Heftlehre") != "1":
            return self._json(403, {"fehler": "Anfrage nicht erlaubt."})
        try:
            laenge = int(self.headers.get("Content-Length", 0))
        except ValueError:
            laenge = 0
        if not 0 < laenge <= MAX_BYTES:
            return self._json(413, {"fehler": "Datei ist leer oder größer als 300 MB."})
        inhalt = self.rfile.read(laenge)
        try:
            with SPERRE:
                if self.path == "/api/laden":
                    # Die Kopie wird direkt nach dem Einlesen wieder gelöscht.
                    with tempfile.TemporaryDirectory(prefix="heftlehre-") as ordner:
                        pfad = Path(ordner) / "modell.step"
                        pfad.write_bytes(inhalt)
                        ergebnis = auswerten(pfad)
                elif self.path == "/api/planen":
                    ergebnis = planen(json.loads(inhalt))
                else:
                    name, daten = exportieren(json.loads(inhalt))
                    ergebnis = {"name": name, "daten": base64.b64encode(daten).decode()}
            self._json(200, ergebnis)
        except (LadeFehler, EingabeFehler) as fehler:
            self._json(422, {"fehler": str(fehler)})
        except Exception:
            traceback.print_exc()
            self._json(500, {"fehler": "Das hat nicht funktioniert. Details stehen im Programmfenster."})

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
