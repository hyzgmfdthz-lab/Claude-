# Heftlehre

Lokales Werkzeug, das aus einer STEP-Datei einer Rohrbaugruppe eine 3D-gedruckte
Heftvorrichtung für einen Lochtisch ableiten soll.

## Stand: Schritt 1 von 4

| Schritt | Inhalt | Stand |
|---|---|---|
| 1 | STEP laden, Rohre, Bögen und Stoßstellen erkennen, Baugruppe in 3D auf dem Lochtisch zeigen | fertig, noch nicht an echter Rohrbaugruppe geprüft |
| 2 | Auflageblöcke mit Spiel, Freiraum an Nähten, Griffmulden, D16-Aufnahme, 3D-Aufbau mit Lochzuordnung | offen |
| 3 | 3MF je Block (Druck per USB), Beschriftung, Aufstellplan | offen |
| 4 | geschlossenes Negativ für kleine Baugruppen, Übergabe an den Drucker per LAN | offen |

Es werden noch **keine Druckdaten** erzeugt.

## Starten unter Windows

1. Python 3 (64 Bit) muss installiert sein. Entwickelt und getestet mit 3.13.
2. `Heftlehre-starten.bat` doppelklicken. Beim ersten Mal werden die Bibliotheken aus dem
   Internet geladen (rund 450 MB), danach ist keine Verbindung mehr nötig.
3. Zum Ausprobieren `beispiel/beispiel-erfunden.step` öffnen (frei erfundene Maße).

STEP-Export aus SolidWorks: als Baugruppe mit Einzelteilen und Volumenkörpern (AP214 oder AP242).

## Für die IT

- Der Server lauscht nur auf `127.0.0.1`. Andere Rechner im Netz erreichen ihn nicht.
- Kein Konto, keine Telemetrie, keine Updates, keine Verbindung nach außen. Die Seite lädt alles
  vom lokalen Programm; eine Content-Security-Policy sperrt fremde Adressen im Browser.
- Anfragen mit fremdem `Host` oder ohne eigenen Header werden abgelehnt.
- Die STEP-Datei liegt nur während des Einlesens in einem temporären Ordner und wird dann gelöscht.
- Prüfung: nach der Einrichtung das Netzwerk trennen, Programm starten, Datei laden.
- Für die geplante LAN-Übergabe an den Drucker (Schritt 4) kommt später eine Verbindung im
  eigenen Netz dazu. Sie wird ausgeschaltet ausgeliefert.

| Bibliothek | Zweck | Lizenz |
|---|---|---|
| cadquery-ocp-novtk (Open CASCADE) | CAD-Kern | Apache 2.0 / LGPL 2.1 mit Ausnahme |
| NumPy | Berechnung | BSD |
| three.js 0.170 (liegt bei, Importpfad in `OrbitControls.js` angepasst) | 3D-Anzeige | MIT |

## Grenzen der Erkennung

- Verschmolzene Körper lassen sich nicht in Rohre und Fittings trennen.
- Berühren sich zwei Formteile flächig, meldet das Werkzeug nur „bitte prüfen“, denn dort kann
  geschweißt oder geschraubt sein. Andere Kontakte zwischen Formteilen erkennt es nicht.
- IGES wird nicht gelesen.
- Der Abstand vom Tischrand zum ersten Loch (50 mm) ist eine Annahme und muss nachgemessen werden.

## Tests

    .venv/bin/python -m unittest discover tests

Konstruktionsdaten (STEP, PDF, SolidWorks) sind über `.gitignore` ausgeschlossen.
