"""Tastenkombinationen: aus Tastendrücken lesen, prüfen, lesbar anzeigen.

Intern sind Kombinationen im Format von pynput gespeichert, zum Beispiel
`<ctrl>+<shift>+s` oder `<print_screen>`.
"""

from PySide6.QtCore import Qt
from pynput import keyboard

MODIFIERS = (
    ("ctrl", Qt.KeyboardModifier.ControlModifier),
    ("alt", Qt.KeyboardModifier.AltModifier),
    ("shift", Qt.KeyboardModifier.ShiftModifier),
    ("cmd", Qt.KeyboardModifier.MetaModifier),
)

SPECIAL_KEYS = {
    Qt.Key.Key_Print: "print_screen",
    Qt.Key.Key_Pause: "pause",
    Qt.Key.Key_ScrollLock: "scroll_lock",
    Qt.Key.Key_Space: "space",
    Qt.Key.Key_Tab: "tab",
    Qt.Key.Key_Return: "enter",
    Qt.Key.Key_Enter: "enter",
    Qt.Key.Key_Insert: "insert",
    Qt.Key.Key_Home: "home",
    Qt.Key.Key_End: "end",
    Qt.Key.Key_PageUp: "page_up",
    Qt.Key.Key_PageDown: "page_down",
    Qt.Key.Key_Left: "left",
    Qt.Key.Key_Right: "right",
    Qt.Key.Key_Up: "up",
    Qt.Key.Key_Down: "down",
}

# Diese Tasten lösen auch ohne Strg/Alt/Umschalt/Windows aus, ohne beim Tippen zu stören.
STANDALONE_KEYS = {"print_screen", "pause", "scroll_lock"} | {f"f{n}" for n in range(1, 25)}

KEY_LABELS = {
    "ctrl": "Strg",
    "shift": "Umschalt",
    "alt": "Alt",
    "cmd": "Windows",
    "print_screen": "Druck",
    "scroll_lock": "Rollen",
    "pause": "Pause",
    "esc": "Esc",
    "space": "Leertaste",
    "tab": "Tab",
    "enter": "Eingabe",
    "insert": "Einfg",
    "home": "Pos1",
    "end": "Ende",
    "page_up": "Bild auf",
    "page_down": "Bild ab",
    "left": "Links",
    "right": "Rechts",
    "up": "Hoch",
    "down": "Runter",
}

REJECTED_MESSAGE = (
    "Diese Taste braucht zusätzlich Strg, Alt, Umschalt oder die Windows-Taste, "
    "sonst würde sie beim Tippen auslösen."
)


def format_hotkey(combo: str) -> str:
    """'<ctrl>+<shift>+s' -> 'Strg+Umschalt+S'."""
    parts = []
    for part in combo.split("+"):
        name = part.strip("<>").lower()
        label = KEY_LABELS.get(name)
        if label is None:
            label = name.upper() if len(name) == 1 else name.capitalize()
        parts.append(label)
    return "+".join(parts)


def key_name(key: int, native_virtual_key: int = 0) -> str | None:
    """pynput-Name einer Taste, None bei reinen Zusatztasten und unbekannten Tasten."""
    # Windows liefert für Buchstaben und Ziffern den Tastencode (ohne Umschalt-Wirkung).
    if 0x30 <= native_virtual_key <= 0x39 or 0x41 <= native_virtual_key <= 0x5A:
        return chr(native_virtual_key).lower()
    if Qt.Key.Key_F1.value <= key <= Qt.Key.Key_F24.value:
        return f"f{key - Qt.Key.Key_F1.value + 1}"
    for qt_key, name in SPECIAL_KEYS.items():
        if key == qt_key.value:
            return name
    if 0x20 < key < 0x7F:  # sichtbare ASCII-Zeichen
        return chr(key).lower()
    return None


def build_combo(modifiers: Qt.KeyboardModifier, key: int, native_virtual_key: int = 0) -> str | None:
    name = key_name(key, native_virtual_key)
    if name is None:
        return None
    parts = [f"<{mod}>" for mod, flag in MODIFIERS if modifiers & flag]
    parts.append(name if len(name) == 1 else f"<{name}>")
    return "+".join(parts)


def is_valid_combo(combo: str) -> bool:
    """Versteht pynput die Kombination, und ist sie sicher (kein einzelner Buchstabe)?"""
    if not combo:
        return False
    try:
        keys = keyboard.HotKey.parse(combo)
    except ValueError:
        return False
    parts = [p.strip("<>").lower() for p in combo.split("+")]
    has_modifier = any(p in {"ctrl", "alt", "shift", "cmd"} for p in parts)
    return has_modifier or (len(keys) == 1 and parts[0] in STANDALONE_KEYS)
