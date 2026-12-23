@echo off
rem Startet Heftlehre lokal. Beim ersten Mal werden die Bibliotheken eingerichtet.
cd /d "%~dp0"
if not exist .venv\fertig (
  echo Einrichtung, dauert beim ersten Mal einige Minuten ...
  py -3 -m venv .venv || goto fehler
  .venv\Scripts\python -m pip install --disable-pip-version-check -r requirements.txt || goto fehler
  echo ok> .venv\fertig
)
.venv\Scripts\python -m heftlehre
goto :eof
:fehler
echo.
echo Einrichtung fehlgeschlagen. Ist Python 64-Bit installiert und beim Einrichten Internet verfuegbar?
pause
