import subprocess
from dataclasses import replace
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QSettings, Qt, Signal
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QDialog, QDialogButtonBox

from snagit_tool import app as app_module
from snagit_tool import autostart, config
from snagit_tool import settings as settings_module
from snagit_tool.keys import build_combo, format_hotkey, is_valid_combo, key_name
from snagit_tool.settings import (
    ACTIONS,
    FACTORY,
    AppSettings,
    apply_settings,
    current_settings,
    load_settings,
    save_settings,
    validate,
    with_hotkey,
)
from snagit_tool.settings_window import HotkeyEdit, SettingsDialog

CTRL = Qt.KeyboardModifier.ControlModifier
SHIFT = Qt.KeyboardModifier.ShiftModifier
ALT = Qt.KeyboardModifier.AltModifier
NONE = Qt.KeyboardModifier.NoModifier


def _store(tmp_path, name="s.ini") -> QSettings:
    return QSettings(str(tmp_path / name), QSettings.Format.IniFormat)


def _sample(tmp_path) -> AppSettings:
    return AppSettings(
        hotkeys={
            "capture": "<print_screen>",
            "region": "<ctrl>+<shift>+s",
            "fullscreen": "<ctrl>+<shift>+f",
            "window": "<ctrl>+<shift>+w",
            "library": "<ctrl>+<shift>+l",
        },
        save_dir=tmp_path / "bilder",
        library_dir=tmp_path / "bilder" / "bibliothek",
        auto_save=True,
        show_on_start=True,
        default_format="png",
    )


@pytest.fixture
def restore_config(monkeypatch):
    """Sorgt dafür, dass `apply_settings` in Tests die echte Konfiguration nicht verändert."""
    for name in (
        "HOTKEYS",
        "SAVE_DIR",
        "LIBRARY_DIR",
        "AUTO_SAVE_CAPTURES",
        "SHOW_CAPTURE_WINDOW_ON_START",
        "DEFAULT_FORMAT",
    ):
        monkeypatch.setattr(config, name, getattr(config, name))


# --- Tasten -----------------------------------------------------------------------


def test_build_combo_orders_modifiers_and_names_keys():
    assert build_combo(CTRL | SHIFT, Qt.Key.Key_S.value) == "<ctrl>+<shift>+s"
    assert build_combo(ALT, Qt.Key.Key_F9.value) == "<alt>+<f9>"
    assert build_combo(NONE, Qt.Key.Key_Print.value) == "<print_screen>"
    assert build_combo(CTRL | ALT | SHIFT, Qt.Key.Key_Left.value) == "<ctrl>+<alt>+<shift>+<left>"
    assert build_combo(Qt.KeyboardModifier.MetaModifier, Qt.Key.Key_S.value) == "<cmd>+s"


def test_modifier_only_press_gives_no_combo():
    assert build_combo(CTRL, Qt.Key.Key_Control.value) is None
    assert build_combo(SHIFT, Qt.Key.Key_Shift.value) is None


def test_windows_virtual_key_wins_over_shifted_character():
    # Umschalt+1 meldet Qt als "!", der Tastencode 0x31 bleibt die "1".
    assert key_name(Qt.Key.Key_Exclam.value, 0x31) == "1"
    assert build_combo(SHIFT | CTRL, Qt.Key.Key_Exclam.value, 0x31) == "<ctrl>+<shift>+1"


@pytest.mark.parametrize(
    ("combo", "valid"),
    [
        ("<print_screen>", True),
        ("<f9>", True),
        ("<ctrl>+a", True),
        ("<ctrl>+<shift>+s", True),
        ("<shift>+<space>", True),
        ("a", False),  # würde beim Tippen auslösen
        ("<space>", False),
        ("<enter>", False),
        ("<ctrl>+<gibtsnicht>", False),
        ("", False),
    ],
)
def test_is_valid_combo(combo, valid):
    assert is_valid_combo(combo) is valid


def test_format_hotkey_uses_german_names():
    assert format_hotkey("<cmd>+<shift>+s") == "Windows+Umschalt+S"
    assert format_hotkey("<ctrl>+<page_up>") == "Strg+Bild auf"
    assert format_hotkey("<print_screen>") == "Druck"


# --- Modell ---------------------------------------------------------------------


