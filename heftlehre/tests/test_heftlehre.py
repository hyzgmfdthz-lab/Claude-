import http.client
import io
import json
import math
import sys
import tempfile
import threading
import unittest
import xml.etree.ElementTree as ET
import zipfile
from http.server import ThreadingHTTPServer
from pathlib import Path

import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.gp import gp_Trsf

WURZEL = Path(__file__).parents[1]
sys.path[:0] = [str(WURZEL), str(WURZEL / "beispiel")]

import erzeugen  # noqa: E402
from heftlehre import server  # noqa: E402
from heftlehre.erkennung import Abschnitt, analysiere, drehen, verketten  # noqa: E402
from heftlehre.ausgabe import aufstellplan  # noqa: E402
from heftlehre.lage import vernetze  # noqa: E402
from heftlehre.negativ import _kreis  # noqa: E402
from heftlehre.schrift import saeubern, umrisse  # noqa: E402
from heftlehre.step_import import lade_step  # noqa: E402
from heftlehre.vorrichtung import EingabeFehler, _prisma, _zylinder, distanzplatte, halter_mitte, probestueck, volumen, wechsel, wechselhalter  # noqa: E402

BEISPIEL = WURZEL / "beispiel" / "erfunden-beispiel.step"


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


def plane(name, hoehe=60, ort=(1000, 600), **mehr):
    """Baugruppe laden, wie die Oberfläche auf den Tisch legen und planen."""
    d = server.auswerten(WURZEL / "beispiel" / f"erfunden-{name}.step")
    lage = np.array(d["lage"])
    p = np.concatenate([n[0] for n in server.MODELL["netze"]]) @ lage.T
    matrix = np.c_[lage, np.array([*ort, hoehe]) - p.min(0)]
    lose = [t["nr"] for t in d["teile"] if t["lose"]]
    anfrage = {"id": d["id"], "matrix": matrix.tolist(), "artikel": "Test-0001", "revision": "R01", "lose": lose, "bauart": "bloecke", **mehr}
    return anfrage, server.planen(anfrage), server.MODELL["planer"]


def server_lage(planer):
    lage = gp_Trsf()
    lage.SetValues(*(float(w) for z in range(3) for w in (*planer.R[z], planer.t[z])))
    return lage


