"""Auflageblöcke und Anschläge auf dem Lochtisch planen und als Volumenkörper bauen.

Koordinaten: Tischsystem, Z nach oben, Tischfläche Z = 0, Maße in mm.
Die Aufnahmen sind nach oben offen. Ein Block steht nie im Weg eines tiefer
liegenden Rohrs, deshalb lässt sich die Baugruppe senkrecht herausheben.
"""
import math
from dataclasses import dataclass, field, fields

import numpy as np
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common, BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform
from OCP.BRepGProp import BRepGProp
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.BRep import BRep_Builder
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopoDS import TopoDS_Compound

from .schrift import umrisse

HOCH = np.array([0.0, 0.0, 1.0])
SCHMAL = 25            # Blocklänge für kurze Rohre zwischen zwei Nähten
STEIL = 0.6            # ab dieser Neigung (dz je mm Rohr) keine Auflage mehr


class EingabeFehler(Exception):
    pass


@dataclass
class Einstellung:
    """Vorgabe, Minimum, Maximum stehen in den Metadaten; alles in mm."""
    spiel: float = field(default=0.5, metadata={"von": 0.05, "bis": 3})
    spiel_anschlag: float = field(default=0.5, metadata={"von": 0, "bis": 5})
    freiraum: float = field(default=35, metadata={"von": 5, "bis": 200})
    stuetzweite: float = field(default=600, metadata={"von": 100, "bis": 3000})
    blocklaenge: float = field(default=50, metadata={"von": 20, "bis": 150})
    fuss: float = field(default=12, metadata={"von": 4, "bis": 60})
    bolzenloch: float = field(default=16.4, metadata={"von": 5, "bis": 40})
    bolzenkopf: float = field(default=36, metadata={"von": 10, "bis": 80})
    raster: float = field(default=50, metadata={"von": 20, "bis": 200})
    rand: float = field(default=50, metadata={"von": 0, "bis": 500})
    tisch_l: float = field(default=6000, metadata={"von": 200, "bis": 20000})
    tisch_b: float = field(default=2000, metadata={"von": 200, "bis": 20000})
    druck_xy: float = field(default=300, metadata={"von": 100, "bis": 1000})
    druck_z: float = field(default=320, metadata={"von": 100, "bis": 1000})

    @classmethod
    def aus(cls, daten):
        werte = {}
        for f in fields(cls):
            if f.name not in daten:
                continue
            w = daten[f.name]
            if not isinstance(w, (int, float)) or not f.metadata["von"] <= w <= f.metadata["bis"]:
                raise EingabeFehler(f"Wert für „{f.name}“ muss zwischen {f.metadata['von']} und {f.metadata['bis']} liegen.")
            werte[f.name] = float(w)
        return cls(**werte)


@dataclass
class Block:
    art: str                       # "auflage" oder "anschlag"
    teil: int
    s: float = 0.0                 # Lage auf dem Rohr
    schluessel: str = ""           # nur Anschlag
    mulde: bool = False
    mitte: np.ndarray = None       # Punkt auf der Rohrachse bzw. an der Anschlagfläche
    d: np.ndarray = None           # Rohrrichtung
    r: float = 0.0
    laenge: float = 0.0            # Säule längs zum Rohr
    breite: float = 0.0            # Säule quer zum Rohr
    oben: float = 0.0
    loecher: list = None           # [(Spalte, Reihe), ...]
    wunsch: set = None             # Löcher, die möglichst beibehalten werden
    fuss: np.ndarray = None        # Umriss der Fußplatte
    nah_an_naht: bool = False
    fehler: str = ""
    form: object = None
    nr: int = 0

    @property
    def laengs(self):
        h = np.array([self.d[0], self.d[1], 0.0])
        return h / np.linalg.norm(h)

    @property
    def quer(self):
        return np.cross(HOCH, self.laengs)

    @property
    def saeule_mitte(self):
        # Beim Anschlag beginnt die Säule erst hinter der Anschlagfläche
        return self.mitte + self.laengs * (self.laenge / 2 if self.art == "anschlag" else 0)

    def saeule(self, rand=0.0):
        m, a, b = self.saeule_mitte, self.laengs * (self.laenge / 2 + rand), self.quer * (self.breite / 2 + rand)
        return np.array([(m + i * a + j * b)[:2] for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))])


