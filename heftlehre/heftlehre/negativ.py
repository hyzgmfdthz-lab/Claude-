"""Geschlossenes Negativ: alle Aufnahmen auf gemeinsamer Grundplatte, bei Bedarf in Segmenten.

Die Rohre liegen auf ganzer Länge in Rippen, ausgenommen die Nahtbereiche.
Jedes Segment sitzt mit eigenen Bolzen im Lochraster, die Lage der Segmente
zueinander gibt also der Tisch vor.
"""
import itertools
import math

import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeRevol
from OCP.gp import gp_Ax1, gp_Ax2, gp_Circ, gp_Dir, gp_Pnt
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer

from .vorrichtung import (wechsel, HOCH, Block, Planer, _aufraeumen, _aussparungen, _prisma, _saeulen, _schneide, _schrift, _spanner,
                          _verbinde, _zug, _zylinder, abstand, huelle, ueberlappt)

FUGE = 0.15            # halbe Fuge zwischen zwei Segmenten
WAND = 8               # Wandstärke der Rippen neben dem Rohr


def beschneide(poly, lo, hi):
    """Konvexen Umriss auf ein achsparalleles Rechteck kürzen."""
    p = [tuple(q) for q in poly]
    for k in (0, 1):
        for grenze, v in ((lo[k], 1), (hi[k], -1)):
            neu = []
            for a, b in zip(p, p[1:] + p[:1]):
                da, db = v * (a[k] - grenze), v * (b[k] - grenze)
                if da >= 0:
                    neu.append(a)
                if da * db < 0:
                    t = da / (da - db)
                    neu.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
            p = neu
            if len(p) < 3:
                return np.zeros((0, 2))
    return np.array(p)


