import time

import pytest
from PySide6.QtCore import QEvent, QObject, QPoint, QSettings, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from snagit_tool import app as app_module
from snagit_tool import config
from snagit_tool.app import SnagitTool
from snagit_tool.capture import draw_cursor
from snagit_tool.capture_window import (
    CaptureOptions,
    CaptureWindow,
    CountdownWidget,
    capture_hotkey_label,
    format_hotkey,
    load_options,
    save_options,
)
from snagit_tool.editor import Capture
from snagit_tool.hotkeys import valid_bindings


def _settings(tmp_path, name="s.ini") -> QSettings:
    return QSettings(str(tmp_path / name), QSettings.Format.IniFormat)


def _image(width=80, height=40, color="white") -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    return image


# --- Optionen ---------------------------------------------------------------


def test_options_roundtrip_through_settings(tmp_path):
    options = CaptureOptions("window", False, True, True, True, 12)

    save_options(_settings(tmp_path), options)

    assert load_options(_settings(tmp_path)) == options


def test_options_defaults_and_invalid_values(tmp_path):
    assert load_options(_settings(tmp_path, "leer.ini")) == CaptureOptions()

    settings = _settings(tmp_path, "kaputt.ini")
    settings.setValue("mode", "video")
    settings.setValue("delay_seconds", 9999)
    assert load_options(settings).mode == "region"
    assert load_options(settings).delay_seconds == 60
    settings.setValue("delay_seconds", -3)
    assert load_options(settings).delay_seconds == 1


def test_effective_delay_is_zero_when_disabled():
    assert CaptureOptions(delay_enabled=False, delay_seconds=5).effective_delay == 0
    assert CaptureOptions(delay_enabled=True, delay_seconds=5).effective_delay == 5


def test_format_hotkey():
    assert format_hotkey("<print_screen>") == "Druck"
    assert format_hotkey("<ctrl>+<shift>+s") == "Strg+Umschalt+S"
    assert format_hotkey("<f9>") == "F9"
    assert capture_hotkey_label() == "Druck"


def test_valid_bindings_skips_unknown_keys():
    result = valid_bindings({"<ctrl>+<shift>+s": "region", "<gibtsnicht>+x": "kaputt"})
    assert result == {"<ctrl>+<shift>+s": "region"}


# --- Fenster ----------------------------------------------------------------


def test_window_shows_saved_options_and_saves_changes(qapp, tmp_path):
    save_options(_settings(tmp_path), CaptureOptions("fullscreen", True, True, False, False, 7))
    window = CaptureWindow(_settings(tmp_path))

    assert window.options() == CaptureOptions("fullscreen", True, True, False, False, 7)

    window._cursor.setChecked(True)
    window._delay.setChecked(True)
    window._mode_buttons["window"].setChecked(True)

    expected = CaptureOptions("window", True, True, True, True, 7)
    assert window.options() == expected
    assert load_options(_settings(tmp_path)) == expected


def test_window_modes_are_exclusive_and_delay_spin_follows_checkbox(qapp, tmp_path):
    window = CaptureWindow(_settings(tmp_path))
    window._mode_buttons["fullscreen"].setChecked(True)
    assert [m for m, b in window._mode_buttons.items() if b.isChecked()] == ["fullscreen"]

    assert not window._delay_seconds.isEnabled()
    window._delay.setChecked(True)
    assert window._delay_seconds.isEnabled()


def test_window_buttons_emit_signals(qapp, tmp_path):
    window = CaptureWindow(_settings(tmp_path))
    seen = []
    window.capture_requested.connect(lambda: seen.append("capture"))
    window.library_requested.connect(lambda: seen.append("library"))

    window._capture_button.click()
    window._library_button.click()

    assert seen == ["capture", "library"]
    assert "Druck" in window._hint.text()


# --- Mauszeiger -------------------------------------------------------------