# ---------- ebene Geometrie ----------

def huelle(punkte):
    p = sorted(set(map(tuple, np.round(punkte, 4))))
    def halb(folge):
        h = []
        for q in folge:
            while len(h) > 1 and (h[-1][0] - h[-2][0]) * (q[1] - h[-2][1]) - (h[-1][1] - h[-2][1]) * (q[0] - h[-2][0]) <= 1e-9:
                h.pop()
            h.append(q)
        return h[:-1]
    return np.array(halb(p) + halb(p[::-1]))


def ueberlappt(a, b, luft=1.0):
    """Trennachsentest für zwei konvexe Umrisse."""
    if (a.max(0) + luft <= b.min(0)).any() or (b.max(0) + luft <= a.min(0)).any():
        return False
    for poly in (a, b):
        for k in np.roll(poly, -1, axis=0) - poly:
            n = np.array([-k[1], k[0]]) / np.hypot(*k)
            pa, pb = a @ n, b @ n
            if pa.max() + luft <= pb.min() or pb.max() + luft <= pa.min():
                return False
    return True


def loch_name(spalte, reihe):
    s, n = "", reihe + 1
    while n:
        n, rest = divmod(n - 1, 26)
        s = chr(65 + rest) + s
    return f"{s}{spalte + 1}"


# ---------- Planung ----------

