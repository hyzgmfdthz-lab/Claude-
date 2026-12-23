"""Rohre, Bögen und Stoßstellen aus der exakten CAD-Geometrie erkennen.

Alle Maße in mm. Es wird nichts geschätzt: Durchmesser und Radien stammen aus
den Zylinder- und Torusflächen. Was nicht eindeutig ist, bekommt einen Hinweis.
"""
import math
from collections import defaultdict
from dataclasses import dataclass, field

import numpy as np
from OCP.Bnd import Bnd_Box
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.BRepGProp import BRepGProp
from OCP.GeomAbs import (GeomAbs_BSplineSurface, GeomAbs_Cylinder, GeomAbs_Plane,
                         GeomAbs_SurfaceOfRevolution, GeomAbs_Torus)
from OCP.gp import gp_Pnt
from OCP.GProp import GProp_GProps
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopoDS import TopoDS

GLEICH = 0.05          # Maße gelten als gleich
SPALT_MAX = 3.0        # größter Wurzelspalt an einer Stoßstelle
ANTEIL_ROHR = 0.85     # Anteil der Außenfläche, der Rohrkontur sein muss
MINDESTLAENGE = 1.5    # kürzestes Rohr als Vielfaches des Durchmessers


@dataclass
class Abschnitt:
    art: str                       # "gerade" oder "bogen"
    a: np.ndarray
    b: np.ndarray
    ta: np.ndarray                 # Laufrichtung am Anfang
    tb: np.ndarray                 # Laufrichtung am Ende
    radius: float = 0.0
    winkel: float = 0.0            # rad
    ergaenzt: bool = False         # Bogen aus den Nachbarn berechnet

    @property
    def laenge(self):
        return self.radius * self.winkel if self.art == "bogen" else float(np.linalg.norm(self.b - self.a))

    def gedreht(self):
        return Abschnitt(self.art, self.b, self.a, -self.tb, -self.ta, self.radius, self.winkel, self.ergaenzt)

    def punkte(self):
        if self.art == "gerade":
            return [self.a, self.b]
        achse = np.cross(self.ta, self.b - self.a)
        achse /= np.linalg.norm(achse)
        mitte = self.a + self.radius * np.cross(achse, self.ta)
        n = max(2, math.ceil(math.degrees(self.winkel) / 6))
        return [mitte + drehen(self.a - mitte, achse, self.winkel * i / n) for i in range(n + 1)]


@dataclass
class Teil:
    nr: int
    name: str
    form: object
    art: str = "formteil"          # "rohr" oder "formteil"
    aussen: float = 0.0
    innen: float = 0.0
    verlauf: list = field(default_factory=list)
    hinweise: list = field(default_factory=list)
    ebenen: list = field(default_factory=list)   # (Mittelpunkt, Normale)
    box: object = None

    @property
    def laenge(self):
        return sum(s.laenge for s in self.verlauf)


def _v(p):
    return np.array([p.X(), p.Y(), p.Z()])


def drehen(v, achse, w):
    return v * math.cos(w) + np.cross(achse, v) * math.sin(w) + achse * (achse @ v) * (1 - math.cos(w))


def bogen_zwischen(p, tp, q, tq):
    """Bogen, der in p mit Richtung tp beginnt und in q mit Richtung tq endet."""
    sehne = q - p
    s = np.linalg.norm(sehne)
    if s < GLEICH:
        return None
    achse = np.cross(tp, sehne / s)
    sinus = np.linalg.norm(achse)
    if sinus < 1e-3 or tp @ sehne < -1e-6 * s:
        return None
    halb = math.atan2(sinus, tp @ sehne / s)
    if np.linalg.norm(drehen(tp, achse / sinus, 2 * halb) - tq) > 5e-3:
        return None
    return Abschnitt("bogen", p, q, tp, tq, s / (2 * math.sin(halb)), 2 * halb, True)