def test_draw_cursor_marks_tip_position_and_respects_scale_and_origin(qapp):
    image = _image(200, 100)

    # Spitze logisch bei (60, 30), Ursprung (10, 10), Skalierung 2 -> Pixel (100, 40).
    draw_cursor(image, QPoint(60, 30), QPoint(10, 10), 2.0)

    outline = [image.pixelColor(100, 40 + dy) for dy in range(0, 8)]
    assert any(c.red() < 60 and c.green() < 60 for c in outline)  # schwarzer Rand
    assert image.pixelColor(100 + 3, 40 + 14) == QColor("white")  # weiße Füllung
    assert image.pixelColor(10, 10) == QColor("white")  # weit weg bleibt unberührt


def test_draw_cursor_outside_image_does_not_crash(qapp):
    image = _image(50, 50)
    draw_cursor(image, QPoint(500, 500), QPoint(0, 0), 1.0)
    draw_cursor(image, QPoint(-20, -20), QPoint(0, 0), 1.0)
    assert image.pixelColor(25, 25) == QColor("white")


# --- Countdown --------------------------------------------------------------


def test_countdown_counts_down_and_signals_once(qapp):
    countdown = CountdownWidget(3)
    finished = []
    countdown.finished.connect(lambda: finished.append(True))
    assert countdown.text() == "Aufnahme in 3 s"

    countdown._tick()
    assert countdown.text() == "Aufnahme in 2 s" and finished == []
    countdown._tick()
    assert countdown.text() == "Aufnahme in 1 s" and finished == []
    countdown._tick()
    assert finished == [True]
    assert not countdown.isVisible()


# --- Ablauf in der App ------------------------------------------------------


class _NoHotkeys(QObject):
    triggered = Signal(str)

    def __init__(self, _bindings):
        super().__init__()

    def start(self):
        pass

    def stop(self):
        pass


class _FakeEditor(QWidget):
    opened: list = []
    paths: list = []
    capture_requested = Signal()
    library_requested = Signal()

    def __init__(self, capture, project=None, project_path=None):
        super().__init__()
        self.project_path = project_path
        _FakeEditor.opened.append(capture)
        _FakeEditor.paths.append(project_path)


class _FrontCalls:
    calls: list = []

    @staticmethod
    def record(hwnd):
        _FrontCalls.calls.append(hwnd)
        return True


@pytest.fixture
def tool(qapp, tmp_path, monkeypatch):
    _FakeEditor.opened = []
    _FakeEditor.paths = []
    monkeypatch.setattr(app_module, "HotkeyListener", _NoHotkeys)
    monkeypatch.setattr(app_module, "EditorWindow", _FakeEditor)
    monkeypatch.setattr(app_module, "HIDE_DELAY_MS", 0)
    # Die Tests sollen keine echten Windows-Fenster in den Vordergrund holen.
    _FrontCalls.calls = []
    monkeypatch.setattr(app_module, "bring_to_front", _FrontCalls.record)
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    monkeypatch.setattr(config, "SHOW_CAPTURE_WINDOW_ON_START", False)
    monkeypatch.setattr(config, "AUTO_SAVE_CAPTURES", True)
    instance = SnagitTool(qapp, _settings(tmp_path, "app.ini"))
    yield instance
    instance._capture_window.close()


def _saved(tmp_path):
    """Die automatisch abgelegten Aufnahmen. Sie liegen als bearbeitbare Projekte vor."""
    return sorted((tmp_path / "lib").glob("*.snagitx"))


def test_finish_with_preview_stores_and_opens_editor(tool, tmp_path):
    tool._options = CaptureOptions(preview_in_editor=True)
    tool._busy = True

    tool._finish(Capture(_image(), 1.0))

    assert len(_saved(tmp_path)) == 1
    assert len(_FakeEditor.opened) == 1
    assert not tool._busy


def test_finish_without_preview_skips_editor_and_copies_to_clipboard(tool, tmp_path):
    QGuiApplication.clipboard().clear()
    tool._options = CaptureOptions(preview_in_editor=False, copy_to_clipboard=True)

    tool._finish(Capture(_image(80, 40, "red"), 1.0))

    assert _FakeEditor.opened == []
    assert len(_saved(tmp_path)) == 1
    copied = QGuiApplication.clipboard().image()
    assert copied.size() == _image().size() and copied.pixelColor(5, 5) == QColor("red")


