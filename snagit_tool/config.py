from pathlib import Path

SAVE_DIR = Path.home() / "Pictures" / "SnagitTool"

# Jede Aufnahme wird automatisch hier abgelegt und erscheint in der Bibliothek.
LIBRARY_DIR = SAVE_DIR / "Bibliothek"
AUTO_SAVE_CAPTURES = True

# Capture-Fenster beim Programmstart anzeigen (sonst nur über das Tray-Icon).
SHOW_CAPTURE_WINDOW_ON_START = True

# "capture" nimmt mit den Einstellungen des Capture-Fensters auf, "region",
# "fullscreen" und "window" wählen den Modus fest. Einzeltasten wie Druck oder F9
# blockiert SnagitTool für Windows, solange es läuft (sonst öffnet Druck unter
# Windows 11 das Snipping Tool). Mit Strg, Alt, Umschalt oder Windows-Taste
# bleibt die Taste bei Windows.
HOTKEYS = {
    "<print_screen>": "capture",
    "<ctrl>+<shift>+s": "region",
    "<ctrl>+<shift>+f": "fullscreen",
    "<ctrl>+<shift>+w": "window",
    "<ctrl>+<shift>+l": "library",
}

# Beim Schließen des Editors nachfragen, wenn Änderungen weder gespeichert noch kopiert sind.
ASK_TO_SAVE = True

# Vorgeschlagenes Dateiformat beim Speichern: "png" oder "jpg".
DEFAULT_FORMAT = "png"

DEFAULT_COLOR = "#e53935"
DEFAULT_STROKE = 4
