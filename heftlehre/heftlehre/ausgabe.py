"""Druckdateien (3MF), STEP zum Nacharbeiten und Aufstellplan als ZIP."""
import html
import io
import re
import tempfile
import zipfile
from datetime import date
from pathlib import Path

import numpy as np
from OCP.gp import gp_Trsf, gp_Vec
from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
from OCP.TopLoc import TopLoc_Location

from .lage import vernetze
from .vorrichtung import distanzplatte, loch_name, probestueck, wechsel, wechselhalter


def dichtes_netz(form):
    """Netz mit gemeinsamen Ecken. Zweiter Wert: ist es geschlossen (druckbar)?"""
    punkte, dreiecke = vernetze(form)
    ecken, zu = np.unique(np.round(punkte, 4), axis=0, return_inverse=True)
    d = zu.reshape(-1)[dreiecke]
    d = d[(d[:, 0] != d[:, 1]) & (d[:, 1] != d[:, 2]) & (d[:, 0] != d[:, 2])]
    kanten = np.concatenate([d[:, [0, 1]], d[:, [1, 2]], d[:, [2, 0]]])
    n = len(ecken)
    hin = np.sort(kanten[:, 0].astype(np.int64) * n + kanten[:, 1])
    her = np.sort(kanten[:, 1].astype(np.int64) * n + kanten[:, 0])
    return ecken, d, len(np.unique(hin)) == len(hin) and np.array_equal(hin, her)


def drei_mf(ecken, dreiecke, name):
    m = ['<?xml version="1.0" encoding="UTF-8"?><model unit="millimeter" xml:lang="de" '
         'xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02"><resources>'
         f'<object id="1" type="model" name="{html.escape(name)}"><mesh><vertices>']
    m += [f'<vertex x="{x:.4f}" y="{y:.4f}" z="{z:.4f}"/>' for x, y, z in ecken]
    m.append("</vertices><triangles>")
    m += [f'<triangle v1="{a}" v2="{b}" v3="{c}"/>' for a, b, c in dreiecke]
    m.append('</triangles></mesh></object></resources><build><item objectid="1"/></build></model>')
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>')
        z.writestr("3D/3dmodel.model", "".join(m))
    return puffer.getvalue()


def _step(form):
    with tempfile.TemporaryDirectory(prefix="heftlehre-") as ordner:
        pfad = Path(ordner) / "block.step"
        schreiber = STEPControl_Writer()
        schreiber.Transfer(form, STEPControl_AsIs)
        schreiber.Write(str(pfad))
        return pfad.read_bytes()


ART = {"auflage": "Auflage", "anschlag": "Anschlag", "formteil": "Formnest", "segment": "Geschlossene Form"}


def loecher(b):
    return [loch_name(*l) for l in b.loecher]