def test_finish_falls_back_to_editor_when_nothing_else_keeps_the_capture(
    tool, tmp_path, monkeypatch
):
    monkeypatch.setattr(config, "AUTO_SAVE_CAPTURES", False)
    tool._options = CaptureOptions(preview_in_editor=False, copy_to_clipboard=False)

    tool._finish(Capture(_image(), 1.0))

    assert len(_FakeEditor.opened) == 1
    assert _saved(tmp_path) == []


def test_all_own_windows_are_hidden_during_capture_and_come_back_after(tool):
    old_editor = _FakeEditor(Capture(_image(), 1.0))
    tool._editors.add(old_editor)
    old_editor.show()
    tool._capture_window.show()
    tool._show_library()
    library = tool._library

    tool._begin("region")
    assert not old_editor.isVisible()
    assert not tool._capture_window.isVisible()
    assert not library.isVisible()

    tool._options = CaptureOptions(preview_in_editor=True)
    tool._finish(Capture(_image(), 1.0))  # öffnet zusätzlich einen neuen Editor

    assert tool._capture_window.isVisible()  # der rote Knopf ist wieder da
    assert old_editor.isVisible() and library.isVisible()
    assert len(_FakeEditor.opened) == 2  # alter Editor plus neue Aufnahme
    library.close()
    old_editor.close()


def test_windows_that_were_not_visible_stay_hidden(tool):
    tool._capture_window.hide()  # per Tray ausgeblendet
    tool._begin("region")
    tool._options = CaptureOptions(preview_in_editor=False)

    tool._finish(Capture(_image(), 1.0))

    assert not tool._capture_window.isVisible()


def test_red_button_in_editor_starts_a_new_capture(tool, monkeypatch):
    started = []
    monkeypatch.setattr(tool, "_begin", started.append)
    tool._capture_window.set_options(CaptureOptions(mode="window"))

    tool._open_editor(Capture(_image(), 1.0))
    editor = next(iter(tool._editors))
    editor.capture_requested.emit()

    assert started == ["window"]


def test_run_capture_uses_mode_from_window_and_ignores_second_start(tool, monkeypatch):
    tool._capture_window.set_options(CaptureOptions(mode="fullscreen"))
    seen = []
    monkeypatch.setattr(tool, "_capture", seen.append)

    tool.run("capture")
    tool.run("region")  # läuft schon eine Aufnahme -> ignoriert
    QTest.qWait(30)

    assert seen == ["fullscreen"]
    assert tool._busy


def test_run_with_delay_waits_for_countdown(tool, monkeypatch):
    tool._capture_window.set_options(CaptureOptions(mode="region", delay_enabled=True, delay_seconds=2))
    seen = []
    monkeypatch.setattr(tool, "_capture", seen.append)

    tool.run("capture")
    QTest.qWait(30)
    assert seen == [] and tool._countdown is not None

    tool._countdown._tick()
    tool._countdown._tick()
    QTest.qWait(30)

    assert seen == ["region"]
    assert tool._countdown is None


def test_cancelled_region_frees_the_tool_and_restores_window(tool):
    tool._capture_window.show()
    tool._busy = True
    tool._hide_windows()
    assert not tool._capture_window.isVisible()

    tool._on_region_cancelled()

    assert not tool._busy
    assert tool._capture_window.isVisible()


def test_fullscreen_capture_runs_end_to_end(tool, tmp_path):
    tool._capture_window.set_options(CaptureOptions(mode="fullscreen", include_cursor=True))
    tool.run("capture")
    QTest.qWait(80)

    assert len(_saved(tmp_path)) == 1
    assert len(_FakeEditor.opened) == 1
    assert not tool._busy