class Planer:
    def __init__(self, teile, netze, stoesse, matrix, e, lose=()):
        m = np.array(matrix, float)
        if m.shape != (3, 4) or not np.isfinite(m).all():
            raise EingabeFehler("Ungültige Lage der Baugruppe.")
        u, _, vt = np.linalg.svd(m[:, :3])
        self.R, self.t = u @ vt, m[:, 3]
        if np.linalg.det(self.R) < 0 or np.abs(self.R - m[:, :3]).max() > 1e-3:
            raise EingabeFehler("Ungültige Lage der Baugruppe.")
        self.e, self.teile, self.hinweise, self.bloecke = e, teile, [], []
        self.punkte = {t.nr: n[0] @ self.R.T + self.t for t, n in zip(teile, netze)}
        self.stoesse = [{**s, "ort": self.R @ s["ort"] + self.t, "richtung": self.R @ s["richtung"]}
                        for s in stoesse if s["a"] not in lose and s["b"] not in lose]
        verbunden = {n for s in self.stoesse for n in (s["a"], s["b"])}
        self.lose = [t for t in teile if t.art == "formteil" and t.nr not in verbunden]
        lose_nr = {t.nr for t in self.lose}
        self.fest = [t for t in teile if t.nr not in lose_nr]
        self.boxen = {t.nr: (self.punkte[t.nr].min(0), self.punkte[t.nr].max(0)) for t in self.fest if t.art == "formteil"}
        # Rohrachsen dicht abgetastet: (Punkt, Radius, Teil, Abschnitt)
        self.proben = []
        for t in self.fest:
            for i, s in enumerate(t.verlauf):
                ecken = np.array(s.punkte()) @ self.R.T + self.t
                for a, b in zip(ecken, ecken[1:]):
                    n = max(1, math.ceil(np.linalg.norm(b - a) / 5))
                    self.proben += [(a + (b - a) * k / n, t.aussen / 2, t.nr, i) for k in range(n + 1)]
        self.pp = np.array([p[0] for p in self.proben]).reshape(-1, 3)
        self.pr = np.array([p[1] for p in self.proben])
        self.pt = np.array([(p[2], p[3]) for p in self.proben]).reshape(-1, 2)
        self.nx = int((e.tisch_l - 2 * e.rand) / e.raster + 1e-6) + 1
        self.ny = int((e.tisch_b - 2 * e.rand) / e.raster + 1e-6) + 1

    def _auf_rohr(self, teil, s):
        """Punkt, Richtung, Abschnitt und Rest bis zum Abschnittsende bei Länge s."""
        for i, a in enumerate(teil.verlauf):
            if s <= a.laenge or i == len(teil.verlauf) - 1:
                if a.art == "bogen":
                    return None
                return self.R @ (a.a + a.ta * s) + self.t, self.R @ a.ta, i
            s -= a.laenge

    def _loch(self, i, j):
        return np.array([self.e.rand + i * self.e.raster, self.e.rand + j * self.e.raster])

    def _saeule_frei(self, b, eigen):
        """Kein festes Teil unterhalb der Blockoberkante im Grundriss der Säule."""
        m, x, y = b.saeule_mitte[:2], b.laengs[:2], b.quer[:2]
        if len(self.pp):
            v = self.pp[:, :2] - m
            drin = (np.abs(v @ x) < b.laenge / 2 + self.pr + 3) & (np.abs(v @ y) < b.breite / 2 + self.pr + 3)
            drin &= self.pp[:, 2] - self.pr < b.oben + 2
            drin &= ~((self.pt[:, 0] == eigen[0]) & (self.pt[:, 1] == eigen[1]))
            if drin.any():
                return False
        saeule = b.saeule()
        for nr, (lo, hi) in self.boxen.items():
            if nr == b.teil and b.art == "anschlag":
                continue
            if lo[2] < b.oben + 2:
                k = np.array([(lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])])
                if ueberlappt(saeule, k, 2):
                    return False
        return True

    def _befestige(self, b):
        """Zwei Rasterlöcher wählen, die neben der Säule liegen und wenig Fuß brauchen."""
        e, m = self.e, b.saeule_mitte
        kopf, steg = e.bolzenkopf / 2, e.bolzenloch / 2 + 11
        weit = max(b.laenge, b.breite) / 2 + kopf + 1.5 * e.raster
        moeglich = []
        for i in range(max(0, math.ceil((m[0] - weit - e.rand) / e.raster)), min(self.nx - 1, math.floor((m[0] + weit - e.rand) / e.raster)) + 1):
            for j in range(max(0, math.ceil((m[1] - weit - e.rand) / e.raster)), min(self.ny - 1, math.floor((m[1] + weit - e.rand) / e.raster)) + 1):
                p = self._loch(i, j)
                v = p - m[:2]
                lokal = np.array([v @ b.laengs[:2], v @ b.quer[:2]])
                if np.hypot(*np.maximum(np.abs(lokal) - (b.laenge / 2, b.breite / 2), 0)) < kopf + 1:
                    continue
                # Bolzenkopf braucht Höhe unter tief liegenden Rohren
                if len(self.pp) and ((np.hypot(*(self.pp[:, :2] - p).T) < kopf + self.pr) & (self.pp[:, 2] - self.pr < e.fuss + 35)).any():
                    continue
                moeglich.append(((i, j), p, lokal))
        kreis = np.array([(math.cos(w), math.sin(w)) for w in np.arange(24) * math.pi / 12]) * steg
        # Kurze Wege zuerst, bevorzugt je ein Bolzen auf gegenüberliegenden Seiten
        paare = sorted((np.linalg.norm(la) + np.linalg.norm(lb) + (0 if la @ lb < 0 else 80), n, k)
                       for n, (_, _, la) in enumerate(moeglich) for k, (_, _, lb) in enumerate(moeglich[:n]))
        nachbarn = [a.fuss for a in self.bloecke if a.fuss is not None and np.hypot(*(a.saeule_mitte[:2] - m[:2])) < 2 * e.druck_xy]
        if b.wunsch:       # bisherige Löcher behalten, wenn sie noch passen
            paare.sort(key=lambda q: {moeglich[q[1]][0], moeglich[q[2]][0]} != b.wunsch)
        # Der Fuß steht 2 mm über die Säule: keine deckungsgleichen Kanten im Volumenkörper
        sockel = b.saeule(2)
        if any(ueberlappt(sockel, a) for a in nachbarn):
            return False
        for _, n, k in paare:
            loecher = moeglich[n][0], moeglich[k][0]
            umriss = huelle(np.vstack([sockel, moeglich[n][1] + kreis, moeglich[k][1] + kreis]))
            if (np.ptp(umriss, axis=0) > e.druck_xy).any() or any(ueberlappt(umriss, a) for a in nachbarn):
                continue
            b.loecher, b.fuss = list(loecher), umriss
            return True
        return False

    def _naht_abstand(self, p):
        return min((np.linalg.norm(s["ort"] - p) for s in self.stoesse), default=math.inf)

    def auflage(self, teil, s, mulde=True, laenge=None, wunsch=None):
        b = Block("auflage", teil.nr, s=round(float(s), 1), mulde=mulde, laenge=laenge or self.e.blocklaenge,
                  r=teil.aussen / 2, wunsch=wunsch)
        ort = self._auf_rohr(teil, s) if 0 <= s <= teil.laenge else None
        if ort is None:
            b.fehler = "Position liegt nicht auf einem geraden Rohrstück."
            return b
        b.mitte, b.d, abschnitt = ort
        if abs(b.d[2]) > STEIL:
            b.fehler = "Rohr ist hier zu steil für eine Auflage."
            return b
        start = sum(a.laenge for a in teil.verlauf[:abschnitt])
        rest = min(s - start, start + teil.verlauf[abschnitt].laenge - s)
        horizontal = math.hypot(b.d[0], b.d[1])
        if rest * horizontal < b.laenge / 2:
            b.fehler = "Block ragt in einen Bogen oder über das Rohrende hinaus."
            return b
        b.oben = b.mitte[2] + b.r / 2 + b.laenge / 2 * abs(b.d[2]) / horizontal
        b.breite = max(2 * (b.r + self.e.spiel) + 24, 0.25 * b.oben)
        boden = b.mitte[2] - b.r - b.laenge / 2 * abs(b.d[2]) / horizontal
        if boden < self.e.fuss + 5:
            b.fehler = "Rohr liegt zu tief. Bitte den Abstand zum Tisch vergrößern."
        elif b.oben > self.e.druck_z:
            b.fehler = "Block wäre höher als der Druckraum."
        elif self._naht_abstand(b.mitte) < self.e.freiraum + b.laenge / 2 - 0.5:
            b.fehler = "Block steht im Freiraum einer Schweißnaht."
        elif not self._saeule_frei(b, (teil.nr, abschnitt)):
            b.fehler = "Ein anderes Teil ist im Weg."
        elif not self._befestige(b):
            b.fehler = "Keine zwei freien Tischlöcher in der Nähe."
        if boden - 18 < self.e.fuss + 5 or b.laenge < 45:
            b.mulde = False
        b.nah_an_naht = self._naht_abstand(b.mitte) - b.laenge / 2 < 60
        return b

    def moegliche_anschlaege(self):
        """Enden der Baugruppe: freie Rohrenden und Formteile mit nur einer Verbindung."""
        ziele = {}
        for t in self.fest:
            if t.art == "rohr":
                for k, (p, d) in enumerate(((t.verlauf[0].a, -t.verlauf[0].ta), (t.verlauf[-1].b, t.verlauf[-1].tb))):
                    p = self.R @ p + self.t
                    # Bei Einsteckmuffen liegt die gemeldete Naht am Muffenrand, also vor dem Rohrende
                    verbunden = any(t.nr in (s["a"], s["b"]) and np.linalg.norm(s["ort"] - p) < 65
                                    and np.linalg.norm(np.cross(s["ort"] - p, self.R @ d)) < 1 for s in self.stoesse)
                    if not verbunden:
                        ziele[f"r{t.nr}-{k + 1}"] = (t, p, self.R @ d, t.aussen / 2, k * (len(t.verlauf) - 1))
            else:
                naehte = [s for s in self.stoesse if t.nr in (s["a"], s["b"])]
                if len(naehte) != 1:
                    continue
                s, wolke = naehte[0], self.punkte[t.nr]
                d = s["richtung"]
                if (wolke.mean(0) - s["ort"]) @ d < 0:
                    d = -d
                r = np.linalg.norm(np.cross(wolke - s["ort"], d), axis=1).max()
                ziele[f"f{t.nr}"] = (t, s["ort"] + d * ((wolke - s["ort"]) @ d).max(), d, min(r, 25), -1)
        return ziele

    def anschlag(self, schluessel, ziel, wunsch=None):
        teil, p, d, r, abschnitt = ziel
        b = Block("anschlag", teil.nr, schluessel=schluessel, r=r, laenge=16, wunsch=wunsch)
        if abs(d[2]) > 0.035:
            b.fehler = "Ende zeigt nicht waagerecht. Hier ist kein Anschlag möglich."
            return b
        b.d = d
        b.mitte = p + b.laengs * self.e.spiel_anschlag
        b.oben = p[2] + r / 2
        b.laenge = max(16, 0.15 * b.oben)
        b.breite = max(46, 2 * r + 10, 0.25 * b.oben)
        b.nah_an_naht = self._naht_abstand(p) < 60
        if b.oben > self.e.druck_z:
            b.fehler = "Anschlag wäre höher als der Druckraum."
        elif not self._saeule_frei(b, (teil.nr, abschnitt)):
            b.fehler = "Ein anderes Teil ist im Weg."
        elif not self._befestige(b):
            b.fehler = "Keine zwei freien Tischlöcher in der Nähe."
        return b

    def _name(self, teil):
        return f"{teil.nr} {teil.name}"

    def plane(self):
        # Kurze Rohre haben die wenigsten Möglichkeiten und kommen deshalb zuerst
        rohre = sorted((t for t in self.fest if t.art == "rohr"), key=lambda t: t.laenge)
        kurz = [t for t in rohre if t.laenge < 2 * (self.e.freiraum + self.e.blocklaenge)]
        gesetzt = {t.nr: [] for t in rohre}
        for t in kurz:
            self._enden(t, gesetzt[t.nr])
        for k, ziel in self.moegliche_anschlaege().items():
            b = self.anschlag(k, ziel)
            if b.fehler:
                self.hinweise.append(f"Kein Anschlag an {self._name(ziel[0])}: {b.fehler}")
            else:
                self.bloecke.append(b)
        for t in rohre:
            if t not in kurz:
                self._enden(t, gesetzt[t.nr])
        # Danach lange Strecken zusätzlich unterstützen
        for t in rohre:
            for _ in range(40):
                stellen = sorted(gesetzt[t.nr])
                if not stellen:
                    self.hinweise.append(f"Rohr {self._name(t)} hat keine Auflage: zu kurz oder kein Platz neben den Nähten.")
                    break
                luecken = [(b - a, a, b) for a, b in zip(stellen, stellen[1:]) if b - a > self.e.stuetzweite]
                if not any(self._suche(t, (a + b) / 2, a, b, gesetzt[t.nr], (b - a) / 3) for _, a, b in sorted(luecken, reverse=True)):
                    if luecken:
                        self.hinweise.append(f"Rohr {self._name(t)} liegt auf {max(luecken)[0]:.0f} mm frei: kein Platz für eine weitere Auflage.")
                    break

    def _enden(self, t, gesetzt):
        for wunsch in (0.0, t.laenge):
            self._suche(t, wunsch, 0, t.laenge, gesetzt)
        if not gesetzt and self.e.blocklaenge > SCHMAL:
            self._suche(t, t.laenge / 2, 0, t.laenge, gesetzt, laenge=SCHMAL)

    def _suche(self, teil, wunsch, von, bis, gesetzt, weit=math.inf, laenge=None):
        abstand = self.e.blocklaenge + 20
        for k in range(int(teil.laenge / 5) + 2):
            for s in {wunsch - 5 * k, wunsch + 5 * k}:
                if not von <= s <= bis or abs(s - wunsch) > weit or any(abs(s - g) < abstand for g in gesetzt):
                    continue
                b = self.auflage(teil, s, laenge=laenge)
                if not b.fehler:
                    self.bloecke.append(b)
                    gesetzt.append(b.s)
                    return True
        return False

    def uebernimm(self, auflagen, anschlaege):
        """Vorgaben aus der Oberfläche. Unveränderte Blöcke kommen zuerst und behalten ihre Löcher."""
        rohre = {t.nr: t for t in self.fest if t.art == "rohr"}
        ziele = self.moegliche_anschlaege()
        loecher = lambda a: {tuple(map(int, l)) for l in a.get("raster") or ()}
        for a in sorted([*anschlaege, *auflagen], key=lambda a: not a.get("raster")):
            if a.get("schluessel") in ziele:
                self.bloecke.append(self.anschlag(a["schluessel"], ziele[a["schluessel"]], loecher(a)))
            elif a.get("teil") in rohre and "s" in a:
                self.bloecke.append(self.auflage(rohre[a["teil"]], float(a["s"]), bool(a.get("mulde", True)),
                                                 SCHMAL if a.get("schmal") else None, loecher(a)))

    # ---------- Bauen und prüfen ----------

    def baue(self, zeilen=(), speicher=None):
        """`speicher` hält Ergebnisse unveränderter Blöcke, damit Änderungen schnell sind."""
        speicher = {} if speicher is None else speicher
        rahmen = (tuple(self.R.flat), tuple(self.t), repr(self.e), tuple(t.nr for t in self.lose), tuple(zeilen))
        neu = {}
        self.bloecke.sort(key=lambda b: (b.teil, b.art, b.s))
        for nr, b in enumerate(self.bloecke, 1):
            b.nr = nr
            if b.fehler:
                continue
            k = (rahmen, nr, b.art, b.teil, b.s, b.schluessel, b.mulde, b.laenge, tuple(b.loecher))
            if k in speicher:
                b.form, b.fehler = speicher[k]
            else:
                b.form = _baue_block(b, self.e, [f"B{nr:02d}", *zeilen], self._loch)
                neu[k] = b
        self._pruefe(list(neu.values()))
        speicher.update({k: (b.form, b.fehler) for k, b in neu.items()})
        if self.lose:
            self.hinweise.append("Lose Teile, beim Heften zurückschieben oder weglassen: " + ", ".join(self._name(t) for t in self.lose))

    def _pruefe(self, bloecke):
        """Unabhängige Gegenprobe mit den echten CAD-Körpern: sitzt und lässt sich ausheben."""
        for t in self.fest:
            lo, hi = self.punkte[t.nr].min(0) - 1, self.punkte[t.nr].max(0) + 1
            nahe = [b for b in bloecke if (b.fuss.min(0) < hi[:2]).all() and (b.fuss.max(0) > lo[:2]).all() and b.oben > lo[2]]
            for hub in (0, 3, 12, 40) if nahe else ():
                lage = gp_Trsf()
                lage.SetValues(*(float(w) for z in range(3) for w in (*self.R[z], self.t[z] + (hub if z == 2 else 0))))
                form = BRepBuilderAPI_Transform(t.form, lage, True).Shape()
                for b in nahe:
                    if not b.fehler and volumen(BRepAlgoAPI_Common(b.form, form).Shape()) > 0.5:
                        b.fehler = f"Berührt {self._name(t)}" + (" beim Herausheben." if hub else ".")