def test_bindings_invert_the_hotkey_table_and_skip_disabled_actions(tmp_path):
    settings = with_hotkey(_sample(tmp_path), "window", "")

    assert settings.bindings == {
        "<print_screen>": "capture",
        "<ctrl>+<shift>+s": "region",
        "<ctrl>+<shift>+f": "fullscreen",
        "<ctrl>+<shift>+l": "library",
    }


def test_settings_survive_a_save_and_load_roundtrip(tmp_path):
    original = replace(
        _sample(tmp_path), auto_save=False, show_on_start=False, default_format="jpg"
    )
    original = with_hotkey(original, "capture", "<f9>")
    original = with_hotkey(original, "window", "")  # abgeschaltet bleibt abgeschaltet

    save_settings(_store(tmp_path), original)

    assert load_settings(_store(tmp_path)) == original


def test_missing_values_fall_back_to_the_current_config(tmp_path, restore_config):
    config.LIBRARY_DIR = tmp_path / "meine-bibliothek"
    config.DEFAULT_FORMAT = "jpg"

    loaded = load_settings(_store(tmp_path, "leer.ini"))

    assert loaded == current_settings()
    assert loaded.library_dir == tmp_path / "meine-bibliothek"
    assert loaded.default_format == "jpg"


def test_unknown_format_in_store_is_ignored(tmp_path):
    store = _store(tmp_path)
    store.setValue("general/default_format", "bmp")
    assert load_settings(store).default_format in ("png", "jpg")


def test_apply_settings_updates_the_config_the_program_reads(tmp_path, restore_config):
    settings = with_hotkey(_sample(tmp_path), "capture", "<f9>")

    apply_settings(replace(settings, auto_save=False, default_format="jpg"))

    assert config.HOTKEYS["<f9>"] == "capture"
    assert "<print_screen>" not in config.HOTKEYS
    assert config.SAVE_DIR == tmp_path / "bilder"
    assert config.LIBRARY_DIR == tmp_path / "bilder" / "bibliothek"
    assert config.AUTO_SAVE_CAPTURES is False
    assert config.DEFAULT_FORMAT == "jpg"


def test_factory_settings_cover_every_action():
    assert set(FACTORY.hotkeys) == {action for action, _label in ACTIONS}
    assert FACTORY.hotkeys["capture"] == "<print_screen>"


def test_validate_reports_duplicates_invalid_keys_and_bad_folders(tmp_path):
    good = _sample(tmp_path)
    assert validate(good) == []

    duplicate = with_hotkey(good, "window", "<ctrl>+<shift>+s")
    [problem] = validate(duplicate)
    assert "doppelt belegt" in problem and "Strg+Umschalt+S" in problem

    invalid = with_hotkey(good, "window", "a")
    assert "ungültige Taste" in validate(invalid)[0]

    assert any("Speicherordner fehlt" in p for p in validate(replace(good, save_dir=Path(""))))

    a_file = tmp_path / "datei.txt"
    a_file.write_text("x")
    assert any("Datei, kein Ordner" in p for p in validate(replace(good, library_dir=a_file)))

    assert validate(with_hotkey(with_hotkey(good, "window", ""), "fullscreen", "")) == []


# --- Tastenfeld --------------------------------------------------------------------


def test_hotkey_edit_records_the_pressed_combination(qapp):
    edit = HotkeyEdit("<ctrl>+<shift>+s")
    seen = []
    edit.changed.connect(seen.append)
    assert edit.text() == "Strg+Umschalt+S"

    QTest.keyClick(edit, Qt.Key.Key_K, CTRL | ALT)

    assert edit.combo() == "<ctrl>+<alt>+k" and edit.text() == "Strg+Alt+K"
    assert seen == ["<ctrl>+<alt>+k"]


def test_hotkey_edit_accepts_print_key_alone(qapp):
    edit = HotkeyEdit()
    QTest.keyClick(edit, Qt.Key.Key_Print)
    assert edit.combo() == "<print_screen>" and edit.text() == "Druck"


def test_hotkey_edit_rejects_a_plain_letter_and_keeps_the_old_value(qapp):
    edit = HotkeyEdit("<ctrl>+<shift>+s")
    reasons = []
    edit.rejected.connect(reasons.append)

    QTest.keyClick(edit, Qt.Key.Key_A)

    assert edit.combo() == "<ctrl>+<shift>+s"
    assert len(reasons) == 1 and "Strg" in reasons[0]
    assert "e53935" in edit.styleSheet()  # rot markiert


