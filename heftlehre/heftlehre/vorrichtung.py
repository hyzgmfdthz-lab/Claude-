"""Heftvorrichtung auf dem Lochtisch planen und als Volumenkörper bauen.

Zwei Bauarten aus denselben Bausteinen: einzelne Auflageblöcke oder ein
zusammenhängendes Negativ (negativ.py). Bausteine sind Auflagen für Rohre,
Formnester für Formteile, Endanschläge und Konsolen für Schnellspanner.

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
from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder, BRepPrimAPI_MakePrism
from OCP.BRep import BRep_Builder
from OCP.collections import List_TopoDS_Shape
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec
from OCP.GProp import GProp_GProps
from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain
from OCP.TopoDS import TopoDS_Compound

from .schrift import umrisse

HOCH = np.array([0.0, 0.0, 1.0])
BOLZENHOCH = 35        # so hoch darf ein Bolzenkopf über der Fußplatte stehen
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
    form_abstand: float = field(default=10, metadata={"von": 3, "bis": 50})    # Formnest bis Naht
    # Schnellspanner, Vorgabe AMF 6802 Größe 2 (Maße aus dem AMF-Katalog, teils Mitte des Verstellwegs)
    sp_seitlich: float = field(default=1, metadata={"von": 0, "bis": 1})      # 1: senkrechter Fuß an Wand, 0: von oben
    sp_wechsel: float = field(default=1, metadata={"von": 0, "bis": 1})       # 1: Spanner auf Wechselhalter, nur mit sp_seitlich
    sp_laengs: float = field(default=20, metadata={"von": 0, "bis": 100})     # C
    sp_quer: float = field(default=27, metadata={"von": 0, "bis": 100})       # nur waagerechter Fuß
    sp_loch: float = field(default=5.5, metadata={"von": 1, "bis": 14})
    sp_weite: float = field(default=38, metadata={"von": 15, "bis": 200})     # Druckstück bis vorderes Loch, 17..42
    sp_hoehe: float = field(default=15.5, metadata={"von": 0, "bis": 120})    # HW, 11,5..19,5
    sp_griff: float = field(default=80, metadata={"von": 0, "bis": 300})      # L2, geöffneter Hebel
    sp_luft: float = field(default=130, metadata={"von": 20, "bis": 400})     # H1 - HW, Hebel über dem Rohr
    sp_spalt: float = field(default=5, metadata={"von": 1, "bis": 20})        # O, Spalt zwischen den Fußblechen
    sp_lochhoehe: float = field(default=7.75, metadata={"von": 3, "bis": 40})
    sp_wand: float = field(default=18, metadata={"von": 6, "bis": 80})        # Wandhöhe, unter dem Hebel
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
    art: str                       # "auflage", "anschlag", "formteil", "rippe" oder "segment"
    teil: int
    s: float = 0.0                 # Lage auf dem Rohr
    schluessel: str = ""           # Anschlag und Formteil
    mulde: bool = False
    mitte: np.ndarray = None       # Punkt auf der Rohrachse bzw. an der Anschlagfläche
    d: np.ndarray = None           # Rohrrichtung
    r: float = 0.0
    laenge: float = 0.0            # Säule längs zum Rohr
    breite: float = 0.0            # Säule quer zum Rohr
    oben: float = 0.0
    loecher: list = None           # [(Spalte, Reihe), ...]
    wunsch: set = None             # Löcher, die möglichst beibehalten werden
    seite: int = 0                 # Schnellspanner: 0 keiner, +1/-1 Seite quer zum Rohr
    wandseite: int = 1          # Fester Halter: Seite der Wand. Wechselhalter: 1 rechts herum, -1 links herum drehen
    kontakt: float = 0.0           # Höhe, auf der das Druckstück aufsetzt
    profil: np.ndarray = None      # Formteil: Nest-Querschnitt (quer, Höhe)
    zug: list = None               # Rippe im Negativ: Folge von Abschnitten
    spanner: list = field(default_factory=list)   # Lage der Spanner für Anzeige und Plan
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

    def rechteck(self, von, bis, halb, rand=0.0):
        """Grundriss quer zum Rohr von..bis, längs +-halb."""
        m, a, q = self.saeule_mitte, self.laengs, self.quer
        return np.array([(m + i * (halb + rand) * a + w * q)[:2]
                         for i, w in ((-1, von - rand), (1, von - rand), (1, bis + rand), (-1, bis + rand))])

    def saeule(self, rand=0.0):
        return self.rechteck(-self.breite / 2, self.breite / 2, self.laenge / 2, rand)

    def konsole(self, e, rand=0.0):
        """Grundriss der Spannerkonsole, 2 mm in die Säule hinein."""
        return self.podest(self.breite / 2 - 2, e, rand)

    def podest(self, von, e, rand=0.0):
        """Fester Halter: nur auf der Wandseite breit, sonst fehlen Tischlöcher."""
        w = sorted((self.seite * von, self.seite * konsole_ende(e)))
        rechts = konsole_halb(e)
        links = 11 if e.sp_seitlich and not wechsel(e) else rechts
        mitte = self.laengs[:2] * self.wandseite * (rechts - links) / 2
        return self.rechteck(*w, (rechts + links) / 2, rand) + mitte

    def kreis_um_halter(self, e, radius):
        """Grundriss, den der Wechselhalter beim Drehen überstreicht."""
        m = self.saeule_mitte + self.quer * self.seite * halter_mitte(e)
        return np.array([m[:2] + radius / math.cos(math.pi / 16) * np.array([math.cos(w), math.sin(w)]) for w in np.arange(16) * math.pi / 8])

    def drehraum(self, e):
        return self.kreis_um_halter(e, HALTER + 1)

    def schwenkraum(self, e):
        """Offener Spanner bei der Vierteldrehung: Hebel erst längs zum Rohr, am Ende vom Rohr weg."""
        u = (self.quer * self.seite)[:2]
        v, weit = np.array([-u[1], u[0]]) * self.wandseite, e.sp_laengs / 2 + 12 + e.sp_griff
        m = self.saeule_mitte[:2] + u * halter_mitte(e)
        hebel = [m + weit * (math.cos(w) * u + math.sin(w) * v) for w in np.linspace(0, math.pi / 2, 7)]
        return huelle(np.vstack([self.kreis_um_halter(e, 40), hebel, [m + weit * u - 14 * v, m + weit * v - 14 * u]]))

    def fassung_unten(self, e):
        return self.konsole_oben(e) - TIEFE

    def wand(self, e):
        """Wand neben dem senkrechten Spannerfuß: der Spanner wird seitlich angeschraubt."""
        w = sorted((self.seite * (e.sp_weite - 10), self.seite * konsole_ende(e)))
        innen = e.sp_spalt / 2 + BLECH
        return self.rechteck(*w, WANDDICKE / 2) + self.laengs[:2] * self.wandseite * (innen + WANDDICKE / 2)

    def luftraum(self, e):
        """Grundriss von Spannarm, Spanner und Hebel, auch beim Öffnen."""
        w = sorted((-self.seite * 20, self.seite * (e.sp_weite + e.sp_laengs + 12 + e.sp_griff)))
        return self.rechteck(*w, 14 if e.sp_seitlich else e.sp_quer / 2 + 6)

    def konsole_oben(self, e):
        return self.kontakt - e.sp_hoehe - (PLATTE if wechsel(e) else 0)

    def grundrisse(self, e, rand=0.0):
        return [self.saeule(rand)] + ([self.konsole(e, rand)] if self.seite else [])


BLECH = 2.0             # angenommene Dicke eines Fußblechs, verschiebt den Spanner nur längs zum Rohr
WANDDICKE = 20.0


# Wechselhalter mit Bajonett: runde Platte mit Wand, darunter ein Hals und ein Fuß mit zwei Flügeln. Von oben einstecken,
# eine Vierteldrehung im Uhrzeigersinn bis zum Anschlag. In allen Vorrichtungen gleich, damit ein Satz Spanner reicht.
# Maße deshalb nicht mehr ändern, sobald gedruckt wurde.
HALTER, PLATTE, HALTERWAND = 21.5, 6.0, 10.0       # HALTER: Radius von Platte und Flügeln
LIPPE, FLUEGEL, TIEFE, LUFT = 3.0, 14.0, 14.4, 0.35  # Höhen unter der Konsole, Luft rundum
KOPF = 5.2                                          # versenkte Schraubenköpfe
NOCKE_INNEN, NOCKE_WINKEL = 16.8, 14.0              # Anschlag auf der Konsole, Winkel in Grad je Seite


def wechsel(e):
    return bool(e.sp_seitlich and e.sp_wechsel)


def halter_mitte(e):
    """Abstand der Drehachse vom Druckstück: Mitte des Spannerfußes."""
    return e.sp_weite + e.sp_laengs / 2


def konsole_ende(e):
    return halter_mitte(e) + HALTER + 8 if wechsel(e) else e.sp_weite + e.sp_laengs + 12


def halter_halb(e):
    return e.sp_spalt / 2 + BLECH + HALTERWAND


def konsole_halb(e):
    if wechsel(e):
        return halter_halb(e) + 2
    return e.sp_spalt / 2 + BLECH + WANDDICKE if e.sp_seitlich else e.sp_quer / 2 + 8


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
            if np.hypot(*k) < 1e-6:
                continue
            n = np.array([-k[1], k[0]]) / np.hypot(*k)
            pa, pb = a @ n, b @ n
            if pa.max() + luft <= pb.min() or pb.max() + luft <= pa.min():
                return False
    return True


def abstand(p, poly):
    """Abstand eines Punkts zu einem konvexen Umriss, innen 0."""
    a, k = poly, np.roll(poly, -1, axis=0) - poly
    v = p - a
    kreuz = k[:, 0] * v[:, 1] - k[:, 1] * v[:, 0]
    if (kreuz >= 0).all() or (kreuz <= 0).all():
        return 0.0
    t = np.clip((v * k).sum(1) / (k * k).sum(1), 0, 1)
    return float(np.hypot(*(v - k * t[:, None]).T).min())


def loch_name(spalte, reihe):
    s, n = "", reihe + 1
    while n:
        n, rest = divmod(n - 1, 26)
        s = chr(65 + rest) + s
    return f"{s}{spalte + 1}"


# ---------- Planung ----------

class Planer:
    melde = staticmethod(lambda text: None)   # Fortschritt; wirft Abbruch, wenn der Anwender abbricht
    kante = np.zeros(2)            # Richtung zum Bediener, dorthin zeigen die Spannergriffe
    nur_seite = False              # Spannerseite von Hand gewählt, nicht ausweichen
    ohne_fuss = False              # im Negativ tragen alle Bausteine eine gemeinsame Platte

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
        self.dreiecke = {t.nr: n[1].astype(int) for t, n in zip(teile, netze)}
        self.stoesse = [{**s, "ort": self.R @ s["ort"] + self.t, "richtung": self.R @ s["richtung"]}
                        for s in stoesse if s["a"] not in lose and s["b"] not in lose]
        verbunden = {n for s in self.stoesse for n in (s["a"], s["b"])}
        self.lose = [t for t in teile if t.art == "formteil" and t.nr not in verbunden]
        lose_nr = {t.nr for t in self.lose}
        self.fest = [t for t in teile if t.nr not in lose_nr]
        self.boxen = {t.nr: (self.punkte[t.nr].min(0), self.punkte[t.nr].max(0)) for t in self.fest if t.art == "formteil"}
        # Rohrachsen dicht abgetastet: (Punkt, Radius, Teil, Abschnitt)
        orte, rest = [], []
        for t in self.fest:
            lauf = 0.0
            for i, s in enumerate(t.verlauf):
                ecken = np.array(s.punkte()) @ self.R.T + self.t
                for a, b in zip(ecken, ecken[1:]):
                    l = np.linalg.norm(b - a)
                    n = max(1, math.ceil(l / 5))
                    for k in range(n + 1):
                        orte.append(a + (b - a) * k / n)
                        rest.append((t.aussen / 2, t.nr, i, lauf + l * k / n, *((b - a) / l)))
                    lauf += l
        self.pp, rest = np.array(orte).reshape(-1, 3), np.array(rest).reshape(-1, 7)
        self.pr, self.pt, self.ps, self.pd = rest[:, 0], rest[:, 1:3].astype(int), rest[:, 3], rest[:, 4:]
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

    def _im_grundriss(self, poly, luft):
        """Welche Rohrproben ragen in einen konvexen Umriss? Der Radius zählt nur quer zum Rohr."""
        lo, hi = poly.min(0) - luft, poly.max(0) + luft
        r = self.pr[:, None]
        nahe = np.flatnonzero(((self.pp[:, :2] + r > lo) & (self.pp[:, :2] - r < hi)).all(1))
        kanten = np.roll(poly, -1, axis=0) - poly
        n = np.c_[-kanten[:, 1], kanten[:, 0]] / np.hypot(*kanten.T)[:, None]
        lage, rand = self.pp[nahe, :2] @ n.T, poly @ n.T
        weit = self.pr[nahe, None] * np.sqrt(np.maximum(0, 1 - (self.pd[nahe, :2] @ n.T) ** 2)) + luft
        drin = np.zeros(len(self.pp), bool)
        drin[nahe] = ((lage > rand.min(0) - weit) & (lage < rand.max(0) + weit)).all(1)
        return drin

    def _saeule_frei(self, b, eigen=None, ohne=(), luft=3):
        """Kein festes Teil unterhalb der Blockoberkante im Grundriss der Säule."""
        saeule = b.saeule()
        drin = self._im_grundriss(saeule, luft) & (self.pp[:, 2] - self.pr < b.oben + 2)
        if eigen is not None:
            drin &= ~eigen
        if drin.any():
            return False
        return not any(nr not in ohne and lo[2] < b.oben + 2 and ueberlappt(saeule, self._kasten(lo, hi), 2)
                       for nr, (lo, hi) in self.boxen.items())

    @staticmethod
    def _kasten(lo, hi):
        return np.array([(lo[0], lo[1]), (hi[0], lo[1]), (hi[0], hi[1]), (lo[0], hi[1])])

    def _spanner_frei(self, b):
        """Konsole steht frei, und über ihr ist Platz für Arm, Spanner und Griff."""
        e, oben = self.e, b.konsole_oben(self.e)
        if (b.fassung_unten(e) < e.fuss if wechsel(e) else oben < e.fuss + 6) \
                or b.breite / 2 > (halter_mitte(e) - HALTER - 0.5 if wechsel(e) else e.sp_weite - 8):
            return False
        if wechsel(e) and not self._drehen_frei(b):
            return False
        konsole, luft = b.konsole(e), b.luftraum(e)
        unten, hoch = self.pp[:, 2] - self.pr, self.pp[:, 2] + self.pr
        aussen = b.podest(b.breite / 2 + 1, e)
        if (self._im_grundriss(aussen, 2) & (unten < b.kontakt + e.sp_luft)).any():
            return False
        if (self._im_grundriss(luft, 0) & (hoch > b.kontakt + 2) & (unten < b.kontakt + e.sp_luft)).any():
            return False
        for nr, (lo, hi) in self.boxen.items():
            k = self._kasten(lo, hi)
            if (nr != b.teil and lo[2] < b.kontakt + e.sp_luft and ueberlappt(aussen, k, 2)) or \
                    (nr != b.teil and hi[2] > b.kontakt + 2 and ueberlappt(luft, k, 0)):
                return False
        for a in self.bloecke:
            if a.fehler or a.d is None:
                continue
            if (a.oben > b.kontakt + 2 and ueberlappt(luft, a.saeule())) or (a.oben > oben and ueberlappt(konsole, a.saeule(), 2)):
                return False
            if a.seite and (ueberlappt(konsole, a.konsole(e), 2) or ueberlappt(luft, a.luftraum(e))
                            or (a.kontakt > b.kontakt + 2 and ueberlappt(luft, a.konsole(e)))
                            or (b.kontakt > a.kontakt + 2 and ueberlappt(a.luftraum(e), konsole))):
                return False
        return True

    def _drehen_frei(self, b):
        """Der Wechselhalter lässt sich mit offenem Spanner einstecken und drehen, auch wenn die Baugruppe schon liegt."""
        e = self.e
        tiefe, hebel = b.fassung_unten(e), b.kontakt + 2
        unten, oben = b.drehraum(e), b.schwenkraum(e)
        hoch, tief = self.pp[:, 2] + self.pr, self.pp[:, 2] - self.pr < b.kontakt + e.sp_luft
        if (self._im_grundriss(unten, 0) & (hoch > tiefe) & tief).any() or (self._im_grundriss(oben, 0) & (hoch > hebel) & tief).any():
            return False
        for lo, hi in self.boxen.values():
            k = self._kasten(lo, hi)
            if lo[2] < b.kontakt + e.sp_luft and ((hi[2] > tiefe and ueberlappt(unten, k, 0)) or (hi[2] > hebel and ueberlappt(oben, k, 0))):
                return False
        for a in self.bloecke:
            if a is b or a.fehler or a.d is None:
                continue
            if (a.oben > tiefe and ueberlappt(unten, a.saeule())) or (a.oben > hebel and ueberlappt(oben, a.saeule())):
                return False
            if a.seite and ((a.konsole_oben(e) + PLATTE > tiefe and ueberlappt(unten, a.konsole(e)))
                            or (b.konsole_oben(e) + PLATTE > a.fassung_unten(e) and ueberlappt(a.drehraum(e), b.konsole(e)))
                            or ueberlappt(unten, a.drehraum(e))
                            # Einer von beiden muss sich drehen lassen, während der andere schon steht
                            or (ueberlappt(oben, a.luftraum(e)) and ueberlappt(a.schwenkraum(e), b.luftraum(e)))):
                return False
            if tiefe < e.fuss + BOLZENHOCH and any(abstand(self._loch(*l), unten) < e.bolzenkopf / 2 for l in a.loecher or ()):
                return False
        return True

    def _drehraeume(self, bloecke):
        """Grundrisse, in denen kein Tischbolzen stehen darf."""
        e = self.e
        return [a.drehraum(e) for a in bloecke if a.seite and not a.fehler and wechsel(e) and a.fassung_unten(e) < e.fuss + BOLZENHOCH]

    def _griffe_frei(self, b):
        """Der neue Block steht keinem schon gesetzten Spanner im Weg."""
        e, saeule = self.e, b.saeule()
        for a in self.bloecke:
            if not a.seite or a.fehler:
                continue
            if (b.oben > a.kontakt + 2 and ueberlappt(a.luftraum(e), saeule)) or (b.oben > a.konsole_oben(e) and ueberlappt(a.konsole(e), saeule, 2)):
                return False
            if not wechsel(e):
                continue
            if b.oben > a.fassung_unten(e) and ueberlappt(a.drehraum(e), saeule):
                return False
            if b.oben > a.kontakt + 2 and ueberlappt(a.schwenkraum(e), saeule):
                # Der Nachbar kann vielleicht andersherum drehen; seine Konsole bleibt dabei gleich
                a.wandseite = -a.wandseite
                if ueberlappt(a.schwenkraum(e), saeule) or not self._drehen_frei(a):
                    a.wandseite = -a.wandseite
                    return False
        return True

    def _stelle(self, b, spanner, seite=0):
        """Block verankern. Mit Spanner werden beide Seiten versucht."""
        if not self._griffe_frei(b):
            b.fehler = "Ein Schnellspanner ist im Weg."
            return
        erste = seite or (-1 if b.quer[:2] @ self.kante < -0.3 else 1)
        for b.seite in ((erste,) if self.nur_seite else (erste, -erste)) if spanner else (0,):
            for b.wandseite in (1, -1) if b.seite and self.e.sp_seitlich else (1,):
                if (not b.seite or self._spanner_frei(b)) and (self.ohne_fuss or self._befestige(b)):
                    return
        # Die gewünschte Seite bleibt stehen, damit die Oberfläche die Wahl weiter anzeigt
        b.seite = erste if spanner else 0
        b.fehler = "Kein Platz für Schnellspanner oder Tischlöcher." if spanner else "Keine zwei freien Tischlöcher in der Nähe."

    def _raster(self, lo, hi):
        e = self.e
        i0, j0 = np.maximum(np.ceil((lo - e.rand) / e.raster), 0).astype(int)
        i1, j1 = np.minimum(np.floor((hi - e.rand) / e.raster), (self.nx - 1, self.ny - 1)).astype(int)
        return [((i, j), self._loch(i, j)) for i in range(int(i0), int(i1) + 1) for j in range(int(j0), int(j1) + 1)]

    def _loch_frei(self, p, risse):
        """Platz für den Bolzenkopf neben den Säulen und unter tief liegenden Rohren."""
        kopf = self.e.bolzenkopf / 2
        return all(abstand(p, r) >= kopf + 1 for r in risse) and not (
            (np.hypot(*(self.pp[:, :2] - p).T) < kopf + self.pr) & (self.pp[:, 2] - self.pr < self.e.fuss + BOLZENHOCH)).any()

    def _befestige(self, b):
        """Zwei Rasterlöcher wählen, die neben der Säule liegen und wenig Fuß brauchen."""
        e, risse = self.e, b.grundrisse(self.e)
        # Der Fuß steht 2 mm über die Säule: keine deckungsgleichen Kanten im Volumenkörper
        sockel = huelle(np.vstack(b.grundrisse(e, 2)))
        m, kopf, steg = (sockel.min(0) + sockel.max(0)) / 2, e.bolzenkopf / 2, e.bolzenloch / 2 + 11
        nachbarn = [a.fuss for a in self.bloecke if a.fuss is not None and np.hypot(*(a.saeule_mitte[:2] - m)) < 2 * e.druck_xy]
        if any(ueberlappt(sockel, a) for a in nachbarn):
            return False
        moeglich = [(l, p, p - m) for l, p in self._raster(sockel.min(0) - kopf - 1.2 * e.raster, sockel.max(0) + kopf + 1.2 * e.raster)
                    if self._loch_frei(p, risse + self._drehraeume([b, *self.bloecke]))]
        kreis = np.array([(math.cos(w), math.sin(w)) for w in np.arange(24) * math.pi / 12]) * steg
        # Kurze Wege zuerst, bevorzugt je ein Bolzen auf gegenüberliegenden Seiten
        paare = sorted((np.linalg.norm(la) + np.linalg.norm(lb) + (0 if la @ lb < 0 else 80), n, k)
                       for n, (_, _, la) in enumerate(moeglich) for k, (_, _, lb) in enumerate(moeglich[:n]))
        if b.wunsch:       # bisherige Löcher behalten, wenn sie noch passen
            paare.sort(key=lambda q: {moeglich[q[1]][0], moeglich[q[2]][0]} != b.wunsch)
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

    def auflage(self, teil, s, mulde=True, laenge=None, wunsch=None, spanner=False, seite=0):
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
        if rest * horizontal < b.laenge / 2 + 2:
            b.fehler = "Block ragt in einen Bogen oder über das Rohrende hinaus."
            return b
        b.oben = b.mitte[2] + b.r / 2 + b.laenge / 2 * abs(b.d[2]) / horizontal
        b.breite, b.kontakt = max(2 * (b.r + self.e.spiel) + 24, 0.25 * b.oben), b.mitte[2] + b.r / horizontal
        boden = b.mitte[2] - b.r - b.laenge / 2 * abs(b.d[2]) / horizontal
        if boden < self.e.fuss + 5:
            b.fehler = "Rohr liegt zu tief. Bitte den Abstand zum Tisch vergrößern."
        elif b.oben > self.e.druck_z:
            b.fehler = "Block wäre höher als der Druckraum."
        elif self._naht_abstand(b.mitte) < self.e.freiraum + b.laenge / 2 - 0.5:
            b.fehler = "Block steht im Freiraum einer Schweißnaht."
        elif not self._saeule_frei(b, (self.pt == (teil.nr, abschnitt)).all(1)):
            b.fehler = "Ein anderes Teil ist im Weg."
        else:
            self._stelle(b, spanner, seite)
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
        elif not self._saeule_frei(b, (self.pt == (teil.nr, abschnitt)).all(1), (teil.nr,)):
            b.fehler = "Ein anderes Teil ist im Weg."
        else:
            self._stelle(b, False)
        return b

    def formteile(self):
        """Verbundene Formteile, die ein Nest bekommen können."""
        return {f"a{t.nr}": t for t in self.fest if t.art == "formteil"}

    def formnest(self, teil, wunsch=None, spanner=False, seite=0):
        """Schmale Säule mitten unter einem Formteil, oben mit dessen Negativ."""
        e = self.e
        b = Block("formteil", teil.nr, schluessel=f"a{teil.nr}", wunsch=wunsch)
        naehte = [s for s in self.stoesse if teil.nr in (s["a"], s["b"])]
        wolke = self.punkte[teil.nr]
        flach = []
        for s in naehte:
            d = s["richtung"] * (1 if (wolke.mean(0) - s["ort"]) @ s["richtung"] > 0 else -1)
            if abs(d[2]) < 0.035:
                tief = ((wolke - s["ort"]) @ d).max()
                for g in naehte:       # Gegenüberliegende Naht in derselben Flucht begrenzt das Nest
                    v = g["ort"] - s["ort"]
                    if g is not s and np.linalg.norm(np.cross(v, d)) < 1:
                        tief = min(tief, v @ d - e.form_abstand + 1)
                flach.append((tief, len(flach), s, d))
        if not flach:
            b.fehler = "Kein waagerechter Anschluss."
            return b
        # Durchgehende Flucht bevorzugen, sonst das längste Stück
        durch = [f for f in flach if any(g is not f[2] and np.linalg.norm(np.cross(g["ort"] - f[2]["ort"], f[3])) < 1 for g in naehte)]
        tief, _, s, b.d = max(durch or flach, key=lambda f: f[:2])
        von, bis = e.form_abstand, tief - 1
        b.laenge = min(25, bis - von)
        if b.laenge < 8:
            b.fehler = "Zu kurz für ein Nest zwischen den Nähten."
            return b
        b.mitte = s["ort"] + b.laengs * (von + bis) / 2
        b.r = s["durchmesser"] / 2 or 8
        if any(ueberlappt(b.saeule(), self._kasten(self.punkte[l.nr].min(0), self.punkte[l.nr].max(0)), 0)
               and self.punkte[l.nr].min(0)[2] < wolke.max(0)[2] for l in self.lose):
            b.fehler = "Ein loses Teil sitzt darüber."
            return b
        y, z = self._schnitt(teil.nr, b)
        # Zur Seite eines Abgangs hin schmal bleiben, damit dessen Naht frei ist
        grenzen = []
        for v in (-1, 1):
            g = max(v * y.min(), v * y.max()) + e.spiel + 10
            for n in naehte:
                w = (n["ort"] - b.mitte) @ b.quer * v
                if w > 2:
                    g = min(g, max(w - e.form_abstand, b.r + 3))
            grenzen.append(max(g, b.r + 3))
        halb = min(max(grenzen), 60)
        # Säule mittig unter der Achse; die schmalere Seite begrenzt nur, wenn dort ein Abgang ist
        b.mitte = b.mitte + b.quer * (min(grenzen[1], halb) - min(grenzen[0], halb)) / 2
        b.breite = min(grenzen[0], 60) + min(grenzen[1], 60)
        y, z = self._schnitt(teil.nr, b)
        b.profil = self._nest(y, z, b.breite / 2)
        mitte = np.abs(y) < b.breite / 2
        unten = b.profil[:, 1].min()
        b.kontakt = z[mitte].max()
        b.oben = unten + 0.6 * (b.kontakt - unten)
        b.nah_an_naht = True
        if unten < e.fuss + 5:
            b.fehler = "Formteil liegt zu tief."
        elif b.oben > e.druck_z:
            b.fehler = "Block wäre höher als der Druckraum."
        elif not self._saeule_frei(b, None, (teil.nr,), 1):
            b.fehler = "Ein anderes Teil ist im Weg."
        else:
            self._stelle(b, spanner, seite)
        return b

    def _schnitt(self, nr, b):
        """Formteil im Streifen der Säule, entlang des Rohrs gesehen: dichte Punkte (quer, Höhe)."""
        p, d = self.punkte[nr], self.dreiecke[nr]
        lokal = np.c_[(p - b.mitte) @ b.laengs, (p - b.mitte) @ b.quer, p[:, 2]]
        h = b.laenge / 2 + self.e.spiel
        l = lokal[d, 0]
        strecken = []
        for ecken in lokal[d[(l.min(1) <= h) & (l.max(1) >= -h)]]:
            for v in (1, -1):          # Dreieck an beiden Streifenrändern abschneiden
                neu = []
                for m, n in zip(ecken, np.roll(ecken, -1, axis=0)):
                    dm, dn = h - v * m[0], h - v * n[0]
                    if dm >= 0:
                        neu.append(m)
                    if dm * dn < 0:
                        neu.append(m + (n - m) * dm / (dm - dn))
                ecken = np.array(neu).reshape(-1, 3)
                if not len(ecken):
                    break
            strecken += [(m[1:], n[1:]) for m, n in zip(ecken, np.roll(ecken, -1, axis=0))]
        if not strecken:
            return np.zeros(1), np.full(1, b.mitte[2])
        q = np.concatenate([m + (n - m) * np.linspace(0, 1, int(abs(n[0] - m[0]) / 0.025) + 2)[:, None] for m, n in strecken])
        return q[:, 0], q[:, 1]

    def _nest(self, y, z, halb):
        """Unterkante des Formteils, um das Spiel nach außen versetzt, als Linienzug über die Säulenbreite."""
        schritt, grob = 0.05, 0.03
        # Radius so groß, dass Raster und Vereinfachung das Spiel nie unterschreiten
        c = self.e.spiel + schritt / 2 + grob
        n = int(math.ceil((halb + 2) / schritt))
        faecher = np.full(2 * n + 1, np.inf)
        k = np.round(y / schritt).astype(int) + n
        gut = (k >= 0) & (k <= 2 * n)
        np.minimum.at(faecher, k[gut], z[gut])
        w = np.arange(-n, n + 1) * schritt
        weit = int(c / schritt)
        tief = np.full_like(faecher, np.inf)
        for v in range(-weit, weit + 1):
            hoehe = math.sqrt(c ** 2 - (v * schritt) ** 2)
            tief = np.minimum(tief, np.roll(faecher, v) - hoehe)
        # Auch die Verbindungslinie zwischen zwei Fächern darf nicht ins Spiel ragen
        tief = np.minimum(tief, np.minimum(np.roll(tief, 1), np.roll(tief, -1)))
        # Lücken zwischen Netzpunkten nicht als Wand stehen lassen
        da = np.flatnonzero(np.isfinite(tief))
        w, tief = w[da[0]:da[-1] + 1], tief[da[0]:da[-1] + 1]
        for i in np.flatnonzero(~np.isfinite(tief)):
            tief[i] = min(tief[:i][np.isfinite(tief[:i])][-1], tief[i + 1:][np.isfinite(tief[i + 1:])][0])
        punkte = np.c_[w, tief]
        # Linienzug vereinfachen, höchstens um die eingerechnete Toleranz
        behalten = {0, len(punkte) - 1}
        offen = [(0, len(punkte) - 1)]
        while offen:
            i, j = offen.pop()
            if j - i < 2:
                continue
            soll = np.interp(w[i + 1:j], [w[i], w[j]], [tief[i], tief[j]])
            fehler = np.abs(soll - tief[i + 1:j])
            m = int(fehler.argmax()) + i + 1
            if fehler.max() > grob:
                behalten.add(m)
                offen += [(i, m), (m, j)]
        return punkte[sorted(behalten)]

    def _name(self, teil):
        return f"{teil.nr} {teil.name}"

    def _formnester(self, spanner):
        for t in self.formteile().values():
            b = self.formnest(t, spanner=spanner)
            if b.fehler and spanner:
                b = self.formnest(t)
                if not b.fehler:
                    self.hinweise.append(f"Kein Platz für einen Schnellspanner an {self._name(t)}.")
            if b.fehler:
                self.hinweise.append(f"{self._name(t)} liegt nicht in der Form: {b.fehler}")
            else:
                self.bloecke.append(b)

    def _anschlaege(self):
        for k, ziel in self.moegliche_anschlaege().items():
            b = self.anschlag(k, ziel)
            if b.fehler:
                self.hinweise.append(f"Kein Anschlag an {self._name(ziel[0])}: {b.fehler}")
            else:
                self.bloecke.append(b)

    def plane(self, spanner=True):
        """Mehrere Reihenfolgen durchspielen und die mit den wenigsten Lücken nehmen."""
        bester = None
        for folge in ("fka", "kaf", "akf"):
            self.bloecke, self.hinweise = [], []
            self.melde("Suche Plätze für Auflagen und Spanner")
            self._plane(spanner, folge)
            note = self._note(spanner)
            if bester is None or note < bester[0]:
                bester = note, self.bloecke, self.hinweise
            if note == 0:
                break
        _, self.bloecke, self.hinweise = bester

    def _note(self, spanner):
        hat = {(b.art, b.teil) for b in self.bloecke}
        geklemmt = {b.teil for b in self.bloecke if b.seite}
        note = 0
        for t in self.fest:
            fehlt = ("auflage" if t.art == "rohr" else "formteil", t.nr) not in hat
            note += (10 if t.art == "rohr" else 5) * fehlt + 3 * (spanner and t.nr not in geklemmt)
        return note + 6 * (len(self.moegliche_anschlaege()) - sum(b.art == "anschlag" for b in self.bloecke))

    def _plane(self, spanner, folge):
        self.spanner = spanner
        rohre = sorted((t for t in self.fest if t.art == "rohr"), key=lambda t: t.laenge)
        kurz = [t for t in rohre if t.laenge < 2 * (self.e.freiraum + self.e.blocklaenge)]
        gesetzt = {t.nr: [] for t in rohre}
        for schritt in folge:
            if schritt == "f":
                self._formnester(spanner)
            elif schritt == "a":
                self._anschlaege()
            else:
                for t in kurz:
                    self._enden(t, gesetzt[t.nr])
        for t in rohre:
            if t not in kurz:
                self._enden(t, gesetzt[t.nr])
        # Danach lange Strecken zusätzlich unterstützen
        for t in rohre:
            for runde in range(40):
                stellen = sorted(gesetzt[t.nr])
                if runde == 0 and stellen and spanner and not any(b.seite for b in self.bloecke if b.art == "auflage" and b.teil == t.nr):
                    self.hinweise.append(f"Kein Platz für einen Schnellspanner an {self._name(t)}.")
                if not stellen:
                    self.hinweise.append(f"Rohr {self._name(t)} hat keine Auflage: zu kurz oder kein Platz neben den Nähten.")
                    break
                luecken = [(b - a, a, b) for a, b in zip(stellen, stellen[1:]) if b - a > self.e.stuetzweite]
                if not any(self._suche(t, (a + b) / 2, a, b, gesetzt[t.nr], (b - a) / 3) for _, a, b in sorted(luecken, reverse=True)):
                    if luecken:
                        self.hinweise.append(f"Rohr {self._name(t)} liegt auf {max(luecken)[0]:.0f} mm frei: kein Platz für eine weitere Auflage.")
                    break

    def _enden(self, t, gesetzt):
        self.melde("Suche Plätze für Auflagen und Spanner")
        for wunsch in (0.0, t.laenge):
            # Erst nahe am Ende mit Spanner, sonst lieber eine gute Lage ohne
            if not (self.spanner and self._suche(t, wunsch, 0, t.laenge, gesetzt, 200, spanner=True)):
                self._suche(t, wunsch, 0, t.laenge, gesetzt)
        if not gesetzt and self.e.blocklaenge > SCHMAL:
            if not (self.spanner and self._suche(t, t.laenge / 2, 0, t.laenge, gesetzt, laenge=SCHMAL, spanner=True)):
                self._suche(t, t.laenge / 2, 0, t.laenge, gesetzt, laenge=SCHMAL)

    def _suche(self, teil, wunsch, von, bis, gesetzt, weit=math.inf, **art):
        luecke = self.e.blocklaenge + 20
        for k in range(int(teil.laenge / 5) + 2):
            for s in sorted({wunsch - 5 * k, wunsch + 5 * k}):
                if not von <= s <= bis or abs(s - wunsch) > weit or any(abs(s - g) < luecke for g in gesetzt):
                    continue
                b = self.auflage(teil, s, **art)
                if not b.fehler:
                    self.bloecke.append(b)
                    gesetzt.append(b.s)
                    return True
        return False

    def uebernimm(self, vorgaben):
        """Vorgaben aus der Oberfläche. Unveränderte Blöcke kommen zuerst und behalten ihre Löcher."""
        rohre = {t.nr: t for t in self.fest if t.art == "rohr"}
        ziele, formteile = self.moegliche_anschlaege(), self.formteile()
        for a in sorted(vorgaben, key=lambda a: not a.get("raster")):
            art = dict(wunsch={tuple(map(int, l)) for l in a.get("raster") or ()})
            k = a.get("schluessel")
            if k in ziele:
                self.bloecke.append(self.anschlag(k, ziele[k], **art))
                continue
            art |= dict(spanner=bool(a.get("spanner")), seite=1 if a.get("seite", 0) > 0 else -1 if a.get("seite", 0) < 0 else 0)
            self.nur_seite = bool(a.get("nurSeite"))
            if k in formteile:
                self.bloecke.append(self.formnest(formteile[k], **art))
            elif a.get("teil") in rohre and "s" in a:
                self.bloecke.append(self.auflage(rohre[a["teil"]], float(a["s"]), bool(a.get("mulde", True)),
                                                 SCHMAL if a.get("schmal") else None, **art))

    # ---------- Bauen und prüfen ----------

    def baue(self, zeilen=(), speicher=None):
        """`speicher` hält Ergebnisse unveränderter Blöcke, damit Änderungen schnell sind."""
        speicher = {} if speicher is None else speicher
        rahmen = (tuple(self.R.flat), tuple(self.t), repr(self.e), tuple(t.nr for t in self.lose), tuple(zeilen))
        neu = {}
        self.bloecke.sort(key=lambda b: (b.teil, b.art, b.s))
        for nr, b in enumerate(self.bloecke, 1):
            b.nr = nr
            b.spanner = [_spanner(b, self.e)] if b.seite and not b.fehler else []
            if b.fehler:
                continue
            k = (rahmen, nr, b.art, b.teil, b.s, b.schluessel, b.mulde, b.laenge, b.seite, tuple(b.loecher))
            if k in speicher:
                b.form, b.fehler = speicher[k]
            else:
                self.melde(f"Baue Block {nr} von {len(self.bloecke)}")
                b.form = _baue_block(b, self.e, [f"B{nr:02d}", *zeilen], self._loch)
                neu[k] = b
        self._pruefe(list(neu.values()))
        speicher.update({k: (b.form, b.fehler) for k, b in neu.items()})
        self._lose_melden()

    def _lose_melden(self):
        if self.lose:
            self.hinweise.append("Lose Teile, beim Heften zurückschieben oder weglassen: " + ", ".join(self._name(t) for t in self.lose))

    def _pruefe(self, bloecke):
        """Unabhängige Gegenprobe mit den echten CAD-Körpern: sitzt und lässt sich ausheben."""
        for n, t in enumerate(self.fest, 1):
            self.melde(f"Prüfe Sitz und Herausheben, Teil {n} von {len(self.fest)}")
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


def _spanner(b, e):
    """Punkte für Anzeige und Prüfung: Fuß, Druckstück, Richtung."""
    achse = b.saeule_mitte
    richtung = b.quer * b.seite
    return {"kontakt": [*achse[:2], b.kontakt], "fuss": [*(achse + richtung * (e.sp_weite + e.sp_laengs / 2))[:2], b.kontakt - e.sp_hoehe],
            "richtung": richtung[:2].tolist(), "drehung": [b.wandseite if wechsel(e) else 0]}


def _saeulen(b, e):
    form = [_prisma([(x, y, 0) for x, y in b.saeule()], HOCH * b.oben)]
    if b.seite:
        form.append(_prisma([(x, y, 0) for x, y in b.konsole(e)], HOCH * b.konsole_oben(e)))
        if wechsel(e):
            form.append(_nocke(e, _ort(b, e), b.wandseite))
        elif e.sp_seitlich:
            form.append(_prisma([(x, y, 0) for x, y in b.wand(e)], HOCH * (b.konsole_oben(e) + e.sp_wand)))
    return form


def _aussparungen(b, e):
    ab = []
    if b.art == "auflage":
        neigung = math.hypot(b.d[0], b.d[1])
        r = b.r + e.spiel
        weit = b.laenge / 2 / neigung + r * abs(b.d[2]) / neigung + 1
        a, c, n = b.mitte - b.d * weit, b.mitte + b.d * weit, b.quer * r
        ab += [_zylinder(a, b.d, r, 2 * weit), _prisma([a - n, c - n, c + n, a + n], HOCH * (b.oben + weit))]
    elif b.art == "formteil":
        q = lambda y, z: b.mitte * [1, 1, 0] - b.laengs * (b.laenge / 2 + 1) + b.quer * y + HOCH * z
        zug = [q(y, z) for y, z in b.profil]
        oben = b.oben + 50
        ab.append(_prisma([q(b.profil[0, 0], oben), *zug, q(b.profil[-1, 0], oben)], b.laengs * (b.laenge + 2)))
    if b.mulde:
        ab += _mulde(b)
    if b.seite:
        oben = b.konsole_oben(e)
        if wechsel(e):
            return ab + _fassung(e, _ort(b, e))
        if e.sp_seitlich:         # zwei waagerechte Durchgangslöcher durch die Wand
            for i in (0, 1) if e.sp_laengs else (0,):
                p = b.saeule_mitte * [1, 1, 0] + b.quer * b.seite * (e.sp_weite + i * e.sp_laengs) + HOCH * (oben + e.sp_lochhoehe)
                ab.append(_zylinder(p, b.laengs * b.wandseite, e.sp_loch / 2, konsole_halb(e) + 5))
            return ab
        for i in (0, 1) if e.sp_laengs else (0,):
            for j in (-0.5, 0.5) if e.sp_quer else (0,):
                p = b.saeule_mitte + b.quer * b.seite * (e.sp_weite + i * e.sp_laengs) + b.laengs * j * e.sp_quer
                tief = min(18, oben - 3)
                ab.append(_zylinder((p[0], p[1], oben - tief), HOCH, e.sp_loch / 2, tief + 1))
    return ab


def distanzplatte(e):
    """Füllt den Spalt zwischen den beiden Fußblechen, damit die Schrauben sie nicht verbiegen."""
    lang, hoch, dick = e.sp_laengs + 10, min(e.sp_wand, 2 * e.sp_lochhoehe), e.sp_spalt - 0.2
    ecken = [(-5, 0, 0), (lang - 5, 0, 0), (lang - 5, hoch, 0), (-5, hoch, 0)]
    loecher = [_zylinder((x, e.sp_lochhoehe, -1), HOCH, e.sp_loch / 2, dick + 2) for x in sorted({0, e.sp_laengs})]
    return _schneide(_prisma(ecken, HOCH * dick), loecher)


# Bajonett. ort(u, v, z) rechnet um: u Abstand vom Druckstück, v längs zum Rohr, z Höhe über der Konsole.

def _ort(b, e):
    u, grund = b.quer * b.seite, b.saeule_mitte * [1, 1, 0] + HOCH * b.konsole_oben(e)
    v = np.cross(HOCH, u)                # nie gespiegelt: derselbe Halter muss überall passen
    return lambda x, y, z: grund + u * x + v * y + HOCH * z


def _rund(ort, m, r, z0, z1, r1=None):
    unten = ort(m, 0, z0)
    achse = ort(m, 0, z0 + 1) - unten
    if r1 is None:
        return _zylinder(unten, achse, r, z1 - z0)
    return BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(*map(float, unten)), gp_Dir(*map(float, achse))), float(r), float(r1), float(z1 - z0)).Shape()


def _quader(ort, u, v, z):
    return _prisma([ort(u[0], v[0], z[0]), ort(u[1], v[0], z[0]), ort(u[1], v[1], z[0]), ort(u[0], v[1], z[0])], ort(0, 0, z[1]) - ort(0, 0, z[0]))


def _sektor(ort, m, innen, aussen, von, bis, z):
    """Kreisringstück, Winkel in Grad ab der Richtung vom Rohr weg."""
    w = np.radians(np.linspace(von, bis, max(2, round((bis - von) / 5))))
    ecken = [(innen * math.cos(x), innen * math.sin(x)) for x in w] + [(aussen * math.cos(x), aussen * math.sin(x)) for x in w[::-1]]
    return _prisma([ort(m + x, y, z[0]) for x, y in ecken], ort(0, 0, z[1]) - ort(0, 0, z[0]))


def _nocke(e, ort, richtung=1):
    """Anschlag für die Vierteldrehung: rechts herum auf der Seite vom Rohr weg, links herum auf der Rohrseite."""
    w, aussen = (0, HALTER + 7.5) if richtung > 0 else (180, HALTER)
    return _sektor(ort, halter_mitte(e), NOCKE_INNEN, aussen, w - NOCKE_WINKEL, w + NOCKE_WINKEL, (-1, PLATTE - 0.5))


def _fassung(e, ort):
    """Einsteckkanal längs zum Rohr und Drehraum darunter; die Lippen sind 45 Grad schräg und drucken ohne Stützen."""
    m, hals, halb = halter_mitte(e), halter_halb(e) + LUFT, HALTER + 5
    kegel = -LIPPE - (HALTER - halter_halb(e))
    return [_quader(ort, (m - hals, m + hals), (-halb, halb), (-TIEFE, 1)),
            _rund(ort, m, HALTER + LUFT, -TIEFE, kegel), _rund(ort, m, HALTER + LUFT, kegel, -LIPPE, hals)]


def wechselhalter(e, ort=None):
    """Spannerhalter mit Bajonett. Ohne Angabe von ort in Drucklage: liegt auf der Wand, braucht keine Stützen."""
    halb, m, innen = halter_halb(e), halter_mitte(e), e.sp_spalt / 2 + BLECH
    ort = ort or (lambda u, v, z: np.array([u, z, halb - v]))
    kegel = -LIPPE - (HALTER - halb)
    form = _verbinde(_rund(ort, m, HALTER, 0, PLATTE),
                     [_rund(ort, m, halb, kegel - 1, 1), _rund(ort, m, HALTER, kegel, -LIPPE, halb), _rund(ort, m, HALTER, -FLUEGEL, kegel),
                      BRepAlgoAPI_Common(_rund(ort, m, HALTER, PLATTE - 1, PLATTE + e.sp_wand),
                                         _quader(ort, (m - 30, m + 30), (innen, halb), (PLATTE - 1, PLATTE + e.sp_wand))).Shape()])
    form = BRepAlgoAPI_Common(form, _quader(ort, (m - 30, m + 30), (-halb, halb), (-30, 60))).Shape()
    achse = ort(0, 1, 0) - ort(0, 0, 0)
    ab = [_zylinder(ort(e.sp_weite + i, innen - 1, PLATTE + e.sp_lochhoehe), achse, e.sp_loch / 2, halb - innen + 2) for i in sorted({0, e.sp_laengs})]
    # Köpfe versenkt, sonst streifen sie beim Drehen am Block (M5: Kopf 8,5 × 5 mm)
    ab += [_zylinder(ort(e.sp_weite + i, halb - KOPF, PLATTE + e.sp_lochhoehe), achse, e.sp_loch / 2 + 1.75, KOPF + 1) for i in sorted({0, e.sp_laengs})]
    # Freistich für die Nocken beider Drehrichtungen; die Anschläge liegen links und rechts unter der Wand
    ab.append(_sektor(ort, m, NOCKE_INNEN - LUFT, HALTER + 3, -180 - NOCKE_WINKEL - 0.5, NOCKE_WINKEL + 0.5, (-0.5, PLATTE + 0.01)))
    return _aufraeumen(_schneide(form, ab))


def probestueck(e):
    """Fassung mit Gegenfläche für das Druckstück: Drehen und Spannen testen, ohne eine Vorrichtung zu drucken."""
    boden, m = 6.0, halter_mitte(e)
    ort = lambda u, v, z: np.array([u, v, z + TIEFE + boden], float)
    halb, stand = konsole_halb(e), -TIEFE - boden
    form = _verbinde(_quader(ort, (-15, konsole_ende(e)), (-halb, halb), (stand, 0)),
                     [_quader(ort, (-15, m - HALTER - 1), (-halb, halb), (stand, PLATTE + e.sp_hoehe)), _nocke(e, ort)])
    return _aufraeumen(_schneide(form, _fassung(e, ort)))


def _mulde(b):
    g, tief = 12.5, b.mitte - HOCH * (b.r + 4)       # 25 mm breit, gut 16 mm unter dem Rohr
    q, l = b.quer * (b.breite / 2 + 5), b.laengs * g
    return [_zylinder(tief - q, b.quer, g, b.breite + 10), _prisma([tief - q - l, tief + q - l, tief + q + l, tief - q + l], HOCH * b.oben)]


def _rechne(art, form, weitere):
    """Alle Werkzeuge in einem Durchgang: deutlich schneller als eines nach dem anderen."""
    if not weitere:
        return form
    links, rechts = List_TopoDS_Shape(), List_TopoDS_Shape()
    links.Append(form)
    for w in weitere:
        rechts.Append(w)
    rechnung = art()
    rechnung.SetArguments(links)
    rechnung.SetTools(rechts)
    rechnung.SetRunParallel(True)
    rechnung.Build()
    return rechnung.Shape()


def _verbinde(form, weitere):
    return _rechne(BRepAlgoAPI_Fuse, form, weitere)


def _schneide(form, abzug):
    return _rechne(BRepAlgoAPI_Cut, form, abzug)


def _aufraeumen(form):
    einheit = ShapeUpgrade_UnifySameDomain(form, True, True, False)
    einheit.Build()
    return einheit.Shape()


def _baue_block(b, e, zeilen, loch):
    form = _verbinde(_prisma([(x, y, 0) for x, y in b.fuss], HOCH * e.fuss), _saeulen(b, e))
    form = _schneide(form, _aussparungen(b, e) + [_zylinder((*loch(i, j), -1), HOCH, e.bolzenloch / 2, e.fuss + 2) for i, j in b.loecher])
    if b.art == "anschlag":
        flaeche, rechts, aussen, platz = b.mitte + b.laengs * b.laenge, b.quer, b.laengs, b.breite
        decke = b.oben - 2
    else:
        seite = -(b.seite or 1)       # Schrift gegenüber vom Spanner
        flaeche, rechts, aussen, platz = b.mitte + b.quer * seite * b.breite / 2, -b.laengs * seite, b.quer * seite, b.laenge
        decke = b.mitte[2] - b.r - 18 if b.art == "auflage" else b.profil[:, 1].min() - 2
    schrift = _schrift(zeilen, flaeche, rechts, aussen, platz - 6, e.fuss + 3, decke)
    if schrift is not None:
        form = BRepAlgoAPI_Cut(form, schrift).Shape()
    return _aufraeumen(form)


def _schrift(zeilen, flaeche, rechts, aussen, platz, unten, oben, auf=HOCH):
    """Vertiefte Schrift, 0,8 mm tief. Die erste Zeile (Blocknummer) steht groß."""
    bau, alles = BRep_Builder(), TopoDS_Compound()
    bau.MakeCompound(alles)
    z, leer = oben, True
    for i, text in enumerate(t for t in zeilen if t):
        spalten = 6 * len(text) - 1
        px = min(1.4 if i == 0 else 0.9, platz / spalten)
        if z - 7 * px < unten or px < 0.45:
            break
        grund = flaeche - auf * (flaeche @ auf)
        start = grund + auf * (z - 7 * px) - rechts * spalten * px / 2 - aussen * 0.8
        raum = lambda poly: [start + rechts * x * px + auf * y * px for x, y in poly]
        for umriss, innen in umrisse(text):
            bau.Add(alles, _prisma(raum(umriss), aussen * 1.8, [raum(l) for l in innen]))
            leer = False
        z -= 7 * px + 2.5
    return None if leer else alles