# ---------- Volumenkörper ----------

def volumen(form):
    g = GProp_GProps()
    BRepGProp.VolumeProperties_s(form, g)
    return abs(g.Mass())


def _zug(ecken):
    zug = BRepBuilderAPI_MakePolygon()
    for p in ecken:
        zug.Add(gp_Pnt(*map(float, p)))
    zug.Close()
    return zug.Wire()


def _prisma(ecken, hoehe, loecher=()):
    flaeche = BRepBuilderAPI_MakeFace(_zug(ecken))
    for l in loecher:
        flaeche.Add(_zug(l))
    return BRepPrimAPI_MakePrism(flaeche.Face(), gp_Vec(*map(float, hoehe))).Shape()


def _zylinder(p, d, r, l):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(*map(float, p)), gp_Dir(*map(float, d))), float(r), float(l)).Shape()


def _baue_block(b, e, zeilen, loch):
    saeule = [(x, y, 0) for x, y in b.saeule()]
    form = BRepAlgoAPI_Fuse(_prisma([(x, y, 0) for x, y in b.fuss], HOCH * e.fuss), _prisma(saeule, HOCH * b.oben)).Shape()
    abzug = []
    if b.art == "auflage":
        r, weit = b.r + e.spiel, b.laenge + 4 * b.r
        a, c, n = b.mitte - b.d * weit, b.mitte + b.d * weit, b.quer * r
        abzug += [_zylinder(a, b.d, r, 2 * weit), _prisma([a - n, c - n, c + n, a + n], HOCH * (b.oben + weit))]
        if b.mulde:
            g, tief = 12.5, b.mitte - HOCH * (b.r + 4)       # 25 mm breit, gut 16 mm unter dem Rohr
            q, l = b.quer * (b.breite / 2 + 5), b.laengs * g
            abzug += [_zylinder(tief - q, b.quer, g, b.breite + 10), _prisma([tief - q - l, tief + q - l, tief + q + l, tief - q + l], HOCH * b.oben)]
        flaeche, rechts, aussen, platz = b.mitte - b.quer * b.breite / 2, b.laengs, -b.quer, b.laenge
        decke = b.mitte[2] - b.r - 18
    else:
        flaeche, rechts, aussen, platz = b.mitte + b.laengs * b.laenge, b.quer, b.laengs, b.breite
        decke = b.oben - 2
    for i, j in b.loecher:
        abzug.append(_zylinder((*loch(i, j), -1), HOCH, e.bolzenloch / 2, e.fuss + 2))
    for w in abzug:
        form = BRepAlgoAPI_Cut(form, w).Shape()
    schrift = _schrift(zeilen, flaeche, rechts, aussen, platz - 6, e.fuss + 3, decke)
    if schrift is not None:
        form = BRepAlgoAPI_Cut(form, schrift).Shape()
    einheit = ShapeUpgrade_UnifySameDomain(form, True, True, False)
    einheit.Build()
    return einheit.Shape()


def _schrift(zeilen, flaeche, rechts, aussen, platz, unten, oben):
    """Vertiefte Schrift, 0,8 mm tief. Die erste Zeile (Blocknummer) steht groß."""
    bau, alles = BRep_Builder(), TopoDS_Compound()
    bau.MakeCompound(alles)
    z, leer = oben, True
    for i, text in enumerate(t for t in zeilen if t):
        spalten = 6 * len(text) - 1
        px = min(1.4 if i == 0 else 0.9, platz / spalten)
        if z - 7 * px < unten or px < 0.45:
            break
        start = np.array([flaeche[0], flaeche[1], z - 7 * px]) - rechts * spalten * px / 2 - aussen * 0.8
        raum = lambda poly: [start + rechts * x * px + HOCH * y * px for x, y in poly]
        for umriss, innen in umrisse(text):
            bau.Add(alles, _prisma(raum(umriss), aussen * 1.8, [raum(l) for l in innen]))
            leer = False
        z -= 7 * px + 2.5
    return None if leer else alles
