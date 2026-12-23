"""Erzeugt frei erfundene Rohrbaugruppen zum Testen (keine echten Bauteildaten)."""
from pathlib import Path

from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut, BRepAlgoAPI_Fuse
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakeWire
from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipe
from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder
from OCP.GC import GC_MakeArcOfCircle
from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt, gp_Vec
from OCP.STEPCAFControl import STEPCAFControl_Writer
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDocStd import TDocStd_Document
from OCP.XCAFDoc import XCAFDoc_DocumentTool

import numpy as np


def _p(v):
    return gp_Pnt(*map(float, v))


def _d(v):
    return gp_Dir(*map(float, v))


def rohr(ecken, d, s, r):
    """Rohr entlang eines Eckenzugs, jede Ecke mit Biegeradius r."""
    e = [np.array(p, float) for p in ecken]
    draht, start = BRepBuilderAPI_MakeWire(), e[0]
    for vor, ecke, nach in zip(e, e[1:], e[2:]):
        t1, t2 = (ecke - vor) / np.linalg.norm(ecke - vor), (nach - ecke) / np.linalg.norm(nach - ecke)
        w = np.arccos(np.clip(t1 @ t2, -1, 1))
        a, b = ecke - t1 * r * np.tan(w / 2), ecke + t2 * r * np.tan(w / 2)
        draht.Add(BRepBuilderAPI_MakeEdge(_p(start), _p(a)).Edge())
        draht.Add(BRepBuilderAPI_MakeEdge(GC_MakeArcOfCircle(_p(a), gp_Vec(*map(float, t1)), _p(b)).Value()).Edge())
        start = b
    draht.Add(BRepBuilderAPI_MakeEdge(_p(start), _p(e[-1])).Edge())

    def voll(radius):
        kreis = gp_Circ(gp_Ax2(_p(e[0]), _d(e[1] - e[0])), radius)
        profil = BRepBuilderAPI_MakeFace(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(kreis).Edge()).Wire()).Face()
        return BRepOffsetAPI_MakePipe(draht.Wire(), profil).Shape()

    return BRepAlgoAPI_Cut(voll(d / 2), voll(d / 2 - s)).Shape()


def zyl(p, d, r, l):
    return BRepPrimAPI_MakeCylinder(gp_Ax2(_p(p), _d(d)), r, l).Shape()


def cut(a, b):
    return BRepAlgoAPI_Cut(a, b).Shape()


def fuse(a, b):
    return BRepAlgoAPI_Fuse(a, b).Shape()


def t_stueck(m):
    x, y, z = m
    k = BRepPrimAPI_MakeBox(gp_Pnt(x - 13, y - 13, z - 13), gp_Pnt(x + 13, y + 13, z + 13)).Shape()
    k = fuse(k, zyl((x - 25, y, z), (1, 0, 0), 8, 50))
    k = fuse(k, zyl((x, y, z), (0, 1, 0), 5, 25))
    k = cut(k, zyl((x - 25, y, z), (1, 0, 0), 5.5, 50))
    return cut(k, zyl((x, y, z), (0, 1, 0), 3, 25))


def kegel(p, d, r, wand):
    p, d = np.array(p, float), np.array(d, float)
    k = fuse(zyl(p, d, r, 12), BRepPrimAPI_MakeCone(gp_Ax2(_p(p + 12 * d), _d(d)), r + 3, r, 14).Shape())
    return cut(k, zyl(p, d, r - wand, 26))


def mutter(p, d, r):
    p, d = np.array(p, float), np.array(d, float)
    return cut(zyl(p, d, r + 7, 22), zyl(p, d, r + 3.2, 22))


def beispiel():
    return [
        ("Rohr 16x2,5 lang", rohr([(25, 0, 0), (1000, 0, 0), (1150, 60, 0), (1500, 60, 0)], 16, 2.5, 48)),
        ("T-Stueck 16/10/16", t_stueck((0, 0, 0))),
        ("Rohr 16x2,5 kurz", rohr([(-25, 0, 0), (-120, 0, 0)], 16, 2.5, 48)),
        ("Schweisskegel 16", kegel((-120, 0, 0), (-1, 0, 0), 8, 2.5)),
        ("Ueberwurfmutter 16", mutter((-134, 0, 0), (-1, 0, 0), 8)),
        ("Rohr 10x2 Schlange", rohr([(0, 25, 0), (0, 120, 0), (180, 120, 47), (180, 260, 47), (0, 260, 47),
                                     (0, 400, 47), (150, 400, 47)], 10, 2, 30)),
        ("Schweisskegel 10", kegel((150, 400, 47), (1, 0, 0), 5, 2)),
        ("Muffe 16", cut(zyl((1485, 60, 0), (1, 0, 0), 13, 40),
                         fuse(zyl((1485, 60, 0), (1, 0, 0), 8, 15), zyl((1485, 60, 0), (1, 0, 0), 5.5, 40)))),
    ]


