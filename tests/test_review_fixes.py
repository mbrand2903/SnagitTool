"""Regressionstests zu den Befunden aus der Durchsicht des Projekts."""

import ctypes
import logging
import os
import sys
import time
from ctypes import wintypes
from datetime import datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

import pytest
import shiboken6
from PySide6.QtCore import QEvent, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from snagit_tool import app as app_module
from snagit_tool import config
from snagit_tool import editor as editor_module
from snagit_tool import library_window as library_window_module
from snagit_tool import model as model_module
from snagit_tool import project as project_module
from snagit_tool import windows
from snagit_tool.editor import Canvas, EditorWindow, scale_annotation
from snagit_tool.hotkeys import HotkeyListener, valid_bindings
from snagit_tool.library import save_new_project
from snagit_tool.library_window import LibraryWindow
from snagit_tool.model import MAX_PATCH_PIXELS, Annotation, Capture, Tool, make_magnify_patch
from snagit_tool.project import (
    MAX_ANNOTATIONS,
    MAX_COORD,
    MAX_POINTS,
    Project,
    ProjectError,
    annotation_from_dict,
    annotation_to_dict,
    image_from_png,
    image_to_png,
    load_project,
    save_project,
)
from snagit_tool.screens import ScreenLayout, layouts, rect_to_logical, window_rect_logical
from snagit_tool.settings import AppSettings
from snagit_tool.settings_window import SettingsDialog
from snagit_tool.windows import WindowInfo, list_monitors


def _image(width=200, height=100, color="white") -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    return image


def _ann(tool, start=(10, 10), end=(80, 60), stroke=4, **kwargs) -> Annotation:
    return Annotation(tool, QColor("#e53935"), stroke, QPoint(*start), QPoint(*end), **kwargs)


def _flush_deletes(qapp):
    QApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    qapp.processEvents()


# ===== 1. Bibliothek: Rechtsklick wirkt auf den Eintrag unter der Maus ===========================


@pytest.fixture
def library_with_three(qapp, tmp_path):
    folder = tmp_path / "lib"
    paths = [
        save_new_project(Project(Capture(_image(50 + i, 40), 1.0)), folder, now=datetime(2026, 5, 1 + i))
        for i in range(3)
    ]
    window = LibraryWindow(folder)
    window.show()
    qapp.processEvents()
    yield window, folder
    window.close()


def _center_of(window, row) -> QPoint:
    return window._list.visualItemRect(window._list.item(row)).center()


def test_right_click_selects_the_item_under_the_mouse(library_with_three):
    window, _ = library_with_three
    window._list.item(0).setSelected(True)  # A ist ausgewählt ...

    menu = window.build_context_menu(_center_of(window, 2))  # ... Rechtsklick auf C

    assert menu is not None
    assert window.selected_paths() == [window.visible_paths()[2]]


def test_delete_from_the_menu_deletes_the_clicked_item_not_the_old_selection(
    library_with_three, monkeypatch
):
    window, folder = library_with_three
    paths = window.visible_paths()
    window._list.item(0).setSelected(True)
    monkeypatch.setattr(
        library_window_module.QMessageBox,
        "question",
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Yes),
    )

    window.build_context_menu(_center_of(window, 2))
    window._delete_action.trigger()

    assert not paths[2].exists()  # der Eintrag unter der Maus ist weg
    assert paths[0].exists() and paths[1].exists()  # die alte Auswahl bleibt unberührt


def test_right_click_inside_a_multi_selection_keeps_it(library_with_three):
    window, _ = library_with_three
    for row in (0, 1):
        window._list.item(row).setSelected(True)

    window.build_context_menu(_center_of(window, 1))

    assert set(window.selected_paths()) == {window.visible_paths()[0], window.visible_paths()[1]}


def test_right_click_on_empty_space_opens_no_menu(library_with_three):
    window, _ = library_with_three
    window._list.item(0).setSelected(True)

    assert window.build_context_menu(QPoint(window._list.viewport().width() - 5, 400)) is None
    assert len(window.selected_paths()) == 1  # nichts verändert