def _flaechen(form):
    suche = TopExp_Explorer(form, TopAbs_FACE)
    while suche.More():
        flaeche = TopoDS.Face(suche.Current())
        masse = GProp_GProps()
        BRepGProp.SurfaceProperties_s(flaeche, masse)
        yield flaeche, BRepAdaptor_Surface(flaeche), masse
        suche.Next()


def _zylinder_abschnitt(flaeche):
    achse = flaeche.Cylinder().Axis()
    p, d = _v(achse.Location()), _v(achse.Direction())
    v0, v1 = flaeche.FirstVParameter(), flaeche.LastVParameter()
    return Abschnitt("gerade", p + v0 * d, p + v1 * d, d, d)


def _torus_abschnitt(flaeche):
    torus = flaeche.Torus()
    lage = torus.Position()
    m, x, y = _v(lage.Location()), _v(lage.XDirection()), _v(lage.YDirection())
    u0, u1, r = flaeche.FirstUParameter(), flaeche.LastUParameter(), torus.MajorRadius()
    ort = lambda u: m + r * (math.cos(u) * x + math.sin(u) * y)
    richtung = lambda u: -math.sin(u) * x + math.cos(u) * y
    return Abschnitt("bogen", ort(u0), ort(u1), richtung(u0), richtung(u1), r, u1 - u0)


def _ohne_doppelte(abschnitte):
    """CAD-Systeme teilen Rohrflächen oft in zwei Halbschalen: nur einmal zählen."""
    ergebnis = []
    for s in abschnitte:
        if s.laenge < GLEICH:
            continue
        for alt in ergebnis:
            if s.art != alt.art or abs(s.radius - alt.radius) > GLEICH or abs(s.laenge - alt.laenge) > GLEICH:
                continue
            gleich = max(np.linalg.norm(s.a - alt.a), np.linalg.norm(s.b - alt.b))
            kreuz = max(np.linalg.norm(s.a - alt.b), np.linalg.norm(s.b - alt.a))
            if min(gleich, kreuz) < GLEICH:
                break
        else:
            ergebnis.append(s)
    return ergebnis


def verketten(abschnitte):
    """Abschnitte zu einem Rohrverlauf ordnen. Rückgabe: (Verlauf, vollständig)."""
    n = len(abschnitte)
    ort = lambda e: abschnitte[e[0]].b if e[1] else abschnitte[e[0]].a
    hinaus = lambda e: abschnitte[e[0]].tb if e[1] else -abschnitte[e[0]].ta
    enden = [(i, k) for i in range(n) for k in (0, 1)]
    paare = sorted((float(np.linalg.norm(ort(e) - ort(f))), e, f)
                   for i, e in enumerate(enden) for f in enden[i + 1:] if e[0] != f[0])
    partner, fuellung = {}, {}
    gruppe = list(range(n))
    for abstand, e, f in paare:
        if e in partner or f in partner or gruppe[e[0]] == gruppe[f[0]]:
            continue
        if abstand < GLEICH:
            # Rohr läuft tangential weiter (Knicke gibt es bei gebogenen Rohren nicht)
            if hinaus(e) @ hinaus(f) > -0.99:
                continue
        else:
            bogen = bogen_zwischen(ort(e), hinaus(e), ort(f), -hinaus(f))
            if bogen is None:
                continue
            fuellung[e], fuellung[f] = bogen, bogen.gedreht()
        partner[e], partner[f] = f, e
        alt, neu = gruppe[f[0]], gruppe[e[0]]
        gruppe = [neu if g == alt else g for g in gruppe]
    frei = [e for e in enden if e not in partner]
    verlauf, e, besucht = [], min(frei), 0
    while True:
        i, k = e
        verlauf.append(abschnitte[i].gedreht() if k else abschnitte[i])
        besucht += 1
        ausgang = (i, 1 - k)
        if ausgang not in partner:
            return verlauf, besucht == n
        if ausgang in fuellung:
            verlauf.append(fuellung[ausgang])
        e = partner[ausgang]


