@echo off
rem Startet Heftlehre lokal.
rem Mit Ordner "python" (Komplettpaket) ist weder Installation noch Internet noetig.
rem Ohne diesen Ordner werden die Bibliotheken beim ersten Mal eingerichtet.
cd /d "%~dp0"
if exist python\python.exe (
  python\python.exe -E -s -m heftlehre || goto absturz
  goto :eof
)
if not exist .venv\fertig (
  echo Einrichtung, dauert beim ersten Mal einige Minuten ...
  py -3 -m venv .venv || goto fehler
  .venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt || goto fehler
  echo ok> .venv\fertig
)
.venv\Scripts\python -m heftlehre || goto absturz
goto :eof
:fehler
echo.
echo Einrichtung fehlgeschlagen. Ist Python 64-Bit installiert und beim Einrichten Internet verfuegbar?
pause
goto :eof
:absturz
echo.
echo Das Programm wurde mit einem Fehler beendet. Bitte die Meldung oben abfotografieren.
pause