def test_menu_actions_follow_the_new_selection(library_with_three):
    window, _ = library_with_three
    window._list.item(0).setSelected(True)
    window._list.item(1).setSelected(True)
    assert not window._open_action.isEnabled()  # zwei markiert

    window.build_context_menu(_center_of(window, 2))

    assert window._open_action.isEnabled() and window._copy_action.isEnabled()


# ===== 2. Speicher ============================================================================


def test_closed_editor_is_really_freed_and_leaves_the_registry(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    destroyed = []
    window.destroyed.connect(lambda *_: destroyed.append(True))
    window.show()

    window.close()
    _flush_deletes(qapp)

    assert destroyed == [True]
    assert not shiboken6.isValid(window)


def test_cancelled_close_keeps_the_window_alive(qapp, monkeypatch):
    monkeypatch.setattr(config, "ASK_TO_SAVE", True)
    monkeypatch.setattr(
        editor_module.QMessageBox,
        "question",
        staticmethod(lambda *a, **k: QMessageBox.StandardButton.Cancel),
    )
    window = EditorWindow(Capture(_image(), 1.0))
    window.show()
    window._canvas._add(_ann(Tool.RECTANGLE))

    assert window.close() is False
    _flush_deletes(qapp)

    assert shiboken6.isValid(window) and window.isVisible()
    window._mark_clean()
    window.close()
    _flush_deletes(qapp)


def _stroke(canvas, y):
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(10, y))
    QTest.mouseMove(canvas, QPoint(190, y))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(190, y))


def test_erase_history_stays_within_the_memory_budget(qapp, monkeypatch):
    image = _image(400, 300)
    size = image.sizeInBytes()
    monkeypatch.setattr(editor_module, "HISTORY_IMAGE_BUDGET", 4 * size)
    canvas = Canvas(Capture(image, 1.0))
    canvas.set_tool(Tool.ERASER)

    for i in range(12):
        _stroke(canvas, 10 + i * 20)

    assert canvas._history_bytes() <= 4 * size  # statt 13 Bildern nur noch höchstens 4
    assert 0 < len(canvas._undo) < 12


def test_recent_erase_strokes_can_still_be_undone_after_trimming(qapp, monkeypatch):
    image = _image(400, 300)
    monkeypatch.setattr(editor_module, "HISTORY_IMAGE_BUDGET", 3 * image.sizeInBytes())
    canvas = Canvas(Capture(image, 1.0))
    canvas.set_tool(Tool.ERASER)
    for i in range(8):
        _stroke(canvas, 10 + i * 30)
    assert canvas.capture.image.pixelColor(100, 10 + 7 * 30).alpha() == 0

    canvas.undo()

    assert canvas.capture.image.pixelColor(100, 10 + 7 * 30).alpha() == 255  # letzter Strich zurück
    assert canvas.capture.image.pixelColor(100, 10 + 6 * 30).alpha() == 0  # der davor bleibt


def test_annotation_only_history_shares_one_image_and_is_not_trimmed(qapp, monkeypatch):
    image = _image(400, 300)
    monkeypatch.setattr(editor_module, "HISTORY_IMAGE_BUDGET", 2 * image.sizeInBytes())
    canvas = Canvas(Capture(image, 1.0))

    for i in range(40):  # viele Zeichnungen, aber nur ein einziges Bild
        canvas._add(_ann(Tool.LINE, (i, 0), (i, 50)))

    assert len(canvas._undo) == 40
    assert canvas._history_bytes() == image.sizeInBytes()


def test_trimming_works_with_the_default_budget_on_big_screenshots(qapp):
    big = _image(3840, 2160)  # ≈ 33 MB
    canvas = Canvas(Capture(big, 1.0))
    canvas.set_tool(Tool.ERASER)

    for i in range(14):
        _stroke(canvas, 100 + i * 50)

    assert canvas._history_bytes() <= editor_module.HISTORY_IMAGE_BUDGET


# ===== 4. Unsichere Tasten ===========================================================================


