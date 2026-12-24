# Heftlehre

Lokales Werkzeug, das aus der STEP-Datei einer Rohrbaugruppe eine 3D-gedruckte
Heftvorrichtung für einen Lochtisch ableitet.

| Schritt | Inhalt | Stand |
|---|---|---|
| 1 | STEP laden, Rohre, Bögen und Stoßstellen erkennen, 3D-Ansicht auf dem Lochtisch | fertig |
| 2 | Auflageblöcke und Anschläge mit Spiel, Freiraum an Nähten, Griffmulden, D16-Löchern | fertig |
| 3 | 3MF und STEP je Block, Beschriftung, Aufstellplan | fertig |
| 4 | Formnester für Formteile, Halter für Schnellspanner, geschlossenes Negativ für kleine Baugruppen | fertig |
| 5 | Übergabe an den Drucker per LAN | offen |

**Geprüft ist alles nur rechnerisch an sechs erfundenen Baugruppen.** Offen sind ein Versuch mit
einer echten STEP-Datei, ein Probedruck und ein Versuch am Tisch. Vor dem ersten Einsatz die
Vorrichtung nachmessen.

## Ablauf

1. STEP-Datei öffnen und die erkannten Rohre und Stoßstellen kontrollieren.
2. Überwurfmuttern und Druckschrauben als „loses Teil“ markieren. Arbeitskante wählen: Die Baugruppe
   rückt mit 100 mm Abstand an diese Kante, vorgegeben ist die lange Kante ab der linken Ecke.
3. Artikelnummer, Revision und Spiel eintragen, Bauart und Schnellspanner wählen,
   dann „Vorrichtung berechnen“. Die Berechnung lässt sich abbrechen.
4. Blöcke bei Bedarf verschieben, löschen oder ergänzen. Mit „Baugruppe anheben“ den Aufbau ansehen.
5. „Druckdateien und Aufstellplan speichern“. Die ZIP-Datei enthält `Druck/*.3mf` für den Slicer,
   `STEP/*.step` zum Nacharbeiten im CAD und `Aufstellplan.html` zum Drucken.

## Bauarten

- **Einzelne Blöcke** für große Baugruppen. Jeder Block lässt sich verschieben, ergänzen und löschen.
- **Geschlossene Form** (Negativ) für kleine Baugruppen: Die Rohre liegen auf fast ganzer Länge in Rippen auf
  einer gemeinsamen Platte, Nähte bleiben frei. Ist die Platte größer als der Druckraum, wird sie
  geteilt. Jedes Segment hat eigene Bolzen im Raster. Segmente lassen sich nicht einzeln bearbeiten.
- „Automatisch“ nimmt die geschlossene Form bis 600 × 600 mm. Lässt sie sich nicht bauen, zeigt das Programm
  einzelne Blöcke und nennt den Grund.

## Schnellspanner

Voreingestellt ist der Senkrechtspanner AMF 6802 Größe 2 auf einem **Wechselhalter**. Der Halter hat unten
ein Bajonett. Ablauf: Baugruppe einlegen, Spanner öffnen, Halter mit dem Hebel längs zum Rohr von oben einstecken,
eine Vierteldrehung bis zum Anschlag, spannen. Rechts oder links herum wählt das Programm je nach Platz und
zeigt es im Aufstellplan (↻ ↺); der Halter ist für beide Richtungen derselbe. Die Fassung ist in allen Vorrichtungen gleich, ein
Satz Halter mit Spannern reicht deshalb für alle. Die Druckdateien liegen im Ordner `Spannersatz` und werden nur
einmal gebraucht: je Spanner ein Wechselhalter (liegt beim Drucken auf der Wand, ohne Stützen), eine Distanzplatte
für den Spalt zwischen den Fußblechen, 2 Innensechskantschrauben M5 × 25 (Köpfe versenkt in der Wand) mit Scheiben und Sicherungsmuttern. Das `Probestueck` ist eine
einzelne Fassung mit Gegenfläche zum Testen von Passung und Spannkraft.
**Maße des Halters nicht mehr ändern, sobald Vorrichtungen gedruckt sind.** Sie stehen in `vorrichtung.py`
bei `HALTER`; auch die Spannermaße in der Oberfläche verändern ihn.

Wählbar sind auch ein fest angeschraubter Spanner, der AMF 6800 Größe 2 (von oben verschraubt) und eigene Maße.

Geplant wird je ein Spanner an den Enden jedes Rohrs und an jedem Formteil, sofern Halter, Arm, geöffneter
Hebel und Vierteldrehung Platz haben. Hebel zeigen bevorzugt zur Arbeitskante. Fehlt der Platz, steht das in den
Hinweisen. **Die Maße stammen aus dem AMF-Katalog, die Dicke der Fußbleche (2 mm) ist angenommen. Die
Festigkeit der gedruckten Teile ist nicht nachgewiesen:** erst einen Halter mit einem Block probedrucken.

