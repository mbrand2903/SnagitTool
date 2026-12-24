# SnagitTool

Ein Snipping-Tool für Windows, angelehnt an Snagit: Bereich, Vollbild oder Fenster aufnehmen, anschließend mit Pfeilen, Rechtecken, Markierungen, Unschärfe und Text bearbeiten und speichern oder kopieren.

## Funktionen

- **Bereich aufnehmen** per Mausauswahl (Strg+Shift+S)
- **Vollbild aufnehmen**, auch über mehrere Monitore (Strg+Shift+F)
- **Fenster aufnehmen** über eine Fensterauswahl (Strg+Shift+W)
- Alle drei Tastenkombinationen und die Druck-Taste beachten die Optionen des Capture-Fensters
- **Auswahlrahmen** bei „Bereich": Das Fenster unter der Maus wird hell hervorgehoben, ein einfacher Klick nimmt dieses Fenster auf, Ziehen wählt einen freien Bereich. Esc oder Rechtsklick bricht ab, eine Hilfezeile oben erklärt das
- **Editor-Layout** wie bei Snagit: Werkzeuge links, Eigenschaften rechts (Schnellstile, Farbe, Stärke, Schatten), Bildgröße in der Statusleiste
- **Zeichnen**: Stift (Freihand, geglättet), Pfeil, Linie, Rechteck, Ellipse, Markierung, Unschärfe, Lupe, Text, Sprechblase, nummerierte Schritte und Radierer
- **Füllen**: Rechteck und Ellipse lassen sich im Eigenschaften-Panel mit ihrer Farbe ausfüllen, etwa um Inhalte vollständig abzudecken (Unschärfe lässt sich teils noch erahnen, ein gefülltes Rechteck nicht)
- **Lupe**: Ein Rahmen, der den Bereich in seiner Mitte vergrößert, 1,5- bis 8-fach (Eigenschaften-Panel, Abschnitt „Lupe"). Beim Ziehen und Verschieben zeigt er live, was er vergrößert. Größe über die Anfasser, Rand und Schatten wie bei anderen Elementen
- **Radierer**: Mit gedrückter Maustaste wegradieren, die Stellen werden durchsichtig und als Schachbrett angezeigt. Die Breite richtet sich nach der Strichstärke. Jeder Strich ist ein Schritt für Rückgängig. PNG behält die Transparenz, JPEG füllt sie weiß. Unschärfe und Lupe darunter passen sich an. Die radierten Stellen werden auch im Projekt gespeichert. Bei sehr großen Aufnahmen werden ältere Radier-Schritte verworfen, damit der Speicher begrenzt bleibt; der letzte Schritt bleibt immer rückgängig
- **Elemente kopieren und einfügen**: Strg+C kopiert das mit dem Auswahl-Werkzeug markierte Element (ohne Auswahl das ganze Bild), Strg+X schneidet aus, Strg+V fügt ein, Strg+D dupliziert. Eingefügte Elemente liegen leicht versetzt und sind gleich ausgewählt. Das funktioniert auch von einem Editor-Fenster ins andere. Rechtsklick öffnet ein Menü mit Kopieren, Ausschneiden, Duplizieren, Einfügen (an der Klickstelle), Nach vorn, Nach hinten und Löschen
- **Text direkt im Bild**: Mit dem Text-Werkzeug ins Bild klicken und tippen, kein Dialog. Enter macht eine neue Zeile, Strg+Enter oder ein Klick daneben übernimmt den Text, Esc verwirft ihn. Text jederzeit ändern: mit dem Text-Werkzeug auf den vorhandenen Text klicken, mit dem Auswahl-Werkzeug doppelklicken oder F2 drücken. Wird der ganze Text gelöscht, verschwindet das Element. Sprechblasen werden genauso direkt in der Blase getippt. Der Text wird beim Kopieren und Speichern auch dann übernommen, wenn das Feld noch offen ist
- **Schrift**: Größe (4 bis 300 pt) und Fett im Eigenschaften-Panel, für neue Texte und für den ausgewählten Text. Die Strichstärke ändert die Schriftgröße nicht mehr
- **Zoom** von 10 bis 800 %: Strg+Mausrad (zoomt auf die Mausposition), Strg+Plus/Minus, Strg+0 für 100 %, Strg+9 oder „Einpassen" passt das Bild an das Fenster an. Große Aufnahmen öffnen sich automatisch eingepasst. Der Zoom wirkt nur auf die Anzeige, nicht auf Kopie und Export
- **Schatten pro Element** über das Eigenschaften-Panel
- **Umschalt-Taste** beim Ziehen: Linien, Pfeile und der Stift zeichnen gerade Linien in 45°-Schritten, Rahmen-Werkzeuge und Zuschnitt werden quadratisch
- **Auswahl**: Elemente anklicken und verschieben, an den Anfassern in der Größe ändern, Text und Sprechblase per Doppelklick ändern, mit Entf löschen. Das Eigenschaften-Panel zeigt und ändert das ausgewählte Element
- **Schritte** werden nach dem Löschen automatisch neu nummeriert
- **Zuschneiden**: Bereich im Bild aufziehen, der Rest wird entfernt
- **Größe ändern**: Bild samt Elementen in Prozent skalieren; Strichstärke und Schriftgröße wachsen und schrumpfen mit
- **Rahmen** und **Schatten** um das fertige Bild (greifen beim Kopieren und Speichern)
- **Rückgängig** (Strg+Z) und **Wiederholen** (Strg+Y) für alle Änderungen, auch Zuschnitt und Größenänderung
- **Titel**: Ein Sternchen im Fenstertitel zeigt ungespeicherte Änderungen; nach Speichern oder Kopieren verschwindet es
- **Roter Knopf „Neue Aufnahme"** links oben im Editor: startet direkt die nächste Aufnahme mit den Einstellungen des Capture-Fensters. Daneben öffnet **„Bibliothek"** die Bibliothek
- **Kopieren** (blau, Strg+C) legt das fertige Bild in die Zwischenablage und bestätigt es sichtbar („✓ Kopiert" am Knopf und in der Statusleiste). **Kopieren & schließen** (Strg+Umschalt+C) kopiert und schließt das Fenster in einem Schritt
- **Speichern** als PNG oder JPEG (JPEG mit weißem Hintergrund statt Transparenz), **In Bibliothek speichern** (Strg+L) legt die bearbeitete Fassung ohne Dialog ab
- **Weiterbearbeitbare Aufnahmen**: Jede Aufnahme wird als Projektdatei `.snagitx` in der Bibliothek abgelegt. Sie enthält das Originalbild und alle Zeichnungen getrennt, deshalb sind Pfeile, Texte, Formen, Unschärfe und Nummern auch nach dem Schließen und Neustart noch einzeln änderbar, verschiebbar und löschbar. **In Bibliothek speichern** (Strg+L) schreibt in dieselbe Datei zurück, es entstehen keine Kopien. Die Bibliothek zeigt solche Einträge mit „bearbeitbar" und einer Vorschau samt Zeichnungen. Kopieren aus der Bibliothek liefert das fertige Bild mit allen Zeichnungen. Zuschneiden und „Größe ändern" werden mitgespeichert, das Originalbild davor nicht. Alte PNG-Dateien in der Bibliothek bleiben sichtbar und lassen sich wie bisher öffnen. „Speichern…" bietet das Projekt zusätzlich als Dateityp an, PNG und JPEG sind die fertigen Bilder zum Weitergeben. Wird ein Projekt über „Speichern…" direkt in den Bibliotheksordner geschrieben, schreibt Strg+L später in genau diese Datei; eine Kopie an anderer Stelle bleibt ein Export
- **Nachfrage beim Schließen**: Hat ein Bild Änderungen, die weder gespeichert noch kopiert wurden, fragt der Editor nach (Speichern, Nicht speichern, Abbrechen). Das gilt auch für „Beenden" im Tray-Menü. Kopieren zählt als erledigt, auch „Kopieren & schließen" fragt nicht. Abschaltbar in den Einstellungen. Ein Sternchen im Fenstertitel zeigt die ungespeicherten Änderungen an
- **Bibliothek** (Strg+Shift+L, Tray-Menü, Knopf im Capture-Fenster oder „Bibliothek" im Editor; das Fenster wird auch aus dem Hintergrund nach vorn geholt): Jede Aufnahme wird automatisch abgelegt und erscheint als Vorschaubild, neueste zuerst. Suche nach Name oder Datum (z. B. `21.11.2026` oder `2026-11-21`), Doppelklick oder „Im Editor öffnen" zum Weiterbearbeiten, Kopieren, „Im Explorer zeigen" und Löschen (mit Rückfrage, in den Papierkorb). Neue Dateien im Ordner erscheinen automatisch
- **Capture-Fenster** wie bei Snagit: Aufnahmeart (Bereich, Vollbild, Fenster) und Optionen wählen, dann der rote Knopf „Aufnahme" oder die Taste **Druck**. Optionen: Vorschau im Editor (aus = Aufnahme wird nur abgelegt), In Zwischenablage kopieren, Mauszeiger aufnehmen, Verzögerung (1 bis 60 Sekunden mit Countdown-Anzeige). Die Einstellungen bleiben beim nächsten Start erhalten. Ein erneutes Drücken der Aufnahmetaste bricht den Countdown ab. Ist ein Dialog des Programms offen (etwa die Einstellungen), startet keine Aufnahme; das gilt auch, wenn er erst während des Countdowns geöffnet wird. Während der Aufnahme werden alle SnagitTool-Fenster ausgeblendet (damit sie nicht im Bild landen) und danach wieder eingeblendet, das Capture-Fenster ist also nach jeder Aufnahme wieder da
- **Einstellungen** (Tray-Menü „Einstellungen…" oder Knopf im Capture-Fenster), Änderungen gelten sofort ohne Neustart:
  - **Tastenkombinationen** für Aufnahme, Bereich, Vollbild, Fenster und Bibliothek: ins Feld klicken und die Tasten drücken. Entf schaltet eine Taste ab, Esc bricht ab. Doppelt belegte oder unsichere Tasten (einzelne Buchstaben ohne Strg, Alt, Umschalt oder Windows-Taste) werden rot markiert und verhindern das Speichern. Auch beim Start werden unsichere Tasten aus der Registry verworfen
  - **Ordner** für Speicherordner und Bibliothek, mit Durchsuchen-Knopf
  - **Verhalten**: Aufnahmen automatisch ablegen, beim Schließen nach ungespeicherten Änderungen fragen, Capture-Fenster beim Start zeigen, **Mit Windows starten** (schaltet den Autostart-Eintrag an oder aus), Standard-Dateiformat PNG oder JPEG beim Speichern
  - **Standardwerte** setzt Tasten, Ordner und Verhalten auf die Werkseinstellungen zurück
- **Tray-Icon** im Infobereich: Linksklick öffnet das Capture-Fenster, das Kontextmenü bietet alle Aktionen

Standard-Speicherordner: `%USERPROFILE%\Pictures\SnagitTool`, die Bibliothek liegt darin im Unterordner `Bibliothek`. Das automatische Ablegen lässt sich in `snagit_tool/config.py` mit `AUTO_SAVE_CAPTURES = False` abschalten.

## Installation

Voraussetzung: Python 3.10 oder neuer (getestet mit 3.12) unter Windows.

```powershell
cd C:\Projekte\SnagitTool
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

## Starten

```powershell
python -m snagit_tool
```

Das Icon erscheint im Infobereich der Taskleiste. Mit Rechtsklick auf das Icon lässt sich das Programm beenden.

### Desktop-Symbol und Autostart

```powershell
.\install_shortcuts.ps1
```

Das Skript legt zwei Verknüpfungen an (mit `pythonw.exe`, also ohne Konsolenfenster):

- **Desktop** `SnagitTool.lnk`: startet das Programm mit Capture-Fenster.
- **Autostart** (Ordner `shell:startup`): startet das Programm beim Anmelden still im Infobereich (`--tray`).

Es läuft immer nur eine Instanz. Startet man das Programm ein zweites Mal, etwa über das Desktop-Symbol, wird nur das Capture-Fenster der laufenden Instanz nach vorn geholt.

Entfernen: `.\install_shortcuts.ps1 -Remove`. Nur den Autostart abschalten geht auch über Windows: Einstellungen > Apps > Autostart.

Von Hand ohne Konsolenfenster starten: `.\.venv\Scripts\pythonw.exe -m snagit_tool` (mit `--tray` ohne Capture-Fenster).

## Tests

```powershell
pip install -r requirements-dev.txt
pytest
```

## Projektstruktur

| Datei | Aufgabe |
| --- | --- |
| `snagit_tool/app.py` | Tray-Icon, Menü, Steuerung der Aufnahmen |
| `snagit_tool/hotkeys.py` | Globale Tastenkombinationen (pynput) |
| `snagit_tool/capture.py` | Momentaufnahme des virtuellen Desktops, Mauszeiger, Zuschneiden |
| `snagit_tool/capture_window.py` | Capture-Fenster, gespeicherte Optionen, Countdown |
| `snagit_tool/single_instance.py` | Nur eine Instanz: zweiter Start holt das laufende Fenster |
| `snagit_tool/settings.py` | Einstellungen: laden, speichern, prüfen, in `config` übernehmen |
| `snagit_tool/settings_window.py` | Einstellungsfenster mit Tastenaufnahme |
| `snagit_tool/keys.py` | Tastenkombinationen lesen, prüfen und deutsch anzeigen |
| `snagit_tool/autostart.py` | Autostart-Eintrag an- und ausschalten |
| `snagit_tool/icon.py` | Programm-Symbol in mehreren Größen (Quelle für `assets/snagittool.ico`) |
| `install_shortcuts.ps1` | Verknüpfungen für Desktop und Autostart anlegen oder entfernen |
| `snagit_tool/overlay.py` | Bereichsauswahl und Fensterauswahl |
| `snagit_tool/windows.py` | Fenster- und Monitorliste über die Windows-API |
| `snagit_tool/screens.py` | Monitore und Umrechnung physischer Fensterkoordinaten in logische |
| `snagit_tool/editor.py` | Bearbeitungsfenster und Annotationen |
| `snagit_tool/text_edit.py` | Eingabefeld, das direkt im Bild für Texte und Sprechblasen erscheint |
| `snagit_tool/model.py` | Daten einer Aufnahme: Werkzeuge, Bild, Zeichnungen, Effekte, Ausschnitte für Unschärfe und Lupe |
| `snagit_tool/project.py` | Projektformat `.snagitx`: speichern und laden, mit Fehlermeldungen |
| `snagit_tool/library.py` | Bibliothek-Logik: ablegen, auflisten, filtern, löschen, Vorschaubilder |
| `snagit_tool/library_window.py` | Bibliotheksfenster mit Vorschaubildern und Suche |
| `snagit_tool/config.py` | Hotkeys, Standardfarbe, Speicherordner |

## Hinweise

- Die Fensteraufnahme nutzt die sichtbaren Fenster zum Aufnahmezeitpunkt. Verdeckte Teile eines Fensters erscheinen so, wie sie auf dem Bildschirm zu sehen waren.
- Auf mehreren Monitoren mit unterschiedlicher Skalierung rechnet die Fensterauswahl mit der Skalierung des jeweiligen Monitors. Die Momentaufnahme selbst entsteht mit der höchsten Skalierung; ein Monitor mit niedrigerer Skalierung wird darin hochgerechnet und erscheint dadurch etwas weicher.
- Hotkeys, Ordner und Verhalten ändert man im Einstellungsfenster. Sie werden in der Windows-Registry unter `HKEY_CURRENT_USER\Software\SnagitTool\SnagitTool` gespeichert und überschreiben die Vorgaben aus `snagit_tool/config.py`, die weiterhin als Werkseinstellung gelten. Ungültige oder unsichere Tastenangaben werden übersprungen, das Programm startet trotzdem.
- Die Protokolldatei `snagit_tool.log` liegt immer im Standard-Speicherordner und zieht bei einer Änderung des Speicherordners nicht mit um.
- **Druck-Taste**: Unter Windows 11 öffnet sie von sich aus das Snipping Tool. Solange SnagitTool läuft, blockiert es die Taste für Windows und startet stattdessen die eigene Aufnahme, in den Windows-Einstellungen muss dafür nichts geändert werden. Das gilt für alle Einzeltasten, die man belegt (zum Beispiel F9). Mit Strg, Alt, Umschalt oder Windows-Taste bleibt die Taste bei Windows (Alt+Druck, Win+Druck). Läuft SnagitTool nicht, öffnet Druck wie gewohnt das Snipping Tool. Im Protokoll steht bei jedem Tastendruck „Taste gedrückt: …".
- Der aufgenommene Mauszeiger ist ein nachgezeichneter Standardzeiger an der Mausposition zum Aufnahmezeitpunkt, nicht die tatsächliche Form (Textcursor, Hand usw.).
- Was das Programm tut, steht in `%USERPROFILE%\Pictures\SnagitTool\snagit_tool.log` (Start, Aufnahmen, Abbrüche, Fehler). Bei Problemen hilft diese Datei weiter.
- Das Capture-Fenster beim Start lässt sich mit `SHOW_CAPTURE_WINDOW_ON_START = False` in `snagit_tool/config.py` abschalten.