def aufstellplan(planer, titel):
    e, gut = planer.e, [b for b in planer.bloecke if not b.fehler]
    alle = np.vstack([planer.pp[:, :2]] + [b.fuss for b in gut])
    # Ausschnitt auf ganze Rasterfelder, Y zeigt im Plan nach oben
    lo = np.maximum(np.floor((alle.min(0) - e.rand) / e.raster) - 1, 0).astype(int)
    hi = np.minimum(np.ceil((alle.max(0) - e.rand) / e.raster) + 1, (planer.nx - 1, planer.ny - 1)).astype(int)
    (x0, y0), (x1, y1) = planer._loch(*lo) - 45, planer._loch(*hi) + 25
    # Liegt die Baugruppe am Rand, die Tischkante mit zeichnen
    x0, y0 = (-35 if w - 45 < e.raster else w for w in (x0, y0))
    x1, y1 = (g + 35 if w + 45 > g else w for w, g in ((x1, e.tisch_l), (y1, e.tisch_b)))
    y0 -= 30 if planer.kante[1] < 0 else 0        # Zeile für den Standort unter den Lochzahlen
    q = lambda p: f"{p[0] - x0:.1f},{y1 - p[1]:.1f}"
    s = [f'<svg viewBox="0 0 {x1 - x0:.0f} {y1 - y0:.0f}" role="img" aria-label="Draufsicht">']
    s.append(f'<rect x="{-x0:.0f}" y="{y1 - e.tisch_b:.0f}" width="{e.tisch_l:.0f}" height="{e.tisch_b:.0f}" class="tisch"/>')
    benutzt = {l for b in gut for l in b.loecher}
    for b in gut:
        s.append(f'<polygon points="{" ".join(map(q, b.fuss))}" class="fuss"/>')
        s += [f'<polygon points="{" ".join(map(q, r))}" class="saeule"/>' for r in (b.risse if b.art == "segment" else b.grundrisse(e))]
    for i in range(lo[0], hi[0] + 1):
        for j in range(lo[1], hi[1] + 1):
            x, y = q(planer._loch(i, j)).split(",")
            s.append(f'<circle cx="{x}" cy="{y}" r="{8 if (i, j) in benutzt else 3}" class="{"bolzen" if (i, j) in benutzt else "loch"}"/>')
    for i in range(lo[0], hi[0] + 1):
        if (i + 1) % 2 == 0 or hi[0] - lo[0] < 14:
            x, y = q((planer._loch(i, 0)[0], y0 + (36 if planer.kante[1] < 0 else 6))).split(",")
            s.append(f'<text x="{x}" y="{y}" class="achse">{i + 1}</text>')
    for j in range(lo[1], hi[1] + 1):
        x, y = q((x0 + 16, planer._loch(0, j)[1] - 6)).split(",")
        s.append(f'<text x="{x}" y="{y}" class="achse">{loch_name(0, j)[:-1]}</text>')
    for t in planer.fest:
        if t.verlauf:
            zug = [p for a in t.verlauf for p in np.array(a.punkte()) @ planer.R.T + planer.t]
            s.append(f'<polyline points="{" ".join(map(q, zug))}" style="stroke-width:{t.aussen}" class="rohr"/>')
    for n in planer.stoesse:
        x, y = q(n["ort"]).split(",")
        s.append(f'<circle cx="{x}" cy="{y}" r="7" class="naht"/>')
    for b in gut:
        for k in b.spanner:
            (x1_, y1_), (x2_, y2_) = (q(k[n]).split(",") for n in ("kontakt", "fuss"))
            s.append(f'<line x1="{x1_}" y1="{y1_}" x2="{x2_}" y2="{y2_}" class="spanner"/><circle cx="{x1_}" cy="{y1_}" r="6" class="druck"/>')
            if k["drehung"][0]:
                s.append(f'<text x="{x2_}" y="{y2_}" class="drehung">{"↻" if k["drehung"][0] > 0 else "↺"}</text>')
    for b in gut:
        x, y = q(b.saeule_mitte).split(",")
        s.append(f'<text x="{x}" y="{float(y) + 7:.1f}" class="nr">B{b.nr:02d}</text>')
    kx, ky = planer.kante
    if (kx, ky) != (0, 0):
        mx = 14 if kx < 0 else x1 - x0 - 14 if kx > 0 else (x1 - x0) / 2
        my = 22 if ky > 0 else y1 - y0 - 10 if ky < 0 else (y1 - y0) / 2
        s.append(f'<text x="{mx:.0f}" y="{my:.0f}" class="mensch"{f' transform="rotate(-90 {mx:.0f} {my:.0f})"' if kx else ''}>Schweißer steht hier</text>')
    s.append("</svg>")
    namen = {t.nr: t.name for t in planer.teile}
    zeilen = "".join(
        f"<tr><td><b>B{b.nr:02d}</b></td><td><b>{' + '.join(loecher(b))}</b></td><td>{ART[b.art]}</td>"
        f"<td>{'Baugruppe' if b.art == 'segment' else html.escape(namen[b.teil])}</td><td>{len(b.spanner) or '–'}</td><td>{b.oben:.0f}</td><td>{'ASA (nah an Naht)' if b.nah_an_naht else 'PETG'}</td></tr>" for b in gut)
    n = sum(len(b.spanner) for b in gut)
    wahl = "" if not n else (
        f"<h2>Spanner einsetzen</h2><p>Du brauchst {n} Wechselhalter mit Spanner. Sie passen in jede Vorrichtung, der Satz wird nur einmal gebaut. "
        f"Baugruppe einlegen. Spanner öffnen, Halter mit dem Hebel längs zum Rohr von oben einstecken, eine Vierteldrehung bis zum Anschlag, dann spannen. Drehrichtung wie im Plan: ↻ rechts herum, ↺ links herum. Falsch herum lässt er sich nicht drehen.</p>"
        f"<p>Einmalig je Halter: Spanner auf die Platte stellen, Distanzplatte zwischen die beiden Fußbleche schieben, mit 2 Innensechskantschrauben M5 × 25 "
        f"verschrauben: Köpfe versenkt in der Wand, Scheiben und Sicherungsmuttern auf der freien Seite. Druckstück so einstellen, dass es das Teil nur leicht hält.</p>" if wechsel(e) else
        f"<h2>Schnellspanner anschrauben</h2><p>Je Spanner: 2 Schrauben M5 × 40 mit Scheiben und Muttern, 1 gedruckte Distanzplatte. "
        f"Insgesamt {2 * n} Schrauben und {n} Distanzplatten. Spanner auf den Absatz stellen, Distanzplatte zwischen die beiden Fußbleche "
        f"schieben, seitlich durch die Wand verschrauben. Druckstück so einstellen, dass es das Teil nur leicht hält.</p>" if e.sp_seitlich else "")
    offen = "".join(f"<li>{html.escape(h)}</li>" for h in planer.hinweise)
    return f"""<!DOCTYPE html><html lang="de"><head><meta charset="utf-8"><title>Aufstellplan {html.escape(titel)}</title><style>
@page{{size:A4 landscape;margin:12mm}}body{{font:14px/1.4 "Segoe UI",sans-serif;color:#17262b;max-width:1200px;margin:20px auto;padding:0 16px}}
h1{{margin:0;font-size:22px}}svg{{width:100%;max-height:150mm;border:1px solid #9fadb2;margin:12px 0}}.fuss{{fill:#cfe3ea;stroke:#3b7288;stroke-width:1.5}}.saeule{{fill:#7fb2c6}}
.tisch{{fill:#f3f6f7;stroke:#17262b;stroke-width:3}}.mensch{{font:bold 20px sans-serif;text-anchor:middle;fill:#a35c00}}.loch{{fill:#a9b3b6}}.bolzen{{fill:#d9860a}}.rohr{{fill:none;stroke:#17262b;opacity:.45}}.spanner{{stroke:#2e8b57;stroke-width:9;stroke-linecap:round}}.drehung{{font:bold 34px sans-serif;text-anchor:middle;dominant-baseline:central;fill:#17262b;stroke:#fff;stroke-width:5;paint-order:stroke}}.druck{{fill:#fff;stroke:#2e8b57;stroke-width:3}}.naht{{fill:none;stroke:#d0342c;stroke-width:3}}
.nr{{font:bold 21px sans-serif;text-anchor:middle;paint-order:stroke;stroke:#fff;stroke-width:5px}}.achse{{font:15px sans-serif;text-anchor:middle;fill:#52656b}}
table{{border-collapse:collapse;width:100%}}th,td{{border:1px solid #c5ced1;padding:5px 8px;text-align:left}}tr{{break-inside:avoid}}</style></head><body>
<h1>Aufstellplan {html.escape(titel)}</h1><p>{date.today():%d.%m.%Y} · Spiel {str(e.spiel).replace('.', ',')} mm rundum · Buchstabe = Reihe über die Tischbreite, Zahl = Loch entlang der Tischlänge, gezählt ab der Tischecke A1. Orange = Bolzen, rot = Naht, grün = Schnellspanner. Insgesamt {sum(len(b.spanner) for b in gut)} Schnellspanner.</p>
{''.join(s)}<table><thead><tr><th>Block</th><th>Löcher</th><th>Art</th><th>hält</th><th>Schnellspanner</th><th>Höhe mm</th><th>Material (Vorschlag)</th></tr></thead><tbody>{zeilen}</tbody></table>{wahl}
{f'<h2>Hinweise</h2><ul>{offen}</ul>' if offen else ''}</body></html>"""


