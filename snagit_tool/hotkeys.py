import ctypes
import sys
from functools import partial

from PySide6.QtCore import QObject, Signal
from pynput import keyboard

from .keys import is_valid_combo

# Windows-Nachrichten für Tastendruck und Loslassen
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
_DOWN_MESSAGES = (WM_KEYDOWN, WM_SYSKEYDOWN)
# Umschalt, Strg, Alt, linke und rechte Windows-Taste
MODIFIER_VKS = (0x10, 0x11, 0x12, 0x5B, 0x5C)


def valid_bindings(bindings: dict[str, str]) -> dict[str, str]:
    """Nur Tastenkombinationen, die pynput versteht und die sicher sind.

    Eine falsche Angabe in der Konfiguration oder der Registry soll nicht verhindern, dass das
    Programm startet. Ein einzelner Buchstabe wäre zwar lesbar, würde aber bei jedem Tippen
    eine Aufnahme auslösen und wird deshalb wie im Einstellungsfenster abgelehnt.
    """
    return {combo: action for combo, action in bindings.items() if is_valid_combo(combo)}


def standalone_keys(bindings: dict[str, str]) -> dict[int, str]:
    """Tastencode -> Aktion für Kombinationen aus nur einer Taste (zum Beispiel Druck).

    Solche Tasten haben unter Windows oft schon eine eigene Bedeutung: Druck öffnet das
    Snipping Tool. Sie werden deshalb nicht über pynputs Hotkeys behandelt, sondern vom
    Filter von `HotkeyListener`, der sie für Windows blockiert.
    """
    result = {}
    for combo, action in bindings.items():
        keys = keyboard.HotKey.parse(combo)
        # `parse` liefert KeyCodes; Sondertasten wie Druck oder F9 tragen einen Tastencode (vk),
        # Buchstaben nicht (sie sind ohnehin nie allein erlaubt).
        vk = getattr(keys[0], "vk", None) if len(keys) == 1 else None
        if vk:
            result[vk] = action
    return result


def modifier_held() -> bool:
    """Wird gerade Strg, Alt, Umschalt oder eine Windows-Taste gehalten?"""
    if sys.platform != "win32":
        return False
    get_state = ctypes.windll.user32.GetAsyncKeyState
    return any(get_state(vk) & 0x8000 for vk in MODIFIER_VKS)


class HotkeyListener(QObject):
    """Globale Tastenkombinationen. Das Signal wird aus dem pynput-Thread
    gesendet und landet automatisch im Qt-Hauptthread."""

    triggered = Signal(str)

    def __init__(self, bindings: dict[str, str]):
        super().__init__()
        self._bindings = valid_bindings(bindings)
        self._standalone = standalone_keys(self._bindings)
        self._held: set[int] = set()  # gerade gedrückte Einzeltasten, gegen Dauerfeuer
        self._listener: keyboard.GlobalHotKeys | None = None

    def start(self) -> None:
        # Einzeltasten löst der Filter aus. Bei pynput angemeldet, würde Druck auch bei Strg+Druck
        # auslösen, denn pynput achtet nicht auf zusätzlich gehaltene Tasten.
        mapping = {
            combo: partial(self.triggered.emit, action)
            for combo, action in self._bindings.items()
            if not standalone_keys({combo: action})
        }
        self._listener = keyboard.GlobalHotKeys(mapping, win32_event_filter=self._event_filter)
        self._listener.daemon = True
        self._listener.start()

    def stop(self) -> None:
        if self._listener is not None:
            self._listener.stop()
            self._listener = None
        self._held.clear()

    def set_bindings(self, bindings: dict[str, str]) -> None:
        """Übernimmt neue Tastenkombinationen sofort, ohne Neustart des Programms."""
        was_running = self._listener is not None
        self.stop()
        self._bindings = valid_bindings(bindings)
        self._standalone = standalone_keys(self._bindings)
        if was_running:
            self.start()

    def _event_filter(self, msg: int, data) -> bool:
        """Läuft für jeden Tastendruck im System, deshalb schnell und ohne Fehler.

        Einzeltasten wie Druck löst dieser Filter selbst aus und blockiert sie dann für
        Windows und alle anderen Programme. Ginge das über pynputs Rückruf, sähe dieser
        die blockierte Taste nicht mehr. Mit Strg, Alt, Umschalt oder Windows-Taste bleibt
        die Taste bei Windows (zum Beispiel Alt+Druck, Win+Druck) und geht auch an pynput,
        damit eigene Kombinationen wie Strg+Druck funktionieren.

        Das Loslassen gehört immer zum Drücken: Wurde das Drücken blockiert, dann auch das
        Loslassen, egal welche Zusatztasten inzwischen gehalten werden.
        """
        action = self._standalone.get(data.vkCode)
        if action is None:
            return True  # normale Taste: pynput behandelt sie wie bisher
        if msg in _DOWN_MESSAGES:
            if data.vkCode not in self._held:  # Dauerfeuer beim Halten löst nur einmal aus
                if modifier_held():
                    return True  # gehört nicht uns: weder auslösen noch blockieren
                self._held.add(data.vkCode)
                self.triggered.emit(action)
        elif data.vkCode in self._held:
            self._held.discard(data.vkCode)
        else:
            return True  # das Drücken haben wir durchgelassen, also auch das Loslassen
        if self._listener is not None:
            self._listener.suppress_event()  # Windows sieht diese Taste nicht mehr
        return False