def test_second_start_is_ignored_but_a_stale_session_is_reset(tool, monkeypatch):
    seen = []
    monkeypatch.setattr(tool, "_capture", seen.append)
    tool._busy = True
    tool._busy_since = time.monotonic()

    tool.run("region")
    QTest.qWait(30)
    assert seen == []

    tool._busy_since = time.monotonic() - app_module.STALE_SESSION_SECONDS - 1
    tool.run("region")
    QTest.qWait(30)
    assert seen == ["region"]


def test_session_with_visible_overlay_is_never_stale(tool):
    tool._busy = True
    tool._busy_since = time.monotonic() - 10_000
    assert tool._session_is_stale()

    tool._overlay = object()
    assert not tool._session_is_stale()


def test_error_while_capturing_frees_the_tool_and_restores_the_window(tool, monkeypatch):
    def boom():
        raise RuntimeError("Bildschirm nicht lesbar")

    monkeypatch.setattr(tool, "_capture_region", boom)
    tool._capture_window.show()

    tool.run("region")
    QTest.qWait(30)

    assert not tool._busy
    assert tool._capture_window.isVisible()


def test_error_while_finishing_still_ends_session_and_keeps_the_capture(tool, monkeypatch):
    def boom(_capture):
        raise OSError("Platte voll")

    monkeypatch.setattr(tool, "_store_capture", boom)
    tool._busy = True
    tool._options = CaptureOptions(preview_in_editor=False)

    tool._finish(Capture(_image(), 1.0))

    assert not tool._busy
    assert len(_FakeEditor.opened) == 1  # Aufnahme landet im Editor statt verloren zu gehen


def test_library_opens_from_hotkey_tray_capture_window_and_editor(tool):
    # Hotkey (Strg+Umschalt+L) läuft über run("library")
    tool.run("library")
    library = tool._library
    assert library is not None and library.isVisible()
    library.hide()

    # Knopf im Capture-Fenster
    tool._capture_window._library_button.click()
    assert library.isVisible()
    library.hide()

    # Knopf „Bibliothek" im Editor
    tool._open_editor(Capture(_image(), 1.0))
    editor = next(iter(tool._editors))
    editor.library_requested.emit()
    assert library.isVisible()
    library.close()


def test_present_brings_the_window_to_front_and_survives_failures(tool, monkeypatch):
    window = QWidget()

    tool._present(window)
    assert window.isVisible()
    assert _FrontCalls.calls == [int(window.winId())]

    def boom(_hwnd):
        raise OSError("kein Zugriff")

    monkeypatch.setattr(app_module, "bring_to_front", boom)
    window.hide()
    tool._present(window)  # darf nicht abstürzen
    assert window.isVisible()
    window.close()


def test_minimized_library_is_restored_when_opened_again(tool):
    tool.run("library")
    library = tool._library
    library.showMinimized()
    assert library.isMinimized()

    tool.run("library")

    assert library.isVisible() and not library.isMinimized()
    library.close()


def test_library_error_is_reported_instead_of_crashing(tool, monkeypatch):
    def boom(_folder):
        raise RuntimeError("Ordner nicht lesbar")

    monkeypatch.setattr(app_module, "LibraryWindow", boom)

    tool.run("library")  # keine Ausnahme

    assert tool._library is None


# --- Projekte in der Bibliothek --------------------------------------------------------------


def _project_file(folder, text="Notiz"):
    from snagit_tool.library import save_new_project
    from snagit_tool.model import Annotation, Tool
    from snagit_tool.project import Project
    from PySide6.QtCore import QPoint

    note = Annotation(Tool.TEXT, QColor("red"), 4, QPoint(5, 20), QPoint(5, 20), text, font_size=14)
    return save_new_project(Project(Capture(_image(80, 40), 1.0), [note]), folder)


def test_a_new_capture_is_stored_as_an_editable_project_and_the_editor_knows_the_file(tool, tmp_path):
    tool._options = CaptureOptions(preview_in_editor=True)

    tool._finish(Capture(_image(), 1.0))

    [stored] = _saved(tmp_path)
    assert _FakeEditor.paths == [stored]  # der Editor schreibt später in dieselbe Datei zurück


