import http.client
import json
import math
import sys
import tempfile
import threading
import unittest
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np

WURZEL = Path(__file__).parents[1]
sys.path[:0] = [str(WURZEL), str(WURZEL / "beispiel")]

import erzeugen  # noqa: E402
from heftlehre import server  # noqa: E402
from heftlehre.erkennung import Abschnitt, analysiere, drehen, verketten  # noqa: E402
from heftlehre.step_import import lade_step  # noqa: E402

BEISPIEL = WURZEL / "beispiel" / "beispiel-erfunden.step"


def rundreise(liste):
    with tempfile.TemporaryDirectory() as ordner:
        pfad = Path(ordner) / "t.step"
        erzeugen.schreibe(pfad, liste)
        return analysiere(lade_step(pfad))


class Erkennung(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.teile, cls.stoesse, cls.hinweise = analysiere(lade_step(BEISPIEL))
        cls.nach_name = {t.name: t for t in cls.teile}

    def test_nur_rohre_werden_rohre(self):
        self.assertEqual({t.name for t in self.teile if t.art == "rohr"},
                         {"Rohr 16x2,5 lang", "Rohr 16x2,5 kurz", "Rohr 10x2 Schlange"})

    def test_masse(self):
        t = self.nach_name["Rohr 10x2 Schlange"]
        self.assertEqual((t.aussen, t.innen), (10, 6))
        boegen = [s for s in t.verlauf if s.art == "bogen"]
        self.assertEqual(len(boegen), 5)
        for b in boegen:
            self.assertAlmostEqual(b.radius, 30, 3)
        # Länge = Eckenzug minus Abkürzung je 90°-Bogen
        ecken = np.array([(0, 25, 0), (0, 120, 0), (180, 120, 47), (180, 260, 47), (0, 260, 47), (0, 400, 47), (150, 400, 47)])
        soll = np.linalg.norm(np.diff(ecken, axis=0), axis=1).sum() - 5 * 30 * (2 - math.pi / 2)
        self.assertAlmostEqual(t.laenge, soll, 2)

    def test_verlauf_ist_durchgehend(self):
        for t in self.teile:
            for s, n in zip(t.verlauf, t.verlauf[1:]):
                self.assertLess(np.linalg.norm(s.b - n.a), 0.01)
                self.assertLess(np.linalg.norm(np.array(s.punkte()[-1]) - s.b), 0.01)

    def test_stossstellen(self):
        arten = [s["art"] for s in self.stoesse]
        self.assertEqual((arten.count("stumpf"), arten.count("einsteck"), arten.count("pruefen")), (5, 1, 0))
        muffe = next(s for s in self.stoesse if s["art"] == "einsteck")
        np.testing.assert_allclose(muffe["ort"], (1485, 60, 0), atol=1.01)

    def test_wurzelspalt_und_freies_ende(self):
        teile, stoesse, _ = rundreise([("A", erzeugen.rohr([(0, 0, 0), (100, 0, 0)], 16, 2.5, 48)),
                                       ("B", erzeugen.rohr([(101.5, 0, 0), (200, 0, 0)], 16, 2.5, 48))])
        self.assertEqual(len(stoesse), 1)
        self.assertAlmostEqual(stoesse[0]["spalt"], 1.5, 3)
        self.assertTrue(all(any("freies Rohrende" in h for h in t.hinweise) for t in teile))

    def test_fremder_bogen_wird_berechnet(self):
        x, y = np.eye(3)[:2]
        verlauf, ganz = verketten([Abschnitt("gerade", 0 * x, 100 * x, x, x),
                                   Abschnitt("gerade", 148 * x + 48 * y, 148 * x + 200 * y, y, y)])
        self.assertTrue(ganz)
        self.assertAlmostEqual(verlauf[1].radius, 48)
        self.assertAlmostEqual(verlauf[1].winkel, math.pi / 2)

    def test_schief_im_raum(self):
        achse = np.array([1, 2, 3]) / math.sqrt(14)
        ecken = [drehen(np.array(p, float), achse, 0.7) for p in [(0, 0, 0), (300, 0, 0), (400, 90, 60)]]
        teile, _, _ = rundreise([("A", erzeugen.rohr(ecken, 8, 1.5, 24))])
        self.assertEqual((teile[0].art, teile[0].aussen, len(teile[0].verlauf)), ("rohr", 8, 3))

    def test_tischlage_flach(self):
        lage = np.array(server.auswerten(BEISPIEL)["lage"])
        np.testing.assert_allclose(lage @ lage.T, np.eye(3), atol=1e-3)
        self.assertAlmostEqual(np.linalg.det(lage), 1, 3)
        # Das lange gerade Rohr (Modell-X) liegt parallel zur Tischlänge, nichts ist gekippt
        self.assertAlmostEqual(abs(lage[0][0]), 1, 3)
        self.assertAlmostEqual(abs(lage[2][2]), 1, 3)


class Server(unittest.TestCase):
    def setUp(self):
        self.s = ThreadingHTTPServer(("127.0.0.1", 0), server.Anfrage)
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)

    def anfrage(self, art, pfad, inhalt=None, **kopf):
        v = http.client.HTTPConnection("127.0.0.1", self.s.server_port)
        v.request(art, pfad, inhalt, {k.replace("_", "-"): w for k, w in kopf.items()})
        a = v.getresponse()
        return a.status, a.read()

    def test_laden(self):
        code, text = self.anfrage("POST", "/api/laden", BEISPIEL.read_bytes(), X_Heftlehre="1")
        self.assertEqual((code, len(json.loads(text)["teile"])), (200, 8))

    def test_keine_step(self):
        code, text = self.anfrage("POST", "/api/laden", b"kein step", X_Heftlehre="1")
        self.assertEqual(code, 422, text)

    def test_fremde_zugriffe(self):
        self.assertEqual(self.anfrage("GET", "/", Host="boese.example")[0], 403)
        self.assertEqual(self.anfrage("POST", "/api/laden", b"x")[0], 403)
        self.assertEqual(self.anfrage("GET", "/../server.py")[0], 404)


if __name__ == "__main__":
    unittest.main()