def test_hotkey_edit_clears_with_delete_and_ignores_escape(qapp):
    edit = HotkeyEdit("<f9>")

    QTest.keyClick(edit, Qt.Key.Key_Escape)
    assert edit.combo() == "<f9>"

    QTest.keyClick(edit, Qt.Key.Key_Delete)
    assert edit.combo() == "" and edit.text() == ""


def test_hotkey_edit_waits_for_the_main_key_after_modifiers(qapp):
    edit = HotkeyEdit("<f9>")
    QTest.keyClick(edit, Qt.Key.Key_Control, CTRL)
    assert edit.combo() == "<f9>"


# --- Dialog --------------------------------------------------------------------


def _save_button(dialog):
    return dialog._buttons.button(QDialogButtonBox.StandardButton.Save)


def test_dialog_shows_the_given_settings_and_returns_them_unchanged(qapp, tmp_path):
    current = replace(_sample(tmp_path), default_format="jpg", auto_save=False)

    dialog = SettingsDialog(current, autostart=True)

    assert dialog.settings() == current
    assert dialog.autostart_enabled() is True
    assert _save_button(dialog).isEnabled()
    assert dialog._hotkey_edits["capture"].text() == "Druck"


def test_dialog_blocks_saving_while_two_actions_share_a_key(qapp, tmp_path):
    dialog = SettingsDialog(_sample(tmp_path), autostart=False)

    dialog._hotkey_edits["window"].set_combo("<ctrl>+<shift>+s")
    dialog._refresh()

    assert not _save_button(dialog).isEnabled()
    assert "doppelt belegt" in dialog._message.text()
    dialog.accept()
    assert dialog.result() != QDialog.DialogCode.Accepted  # bleibt offen

    dialog._hotkey_edits["window"].set_combo("<ctrl>+<shift>+w")
    dialog._refresh()
    assert _save_button(dialog).isEnabled() and not dialog._message.isVisibleTo(dialog)
    dialog.accept()
    assert dialog.result() == QDialog.DialogCode.Accepted


def test_dialog_validates_when_keys_are_pressed(qapp, tmp_path):
    dialog = SettingsDialog(_sample(tmp_path), autostart=False)

    QTest.keyClick(dialog._hotkey_edits["window"], Qt.Key.Key_S, CTRL | SHIFT)

    assert not _save_button(dialog).isEnabled()  # kollidiert mit "Bereich aufnehmen"


def test_dialog_rejects_an_empty_folder(qapp, tmp_path):
    dialog = SettingsDialog(_sample(tmp_path), autostart=False)

    dialog._save_dir._edit.setText("   ")

    assert not _save_button(dialog).isEnabled()
    assert "Speicherordner fehlt" in dialog._message.text()


def test_dialog_defaults_button_restores_factory_values_but_not_autostart(qapp, tmp_path):
    changed = replace(_sample(tmp_path), auto_save=not FACTORY.auto_save, default_format="jpg")
    changed = with_hotkey(changed, "capture", "<f9>")
    dialog = SettingsDialog(changed, autostart=True)

    dialog.reset_to_defaults()

    restored = dialog.settings()
    assert restored.hotkeys == FACTORY.hotkeys
    assert restored.auto_save == FACTORY.auto_save
    assert restored.default_format == FACTORY.default_format
    assert restored.save_dir == FACTORY.save_dir
    assert dialog.autostart_enabled() is True


def test_dialog_changes_flow_into_settings(qapp, tmp_path):
    dialog = SettingsDialog(_sample(tmp_path), autostart=False)

    QTest.keyClick(dialog._hotkey_edits["capture"], Qt.Key.Key_F9)
    dialog._library_dir.set_path(tmp_path / "andere")
    dialog._auto_save.setChecked(False)
    dialog._format.setCurrentIndex(1)
    dialog._autostart.setChecked(True)

    result = dialog.settings()
    assert result.hotkeys["capture"] == "<f9>"
    assert result.library_dir == tmp_path / "andere"
    assert result.auto_save is False and result.default_format == "jpg"
    assert dialog.autostart_enabled() is True


# --- Autostart ---------------------------------------------------------------------


