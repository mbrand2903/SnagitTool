"""Regressionstests zu den Befunden der Projektanalyse vom Dezember 2026."""

import json
import zipfile

import pytest
from PySide6.QtCore import QObject, QPoint, QSettings, Signal
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QMessageBox

from snagit_tool import app as app_module
from snagit_tool import config, editor, library
from snagit_tool.editor import Canvas, render_image
from snagit_tool.model import Annotation, Capture, Tool, update_patch
from snagit_tool.project import (
    Project,
    ProjectError,
    load_project,
    project_size,
    read_thumbnail,
    save_project,
)


def _image(width=200, height=100, color="white") -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    return image


def _annotation(tool, start, end, **extra) -> Annotation:
    return Annotation(tool, QColor("#e53935"), 4, QPoint(*start), QPoint(*end), **extra)


# --- Beenden während des Countdowns -------------------------------------------------------


class _NoHotkeys(QObject):
    triggered = Signal(str)

    def __init__(self, _bindings):
        super().__init__()

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def tool(qapp, tmp_path, monkeypatch):
    # Der Konstruktor überträgt Einstellungen nach `config`; danach alles zurücksetzen.
    for name in ("HOTKEYS", "SAVE_DIR", "LIBRARY_DIR", "AUTO_SAVE_CAPTURES", "DEFAULT_FORMAT"):
        monkeypatch.setattr(config, name, getattr(config, name))
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    monkeypatch.setattr(config, "SHOW_CAPTURE_WINDOW_ON_START", False)
    monkeypatch.setattr(app_module, "HotkeyListener", _NoHotkeys)
    monkeypatch.setattr(app_module, "bring_to_front", lambda _hwnd: True)
    store = QSettings(str(tmp_path / "app.ini"), QSettings.Format.IniFormat)
    instance = app_module.SnagitTool(qapp, store, start_hidden=True)
    monkeypatch.setattr(config, "ASK_TO_SAVE", True)
    yield instance
    config.ASK_TO_SAVE = False
    for window in list(instance._editors):
        window.close()
    instance._capture_window.close()


def test_quit_during_the_countdown_still_asks_for_unsaved_changes(tool, monkeypatch):
    quit_calls, asked = [], []
    monkeypatch.setattr(tool._app, "quit", lambda: quit_calls.append(True))

    def answer(*_args, **_kwargs):
        asked.append(True)
        return QMessageBox.StandardButton.Cancel

    monkeypatch.setattr(editor.QMessageBox, "question", answer)
    tool._open_editor(Capture(_image(), 1.0))
    window = next(iter(tool._editors))
    window._canvas._add(_annotation(Tool.LINE, (1, 1), (50, 50)))
    options = tool._capture_window.options()
    monkeypatch.setattr(type(options), "effective_delay", property(lambda _self: 30))
    tool.run("fullscreen")
    assert tool._countdown is not None and not window.isVisible()

    assert tool.request_quit() is False

    assert asked == [True] and quit_calls == []
    assert window.isVisible() and window.has_unsaved_changes()
    assert tool._countdown is None and not tool._busy


# --- Kantenglättung ---------------------------------------------------------------------------


def _colors(image: QImage) -> int:
    return len({image.pixel(x, y) for x in range(image.width()) for y in range(image.height())})


@pytest.mark.parametrize("kind", [Tool.ARROW, Tool.LINE, Tool.ELLIPSE])
def test_slanted_and_round_shapes_are_smooth(qapp, kind):
    out = render_image(Capture(_image(), 1.0), [_annotation(kind, (10, 10), (180, 80))])
    assert _colors(out) > 10


def test_rectangles_keep_crisp_edges(qapp):
    shape = _annotation(Tool.RECTANGLE, (10, 10), (180, 80))
    shape.stroke = 3
    ellipse = _annotation(Tool.ELLIPSE, (50, 30), (90, 60))
    assert _colors(render_image(Capture(_image(), 1.0), [shape])) == 2
    # Die Glättung eines Elements wirkt nicht auf das nächste.
    out = render_image(Capture(_image(), 1.0), [ellipse, shape])
    assert _colors(out.copy(0, 0, 200, 25)) == 2


# --- Beschädigte Projektdateien -----------------------------------------------------------------