def test_capture_without_auto_save_has_no_file_yet(tool, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "AUTO_SAVE_CAPTURES", False)
    tool._options = CaptureOptions(preview_in_editor=True)

    tool._finish(Capture(_image(), 1.0))

    assert _FakeEditor.paths == [None] and _saved(tmp_path) == []


def test_opening_a_project_from_the_library_restores_its_drawings(tool, tmp_path):
    stored = _project_file(tmp_path / "lib")

    tool._open_from_library(str(stored))

    assert _FakeEditor.paths == [stored]
    editor = next(iter(tool._editors))
    assert editor.project_path == stored


def test_the_same_project_is_not_opened_twice(tool, tmp_path):
    stored = _project_file(tmp_path / "lib")
    tool._open_from_library(str(stored))
    tool._open_from_library(str(stored))

    assert len(_FakeEditor.paths) == 1 and len(tool._editors) == 1


def test_broken_project_shows_a_message_instead_of_an_editor(tool, tmp_path, monkeypatch):
    warnings = []
    monkeypatch.setattr(
        app_module.QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a[2]))
    )
    broken = tmp_path / "lib" / "kaputt.snagitx"
    broken.parent.mkdir(parents=True)
    broken.write_bytes(b"kein zip")

    tool._open_from_library(str(broken))

    assert _FakeEditor.paths == [] and "kaputt.snagitx" in warnings[0]


def test_opening_a_plain_image_from_the_library_has_no_project_file(tool, tmp_path):
    image_path = tmp_path / "lib" / "alt.png"
    image_path.parent.mkdir(parents=True)
    _image(60, 30).save(str(image_path))

    tool._open_from_library(str(image_path))

    assert _FakeEditor.paths == [None]  # speichern legt ein neues Projekt an


class _StubbornEditor(QWidget):
    """Ein Editor, der sich nicht schließen lässt, wie bei „Abbrechen" auf die Nachfrage."""

    project_path = None
    capture_requested = Signal()
    library_requested = Signal()

    def closeEvent(self, event):
        event.ignore()


def test_quit_is_blocked_while_an_editor_refuses_to_close(tool, monkeypatch):
    quit_calls = []
    monkeypatch.setattr(tool._app, "quit", lambda: quit_calls.append(True))
    stubborn = _StubbornEditor()
    stubborn.show()
    tool._editors.add(stubborn)

    assert tool.request_quit() is False
    assert quit_calls == [] and stubborn.isVisible()

    tool._editors.discard(stubborn)
    stubborn.hide()


def test_quit_proceeds_when_all_editors_close(tool, monkeypatch):
    quit_calls = []
    monkeypatch.setattr(tool._app, "quit", lambda: quit_calls.append(True))
    editor = _FakeEditor(Capture(_image(), 1.0))
    editor.show()
    tool._editors.add(editor)

    assert tool.request_quit() is True
    assert quit_calls == [True] and not editor.isVisible()


def test_tray_menu_quit_goes_through_the_unsaved_changes_check(tool, monkeypatch):
    quit_calls = []
    monkeypatch.setattr(tool._app, "quit", lambda: quit_calls.append(True))
    entry = next(a for a in tool._menu.actions() if a.text() == "Beenden")
    stubborn = _StubbornEditor()
    stubborn.show()
    tool._editors.add(stubborn)

    entry.trigger()  # der echte Menüeintrag
    assert quit_calls == []  # der Editor hat „Abbrechen" gesagt

    tool._editors.discard(stubborn)
    stubborn.hide()
    entry.trigger()
    assert quit_calls == [True]


# --- Offene Dialoge und Countdown abbrechen ---------------------------------------------------