@pytest.mark.parametrize("combo", ["a", "x", "<space>", "<enter>", "1", ""])
def test_unsafe_hotkeys_from_the_registry_are_rejected(combo):
    assert valid_bindings({combo: "capture"}) == {}


def test_safe_hotkeys_are_kept():
    bindings = {"<ctrl>+a": "region", "<f9>": "library", "<print_screen>": "capture"}
    assert valid_bindings(bindings) == bindings


def test_listener_ignores_an_unsafe_binding(qapp):
    listener = HotkeyListener({"a": "capture", "<f9>": "library"})

    assert listener._bindings == {"<f9>": "library"}
    assert listener._standalone == {0x78: "library"}


# ===== 5. Win32-Typen ==================================================================================


def test_all_used_win32_calls_have_handle_types():
    user32 = windows.user32
    assert user32.IsWindowVisible.argtypes == [wintypes.HWND]
    assert user32.GetWindowRect.argtypes[0] is wintypes.HWND
    assert user32.IsIconic.argtypes == [wintypes.HWND]
    assert user32.GetWindowLongW.argtypes[0] is wintypes.HWND


def test_win32_calls_accept_64_bit_handle_values():
    # Ein Handle jenseits von 32 Bit darf nicht an der Typumwandlung scheitern (ungültig ist es trotzdem).
    big = 2**40 + 5
    rect = windows._RECT()

    assert windows.user32.IsWindowVisible(big) == 0
    assert windows.user32.GetWindowRect(big, ctypes.byref(rect)) == 0


def test_listing_windows_still_works():
    result = windows.list_windows()
    assert isinstance(result, list)
    assert all(w.width > 0 and w.height > 0 for w in result)


# ===== 7. „Größe ändern" skaliert auch Strich und Schrift ===================================================


def test_resize_scales_stroke_and_font_size_with_the_image(qapp):
    canvas = Canvas(Capture(_image(400, 300), 1.0))
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (200, 100), stroke=8))
    canvas._add(_ann(Tool.TEXT, (30, 150), (30, 150), text="Text", stroke=4, font_size=24))

    canvas.resize_image(50)

    rect, text = canvas.annotations
    assert rect.stroke == 4 and rect.start == QPoint(10, 10)
    assert text.font_size == 12 and text.start == QPoint(15, 75)


def test_resize_up_and_down_roundtrips_roughly_and_never_hits_zero(qapp):
    canvas = Canvas(Capture(_image(400, 300), 1.0))
    canvas._add(_ann(Tool.LINE, stroke=2))
    canvas._add(_ann(Tool.TEXT, text="x", stroke=2, font_size=8))

    canvas.resize_image(10)

    assert canvas.annotations[0].stroke == 1  # nie unter 1
    assert canvas.annotations[1].font_size == 4  # nie unter 4

    canvas.undo()
    canvas.resize_image(200)
    assert canvas.annotations[0].stroke == 4 and canvas.annotations[1].font_size == 16


def test_legacy_text_without_font_size_follows_the_stroke(qapp):
    text = _ann(Tool.TEXT, text="alt", stroke=6)  # font_size 0: Größe aus der Strichstärke
    scale_annotation(text, 0.5)

    assert text.font_size == 0 and text.stroke == 3


def test_resize_keeps_values_inside_sane_limits(qapp):
    a = _ann(Tool.TEXT, text="x", stroke=90, font_size=250)
    scale_annotation(a, 8.0)

    assert a.stroke == 100 and a.font_size == 300


def test_lens_and_steps_follow_the_resize_too(qapp):
    canvas = Canvas(Capture(_image(400, 300), 1.0))
    canvas._add(_ann(Tool.STEP, (50, 50), (50, 50), text="1", stroke=10))
    canvas._add(_ann(Tool.MAGNIFY, (100, 100), (220, 180)))

    canvas.resize_image(200)

    step, lens = canvas.annotations
    assert step.stroke == 20
    assert (lens.start, lens.end) == (QPoint(200, 200), QPoint(440, 360))
    assert lens.patch.size() == QSize(241, 161)


