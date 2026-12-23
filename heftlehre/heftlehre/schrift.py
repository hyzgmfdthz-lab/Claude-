"""Einfache 5x7-Punktschrift, damit keine Schriftdatei nötig ist."""
_Z = {
    "0": "0E11111111110E", "1": "040C040404040E", "2": "0E11010204081F", "3": "1F02040201110E", "4": "02060A121F0202",
    "5": "1F101E0101110E", "6": "0608101E11110E", "7": "1F010204080808", "8": "0E11110E11110E", "9": "0E11110F01020C",
    "A": "0E11111F111111", "B": "1E11111E11111E", "C": "0E11101010110E", "D": "1C12111111121C", "E": "1F10101E10101F",
    "F": "1F10101E101010", "G": "0E11101711110F", "H": "1111111F111111", "I": "0E04040404040E", "J": "0702020202120C",
    "K": "11121418141211", "L": "1010101010101F", "M": "111B1515111111", "N": "11111915131111", "O": "0E11111111110E",
    "P": "1E11111E101010", "Q": "0E11111115120D", "R": "1E11111E141211", "S": "0F10100E01011E", "T": "1F040404040404",
    "U": "1111111111110E", "V": "11111111110A04", "W": "1111111515150A", "X": "11110A040A1111", "Y": "1111110A040404",
    "Z": "1F01020408101F", "-": "0000001F000000", "_": "0000000000001F", ".": "00000000000C0C", "/": "00010204081000",
    " ": "00000000000000",
}


def saeubern(text, laenge=16):
    text = text.upper().replace("Ä", "AE").replace("Ö", "OE").replace("Ü", "UE")
    return "".join(z for z in text if z in _Z)[:laenge].strip()


def umrisse(text, luft=0.04):
    """Buchstabenflächen als [(Außenumriss, [Löcher])] in Punkteinheiten, Y nach oben.

    Jeder Umriss ist um `luft` nach innen versetzt. So berühren sich schräg
    benachbarte Punkte nicht, und der Druckkörper bleibt eindeutig geschlossen.
    """
    zellen = {(6 * i + x, 6 - y) for i, z in enumerate(text) for y in range(7) for x in range(5)
              if int(_Z[z][2 * y:2 * y + 2], 16) >> (4 - x) & 1}
    folge = {}
    for x, y in zellen:       # Kanten mit der Fläche links
        for nachbar, a, b in (((x, y - 1), (x, y), (x + 1, y)), ((x + 1, y), (x + 1, y), (x + 1, y + 1)),
                              ((x, y + 1), (x + 1, y + 1), (x, y + 1)), ((x - 1, y), (x, y + 1), (x, y))):
            if nachbar not in zellen:
                folge.setdefault(a, []).append(b)
    aussen, loecher = [], []
    while folge:
        start = min(folge)
        weg, richtung = [start], None
        while True:
            hier = weg[-1]
            ziele = folge[hier]
            # An Berührpunkten links abbiegen: bleibt beim selben Punkt
            ziel = max(ziele, key=lambda q: 0 if richtung is None else richtung[0] * (q[1] - hier[1]) - richtung[1] * (q[0] - hier[0]))
            ziele.remove(ziel)
            if not ziele:
                del folge[hier]
            richtung = (ziel[0] - hier[0], ziel[1] - hier[1])
            if ziel == start:
                break
            weg.append(ziel)
        ecken = []
        for v, p, n in zip(weg[-1:] + weg, weg, weg[1:] + weg[:1]):
            e, f = (p[0] - v[0], p[1] - v[1]), (n[0] - p[0], n[1] - p[1])
            if e != f:
                ecken.append((p[0] - luft * (e[1] + f[1]), p[1] + luft * (e[0] + f[0])))
        flaeche = sum(p[0] * q[1] - q[0] * p[1] for p, q in zip(ecken, ecken[1:] + ecken[:1]))
        (aussen if flaeche > 0 else loecher).append(ecken)
    return [(u, [l for l in loecher if _innen(l[0], u)]) for u in aussen]


def _innen(p, poly):
    drin = False
    for a, b in zip(poly, poly[1:] + poly[:1]):
        if (a[1] > p[1]) != (b[1] > p[1]) and p[0] < a[0] + (p[1] - a[1]) * (b[0] - a[0]) / (b[1] - a[1]):
            drin = not drin
    return drin
