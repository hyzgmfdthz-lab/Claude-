"""STEP-Datei lesen: liefert die Einzelkörper in Einbaulage mit Namen."""
from dataclasses import dataclass

from OCP.IFSelect import IFSelect_RetDone
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_ExtendedString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_ChildIterator, TDF_Label
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.XCAFDoc import XCAFDoc_DocumentTool, XCAFDoc_ShapeTool


class LadeFehler(Exception):
    """Fehler mit einer Meldung, die der Anwender versteht."""


@dataclass
class Koerper:
    name: str
    form: object  # TopoDS_Shape, Lage bereits in Weltkoordinaten


def _name(label):
    attribut = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attribut):
        try:
            return attribut.Get().ToExtString().strip()
        except UnicodeError:
            pass
    return ""


def _kinder(label):
    it = TDF_ChildIterator(label)
    while it.More():
        yield it.Value()
        it.Next()


def _sammeln(label, lage, name, ziel):
    if XCAFDoc_ShapeTool.IsReference_s(label):
        lage = lage.Multiplied(XCAFDoc_ShapeTool.GetLocation_s(label))
        original = TDF_Label()
        XCAFDoc_ShapeTool.GetReferredShape_s(label, original)
        _sammeln(original, lage, _name(original) or _name(label) or name, ziel)
    elif XCAFDoc_ShapeTool.IsAssembly_s(label):
        for kind in _kinder(label):
            if XCAFDoc_ShapeTool.IsComponent_s(kind):
                _sammeln(kind, lage, name, ziel)
    else:
        form = XCAFDoc_ShapeTool.GetShape_s(label).Moved(lage)
        suche = TopExp_Explorer(form, TopAbs_SOLID)
        while suche.More():
            ziel.append(Koerper(_name(label) or name or "ohne Namen", suche.Current()))
            suche.Next()


def lade_step(pfad):
    dokument = TDocStd_Document(TCollection_ExtendedString("XmlXCAF"))
    leser = STEPCAFControl_Reader()
    leser.SetNameMode(True)
    if leser.ReadFile(str(pfad)) != IFSelect_RetDone:
        raise LadeFehler("Die Datei ist keine lesbare STEP-Datei.")
    if not leser.Transfer(dokument):
        raise LadeFehler("Die STEP-Datei enthält keine übertragbare Geometrie.")
    werkzeug = XCAFDoc_DocumentTool.ShapeTool_s(dokument.Main())
    koerper = []
    for label in _kinder(werkzeug.Label()):
        if XCAFDoc_ShapeTool.IsFree_s(label) and XCAFDoc_ShapeTool.IsShape_s(label):
            _sammeln(label, TopLoc_Location(), "", koerper)
    if not koerper:
        raise LadeFehler(
            "In der Datei sind keine Volumenkörper. Bitte in SolidWorks als "
            "Volumenkörper (nicht als Flächen) exportieren."
        )
    return koerper
