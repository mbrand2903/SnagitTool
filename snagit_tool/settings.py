"""Einstellungen, die das Einstellungsfenster ändert und die zwischen Starts erhalten bleiben."""

from dataclasses import dataclass, replace
from pathlib import Path

from PySide6.QtCore import QSettings

from . import config
from .keys import format_hotkey, is_valid_combo

# Aktion -> Beschriftung im Einstellungsfenster
ACTIONS = (
    ("capture", "Aufnahme (wie im Capture-Fenster eingestellt)"),
    ("region", "Bereich aufnehmen"),
    ("fullscreen", "Vollbild aufnehmen"),
    ("window", "Fenster aufnehmen"),
    ("library", "Bibliothek öffnen"),
)
ACTION_LABELS = dict(ACTIONS)
FORMATS = ("png", "jpg")
GROUP = "general/"


@dataclass(frozen=True)
class AppSettings:
    hotkeys: dict  # Aktion -> Kombination im pynput-Format, "" = abgeschaltet
    save_dir: Path
    library_dir: Path
    auto_save: bool
    show_on_start: bool
    default_format: str
    ask_to_save: bool = True  # beim Schließen des Editors nach ungespeicherten Änderungen fragen

    @property
    def bindings(self) -> dict[str, str]:
        """Kombination -> Aktion, so wie `HotkeyListener` sie braucht."""
        return {combo: action for action, combo in self.hotkeys.items() if combo}


def current_settings() -> AppSettings:
    """Die gerade gültigen Werte aus `config`."""
    hotkeys = {action: "" for action, _label in ACTIONS}
    for combo, action in config.HOTKEYS.items():
        if action in hotkeys and not hotkeys[action]:
            hotkeys[action] = combo
    return AppSettings(
        hotkeys=hotkeys,
        save_dir=Path(config.SAVE_DIR),
        library_dir=Path(config.LIBRARY_DIR),
        auto_save=config.AUTO_SAVE_CAPTURES,
        show_on_start=config.SHOW_CAPTURE_WINDOW_ON_START,
        default_format=config.DEFAULT_FORMAT,
        ask_to_save=config.ASK_TO_SAVE,
    )


# Werkseinstellungen für „Standardwerte", einmal beim Import festgehalten.
FACTORY = current_settings()


def load_settings(store: QSettings) -> AppSettings:
    """Gespeicherte Werte, für nicht gespeicherte gilt der aktuelle Stand aus `config`."""
    base = current_settings()
    hotkeys = dict(base.hotkeys)
    for action, _label in ACTIONS:
        key = f"{GROUP}hotkey_{action}"
        if store.contains(key):
            hotkeys[action] = store.value(key, "", type=str)

    def folder(name: str, fallback: Path) -> Path:
        text = store.value(GROUP + name, "", type=str)
        return Path(text) if text else fallback

    fmt = store.value(GROUP + "default_format", base.default_format, type=str)
    return AppSettings(
        hotkeys=hotkeys,
        save_dir=folder("save_dir", base.save_dir),
        library_dir=folder("library_dir", base.library_dir),
        auto_save=store.value(GROUP + "auto_save", base.auto_save, type=bool),
        show_on_start=store.value(GROUP + "show_on_start", base.show_on_start, type=bool),
        default_format=fmt if fmt in FORMATS else base.default_format,
        ask_to_save=store.value(GROUP + "ask_to_save", base.ask_to_save, type=bool),
    )


def save_settings(store: QSettings, settings: AppSettings) -> None:
    for action, combo in settings.hotkeys.items():
        store.setValue(f"{GROUP}hotkey_{action}", combo)
    store.setValue(GROUP + "save_dir", str(settings.save_dir))
    store.setValue(GROUP + "library_dir", str(settings.library_dir))
    store.setValue(GROUP + "auto_save", settings.auto_save)
    store.setValue(GROUP + "show_on_start", settings.show_on_start)
    store.setValue(GROUP + "default_format", settings.default_format)
    store.setValue(GROUP + "ask_to_save", settings.ask_to_save)
    store.sync()


def apply_settings(settings: AppSettings) -> None:
    """Überträgt die Werte in `config`, das der Rest des Programms liest."""
    config.HOTKEYS = settings.bindings
    config.SAVE_DIR = settings.save_dir
    config.LIBRARY_DIR = settings.library_dir
    config.AUTO_SAVE_CAPTURES = settings.auto_save
    config.SHOW_CAPTURE_WINDOW_ON_START = settings.show_on_start
    config.DEFAULT_FORMAT = settings.default_format
    config.ASK_TO_SAVE = settings.ask_to_save


def with_hotkey(settings: AppSettings, action: str, combo: str) -> AppSettings:
    return replace(settings, hotkeys={**settings.hotkeys, action: combo})


def validate(settings: AppSettings) -> list[str]:
    """Verständliche Probleme, die das Speichern verhindern. Leer = alles in Ordnung."""
    problems = []
    seen: dict[str, str] = {}
    for action, label in ACTIONS:
        combo = settings.hotkeys.get(action, "")
        if not combo:
            continue
        if not is_valid_combo(combo):
            problems.append(f"„{label}“: ungültige Taste {format_hotkey(combo)}.")
        elif combo in seen:
            problems.append(
                f"{format_hotkey(combo)} ist doppelt belegt: „{seen[combo]}“ und „{label}“."
            )
        else:
            seen[combo] = label
    for name, folder in (("Speicherordner", settings.save_dir), ("Bibliotheksordner", settings.library_dir)):
        if str(folder).strip() in ("", "."):
            problems.append(f"{name} fehlt.")
        elif folder.exists() and not folder.is_dir():
            problems.append(f"{name} ist eine Datei, kein Ordner: {folder}")
    return problems