def _zusammenfassen(verlauf):
    """Gerade Stücke, die in einer Flucht direkt aneinanderliegen, verbinden."""
    neu = []
    for s in verlauf:
        if neu and s.art == neu[-1].art == "gerade" and neu[-1].tb @ s.ta > 1 - 1e-6:
            neu[-1] = Abschnitt("gerade", neu[-1].a, s.b, neu[-1].ta, s.tb)
        else:
            neu.append(s)
    return neu


def untersuche(nr, name, form):
    teil = Teil(nr, name, form)
    teil.box = Bnd_Box()
    BRepBndLib.Add_s(form, teil.box)
    konvex, konkav = defaultdict(list), defaultdict(float)
    aussen_gesamt = frei_gesamt = 0.0
    for flaeche, form_f, masse in _flaechen(form):
        art, groesse = form_f.GetType(), masse.Mass()
        umgekehrt = flaeche.Orientation() == TopAbs_REVERSED
        if art == GeomAbs_Plane:
            lage = form_f.Plane().Position()
            normale = _v(lage.Direction()) * (-1 if umgekehrt else 1)
            teil.ebenen.append((_v(masse.CentreOfMass()), normale))
            aussen_gesamt += groesse
        elif art in (GeomAbs_Cylinder, GeomAbs_Torus):
            if art == GeomAbs_Cylinder:
                grund, r = form_f.Cylinder(), form_f.Cylinder().Radius()
            else:
                grund, r = form_f.Torus(), form_f.Torus().MinorRadius()
            if umgekehrt == grund.Position().Direct():
                konkav[round(r, 2)] += groesse
            else:
                aussen_gesamt += groesse
                bau = _zylinder_abschnitt if art == GeomAbs_Cylinder else _torus_abschnitt
                konvex[round(r, 2)].append((groesse, bau(form_f)))
        elif art in (GeomAbs_BSplineSurface, GeomAbs_SurfaceOfRevolution):
            frei_gesamt += groesse     # evtl. Bogen als Freiformfläche
        else:
            aussen_gesamt += groesse
    if not konvex:
        return teil
    r = max(konvex, key=lambda k: sum(g for g, _ in konvex[k]))
    anteil = sum(g for g, _ in konvex[r]) / aussen_gesamt
    abschnitte = _ohne_doppelte([s for _, s in konvex[r]])
    if anteil < ANTEIL_ROHR or not abschnitte:
        return teil
    verlauf, vollstaendig = verketten(abschnitte)
    verlauf = _zusammenfassen(verlauf)
    if sum(s.laenge for s in verlauf) < MINDESTLAENGE * 2 * r:
        return teil
    # Abzweigende Stutzen gleichen Durchmessers: T-Stück oder Winkel, kein Rohr
    if not vollstaendig and sum(s.laenge for s in abschnitte) < 10 * 2 * r:
        return teil
    innen = [k for k in konkav if k < r]
    teil.art, teil.aussen, teil.verlauf = "rohr", 2 * r, verlauf
    teil.innen = 2 * max(innen, key=konkav.get) if innen else 0.0
    if not vollstaendig:
        teil.hinweise.append("Rohrverlauf ist unterbrochen und wurde nur teilweise erkannt.")
    if any(s.ergaenzt for s in verlauf):
        teil.hinweise.append("Bogen liegt als Freiformfläche vor und wurde aus den geraden Stücken berechnet.")
    elif frei_gesamt > 0.05 * aussen_gesamt:
        teil.hinweise.append("Enthält Freiformflächen, die nicht zugeordnet wurden.")
    if not innen:
        teil.hinweise.append("Als Vollmaterial modelliert (keine Innenbohrung).")
    return teil


def _abstand(punkt, form):
    ecke = BRepBuilderAPI_MakeVertex(gp_Pnt(*map(float, punkt))).Vertex()
    messung = BRepExtrema_DistShapeShape(ecke, form)
    if not messung.IsDone():
        return math.inf
    return 0.0 if messung.InnerSolution() else messung.Value()