## Wie die Blöcke entstehen

- Je Rohr eine Auflage nahe an beiden Enden, dazwischen so viele, dass die Stützweite eingehalten ist.
- Block und Schweißnaht haben mindestens den eingestellten Freiraum (Vorgabe 35 mm).
- Jeder Block sitzt mit zwei Bolzen in Rasterlöchern. Die Lochnamen werden abgezählt, der Abstand
  der ersten Lochreihe zur Tischkante spielt für die Genauigkeit keine Rolle.
- Formteile (T-Stück, Ventil) bekommen ein Nest mit ihrem Umriss, 10 mm von der Naht entfernt. Das
  Spiel im Nest liegt bis zu 0,16 mm über dem eingestellten Wert, nie darunter.
- Anschläge stehen an freien Rohrenden und an Formteilen mit nur einer Verbindung.
- Nach dem Bauen wird jeder Block mit den CAD-Körpern verschnitten: in Einbaulage und um 3, 12 und
  40 mm angehoben. Berührt er ein festes Teil, wird er rot und der Export ist gesperrt.
- ASA wird für Blöcke unter 60 mm Abstand zur Naht vorgeschlagen, sonst PETG. Das ist eine
  Faustregel und kein Nachweis der Wärmebelastung.

## Starten unter Windows

**Komplettpaket** (enthält den Ordner `python`): entpacken, `Heftlehre-starten.bat` doppelklicken. Es braucht
keine Installation und kein Internet.

**Nur Quellcode:**

1. Python 3 (64 Bit) muss installiert sein. Entwickelt und getestet mit 3.13.
2. `Heftlehre-starten.bat` doppelklicken. Beim ersten Mal werden die Bibliotheken aus dem
   Internet geladen (rund 450 MB), danach ist keine Verbindung mehr nötig.
3. Zum Ausprobieren eine der Dateien `beispiel/erfunden-*.step` öffnen (frei erfundene Maße).

STEP-Export aus SolidWorks: als Baugruppe mit Einzelteilen und Volumenkörpern (AP214 oder AP242).

## Für die IT

- Der Server lauscht nur auf `127.0.0.1`. Andere Rechner im Netz erreichen ihn nicht.
- Kein Konto, keine Telemetrie, keine Updates, keine Verbindung nach außen. Die Seite lädt alles
  vom lokalen Programm; eine Content-Security-Policy sperrt fremde Adressen im Browser.
- Anfragen mit fremdem `Host` oder ohne eigenen Header werden abgelehnt.
- Die geladene Baugruppe bleibt nur im Arbeitsspeicher, bis das Programm endet.
- Die STEP-Datei liegt nur während des Einlesens in einem temporären Ordner und wird dann gelöscht.
- Prüfung: nach der Einrichtung das Netzwerk trennen, Programm starten, Datei laden.
- Für die geplante LAN-Übergabe an den Drucker (Schritt 5) kommt später eine Verbindung im
  eigenen Netz dazu. Sie wird ausgeschaltet ausgeliefert.

| Bibliothek | Zweck | Lizenz |
|---|---|---|
| cadquery-ocp-novtk (Open CASCADE) | CAD-Kern | Apache 2.0 / LGPL 2.1 mit Ausnahme |
| NumPy | Berechnung | BSD |
| three.js 0.170 (liegt bei) | 3D-Anzeige | MIT |

## Grenzen

- Verschmolzene Körper lassen sich nicht in Rohre und Fittings trennen.
- Berühren sich zwei Formteile flächig, meldet das Werkzeug nur „bitte prüfen“, denn dort kann
  geschweißt oder geschraubt sein. Andere Kontakte zwischen Formteilen erkennt es nicht.
- IGES wird nicht gelesen.
- Senkrechte und sehr steile Rohrstücke bekommen keine Auflage, Anschläge gibt es nur an waagerechten Enden.
- Formteile ohne waagerechten Anschluss, sehr kurze oder von einem losen Teil verdeckte bekommen kein Nest.
  Das steht dann in den Hinweisen. Bei runden Formteilen sichert das Nest die Drehlage nicht.
- Haltekraft und Festigkeit der Konsolen sind nicht berechnet. Einschmelzgewinde vorher am Probestück testen.
- Der Klemmbereich der D16-Bolzen muss zu Tischplatte plus Fußplatte (Vorgabe 12 mm) passen.
- Mit 0,5 mm Spiel lassen sich kurze Maße mit engerer Toleranz nicht sicher prüfen.

## Tests

    .venv\Scripts\python -m unittest discover tests

Konstruktionsdaten (STEP, PDF, SolidWorks) sind über `.gitignore` ausgeschlossen.