class Negativ(Planer):
    ohne_fuss = True

    def plane(self, spanner=True):
        super().plane(spanner)
        self.elemente = self.bloecke
        self.rippen = [z for t in self.fest if t.art == "rohr" for z in self._rippen(t)]
        self.bloecke = self._segmente()

    # ---------- Rippen ----------

    def _rippe_frei(self, teil, p, d, s, breite, oben):
        b = Block("rippe", teil.nr, mitte=p, d=d, laenge=5, breite=breite, oben=oben)
        if self._naht_abstand(p) < self.e.freiraum:
            return False
        if not self._saeule_frei(b, (self.pt[:, 0] == teil.nr) & (np.abs(self.ps - s) < 45)):
            return False
        return not any(a.seite and ((oben > a.konsole_oben(self.e) and ueberlappt(b.saeule(), a.konsole(self.e)))
                                    or (wechsel(self.e) and oben > a.fassung_unten(self.e) and ueberlappt(b.saeule(), a.drehraum(self.e))))
                       for a in self.elemente)

    def _rippen(self, teil):
        """Zusammenhängende waagerechte Rohrstücke, auf denen eine Rippe stehen kann."""
        r = teil.aussen / 2
        breite, zuege, zug, lauf = 2 * (r + self.e.spiel + WAND), [], [], 0.0

        def fertig():
            nonlocal zug
            if sum(z["l"] for z in zug) >= 10:
                zuege.append(dict(teil=teil.nr, r=r, breite=breite, stuecke=zug, z=zug[0]["a"][2]))
            zug = []

        for i, a in enumerate(teil.verlauf):
            punkte = np.array(a.punkte()) @ self.R.T + self.t
            if np.ptp(punkte[:, 2]) > 0.01 or abs((self.R @ a.ta)[2]) > 1e-3:
                fertig()
                lauf += a.laenge
                continue
            oben = punkte[0, 2] + r / 2
            tief = punkte[0, 2] - r < self.e.fuss + 5
            if a.art == "bogen":
                w = np.linspace(0, a.laenge, len(punkte))
                rich = np.gradient(punkte, axis=0)
                frei = not tief and all(self._rippe_frei(teil, p, d, lauf + s, breite, oben) for p, d, s in zip(punkte, rich, w))
                if frei:
                    zug.append(dict(art="bogen", a=punkte[0], m=punkte[len(punkte) // 2], b=punkte[-1], l=a.laenge))
                else:
                    fertig()
            else:
                d = self.R @ a.ta
                rand_a, rand_b = (2 if i == 0 else 0), (2 if i == len(teil.verlauf) - 1 else 0)
                n = max(1, math.ceil((a.laenge - rand_a - rand_b) / 4))
                s = np.linspace(rand_a, a.laenge - rand_b, n + 1)
                frei = [not tief and self._rippe_frei(teil, punkte[0] + d * x, d, lauf + x, breite, oben) for x in s]
                k = 0
                while k <= n:
                    if not frei[k]:
                        fertig()
                        k += 1
                        continue
                    j = k
                    while j < n and frei[j + 1]:
                        j += 1
                    if j > k:
                        zug.append(dict(art="gerade", a=punkte[0] + d * s[k], b=punkte[0] + d * s[j], l=s[j] - s[k]))
                    if j < n:
                        fertig()
                    k = j + 1
            lauf += a.laenge
        fertig()
        return zuege

    @staticmethod
    def _risse(zug):
        """Grundriss einer Rippe als Rechtecke."""
        risse = []
        for z in zug["stuecke"]:
            if z["art"] == "gerade":
                ecken = [z["a"], z["b"]]
            else:
                ecken = [z["a"], *_bogenpunkte(z), z["b"]]
            for a, b in zip(ecken, ecken[1:]):
                d = (b - a)[:2] / np.linalg.norm(b - a)
                q = np.array([-d[1], d[0]]) * zug["breite"] / 2
                risse.append(np.array([a[:2] - q, b[:2] - q, b[:2] + q, a[:2] + q]))
        return risse

    # ---------- Segmente ----------

    def _segmente(self):
        e = self.e
        teile = [p for b in self.elemente for p in b.grundrisse(e)] + [p for z in self.rippen for p in self._risse(z)]
        if not teile:
            return [Block("segment", self.fest[0].nr, fehler="Es gibt keine Stelle, an der die Baugruppe aufliegen kann.")]
        sperre = [p for b in self.elemente if b.art != "auflage" or b.seite for p in b.grundrisse(e)]
        alle = np.vstack(teile)
        lo, hi = alle.min(0), alle.max(0)
        anzahl = [max(1, math.ceil((hi[k] - lo[k]) / e.druck_xy)) for k in (0, 1)]
        letzte = None
        for nx, ny in sorted(itertools.product(range(anzahl[0], anzahl[0] + 2), range(anzahl[1], anzahl[1] + 2)), key=lambda n: n[0] * n[1]):
            if nx * ny > 12:
                continue
            gx, gy = (self._schnitte(lo[k], hi[k], n, sperre, k) for k, n in ((0, nx), (1, ny)))
            if gx is None or gy is None:
                continue
            letzte = []
            for (x0, x1), (y0, y1) in itertools.product(zip(gx, gx[1:]), zip(gy, gy[1:])):
                b = self._segment(np.array([x0, y0]), np.array([x1, y1]), teile)
                if b is not None:
                    letzte.append(b)
            if not any(b.fehler for b in letzte):
                return letzte
        return letzte or [Block("segment", self.fest[0].nr, fehler="Die Baugruppe ist zu groß oder zu verwinkelt für ein Negativ.")]

    def _schnitte(self, lo, hi, n, sperre, k):
        """Trennlinien möglichst gleichmäßig, aber nicht durch Spanner, Nester oder Anschläge."""
        grenzen = [-1e6]
        for i in range(1, n):
            soll = lo + (hi - lo) * i / n
            for v in sorted(np.arange(-self.e.druck_xy / 2, self.e.druck_xy / 2, 2), key=abs):
                x = soll + v
                if grenzen[-1] + 40 < x < hi and lo < x and all(x < p[:, k].min() - 4 or x > p[:, k].max() + 4 for p in sperre):
                    grenzen.append(x)
                    break
            else:
                return None
        return [*grenzen, 1e6]

    def _segment(self, lo, hi, teile):
        e, steg = self.e, self.e.bolzenloch / 2 + 11
        innen = [q for q in (beschneide(p, lo + FUGE, hi - FUGE) for p in teile) if len(q)]
        if not innen:
            return None
        punkte = np.vstack(innen)
        p0, p1 = punkte.min(0) - 2, punkte.max(0) + 2
        b = Block("segment", self.fest[0].nr, mitte=np.array([*(p0 + p1) / 2, 0]), d=np.array([1.0, 0, 0]), laenge=1, breite=1)
        b.lo, b.hi, b.risse = lo, hi, innen
        rand = huelle(punkte)
        frei = [(l, p) for l, p in self._raster(np.maximum(p0 - 60, lo + steg + 1), np.minimum(p1 + 60, hi - steg - 1))
                if abstand(p, rand) < 45 and self._loch_frei(p, innen + self._drehraeume(self.elemente))]
        passt = lambda ps: (np.ptp(np.vstack([[p0, p1], *[[p - steg, p + steg] for p in ps]]), axis=0) <= e.druck_xy).all()
        paare = [(np.linalg.norm(p - q), n, m) for n, (_, p) in enumerate(frei) for m, (_, q) in enumerate(frei[:n]) if passt([p, q])]
        if not paare:
            b.fehler = "Ein Stück passt nicht in den Drucker oder findet keine zwei freien Tischlöcher."
            b.fuss = huelle(np.vstack([[p0, p1, (p0[0], p1[1]), (p1[0], p0[1])]]))
            return b
        _, n, m = max(paare)
        wahl = [frei[n], frei[m]]
        while len(wahl) < 4:
            rest = [(min(np.linalg.norm(p - q) for _, q in wahl), i) for i, (_, p) in enumerate(frei) if passt([p, *[q for _, q in wahl]])]
            if not rest or max(rest)[0] < 100:
                break
            wahl.append(frei[max(rest)[1]])
        kreis = np.array([(math.cos(w), math.sin(w)) for w in np.arange(24) * math.pi / 12]) * steg
        b.loecher = [l for l, _ in wahl]
        # 2 mm Überstand wie bei den Blöcken, an der Fuge aber bündig
        ueber = [punkte + v for v in ((2, 2), (2, -2), (-2, 2), (-2, -2))]
        ecken = np.clip(np.vstack([*ueber, *[p + kreis for _, p in wahl]]), lo + FUGE, hi - FUGE)
        b.fuss = huelle(ecken)
        return b

    # ---------- Bauen ----------

    def baue(self, zeilen=(), speicher=None):
        e = self.e
        if any(b.fehler for b in self.bloecke):       # nichts bauen, was am Ende doch nicht passt
            for nr, b in enumerate(self.bloecke, 1):
                b.nr = nr
            return
        for z in self.rippen:
            z["formen"], z["nuten"] = _rippe(z, e)
        for nr, b in enumerate(self.bloecke, 1):
            b.nr = nr
            self.melde(f"Baue Stück {nr} von {len(self.bloecke)} der geschlossenen Form")
            lo, hi = b.lo + FUGE, b.hi - FUGE
            hier = lambda risse: any(len(beschneide(p, lo, hi)) for p in risse)
            elemente = [x for x in self.elemente if hier(x.grundrisse(e))]
            rippen = [z for z in self.rippen if hier(self._risse(z))]
            b.spanner = [_spanner(x, e) for x in elemente if x.seite and hier([x.konsole(e)])]
            b.oben = max([x.oben for x in elemente] + [z["z"] + z["r"] / 2 for z in rippen])
            b.nah_an_naht = any(x.nah_an_naht for x in elemente)
            if b.oben > e.druck_z:
                b.fehler = "Segment wäre höher als der Druckraum."
                continue
            form = _verbinde(_prisma([(x, y, 0) for x, y in b.fuss], HOCH * e.fuss),
                             [k for z in rippen for k in z["formen"]] + [k for x in elemente for k in _saeulen(x, e)])
            form = _schneide(form, [k for z in rippen for k in z["nuten"]] + [k for x in elemente for k in _aussparungen(x, e)]
                             + [_zylinder((*self._loch(i, j), -1), HOCH, e.bolzenloch / 2, e.fuss + 2) for i, j in b.loecher])
            if np.abs(np.r_[b.lo, b.hi]).min() < 1e5:
                kasten = BRepPrimAPI_MakeBox(gp_Pnt(*map(float, np.maximum(lo, b.fuss.min(0) - 50)), -5),
                                             gp_Pnt(*map(float, np.minimum(hi, b.fuss.max(0) + 50)), b.oben + 50)).Shape()
                form = BRepAlgoAPI_Common(form, kasten).Shape()
            schrift = self._beschrifte(b, [f"B{nr:02d}", *zeilen])
            if schrift is not None:
                form = BRepAlgoAPI_Cut(form, schrift).Shape()
            elif any(zeilen):
                self.hinweise.append(f"B{nr:02d}: kein Platz für die Beschriftung.")
            b.form = _aufraeumen(form)
            suche, n = TopExp_Explorer(b.form, TopAbs_SOLID), 0
            while suche.More():
                n += 1
                suche.Next()
            if n != 1:
                b.fehler = "Segment zerfällt in mehrere Teile."
        self._pruefe([b for b in self.bloecke if not b.fehler])
        self._lose_melden()

    def _beschrifte(self, b, zeilen):
        """Freie Fläche auf der Grundplatte suchen, zur Not kleiner schreiben."""
        kopf = [self._loch(*l) for l in b.loecher]
        for w, h in ((70, 32), (52, 28), (40, 26), (28, 14)):
            lo, hi = b.fuss.min(0) + 2, b.fuss.max(0) - 2 - (w, h)
            for x in np.arange(lo[0], hi[0], 5):
                for y in np.arange(lo[1], hi[1], 5):
                    feld = np.array([(x, y), (x + w, y), (x + w, y + h), (x, y + h)])
                    if any(abstand(p, b.fuss) > 0 for p in feld) or any(abstand(p, feld) < self.e.bolzenkopf / 2 for p in kopf) \
                            or any(ueberlappt(feld, r, 1) for r in b.risse):
                        continue
                    return _schrift(zeilen, np.array([x + w / 2, y, self.e.fuss]), np.array([1.0, 0, 0]), HOCH, w - 2, y, y + h - 1,
                                    np.array([0, 1.0, 0]))
        return None


def _bogenpunkte(z, n=8):
    """Zwischenpunkte eines waagerechten Bogens."""
    mitte, k, winkel = _kreis(z)
    r = z["a"] - mitte
    return [mitte + r * math.cos(w) + np.cross(k, r) * math.sin(w) for w in np.linspace(0, winkel, n + 1)[1:-1]]


def _rippe(z, e):
    """Rippe und Nut je Rohrstück aus exakten Zylindern, Quadern und Drehkörpern."""
    r, halb, achse = z["r"] + e.spiel, z["breite"] / 2, z["z"]
    oben, hoch = achse + z["r"] / 2, achse + r + 60
    rippen, nuten = [], []
    for s in z["stuecke"]:
        a, b = s["a"], s["b"]
        if s["art"] == "gerade":
            l = np.linalg.norm(b - a)
            d = (b - a) / l
            q, grund = np.cross(HOCH, d), np.array([1, 1, 0])
            ecken = lambda w, h: [a * grund - q * w + HOCH * h, b * grund - q * w + HOCH * h, b * grund + q * w + HOCH * h, a * grund + q * w + HOCH * h]
            rippen.append(_prisma(ecken(halb, 0), HOCH * oben))
            nuten += [_zylinder(a, d, r, l), _prisma(ecken(r, achse), HOCH * (hoch - achse))]
            continue
        mitte, k, winkel = _kreis(s)
        aus = (a - mitte) / np.linalg.norm(a - mitte)
        q = lambda y, h: a * [1, 1, 0] + aus * y + HOCH * h
        dreh = lambda draht: BRepPrimAPI_MakeRevol(BRepBuilderAPI_MakeFace(draht).Face(), gp_Ax1(gp_Pnt(*map(float, mitte)), gp_Dir(*map(float, k))), winkel).Shape()
        rund = BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(
            gp_Circ(gp_Ax2(gp_Pnt(*map(float, a)), gp_Dir(*map(float, np.cross(k, aus)))), r)).Edge()).Wire()
        rippen.append(dreh(_zug([q(-halb, 0), q(halb, 0), q(halb, oben), q(-halb, oben)])))
        nuten += [dreh(rund), dreh(_zug([q(-r, achse), q(r, achse), q(r, hoch), q(-r, hoch)]))]
    return rippen, nuten


def _kreis(z):
    """Mittelpunkt, Drehachse und Winkel eines Bogens aus Anfang, einem Zwischenpunkt und Ende."""
    a, m, b = z["a"], z["m"], z["b"]
    u, v = m - a, b - a
    k = np.cross(u, v)
    mitte = a + (np.cross(k, u) * (v @ v) + np.cross(v, k) * (u @ u)) / (2 * (k @ k))
    k = k / np.linalg.norm(k)
    ra, rb = a - mitte, b - mitte
    return mitte, k, math.atan2(k @ np.cross(ra, rb), ra @ rb) % (2 * math.pi)