@pytest.fixture
def fake_startup(monkeypatch, tmp_path):
    shortcut = tmp_path / "SnagitTool.lnk"
    monkeypatch.setattr(autostart, "startup_shortcut", lambda: shortcut)
    commands = []

    def fake_run(command, **_kwargs):
        commands.append(command)
        if "-Remove" in command:
            shortcut.unlink(missing_ok=True)
        else:
            shortcut.write_text("lnk")
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(autostart.subprocess, "run", fake_run)
    return shortcut, commands


def test_autostart_enable_and_disable_call_the_script_with_the_right_options(fake_startup):
    shortcut, commands = fake_startup
    assert not autostart.is_enabled()

    assert autostart.set_enabled(True) is None
    assert autostart.is_enabled()
    assert commands[-1][-2:] == ["-Only", "Startup"] and "-Remove" not in commands[-1]
    assert "-ExecutionPolicy" in commands[-1] and commands[-1][0] == "powershell.exe"

    assert autostart.set_enabled(False) is None
    assert not shortcut.exists()
    assert commands[-1][-1] == "-Remove"


def test_autostart_reports_script_failures(monkeypatch, fake_startup):
    def failing(command, **_kwargs):
        return subprocess.CompletedProcess(command, 1, "", "Zugriff verweigert")

    monkeypatch.setattr(autostart.subprocess, "run", failing)
    assert "Zugriff verweigert" in autostart.set_enabled(True)


def test_autostart_reports_when_nothing_changed(monkeypatch, fake_startup):
    monkeypatch.setattr(
        autostart.subprocess, "run", lambda command, **_k: subprocess.CompletedProcess(command, 0, "", "")
    )
    assert "nicht geändert" in autostart.set_enabled(True)


def test_autostart_reports_missing_script_and_start_errors(monkeypatch, fake_startup):
    def boom(*_a, **_k):
        raise OSError("powershell fehlt")

    monkeypatch.setattr(autostart.subprocess, "run", boom)
    assert "powershell fehlt" in autostart.set_enabled(True)

    monkeypatch.setattr(autostart, "SCRIPT", Path("gibt-es-nicht.ps1"))
    assert "nicht gefunden" in autostart.set_enabled(True)


def test_install_script_supports_the_only_option():
    script = (autostart.SCRIPT).read_text(encoding="utf-8")
    assert '"All", "Desktop", "Startup"' in script and "$Only" in script


# --- Übernahme in der App --------------------------------------------------------


class _Hotkeys(QObject):
    triggered = Signal(str)
    created_with: list = []
    history: list = []

    def __init__(self, bindings):
        super().__init__()
        _Hotkeys.created_with.append(dict(bindings))

    def start(self):
        pass

    def stop(self):
        pass

    def set_bindings(self, bindings):
        _Hotkeys.history.append(dict(bindings))


@pytest.fixture
def tool(qapp, tmp_path, monkeypatch, restore_config):
    _Hotkeys.created_with, _Hotkeys.history = [], []
    monkeypatch.setattr(app_module, "HotkeyListener", _Hotkeys)
    monkeypatch.setattr(app_module, "bring_to_front", lambda _hwnd: True)
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    monkeypatch.setattr(config, "SAVE_DIR", tmp_path)
    monkeypatch.setattr(config, "SHOW_CAPTURE_WINDOW_ON_START", False)
    state = {"enabled": False, "calls": []}

    def set_enabled(value):
        state["calls"].append(value)
        state["enabled"] = value
        return None

    monkeypatch.setattr(autostart, "is_enabled", lambda: state["enabled"])
    monkeypatch.setattr(autostart, "set_enabled", set_enabled)
    instance = app_module.SnagitTool(qapp, _store(tmp_path, "app.ini"))
    instance.autostart_state = state
    yield instance
    instance._capture_window.close()


def test_apply_new_settings_saves_applies_and_restarts_the_hotkeys(tool, tmp_path):
    new = with_hotkey(tool._app_settings, "capture", "<f9>")
    new = replace(new, auto_save=False, default_format="jpg")

    assert tool.apply_new_settings(new, autostart_wanted=False) is True

    assert load_settings(tool._store) == new  # dauerhaft gespeichert
    assert config.AUTO_SAVE_CAPTURES is False and config.DEFAULT_FORMAT == "jpg"
    assert _Hotkeys.history[-1]["<f9>"] == "capture"
    assert "<print_screen>" not in _Hotkeys.history[-1]
    assert "F9" in tool._capture_window._hint.text()  # Hinweis unter dem roten Knopf


