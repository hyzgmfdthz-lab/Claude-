"""Erzeugt eine frei erfundene Rohrbaugruppe zum Testen (keine echten Bauteildaten)."""
import sys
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


def teile():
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


def schreibe(pfad, liste):
    dokument = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    werkzeug = XCAFDoc_DocumentTool.ShapeTool_s(dokument.Main())
    for name, form in liste:
        TDataStd_Name.Set_s(werkzeug.AddShape(form, False), TCollection_ExtendedString(name))
    schreiber = STEPCAFControl_Writer()
    schreiber.Transfer(dokument)
    schreiber.Write(str(pfad))


if __name__ == "__main__":
    schreibe(Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).with_name("beispiel-erfunden.step"), teile())