def _ring(mitte, richtung, r):
    quer = np.cross(richtung, np.eye(3)[np.argmin(np.abs(richtung))])
    quer /= np.linalg.norm(quer)
    return [mitte + r * drehen(quer, richtung, w) for w in np.arange(4) * math.pi / 2]


def _nahe(teil, punkt, abstand):
    box = Bnd_Box()
    box.Add(gp_Pnt(*map(float, punkt)))
    box.Enlarge(abstand)
    return not teil.box.IsOut(box)


def stossstellen(teile):
    gefunden = []

    def merken(ort, richtung, d, art, a, b, spalt):
        for s in gefunden:
            if {s["a"], s["b"]} == {a, b} and np.linalg.norm(s["ort"] - ort) < SPALT_MAX + 0.5:
                return
        gefunden.append(dict(ort=ort, richtung=richtung, durchmesser=d, art=art, a=a, b=b, spalt=spalt))

    for rohr in (t for t in teile if t.art == "rohr"):
        for nr, (ende, hinaus) in enumerate(((rohr.verlauf[0].a, -rohr.verlauf[0].ta),
                                             (rohr.verlauf[-1].b, rohr.verlauf[-1].tb)), 1):
            r_mitte = (rohr.aussen + (rohr.innen or rohr.aussen)) / 4
            punkte = _ring(ende, hinaus, r_mitte)
            bester = None
            for anderes in teile:
                if anderes is rohr or not _nahe(anderes, ende, rohr.aussen + SPALT_MAX):
                    continue
                spalt = max(_abstand(p, anderes.form) for p in punkte)
                if spalt <= SPALT_MAX and (bester is None or spalt < bester[0]):
                    bester = (spalt, anderes)
            if bester is None:
                rohr.hinweise.append(f"Ende {nr} hat keine Stoßstelle (freies Rohrende).")
                continue
            spalt, anderes = bester
            # Steckt das Rohr im Fitting? Dann liegt die Naht am Muffenrand.
            tiefe = 0
            while tiefe < 60 and max(_abstand(p, anderes.form) for p in
                                     _ring(ende - hinaus * (tiefe + 1), hinaus, rohr.aussen / 2)) < 0.5:
                tiefe += 1
            art = "einsteck" if tiefe >= 2 else "stumpf"
            ort = ende - hinaus * tiefe if art == "einsteck" else ende
            merken(ort, hinaus, rohr.aussen, art, rohr.nr, anderes.nr, spalt)

    # Formteil an Formteil: nur als Vorschlag, denn hier kann auch geschraubt sein.
    formteile = [t for t in teile if t.art == "formteil"]
    for i, a in enumerate(formteile):
        for b in formteile[i + 1:]:
            if a.box.Distance(b.box) > 0.5:
                continue
            for m, n in a.ebenen:
                treffer = next((q for q, k in b.ebenen if n @ k < -0.999 and np.linalg.norm(q - m) < 0.3), None)
                if treffer is not None:
                    merken(m, n, 0.0, "pruefen", a.nr, b.nr, float(np.linalg.norm(treffer - m)))
    for nr, s in enumerate(gefunden, 1):
        s["nr"] = nr
    return gefunden


def analysiere(koerper):
    teile = [untersuche(i, k.name, k.form) for i, k in enumerate(koerper, 1)]
    hinweise = []
    if len(teile) == 1:
        hinweise.append("Die Datei enthält nur einen Körper. Sind alle Teile verschmolzen, können Rohre und "
                        "Stoßstellen nicht getrennt werden. Bitte die Baugruppe mit Einzelteilen exportieren.")
    if not any(t.art == "rohr" for t in teile):
        hinweise.append("Es wurde kein Rohr erkannt.")
    return teile, stossstellen(teile), hinweise