def t_allgemein(m, d, r1, r2, w1, w2):
    """T-Stück am Punkt m, Durchgang entlang X, Abgang in Richtung d."""
    m, d = np.array(m, float), np.array(d, float)
    a, l = m - (25, 0, 0), 25 + r1
    k = fuse(zyl(a, (1, 0, 0), r1, 50), zyl(m, d, r2, l))
    return cut(cut(k, zyl(a, (1, 0, 0), r1 - w1, 50)), zyl(m, d, r2 - w2, l))


def raeumlich():
    """Große Tiefe, schräge und senkrechte Rohrstücke, freies Rohrende."""
    return [
        ("Hauptrohr", rohr([(25, 0, 0), (700, 0, 0), (1100, 250, 150), (1500, 250, 150)], 16, 2.5, 48)),
        ("T-Stueck", t_allgemein((0, 0, 0), (0, 0, 1), 8, 5, 2.5, 2)),
        ("Abgang hoch", rohr([(0, 0, 33), (0, 0, 200), (0, 300, 200), (250, 300, 200)], 10, 2, 30)),
        ("Zulauf", rohr([(-25, 0, 0), (-300, 0, 0), (-300, -250, 0)], 16, 2.5, 48)),
    ]


def ventil():
    """Rohr mit Ventil: Formteile direkt aneinander, Handrad seitlich."""
    koerper = fuse(BRepPrimAPI_MakeBox(gp_Pnt(400, -20, -20), gp_Pnt(460, 20, 20)).Shape(), zyl((430, 20, 0), (0, 1, 0), 18, 50))
    return [
        ("Rohr A", rohr([(0, 0, 0), (400, 0, 0)], 10, 2, 30)),
        ("Ventil", cut(koerper, zyl((400, 0, 0), (1, 0, 0), 3, 60))),
        ("Reduzierung", cut(zyl((460, 0, 0), (1, 0, 0), 5, 40), zyl((460, 0, 0), (1, 0, 0), 3, 40))),
        ("Rohr B", rohr([(500, 0, 0), (720, 0, 0), (720, 200, 0)], 10, 2, 30)),
    ]


def gross_25():
    return [
        ("Rohr 25 links", rohr([(-33, 0, 0), (-900, 0, 0), (-900, 600, 0)], 25, 3, 75)),
        ("T-Stueck 25", t_allgemein((-8, 0, 0), (0, 1, 0), 12.5, 12.5, 3, 3)),
        ("Rohr 25 rechts", rohr([(17, 0, 0), (900, 0, 0)], 25, 3, 75)),
        ("Rohr 25 quer", rohr([(-8, 37.5, 0), (-8, 500, 0), (400, 500, 0)], 25, 3, 75)),
    ]


def klein_8():
    return [
        ("Rohr 8 links", rohr([(-25, 0, 0), (-180, 0, 0), (-180, 120, 0)], 8, 1.5, 24)),
        ("T-Stueck 8", t_allgemein((0, 0, 0), (0, 1, 0), 4, 4, 1.5, 1.5)),
        ("Rohr 8 rechts", rohr([(25, 0, 0), (200, 0, 0)], 8, 1.5, 24)),
        ("Rohr 8 quer", rohr([(0, 29, 0), (0, 200, 0)], 8, 1.5, 24)),
    ]


def doppelschlange():
    """Knapp 2 m lang, zwei Ebenen, die sich in der Draufsicht kreuzen."""
    def schlange(x):
        return [
            (f"T 10 bei {x}", t_allgemein((x, 0, 47), (0, 0, -1), 5, 5, 2, 2)),
            (f"Schlange rechts {x}", rohr([(x + 25, 0, 47), (x + 110, 0, 47), (x + 110, 130, 47), (x - 60, 130, 47), (x - 60, 260, 47), (x + 60, 260, 47)], 10, 2, 30)),
            (f"Schlange links {x}", rohr([(x - 25, 0, 47), (x - 110, 0, 47), (x - 110, -130, 47), (x + 60, -130, 47), (x + 60, -260, 47)], 10, 2, 30)),
        ]
    return schlange(0) + schlange(1500) + [
        ("Verbindung", rohr([(0, 0, 17), (0, 0, -30), (1500, 0, -30), (1500, 0, 17)], 10, 2, 30))]


BAUGRUPPEN = {f.__name__: f for f in (beispiel, raeumlich, ventil, gross_25, klein_8, doppelschlange)}


def schreibe(pfad, liste):
    dokument = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    werkzeug = XCAFDoc_DocumentTool.ShapeTool_s(dokument.Main())
    for name, form in liste:
        TDataStd_Name.Set_s(werkzeug.AddShape(form, False), TCollection_ExtendedString(name))
    schreiber = STEPCAFControl_Writer()
    schreiber.Transfer(dokument)
    schreiber.Write(str(pfad))


if __name__ == "__main__":
    for name, bau in BAUGRUPPEN.items():
        schreibe(Path(__file__).with_name(f"erfunden-{name}.step"), bau())