def test_changing_the_library_folder_closes_the_open_library(tool, tmp_path):
    tool.run("library")
    library = tool._library
    assert library.isVisible()

    new = replace(tool._app_settings, library_dir=tmp_path / "neue-bibliothek")
    assert tool.apply_new_settings(new, autostart_wanted=False)

    assert tool._library is None and not library.isVisible()
    assert (tmp_path / "neue-bibliothek").is_dir()  # Ordner wurde angelegt
    tool.run("library")
    assert tool._library._folder == tmp_path / "neue-bibliothek"
    tool._library.close()


def test_unchanged_library_folder_keeps_the_window(tool):
    tool.run("library")
    library = tool._library

    tool.apply_new_settings(replace(tool._app_settings, auto_save=False), autostart_wanted=False)

    assert tool._library is library and library.isVisible()
    library.close()


def test_invalid_settings_are_not_applied_or_saved(tool):
    before = dict(config.HOTKEYS)
    broken = with_hotkey(tool._app_settings, "window", tool._app_settings.hotkeys["region"])

    assert tool.apply_new_settings(broken, autostart_wanted=False) is False

    assert config.HOTKEYS == before
    assert _Hotkeys.history == []
    assert not tool._store.contains("general/hotkey_window")


def test_unusable_folder_is_reported_without_saving(tool, tmp_path):
    blocker = tmp_path / "blocker"
    blocker.write_text("x")
    new = replace(tool._app_settings, library_dir=blocker / "unter")  # unter einer Datei

    assert tool.apply_new_settings(new, autostart_wanted=False) is False

    assert not tool._store.contains("general/library_dir")


def test_autostart_is_switched_only_when_the_choice_changed(tool):
    new = tool._app_settings

    tool.apply_new_settings(new, autostart_wanted=False)
    assert tool.autostart_state["calls"] == []

    tool.apply_new_settings(new, autostart_wanted=True)
    assert tool.autostart_state["calls"] == [True]

    tool.apply_new_settings(new, autostart_wanted=True)
    assert tool.autostart_state["calls"] == [True]


def test_autostart_failure_does_not_lose_the_other_settings(tool, monkeypatch):
    monkeypatch.setattr(autostart, "set_enabled", lambda _v: "Zugriff verweigert")
    new = with_hotkey(tool._app_settings, "capture", "<f9>")

    assert tool.apply_new_settings(new, autostart_wanted=True) is True

    assert config.HOTKEYS.get("<f9>") == "capture"


def test_saved_settings_are_active_right_after_the_next_start(qapp, tmp_path, monkeypatch, restore_config):
    monkeypatch.setattr(app_module, "HotkeyListener", _Hotkeys)
    monkeypatch.setattr(config, "SHOW_CAPTURE_WINDOW_ON_START", False)
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    _Hotkeys.created_with = []
    store = _store(tmp_path, "persist.ini")
    saved = with_hotkey(current_settings(), "capture", "<f9>")
    save_settings(store, replace(saved, library_dir=tmp_path / "gespeichert"))

    started = app_module.SnagitTool(qapp, _store(tmp_path, "persist.ini"))

    assert _Hotkeys.created_with[-1].get("<f9>") == "capture"
    assert config.LIBRARY_DIR == tmp_path / "gespeichert"
    started._capture_window.close()


def test_open_settings_applies_the_dialog_result_and_guards_against_reentry(tool, monkeypatch):
    new = with_hotkey(tool._app_settings, "capture", "<f9>")
    opened = []

    class _Dialog:
        def __init__(self, current, autostart_on):
            opened.append((current, autostart_on))

        def show(self):
            pass

        def raise_(self):
            pass

        def activateWindow(self):
            pass

        def isMinimized(self):
            return False

        def winId(self):
            return 0

        def exec(self):
            tool.open_settings()  # zweiter Aufruf während das Fenster offen ist
            return QDialog.DialogCode.Accepted

        def settings(self):
            return new

        def autostart_enabled(self):
            return True

    monkeypatch.setattr(app_module, "SettingsDialog", _Dialog)

    tool.open_settings()

    assert len(opened) == 1  # das zweite open_settings() wurde ignoriert
    assert config.HOTKEYS.get("<f9>") == "capture"
    assert tool.autostart_state["calls"] == [True]
    assert tool._settings_open is False


