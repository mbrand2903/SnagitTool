from types import SimpleNamespace

import pytest

from snagit_tool import hotkeys
from snagit_tool.hotkeys import (
    WM_KEYDOWN,
    WM_KEYUP,
    WM_SYSKEYDOWN,
    HotkeyListener,
    standalone_keys,
)

VK_PRINT = 0x2C
VK_F9 = 0x78
VK_A = 0x41


class _Suppressed(Exception):
    """Steht für pynputs Ausnahme, die ein Ereignis für das ganze System blockiert."""


class _FakeListener:
    def __init__(self):
        self.suppressed = 0

    def suppress_event(self):
        self.suppressed += 1
        raise _Suppressed()

    def stop(self):
        pass


def _key(vk: int) -> SimpleNamespace:
    return SimpleNamespace(vkCode=vk, scanCode=0, flags=0)


@pytest.fixture
def listener(qapp, monkeypatch):
    """Ein Empfänger mit Druck und Strg+Umschalt+S, ohne echten Systemhaken."""
    monkeypatch.setattr(hotkeys, "modifier_held", lambda: False)
    result = HotkeyListener({"<print_screen>": "capture", "<ctrl>+<shift>+s": "region"})
    result._listener = _FakeListener()
    result.fired = []
    result.triggered.connect(result.fired.append)
    return result


def _press(listener, vk, message=WM_KEYDOWN) -> str:
    """Spielt ein Tastenereignis durch den Filter. Liefert 'passiert', 'blockiert' oder 'ignoriert'."""
    try:
        result = listener._event_filter(message, _key(vk))
    except _Suppressed:
        return "blockiert"
    return "passiert" if result else "ignoriert"


# --- Welche Tasten gelten als Einzeltasten ----------------------------------------------


def test_only_single_special_keys_are_handled_by_the_filter():
    found = standalone_keys(
        {
            "<print_screen>": "capture",
            "<f9>": "library",
            "<ctrl>+<shift>+s": "region",  # mit Zusatztasten: normaler Hotkey
            "<ctrl>+<print_screen>": "x",
        }
    )

    assert found == {VK_PRINT: "capture", VK_F9: "library"}


def test_no_standalone_keys_without_bindings():
    assert standalone_keys({}) == {}
    assert standalone_keys({"<alt>+<f4>": "x"}) == {}


# --- Verhalten des Filters --------------------------------------------------------------


def test_print_key_triggers_the_action_once_and_is_blocked_for_windows(listener):
    assert _press(listener, VK_PRINT) == "blockiert"

    assert listener.fired == ["capture"]
    assert listener._listener.suppressed == 1


def test_holding_the_key_does_not_trigger_again(listener):
    for _ in range(6):  # Dauerfeuer: viele Tastendrücke ohne Loslassen
        assert _press(listener, VK_PRINT) == "blockiert"

    assert listener.fired == ["capture"]


def test_release_is_blocked_too_and_allows_the_next_press_to_trigger(listener):
    _press(listener, VK_PRINT)
    assert _press(listener, VK_PRINT, WM_KEYUP) == "blockiert"  # auch das Loslassen sieht Windows nicht
    _press(listener, VK_PRINT)

    assert listener.fired == ["capture", "capture"]


def test_system_key_messages_count_as_a_press(listener):
    assert _press(listener, VK_PRINT, WM_SYSKEYDOWN) == "blockiert"

    assert listener.fired == ["capture"]


def test_ordinary_keys_pass_through_untouched(listener):
    assert _press(listener, VK_A) == "passiert"
    assert _press(listener, VK_A, WM_KEYUP) == "passiert"

    assert listener.fired == [] and listener._listener.suppressed == 0


def test_combinations_with_modifiers_are_left_to_windows(listener, monkeypatch):
    monkeypatch.setattr(hotkeys, "modifier_held", lambda: True)  # zum Beispiel Alt+Druck

    # Nicht blockiert, und pynput sieht die Taste: sonst ginge ein eigenes Strg+Druck nicht.
    assert _press(listener, VK_PRINT) == "passiert"
    monkeypatch.setattr(hotkeys, "modifier_held", lambda: False)  # Alt zuerst losgelassen
    assert _press(listener, VK_PRINT, WM_KEYUP) == "passiert"

    assert listener.fired == [] and listener._listener.suppressed == 0


def test_a_modifier_pressed_later_does_not_leave_the_key_stuck(listener, monkeypatch):
    _press(listener, VK_PRINT)  # ohne Zusatztaste: ausgelöst
    monkeypatch.setattr(hotkeys, "modifier_held", lambda: True)
    assert _press(listener, VK_PRINT) == "blockiert"  # Dauerfeuer: gehört weiter zum ersten Druck
    assert _press(listener, VK_PRINT, WM_KEYUP) == "blockiert"  # Windows sah auch das Drücken nicht
    monkeypatch.setattr(hotkeys, "modifier_held", lambda: False)
    assert listener.fired == ["capture"]

    _press(listener, VK_PRINT)  # der nächste Druck löst sofort wieder aus
    assert listener.fired == ["capture", "capture"]


def test_stopped_listener_lets_the_key_through_instead_of_crashing(listener):
    listener._listener = None

    assert _press(listener, VK_PRINT) == "ignoriert"


def test_filter_survives_unknown_events(listener):
    assert _press(listener, 0xFF) == "passiert"
    assert listener.fired == []


def test_modifier_check_works_on_this_machine():
    assert isinstance(hotkeys.modifier_held(), bool)


# --- Lebenszyklus --------------------------------------------------------------------------


def test_start_hands_the_filter_to_pynput(qapp, monkeypatch):
    seen = {}

    class FakeGlobal:
        def __init__(self, mapping, **kwargs):
            seen["mapping"], seen["kwargs"] = mapping, kwargs
            self.daemon = False

        def start(self):
            seen["started"] = True

        def stop(self):
            seen["stopped"] = True

    monkeypatch.setattr(hotkeys.keyboard, "GlobalHotKeys", FakeGlobal)
    listener = HotkeyListener({"<print_screen>": "capture", "<ctrl>+<print_screen>": "region"})

    listener.start()

    # Druck allein löst nur der Filter aus, sonst käme bei Strg+Druck beides.
    assert list(seen["mapping"]) == ["<ctrl>+<print_screen>"]

    assert seen["started"] and seen["kwargs"]["win32_event_filter"] == listener._event_filter


def test_set_bindings_updates_which_keys_are_taken_over(listener):
    listener.set_bindings({"<f9>": "library"})

    assert listener._standalone == {VK_F9: "library"}
    # Druck gehört nun wieder Windows, die Wiederholsperre ist zurückgesetzt
    listener._listener = _FakeListener()
    assert _press(listener, VK_PRINT) == "passiert"
    assert _press(listener, VK_F9) == "blockiert" and listener.fired == ["library"]


def test_stop_forgets_held_keys(listener):
    _press(listener, VK_PRINT)
    listener.stop()
    listener._listener = _FakeListener()

    assert _press(listener, VK_PRINT) == "blockiert"
    assert listener.fired == ["capture", "capture"]