# ===== 8. Speichern… als Projekt in der Bibliothek =========================================================


def _patch_save_dialog(monkeypatch, path: Path):
    monkeypatch.setattr(
        editor_module.QFileDialog,
        "getSaveFileName",
        staticmethod(lambda *a, **k: (str(path), "SnagitTool-Projekt, weiter bearbeitbar (*.snagitx)")),
    )


def test_saving_a_project_into_the_library_links_the_window_to_that_file(qapp, tmp_path, monkeypatch):
    library = tmp_path / "lib"
    monkeypatch.setattr(config, "LIBRARY_DIR", library)
    monkeypatch.setattr(config, "SAVE_DIR", tmp_path)
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas._add(_ann(Tool.RECTANGLE))
    target = library / "Mein Bild.snagitx"
    _patch_save_dialog(monkeypatch, target)

    window._save()
    window._canvas._add(_ann(Tool.ELLIPSE))
    window._save_to_library()

    assert window.project_path == target
    assert [p.name for p in library.glob("*.snagitx")] == ["Mein Bild.snagitx"]  # keine zweite Kopie
    assert len(load_project(target).annotations) == 2
    window.close()


def test_saving_a_project_copy_elsewhere_does_not_hijack_the_library_link(qapp, tmp_path, monkeypatch):
    library = tmp_path / "lib"
    monkeypatch.setattr(config, "LIBRARY_DIR", library)
    monkeypatch.setattr(config, "SAVE_DIR", tmp_path)
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas._add(_ann(Tool.RECTANGLE))
    _patch_save_dialog(monkeypatch, tmp_path / "export" / "kopie.snagitx")

    window._save()
    window._save_to_library()

    assert window.project_path is not None and window.project_path.parent == library
    assert (tmp_path / "export" / "kopie.snagitx").exists() and len(list(library.glob("*.snagitx"))) == 1
    window.close()


# ===== Sternchen im Titel ===============================================================================