class Vorrichtung(unittest.TestCase):
    def pruefe(self, name, bauart="bloecke"):
        anfrage, antwort, planer = plane(name, bauart=bauart)
        self.assertEqual([b["fehler"] for b in antwort["bloecke"]], [""] * len(antwort["bloecke"]))
        self.assertEqual(antwort["negativ"], bauart == "negativ")
        elemente = planer.elemente if bauart == "negativ" else planer.bloecke
        # Jedes Rohr und Formteil liegt in der Form und ist geklemmt, außer es ist als Hinweis gemeldet
        gehalten, geklemmt = {b.teil for b in elemente if b.art in ("auflage", "formteil")}, {b.teil for b in elemente if b.seite}
        for t in planer.fest:
            for menge in (gehalten, geklemmt):
                if t.nr not in menge:
                    self.assertTrue(any(f"{t.nr} {t.name}" in h for h in antwort["hinweise"]), t.name)
        # Kein Tischloch doppelt belegt
        alle = [l for b in planer.bloecke for l in b.loecher]
        self.assertEqual(len(alle), len(set(alle)))
        # Mit den CAD-Körpern nachmessen: nichts kommt näher als das Spiel, Auflagen treffen es genau
        m = gp_Trsf()
        m.SetValues(*(float(w) for z in range(3) for w in (*planer.R[z], planer.t[z])))
        formen = {t.nr: BRepBuilderAPI_Transform(t.form, m, True).Shape() for t in planer.fest}
        abstand = lambda a, b: BRepExtrema_DistShapeShape(a, b).Value()
        for b in planer.bloecke:
            self.assertGreaterEqual(b.fuss.min(), -10)
            self.assertLessEqual(max(np.ptp(b.fuss, axis=0)), 300.01)
            if b.art == "segment":
                self.assertAlmostEqual(min(abstand(b.form, f) for f in formen.values()), 0.5, 2, f"{name} B{b.nr}")
            elif b.art == "formteil":       # Nest aus Linienzug: bis zu 0,16 mm weiter, nie enger
                self.assertTrue(0.495 < abstand(b.form, formen[b.teil]) < 0.66, f"{name} B{b.nr} {abstand(b.form, formen[b.teil])}")
            else:
                self.assertAlmostEqual(abstand(b.form, formen[b.teil]), 0.5, 2, f"{name} B{b.nr}")
        # 3 mm: die eigene Wand neben dem Arm reicht 2,5 mm über das Rohr
        # Arm und Griff jedes Spanners sind frei von Rohren, Formteilen und Blöcken
        e = planer.e
        for b in planer.bloecke:
            for k in b.spanner:
                fuss, kontakt, r = np.array(k["fuss"]), np.array(k["kontakt"]), np.array([*k["richtung"], 0])
                self.assertAlmostEqual(abs((fuss - kontakt) @ r), e.sp_weite + e.sp_laengs / 2, 3)
                self.assertAlmostEqual(kontakt[2] - fuss[2], e.sp_hoehe, 3)
                q = np.array([-r[1], r[0], 0]) * 7
                a, c = kontakt * [1, 1, 0] + [0, 0, kontakt[2] + 3] - r * 18, fuss * [1, 1, 0] + [0, 0, kontakt[2] + 3] + r * (e.sp_laengs / 2 + 12 + e.sp_griff)
                raum = _prisma([a - q, c - q, c + q, a + q], np.array([0, 0, e.sp_luft - 3]))
                for f in [*formen.values(), *(x.form for x in planer.bloecke)]:
                    self.assertLess(volumen(BRepAlgoAPI_Common(raum, f).Shape()), 0.1, f"{name} Spanner an B{b.nr}")
        # Druckdateien lesen: Volumen des Netzes stimmt mit dem CAD-Körper überein
        _, daten = server.exportieren(anfrage)
        paket = zipfile.ZipFile(io.BytesIO(daten))
        self.assertIn("Aufstellplan.html", paket.namelist())
        n = "{http://schemas.microsoft.com/3dmanufacturing/core/2015/02}"
        for b in planer.bloecke:
            with zipfile.ZipFile(io.BytesIO(paket.read(f"Druck/TEST-0001_R01_B{b.nr:02d}.3mf"))) as z:
                baum = ET.fromstring(z.read("3D/3dmodel.model"))
            e = np.array([[float(v.get(k)) for k in "xyz"] for v in baum.iter(n + "vertex")])
            d = np.array([[int(v.get(k)) for k in ("v1", "v2", "v3")] for v in baum.iter(n + "triangle")])
            v = np.einsum("ij,ij->i", e[d[:, 0]], np.cross(e[d[:, 1]], e[d[:, 2]])).sum() / 6
            self.assertAlmostEqual(v / volumen(b.form), 1, 2)
            self.assertAlmostEqual(e[:, 2].min(), 0, 3)

    def test_kurzes_rohr_bekommt_schmalen_block(self):
        _, antwort, _ = plane("beispiel")
        self.assertTrue(any(b["teil"] == 3 and b["schmal"] for b in antwort["bloecke"]))

    def test_aendern_laesst_andere_bloecke_in_ruhe(self):
        anfrage, vorher, _ = plane("beispiel")
        b = [dict(x) for x in vorher["bloecke"]]
        neu = next(x for x in b if x["art"] == "auflage" and x["teil"] == 1)
        neu.update(s=90, raster=None)
        nachher = server.planen({**anfrage, "bloecke": b})
        self.assertEqual([x["fehler"] for x in nachher["bloecke"]], [""] * len(b))
        for x, y in zip(vorher["bloecke"], nachher["bloecke"]):
            if x["nr"] != neu["nr"]:
                self.assertEqual(set(x["loecher"]), set(y["loecher"]))

    def test_senkrechter_fuss_passt_in_den_halter(self):
        """Nachgebauter AMF-6802-Fuß: steht frei auf dem Absatz, liegt an der Wand an, Schrauben gehen durch."""
        planer = plane("klein_8", einstellung=dict(sp_wechsel=0))[2]
        e, hoch = planer.e, np.array([0, 0, 1.0])
        geprueft = 0
        for b in planer.bloecke:
            for k in b.spanner:
                r, fuss = np.array([*k["richtung"], 0]), np.array(k["fuss"])
                l = b.laengs * b.wandseite
                block = lambda x0, x1, y0, y1, z0, z1: _prisma([fuss + r * x + l * y + hoch * z0 for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1))], hoch * (z1 - z0))
                for y in (2.55, -4.45):
                    blech = block(-16, 16, y, y + 1.9, 0.05, 38)
                    self.assertLess(volumen(BRepAlgoAPI_Common(blech, b.form).Shape()), 0.1, f"B{b.nr}")
                arm = block(-62, 0, -9, 9, 38, 50)
                hebel = block(-16, -4, -10.5, 10.5, 22.5, 140)
                for teil in (arm, hebel):
                    self.assertLess(volumen(BRepAlgoAPI_Common(teil, b.form).Shape()), 0.1, f"B{b.nr}")
                for x in (-10, 10):
                    schraube = _zylinder(fuss + r * x + hoch * 7.75 - l * 12, l, 2.5, 50)
                    self.assertLess(volumen(BRepAlgoAPI_Common(schraube, b.form).Shape()), 0.1, f"B{b.nr}")
                    rundum = _zylinder(fuss + r * x + hoch * 7.75 + l * 6, l, 4.5, 15)
                    self.assertGreater(volumen(BRepAlgoAPI_Common(rundum, b.form).Shape()), 0.99 * 15 * math.pi * (4.5 ** 2 - 2.75 ** 2))
                geprueft += 1
        self.assertGreaterEqual(geprueft, 3)
        self.assertAlmostEqual(volumen(distanzplatte(e)), 4.8 * (30 * 15.5 - 2 * math.pi * 2.75 ** 2), 1)

    def test_wechselhalter(self):
        """Ein und derselbe Halter lässt sich überall einstecken und drehen, stößt am Anschlag an und hält gegen Abheben."""
        hoch, geprueft, masse, drehungen = np.array([0, 0, 1.0]), 0, set(), set()
        for name, bauart in (("klein_8", "bloecke"), ("klein_8", "negativ"), ("ventil", "bloecke")):
            _, antwort, planer = plane(name, bauart=bauart)
            self.assertEqual(antwort["negativ"], bauart == "negativ")
            e = planer.e
            self.assertTrue(wechsel(e))
            masse.add(round(volumen(wechselhalter(e)), 2))
            rohre = [BRepBuilderAPI_Transform(t.form, server_lage(planer), True).Shape() for t in planer.fest]
            for b in planer.bloecke:
                elemente = planer.elemente if bauart == "negativ" else [b]
                for x in (x for x in elemente if x.seite and any(np.allclose(k["kontakt"][:2], x.saeule_mitte[:2]) for k in b.spanner)):
                    u, grund = x.quer * x.seite, x.saeule_mitte * [1, 1, 0] + hoch * x.konsole_oben(e)
                    v, m = np.cross(hoch, u), halter_mitte(e)              # Händigkeit wie gedruckt, nie gespiegelt

                    def gemeinsam(form, grad, dz):
                        c, d = math.cos(math.radians(grad)), math.sin(math.radians(grad))
                        halter = wechselhalter(e, lambda a, b, z: grund + u * (m + (a - m) * c - b * d) + v * ((a - m) * d + b * c) + hoch * (z + dz))
                        return volumen(BRepAlgoAPI_Common(halter, form).Shape())
                    s = x.wandseite
                    drehungen.add(s)
                    self.assertGreater(gemeinsam(b.form, 60 * -s, 0.02), 5, "falsche Richtung gesperrt")
                    for grad, dz in ((90, 25), (90, 8), (90, 0.02), (60, 0.02), (30, 0.02), (0, 0.02)):   # leicht angehoben: Flächen liegen auf
                        for form in (b.form, *rohre):
                            self.assertLess(gemeinsam(form, grad * s, dz), 0.1, f"{name} B{b.nr} {grad} {dz}")
                    self.assertGreater(gemeinsam(b.form, -3 * s, 0.02), 5, "Anschlag")
                    self.assertGreater(gemeinsam(b.form, 0, 1), 50, "Abheben")
                    geprueft += 1
        self.assertGreaterEqual(geprueft, 9)
        self.assertEqual(len(masse), 1)
        self.assertEqual(drehungen, {1, -1})
        gedruckt = wechselhalter(e)
        # Spanner mit Schrauben bleibt im Drehkreis: Köpfe in der Wand versenkt, Muttern und Schraubenenden innen
        for u in (e.sp_weite, e.sp_weite + e.sp_laengs):
            kopf = _zylinder(np.array([u, 6 + e.sp_lochhoehe, 0.0]), hoch, 4.25, 5)      # Drucklage: Wand liegt bei 0
            self.assertLess(volumen(BRepAlgoAPI_Common(kopf, gedruckt).Shape()), 0.1)
            self.assertLess(math.hypot(abs(u - halter_mitte(e)) + 4.6, 14.5), 21.5)
        self.assertAlmostEqual(np.ptp(vernetze(gedruckt)[0], axis=0)[2], 29, 2)
        self.assertGreater(volumen(probestueck(e)), 5e4)

    def hebel_frei(self, name):
        """Jede Spannerstelle des festen Halters gibt es auch mit Bajonett, und der offene Hebel schwenkt frei durch."""
        fest = plane(name, einstellung=dict(sp_wechsel=0))[1]
        _, antwort, planer = plane(name)
        zahl = lambda a: sum(len(b["spanner"]) if isinstance(b["spanner"], list) else bool(b["spanner"]) for b in a["bloecke"])
        self.assertGreaterEqual(zahl(antwort), zahl(fest))
        e, hoch = planer.e, np.array([0, 0, 1.0])
        formen = [BRepBuilderAPI_Transform(t.form, server_lage(planer), True).Shape() for t in planer.fest] + [b.form for b in planer.bloecke]
        for b in (b for b in planer.bloecke if b.seite):
            u, l = b.quer * b.seite, np.cross(hoch, b.quer * b.seite) * b.wandseite
            grund = b.saeule_mitte * [1, 1, 0] + u * halter_mitte(e) + hoch * (b.kontakt + 3)
            for grad in range(0, 91, 15):
                r = u * math.cos(math.radians(grad)) + l * math.sin(math.radians(grad))
                q = np.cross(hoch, r) * 11
                hebel = _prisma([grund - q, grund + r * 98 - q, grund + r * 98 + q, grund + q], hoch * 120)
                for f in formen:
                    self.assertLess(volumen(BRepAlgoAPI_Common(hebel, f).Shape()), 0.1, f"{name} B{b.nr} bei {grad} Grad")

    def test_waagerechter_fuss(self):
        masse = dict(sp_seitlich=0, sp_loch=4.2, sp_hoehe=0.75, sp_griff=89, sp_luft=140)
        antwort = plane("klein_8", einstellung=masse)[1]
        self.assertEqual({b["fehler"] for b in antwort["bloecke"]}, {""})
        self.assertTrue(any(b["spanner"] for b in antwort["bloecke"]))

    def test_spanner_schalten(self):
        anfrage, vorher, _ = plane("klein_8")
        self.assertFalse(any(b["spanner"] for b in plane("klein_8", spanner=False)[1]["bloecke"]))
        anfrage["id"] = server.MODELL["id"]
        b = [dict(x) for x in vorher["bloecke"]]
        ziel = next(x for x in b if x["spanner"] and x["art"] == "auflage")
        ziel.update(spanner=False, raster=None)
        nachher = server.planen({**anfrage, "bloecke": b})["bloecke"]
        self.assertEqual(sum(x["spanner"] for x in nachher), sum(x["spanner"] for x in vorher["bloecke"]) - 1)
        self.assertEqual([x["fehler"] for x in nachher], [""] * len(b))

    def test_automatik_waehlt_bauart(self):
        self.assertTrue(plane("klein_8", bauart="auto")[1]["negativ"])
        self.assertFalse(plane("gross_25", bauart="auto")[1]["negativ"])

    def test_unmoegliche_form_wird_zu_bloecken(self):
        for name in ("raeumlich", "gross_25"):
            antwort = plane(name, bauart="negativ")[1]
            self.assertFalse(antwort["negativ"])
            self.assertIn("Geschlossene Form geht", antwort["hinweise"][0])
            self.assertEqual({b["fehler"] for b in antwort["bloecke"]}, {""})

    def test_bogen_mit_beliebigem_zwischenpunkt(self):
        a, m, b = (100 * np.array([math.cos(w), math.sin(w), 0]) for w in (0, 0.9, 1.5))
        self.assertAlmostEqual(_kreis({"a": a, "m": m, "b": b})[2], 1.5)

    def test_tischecke_und_griffe_zum_schweisser(self):
        anfrage, antwort, planer = plane("gross_25", ort=(100, 100), kante="vorn")
        self.assertEqual({b["fehler"] for b in antwort["bloecke"]}, {""})
        fuss = np.vstack([b.fuss for b in planer.bloecke])
        self.assertTrue((fuss.min(0) < 60).all() and (fuss.min(0) > 0).all())
        zum, weg = (sum(v * k["richtung"][1] < -0.3 for b in planer.bloecke for k in b.spanner) for v in (1, -1))
        self.assertGreater(zum, weg)
        self.assertIn("Schweißer steht hier", aufstellplan(planer, "x"))

    def test_abbrechen(self):
        anfrage, _, _ = plane("klein_8")
        anfrage["revision"] = "R02"
        server.STAND["nr"] = 2
        with self.assertRaises(server.Abbruch):
            server.planen(anfrage, 1)
        self.assertTrue(server.planen(anfrage, 2)["bloecke"])

    def test_steil_tief_und_naht(self):
        anfrage, _, planer = plane("raeumlich", bloecke=[{"teil": 3, "s": 60}, {"teil": 1, "s": 20}, {"teil": 1, "s": 5000}])
        self.assertEqual(sorted(b.fehler[:12] for b in planer.bloecke), sorted(["Rohr ist hie", "Block ragt i", "Position lie"]))
        with self.assertRaises(EingabeFehler):
            server.exportieren(anfrage)
        self.assertIn("zu tief", plane("klein_8", 5, bloecke=[{"teil": 1, "s": 80}])[1]["bloecke"][0]["fehler"])

    def test_gegenprobe_findet_kollision(self):
        """Die Prüfung mit CAD-Körpern schlägt an, auch wenn die Planung etwas übersieht."""
        _, _, planer = plane("ventil", bloecke=[{"teil": 1, "s": 200}])
        b = planer.bloecke[0]
        planer.t = planer.t + [0, 3, 0]
        planer._pruefe([b])
        self.assertIn("Berührt", b.fehler)

    def test_ungueltige_eingaben(self):
        for falsch in ({"einstellung": {"spiel": -1}}, {"einstellung": {"spiel": "x"}}, {"matrix": [[1, 0, 0, 0]] * 3}, {"id": "alt"}):
            with self.assertRaises(EingabeFehler):
                plane("klein_8", **falsch)

    def test_schrift(self):
        self.assertEqual(saeubern("zb-12 <ä>"), "ZB-12 AE")
        # Fläche der Umrisse abzüglich der Löcher entspricht den gesetzten Punkten
        flaeche = lambda p: abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(p, p[1:] + p[:1]))) / 2
        for z, punkte in (("B", 20), ("1", 10), ("-", 5), ("8", 17), ("H", 17)):
            self.assertAlmostEqual(sum(flaeche(u) - sum(map(flaeche, l)) for u, l in umrisse(z, 0)), punkte, 6, z)


for _name in erzeugen.BAUGRUPPEN:
    setattr(Vorrichtung, f"test_baugruppe_{_name}", lambda self, n=_name: self.pruefe(n))
    setattr(Vorrichtung, f"test_hebel_{_name}", lambda self, n=_name: self.hebel_frei(n))
for _name in ("klein_8", "ventil"):
    setattr(Vorrichtung, f"test_negativ_{_name}", lambda self, n=_name: self.pruefe(n, "negativ"))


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