@pytest.mark.parametrize("part", ["project.json", "image.png", "thumb.png"])
def test_flipped_byte_is_reported_as_damaged(qapp, tmp_path, part):
    path = tmp_path / "x.snagitx"
    save_project(path, Project(Capture(_image(), 1.0)))
    with zipfile.ZipFile(path) as archive:
        content = archive.read(part)
    data = bytearray(path.read_bytes())
    data[data.index(content) + len(content) // 2] ^= 0xFF
    path.write_bytes(data)

    if part == "thumb.png":
        assert read_thumbnail(path).isNull()
        return
    with pytest.raises(ProjectError, match="beschädigt"):
        load_project(path)
    assert project_size(path).isValid() == (part != "project.json")


def test_effects_of_the_wrong_type_are_reported(qapp, tmp_path):
    path = tmp_path / "x.snagitx"
    save_project(path, Project(Capture(_image(), 1.0)))
    with zipfile.ZipFile(path) as archive:
        parts = {name: archive.read(name) for name in archive.namelist()}
    manifest = json.loads(parts["project.json"])
    manifest["effects"] = ["border"]
    parts["project.json"] = json.dumps(manifest).encode()
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in parts.items():
            archive.writestr(name, content)

    with pytest.raises(ProjectError):
        load_project(path)


# --- Unschärfe am Bildrand ------------------------------------------------------------------------


@pytest.mark.parametrize("scale", [1.0, 2.0])
@pytest.mark.parametrize("start, end", [((50, 20), (349, 80)), ((-200, 20), (149, 80))])
def test_blur_beyond_the_edge_keeps_the_content_in_place(qapp, scale, start, end):
    image = _image(round(200 * scale), round(100 * scale))
    painter = QPainter(image)
    painter.fillRect(0, 0, round(100 * scale), image.height(), QColor("black"))
    painter.end()
    capture = Capture(image, scale)
    blur = _annotation(Tool.BLUR, start, end)
    update_patch(capture, blur)

    out = render_image(capture, [blur])

    row = round(50 * scale)
    edge = next(
        x for x in range(round(55 * scale), image.width())
        if QColor(out.pixel(x, row)).red() > 127
    )
    assert abs(edge / scale - 100) <= 8


def test_blur_outside_the_image_draws_nothing(qapp):
    capture = Capture(_image(), 1.0)
    blur = _annotation(Tool.BLUR, (300, 20), (400, 80))
    update_patch(capture, blur)

    assert blur.patch.isNull()
    assert render_image(capture, [blur]) == capture.image


# --- Rückgängig-Verlauf -------------------------------------------------------------------------------


@pytest.fixture
def canvas(qapp):
    result = Canvas(Capture(_image(), 1.0))
    line = _annotation(Tool.LINE, (1, 1), (50, 50))
    result._add(line)
    result.selected = line
    return result


def test_quick_stroke_changes_are_one_undo_step(canvas):
    steps, revision = len(canvas._undo), canvas.revision
    for value in range(5, 25):
        canvas.set_stroke(value)

    assert len(canvas._undo) == steps + 1 and canvas.revision > revision
    canvas.undo()
    assert canvas.annotations[0].stroke == 4
    canvas.redo()
    assert canvas.annotations[0].stroke == 24


def test_slow_or_interrupted_changes_stay_separate_steps(canvas, monkeypatch):
    now = [100.0]
    monkeypatch.setattr(editor.time, "monotonic", lambda: now[0])
    steps = len(canvas._undo)
    canvas.set_stroke(5)
    now[0] += editor.MERGE_SECONDS + 0.1
    canvas.set_stroke(6)
    assert len(canvas._undo) == steps + 2

    canvas.set_color(QColor("#1e88e5"))
    canvas.set_stroke(7)
    assert len(canvas._undo) == steps + 4


def test_setting_the_same_value_adds_no_step(canvas):
    steps, line = len(canvas._undo), canvas.selected
    canvas.set_color(QColor(line.color))
    canvas.set_stroke(line.stroke)
    canvas.set_shadow(line.shadow)
    assert len(canvas._undo) == steps


# --- Papierkorb --------------------------------------------------------------------------------------------


def test_delete_uses_the_trash(tmp_path, trashed):
    path = tmp_path / "a.png"
    path.write_bytes(b"x")
    library.delete_file(path, tmp_path)
    assert trashed == [path]


def test_file_stays_when_the_trash_refuses_it(tmp_path, monkeypatch):
    def refuse(_path):
        raise OSError("kein Papierkorb")

    monkeypatch.setattr(library, "move_to_trash", refuse)
    path = tmp_path / "a.png"
    path.write_bytes(b"x")
    with pytest.raises(OSError):
        library.delete_file(path, tmp_path)
    assert path.exists()