def test_title_shows_an_asterisk_for_unsaved_changes(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    window = EditorWindow(Capture(_image(), 1.0))
    assert not window.windowTitle().endswith("*")

    window._canvas._add(_ann(Tool.RECTANGLE))
    assert window.windowTitle().endswith(" *")

    window._save_to_library()
    assert not window.windowTitle().endswith("*") and ".snagitx" in window.windowTitle()

    window._canvas._add(_ann(Tool.LINE))
    assert window.windowTitle().endswith(" *")
    window._copy()
    assert not window.windowTitle().endswith("*")

    window._canvas.undo()
    assert window.windowTitle().endswith(" *")
    window._mark_clean()
    window.close()


def test_effects_toggle_marks_the_title_too(qapp):
    window = EditorWindow(Capture(_image(), 1.0))

    window._shadow_action.setChecked(True)

    assert window.windowTitle().endswith(" *")
    window._mark_clean()
    window.close()


# ===== Laden: Grenzen ====================================================================================


def _bad_project(tmp_path, scale=1.0, annotations=None):
    import json
    import zipfile

    from snagit_tool.project import image_to_png

    path = tmp_path / "x.snagitx"
    manifest = {
        "format": "snagitx",
        "version": 1,
        "scale": scale,
        "width": 10,
        "height": 10,
        "annotations": annotations or [],
    }
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("project.json", json.dumps(manifest))
        archive.writestr("image.png", image_to_png(_image(10, 10)))
    return path


@pytest.mark.parametrize("scale", [1e9, 17.0, 0, -1, float("inf"), float("nan")])
def test_absurd_scale_is_rejected_on_load(qapp, tmp_path, scale):
    with pytest.raises(ProjectError, match="Bildskalierung"):
        load_project(_bad_project(tmp_path, scale=scale))


def test_normal_scales_are_accepted_on_load(qapp, tmp_path):
    for scale in (1.0, 1.25, 2.0, 4.0):
        assert load_project(_bad_project(tmp_path, scale=scale)).capture.scale == scale


def _dict(**overrides):
    data = {"tool": "LINE", "color": "#ff0000", "stroke": 4, "start": [0, 0], "end": [5, 5]}
    data.update(overrides)
    return data


@pytest.mark.parametrize(
    "overrides",
    [
        {"start": [MAX_COORD + 1, 0]},
        {"end": [0, -MAX_COORD - 1]},
        {"start": [1, 2, 3]},
        {"start": "ab"},
        {"points": [[0, 0]] * (MAX_POINTS + 1)},
        {"points": [[0, 10**12]]},
    ],
)
def test_absurd_coordinates_and_point_counts_are_rejected(qapp, overrides):
    with pytest.raises(ProjectError):
        annotation_from_dict(_dict(**overrides))


def test_stroke_and_font_size_are_clamped_on_load(qapp):
    a = annotation_from_dict(_dict(tool="TEXT", stroke=10**9, font_size=10**9))
    assert a.stroke == 100 and a.font_size == 300

    a = annotation_from_dict(_dict(stroke=-5, font_size=-3))
    assert a.stroke == 1 and a.font_size == 0


def test_too_many_drawings_are_rejected(qapp, tmp_path):
    many = [_dict()] * (MAX_ANNOTATIONS + 1)
    with pytest.raises(ProjectError):
        load_project(_bad_project(tmp_path, annotations=many))


def test_normal_coordinates_still_roundtrip(qapp):
    original = _ann(Tool.PEN, (-50, 20), (900, 800), points=[QPoint(-50, 20), QPoint(900, 800)])
    assert annotation_from_dict(annotation_to_dict(original)) == original


def test_giant_lens_does_not_allocate_a_giant_patch(qapp):
    capture = Capture(_image(100, 100), 1.0)
    started = time.monotonic()

    patch = make_magnify_patch(capture, QRect(0, 0, 100_000, 100_000), 2.0)

    assert patch.isNull() and time.monotonic() - started < 1.0
    assert 100_000 * 100_000 > MAX_PATCH_PIXELS


def test_project_with_a_giant_lens_opens_without_blowing_up(qapp, tmp_path):
    lens = _dict(tool="MAGNIFY", start=[0, 0], end=[MAX_COORD, MAX_COORD])

    project = load_project(_bad_project(tmp_path, annotations=[lens]))

    assert project.annotations[0].patch.isNull()


# ===== Performance ======================================================================================


def test_typing_in_the_search_box_does_not_reopen_files(qapp, tmp_path, monkeypatch):
    folder = tmp_path / "lib"
    for i in range(3):
        save_new_project(Project(Capture(_image(30 + i, 30), 1.0)), folder, now=datetime(2026, 5, 1 + i))
    calls = []
    real = library_window_module.image_size
    monkeypatch.setattr(
        library_window_module, "image_size", lambda path: (calls.append(path), real(path))[1]
    )
    window = LibraryWindow(folder)
    assert len(calls) == 3

    for text in ("a", "au", "auf", "aufn", ""):
        window._search.setText(text)

    assert len(calls) == 3  # Größen sind gemerkt
    window.close()


def test_caches_forget_deleted_and_changed_files_on_refresh(qapp, tmp_path):
    folder = tmp_path / "lib"
    paths = [
        save_new_project(Project(Capture(_image(30, 30), 1.0)), folder, now=datetime(2026, 5, 1 + i))
        for i in range(3)
    ]
    window = LibraryWindow(folder)
    while window.load_pending_batch():
        pass
    assert len(window._icons) == 3 and len(window._sizes) == 3

    paths[0].unlink()
    window.refresh()

    assert len(window._icons) == 2 and len(window._sizes) == 2
    window.close()


def test_checkerboard_brush_is_built_only_once(qapp):
    assert editor_module._checker_brush() is editor_module._checker_brush()


# ===== Kleinigkeiten =====================================================================================


def test_logging_setup_does_not_add_a_handler_on_every_call(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "SAVE_DIR", tmp_path)
    monkeypatch.setattr(app_module.sys, "excepthook", app_module.sys.excepthook)
    log = app_module.log
    before = list(log.handlers)
    try:
        app_module.setup_logging()
        app_module.setup_logging()
        app_module.setup_logging()
        added = [h for h in log.handlers if h not in before and isinstance(h, RotatingFileHandler)]
        assert len(added) == 1
    finally:
        for handler in list(log.handlers):
            if handler not in before:
                handler.close()
                log.removeHandler(handler)
        log.setLevel(logging.NOTSET)


def test_settings_dialog_survives_an_unknown_default_format(qapp, tmp_path):
    odd = AppSettings(
        hotkeys={},
        save_dir=tmp_path,
        library_dir=tmp_path / "lib",
        auto_save=True,
        show_on_start=True,
        default_format="bmp",  # aus config.py von Hand eingetragen
    )

    dialog = SettingsDialog(odd, autostart=False)

    assert dialog.settings().default_format in ("png", "jpg")


def test_screens_are_described_for_the_log(qapp):
    lines = app_module.describe_screens()

    assert lines and all("Skalierung" in line and "Bildschirm" in line for line in lines)


def test_shortcuts_are_created_with_a_normal_window_style():
    script = (Path(__file__).resolve().parent.parent / "install_shortcuts.ps1").read_text(encoding="utf-8")

    assert "$link.WindowStyle = 1" in script and "WindowStyle = 7" not in script


# ===== Runde 2: Timer dürfen nach dem Schließen nicht mehr laufen ============================


def _collect_unhandled(monkeypatch) -> list:
    errors = []
    monkeypatch.setattr(sys, "excepthook", lambda kind, error, trace: errors.append(error))
    return errors


def test_copy_and_close_leaves_no_timer_on_deleted_widgets(qapp, monkeypatch):
    errors = _collect_unhandled(monkeypatch)
    window = EditorWindow(Capture(_image(), 1.0))
    window.show()
    qapp.processEvents()

    window._copy_and_close()
    _flush_deletes(qapp)
    QTest.qWait(1700)  # jetzt wäre der Timer für die Knopf-Beschriftung fällig

    assert errors == []
    assert not shiboken6.isValid(window)


def test_close_right_after_showing_does_not_touch_the_deleted_scroll_area(qapp, monkeypatch):
    errors = _collect_unhandled(monkeypatch)
    window = EditorWindow(Capture(_image(4000, 3000), 1.0))
    window.show()
    window.close()  # noch vor dem 0-ms-Timer, der das Bild einpasst
    _flush_deletes(qapp)
    QTest.qWait(100)

    assert errors == []


def test_library_loader_stops_when_the_window_is_deleted(qapp, monkeypatch, tmp_path):
    errors = _collect_unhandled(monkeypatch)
    folder = tmp_path / "lib"
    for i in range(3):
        save_new_project(
            Project(Capture(_image(50 + i, 40), 1.0)), folder, now=datetime(2026, 5, 1 + i)
        )
    window = LibraryWindow(folder)
    window.deleteLater()
    _flush_deletes(qapp)
    QTest.qWait(100)

    assert errors == []


# ===== Runde 2: Infinity in der Projektdatei ================================================


@pytest.mark.parametrize(
    "overrides",
    [
        {"start": [float("inf"), 0]},
        {"end": [0, float("-inf")]},
        {"stroke": float("inf")},
        {"font_size": float("inf")},
        {"points": [[0, float("inf")]]},
    ],
)
def test_infinite_numbers_are_reported_as_broken(qapp, overrides):
    with pytest.raises(ProjectError, match="beschädigt"):
        annotation_from_dict(_dict(**overrides))


def test_project_with_infinite_coordinates_raises_a_project_error(qapp, tmp_path):
    path = _bad_project(tmp_path, annotations=[_dict(start=[float("inf"), 0])])

    with pytest.raises(ProjectError, match="beschädigt"):
        load_project(path)


def test_absurd_image_size_is_rejected_before_decoding(qapp, monkeypatch):
    monkeypatch.setattr(project_module, "MAX_IMAGE_PIXELS", 10)

    with pytest.raises(ProjectError, match="zu groß"):
        image_from_png(image_to_png(_image(20, 20)))


# ===== Runde 2: Lupe auf großen Bildern =====================================================


def test_a_lens_may_be_as_large_as_the_image(qapp, monkeypatch):
    monkeypatch.setattr(model_module, "MAX_PATCH_PIXELS", 100)
    capture = Capture(_image(200, 100), 1.0)

    patch = make_magnify_patch(capture, QRect(0, 0, 200, 100), 2.0)

    assert not patch.isNull()
    assert make_magnify_patch(capture, QRect(0, 0, 100_000, 100_000), 2.0).isNull()


# ===== Runde 2: Fensterkoordinaten auf Monitoren mit verschiedener Skalierung ===============

LEFT = ScreenLayout("links", QRect(0, 0, 1920, 1080), QRect(0, 0, 1920, 1080), 1.0)
RIGHT = ScreenLayout("rechts", QRect(1920, 0, 1280, 720), QRect(1920, 0, 1920, 1080), 1.5)


def test_window_on_a_100_percent_monitor_keeps_its_logical_rect():
    assert rect_to_logical(QRect(100, 100, 800, 600), [LEFT, RIGHT]) == QRect(100, 100, 800, 600)


def test_window_on_a_scaled_monitor_uses_its_own_factor_and_origin():
    assert rect_to_logical(QRect(2000, 100, 600, 600), [LEFT, RIGHT]) == QRect(1973, 67, 400, 400)


def test_window_info_is_converted_with_the_same_mapping():
    info = WindowInfo("Fenster", 2000, 100, 600, 600)

    assert window_rect_logical(info, [LEFT, RIGHT]) == QRect(1973, 67, 400, 400)


def test_monitor_with_the_largest_overlap_wins():
    # Reicht von links in den rechten Monitor hinein; rechts überlappt mehr.
    assert rect_to_logical(QRect(1700, 100, 600, 400), [LEFT, RIGHT]) == QRect(1773, 67, 400, 267)


def test_unknown_rect_falls_back_to_the_shared_scale():
    assert rect_to_logical(QRect(9000, 9000, 100, 100), [LEFT, RIGHT]) == QRect(6000, 6000, 67, 67)
    assert rect_to_logical(QRect(100, 100, 500, 500), [], 2.0) == QRect(50, 50, 250, 250)


def test_screens_and_monitors_are_listed(qapp):
    assert len(layouts()) == len(QApplication.instance().screens())
    monitors = list_monitors()

    assert monitors
    assert all(m.width > 0 and m.height > 0 for m in monitors)


# ===== Runde 2: Grenzen an einer Stelle, gemerkte Dateigrößen ================================


def test_element_limits_are_shared_between_editor_and_project(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    try:
        assert project_module.MAX_STROKE == model_module.MAX_STROKE
        assert project_module.MAX_FONT_SIZE == model_module.MAX_FONT_SIZE
        assert window._stroke_spin.minimum() == model_module.MIN_STROKE
        assert window._stroke_spin.maximum() == model_module.MAX_STROKE
        assert window._font_spin.minimum() == model_module.MIN_FONT_SIZE
        assert window._font_spin.maximum() == model_module.MAX_FONT_SIZE
    finally:
        window.close()


def test_a_changed_file_gets_its_size_read_again(qapp, tmp_path, monkeypatch):
    folder = tmp_path / "lib"
    path = save_new_project(
        Project(Capture(_image(30, 30), 1.0)), folder, now=datetime(2026, 5, 1)
    )
    calls = []
    real = library_window_module.image_size
    monkeypatch.setattr(
        library_window_module, "image_size", lambda p: (calls.append(p), real(p))[1]
    )
    window = LibraryWindow(folder)
    assert len(calls) == 1

    stamp = time.time() + 10
    os.utime(path, (stamp, stamp))
    window.refresh()

    assert len(calls) == 2
    window.close()
