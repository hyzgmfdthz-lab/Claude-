"""Vernetzung für die Anzeige und Vorschlag, wie die Baugruppe auf dem Tisch liegt."""
import math

import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepMesh import BRepMesh_IncrementalMesh
from OCP.TopAbs import TopAbs_FACE, TopAbs_REVERSED
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.TopoDS import TopoDS

from .erkennung import drehen


def vernetze(form, abweichung=0.15, winkel=0.3):
    BRepMesh_IncrementalMesh(form, abweichung, False, winkel, True)
    punkte, dreiecke = [], []
    suche = TopExp_Explorer(form, TopAbs_FACE)
    while suche.More():
        flaeche = TopoDS.Face(suche.Current())
        suche.Next()
        ort = TopLoc_Location()
        netz = BRep_Tool.Triangulation_s(flaeche, ort)
        if netz is None:
            continue
        start, trafo = len(punkte), ort.Transformation()
        for i in range(1, netz.NbNodes() + 1):
            p = netz.Node(i).Transformed(trafo)
            punkte.append((p.X(), p.Y(), p.Z()))
        umgekehrt = flaeche.Orientation() == TopAbs_REVERSED
        for i in range(1, netz.NbTriangles() + 1):
            a, b, c = netz.Triangle(i).Get()
            if umgekehrt:
                b, c = c, b
            dreiecke.append((start + a - 1, start + b - 1, start + c - 1))
    return np.array(punkte, float).reshape(-1, 3), np.array(dreiecke, np.uint32).reshape(-1, 3)


def tischlage(punkte, teile):
    """Drehmatrix: flach auf dem Tisch, Rohre parallel zum Raster, lange Seite entlang X."""
    richtungen = [(s.laenge, s.ta) for t in teile for s in t.verlauf if s.art == "gerade"]
    kandidaten = list(np.eye(3))
    if richtungen:
        haupt = max(richtungen, key=lambda r: r[0])[1]
        quer = np.cross(haupt, np.eye(3)[np.argmin(np.abs(haupt))])
        quer /= np.linalg.norm(quer)
        kandidaten += [drehen(quer, haupt, math.radians(w)) for w in range(0, 180, 5)]
        for i, (_, a) in enumerate(richtungen):
            for _, b in richtungen[i + 1:]:
                n = np.cross(a, b)
                if np.linalg.norm(n) > 0.02:
                    kandidaten.append(n / np.linalg.norm(n))
    # Unter den flachen Lagen die nehmen, in der die meiste Rohrlänge waagerecht liegt
    hoehen = [float(np.ptp(punkte @ n)) for n in kandidaten]
    flach = [(n, h) for n, h in zip(kandidaten, hoehen) if h <= 1.3 * min(hoehen) + 10]
    waagerecht = lambda n: sum(l for l, d in richtungen if abs(d @ n) < 1e-3)
    hoch = max(flach, key=lambda k: (round(waagerecht(k[0])), -k[1]))[0]
    # Seite nach unten, auf der der größte Teil der Rohrlänge liegt
    if richtungen:
        z = [(s.laenge, (s.a + s.b) @ hoch / 2) for t in teile for s in t.verlauf]
        schwer = sum(l * h for l, h in z) / sum(l for l, _ in z)
        h = punkte @ hoch
        if schwer > (h.min() + h.max()) / 2:
            hoch = -hoch
    laengs = [d - (d @ hoch) * hoch for _, d in richtungen] + [np.cross(hoch, e) for e in np.eye(3)]
    laengs = [d / np.linalg.norm(d) for d in laengs if np.linalg.norm(d) > 0.3]
    # Entlang der Richtung ausrichten, zu der die meiste Rohrlänge parallel oder quer liegt
    def am_raster(x):
        quer = np.cross(hoch, x)
        return sum(l for l, d in richtungen if max(abs(d @ x), abs(d @ quer), abs(d @ hoch)) > 1 - 1e-6)
    x = max(laengs, key=am_raster)
    y = np.cross(hoch, x)
    if np.ptp(punkte @ y) > np.ptp(punkte @ x):
        x, y = y, -x
    return np.array([x, y, hoch])