def test_cancelled_settings_dialog_changes_nothing(tool, monkeypatch):
    class _Dialog:
        def __init__(self, *_a):
            pass

        def show(self):
            pass

        def raise_(self):
            pass

        def activateWindow(self):
            pass

        def isMinimized(self):
            return False

        def winId(self):
            return 0

        def exec(self):
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(app_module, "SettingsDialog", _Dialog)
    before = dict(config.HOTKEYS)

    tool.open_settings()

    assert config.HOTKEYS == before and _Hotkeys.history == []


def test_capture_window_settings_button_and_tray_menu_open_the_dialog(tool, monkeypatch):
    opened = []

    class _Dialog:
        def __init__(self, current, autostart_on):
            opened.append(current)

        def show(self):
            pass

        def raise_(self):
            pass

        def activateWindow(self):
            pass

        def isMinimized(self):
            return False

        def winId(self):
            return 0

        def exec(self):
            return QDialog.DialogCode.Rejected

    monkeypatch.setattr(app_module, "SettingsDialog", _Dialog)

    tool._capture_window._settings_button.click()
    assert len(opened) == 1  # der Knopf im Capture-Fenster ist angeschlossen

    entry = next(a for a in tool._menu.actions() if a.text() == "Einstellungen…")
    entry.trigger()
    assert len(opened) == 2  # ebenso der Eintrag im Tray-Menü


def test_hotkey_listener_set_bindings_filters_invalid_and_restarts(monkeypatch):
    from snagit_tool import hotkeys

    started = []

    class _FakeGlobal:
        def __init__(self, mapping, **_kwargs):
            self.mapping = mapping
            self.daemon = False

        def start(self):
            started.append(self.mapping)

        def stop(self):
            pass

    monkeypatch.setattr(hotkeys.keyboard, "GlobalHotKeys", _FakeGlobal)
    listener = hotkeys.HotkeyListener({"<ctrl>+<shift>+s": "region"})

    listener.set_bindings({"<f9>": "capture"})  # läuft noch nicht -> kein Start
    assert started == []

    listener.start()
    listener.set_bindings({"<ctrl>+<f10>": "library", "<kaputt>": "x"})

    assert list(started[-1]) == ["<ctrl>+<f10>"]


# --- Nachfrage beim Schließen als Einstellung ------------------------------------------------


def test_ask_to_save_defaults_to_on_and_survives_save_and_load(tmp_path):
    assert FACTORY.ask_to_save is True
    off = replace(_sample(tmp_path), ask_to_save=False)

    save_settings(_store(tmp_path), off)

    assert load_settings(_store(tmp_path)).ask_to_save is False


def test_ask_to_save_is_applied_to_the_config(tmp_path, restore_config, monkeypatch):
    monkeypatch.setattr(config, "ASK_TO_SAVE", True)

    apply_settings(replace(_sample(tmp_path), ask_to_save=False))

    assert config.ASK_TO_SAVE is False


def test_dialog_has_the_ask_to_save_checkbox_and_defaults_button_resets_it(qapp, tmp_path):
    dialog = SettingsDialog(replace(_sample(tmp_path), ask_to_save=False), autostart=False)
    assert dialog._ask_to_save.isChecked() is False and dialog.settings().ask_to_save is False

    dialog._ask_to_save.setChecked(True)
    assert dialog.settings().ask_to_save is True

    dialog._ask_to_save.setChecked(False)
    dialog.reset_to_defaults()
    assert dialog.settings().ask_to_save is FACTORY.ask_to_save


# --- Globale Taste im Protokoll und im Einstellungsfenster ---------------------------------


def test_hotkey_press_is_logged_and_runs_the_action(tool, caplog):
    import logging

    with caplog.at_level(logging.INFO, logger="snagit_tool"):
        tool._hotkeys.triggered.emit("library")  # so kommt ein Tastendruck aus dem Hook an

    assert tool._library is not None and tool._library.isVisible()
    assert "Taste gedrückt: library" in caplog.text
    tool._library.close()


def test_settings_dialog_explains_that_single_keys_belong_to_snagittool(qapp, tmp_path):
    dialog = SettingsDialog(_sample(tmp_path), autostart=False)
    text = " ".join(label.text() for label in dialog.findChildren(type(dialog._message)))

    assert "Druck" in text and "Snipping Tool" in text and "Alt+Druck" in text