def paket(planer, artikel, revision):
    kopf = re.sub(r"[^A-Za-z0-9_.-]+", "-", "_".join(t for t in (artikel, revision) if t)).strip("-.") or "Vorrichtung"
    puffer = io.BytesIO()
    with zipfile.ZipFile(puffer, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("Aufstellplan.html", aufstellplan(planer, " ".join(t for t in (artikel, revision) if t) or "ohne Artikelnummer"))
        anzahl = sum(len(b.spanner) for b in planer.bloecke if not b.fehler)
        if anzahl and planer.e.sp_seitlich:
            satz = wechsel(planer.e)
            for name, form in (("Distanzplatte", distanzplatte), *([("Wechselhalter", wechselhalter), ("Probestueck", probestueck)] if satz else [])):
                ecken, dreiecke, _ = dichtes_netz(form(planer.e))
                name = f"Spannersatz/{name}" if satz else f"Druck/{kopf}_{name}_{anzahl}x_drucken"
                z.writestr(f"{name}.3mf", drei_mf(ecken, dreiecke, name.split("/")[1]))
        for b in planer.bloecke:
            if b.fehler:
                continue
            name = f"{kopf}_B{b.nr:02d}"
            ecken, dreiecke, dicht = dichtes_netz(b.form)
            if not dicht:
                raise RuntimeError(f"Netz von {name} ist nicht geschlossen")
            ecken = ecken - [*(ecken.min(0) + ecken.max(0))[:2] / 2, 0]
            z.writestr(f"Druck/{name}.3mf", drei_mf(ecken, dreiecke, name))
            nullpunkt = gp_Trsf()
            nullpunkt.SetTranslation(gp_Vec(*(-b.saeule_mitte[:2]).tolist(), 0.0))
            z.writestr(f"STEP/{name}.step", _step(b.form.Moved(TopLoc_Location(nullpunkt))))
    return f"{kopf}_Heftvorrichtung.zip", puffer.getvalue()