def test_capture_is_refused_while_a_modal_dialog_is_open(tool, qapp):
    from PySide6.QtWidgets import QDialog

    dialog = QDialog()
    dialog.setWindowTitle("Einstellungen")
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.show()
    qapp.processEvents()
    try:
        tool.run("capture")

        assert not tool._busy and tool._overlay is None  # der Dialog sperrt den Auswahlrahmen
        assert dialog.isVisible()  # und er wird nicht ausgeblendet oder geschlossen
    finally:
        dialog.close()
    qapp.processEvents()

    tool.run("capture")
    assert tool._busy  # ohne Dialog geht es wieder
    tool._end_session()


def test_pressing_the_capture_key_again_cancels_the_countdown(tool, monkeypatch):
    tool._capture_window.set_options(
        CaptureOptions(mode="region", delay_enabled=True, delay_seconds=5)
    )
    seen = []
    monkeypatch.setattr(tool, "_capture", seen.append)
    tool._capture_window.show()

    tool.run("capture")
    QTest.qWait(30)
    assert tool._countdown is not None and not tool._capture_window.isVisible()

    tool.run("capture")  # noch einmal: Abbruch statt „läuft schon"

    assert tool._countdown is None and not tool._busy
    assert tool._capture_window.isVisible()  # die Fenster kommen zurück
    QTest.qWait(60)
    assert seen == []  # es wurde nie aufgenommen


def test_cancelled_countdown_never_fires_its_finished_signal(qapp):
    countdown = CountdownWidget(1)  # würde nach einer Sekunde fertig
    fired = []
    countdown.finished.connect(lambda: fired.append(True))
    countdown.start()
    assert countdown._timer.isActive()

    countdown.cancel()
    QTest.qWait(1300)  # echte Zeit abwarten: der Timer hätte längst ausgelöst

    assert fired == [] and not countdown.isVisible() and not countdown._timer.isActive()


def test_capture_is_aborted_if_a_dialog_opens_during_the_countdown(tool, qapp, monkeypatch):
    from PySide6.QtWidgets import QDialog

    tool._capture_window.set_options(
        CaptureOptions(mode="region", delay_enabled=True, delay_seconds=5)
    )
    seen = []
    monkeypatch.setattr(tool, "_capture", seen.append)
    tool.run("capture")
    QTest.qWait(20)
    assert tool._countdown is not None

    dialog = QDialog()
    dialog.setWindowTitle("Einstellungen")
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.show()
    qapp.processEvents()
    try:
        tool._after_countdown("region")

        assert tool._countdown is None and not tool._busy
        assert seen == []  # es wurde nicht aufgenommen
        assert dialog.isVisible()  # der Dialog bleibt offen
    finally:
        dialog.close()
    qapp.processEvents()


def test_windows_opened_during_the_countdown_are_hidden_again(tool, qapp, monkeypatch):
    tool._capture_window.set_options(
        CaptureOptions(mode="region", delay_enabled=True, delay_seconds=5)
    )
    tool.show_capture_window()
    tool.run("capture")
    QTest.qWait(20)
    assert not tool._capture_window.isVisible()

    tool._capture_window.show()  # über das Tray-Menü während des Countdowns geöffnet
    qapp.processEvents()
    seen = []
    monkeypatch.setattr(tool, "_capture", seen.append)

    tool._after_countdown("region")
    assert not tool._capture_window.isVisible()
    assert tool._capture_window in tool._hidden_windows
    QTest.qWait(20)
    assert seen == ["region"]

    tool._end_session()
    assert tool._capture_window.isVisible()


def test_closed_editor_is_removed_from_the_app_registry(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "HotkeyListener", _NoHotkeys)
    monkeypatch.setattr(app_module, "bring_to_front", _FrontCalls.record)
    monkeypatch.setattr(config, "SHOW_CAPTURE_WINDOW_ON_START", False)
    tool = SnagitTool(qapp, _settings(tmp_path, "registry.ini"))
    try:
        tool._open_editor(Capture(_image(), 1.0))
        editor = next(iter(tool._editors))
        editor.show()
        qapp.processEvents()

        editor.close()
        QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
        qapp.processEvents()

        assert not tool._editors  # destroyed hat den Eintrag entfernt
    finally:
        tool._capture_window.close()
