import json
import os
import zipfile
from datetime import datetime
from pathlib import Path

import pytest
from PySide6.QtCore import QPoint, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QMessageBox

from snagit_tool import config
from snagit_tool import editor as editor_module
from snagit_tool import project as project_module
from snagit_tool.editor import EditorWindow, render_image
from snagit_tool.library import (
    delete_file,
    filter_entries,
    image_size,
    list_library,
    load_entry_image,
    make_thumbnail,
    save_new_project,
)
from snagit_tool.library_window import LibraryWindow
from snagit_tool.model import Annotation, Capture, Effects, Tool
from snagit_tool.project import (
    FORMAT_VERSION,
    Project,
    ProjectError,
    annotation_from_dict,
    annotation_to_dict,
    is_project,
    load_project,
    project_size,
    read_thumbnail,
    save_project,
)


def _image(width=200, height=100, color="white") -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    return image


def _ann(tool, start=(10, 10), end=(80, 60), color="#e53935", **kwargs) -> Annotation:
    return Annotation(tool, QColor(color), kwargs.pop("stroke", 4), QPoint(*start), QPoint(*end), **kwargs)


def _red(color: QColor) -> bool:
    return color.red() > 200 and color.green() < 90


def _sample_project(scale=1.0) -> Project:
    return Project(
        Capture(_image(300, 200), scale),
        [
            _ann(Tool.RECTANGLE, (20, 20), (120, 80)),
            _ann(Tool.TEXT, (30, 150), (30, 150), text="Größe: 5 €\nzweite Zeile", font_size=22, bold=False),
        ],
        Effects(border=True, shadow=False),
    )


# --- Zeichnungen <-> JSON -----------------------------------------------------------


@pytest.mark.parametrize("tool", [t for t in Tool if t not in (Tool.SELECT, Tool.CROP)])
def test_every_drawing_tool_survives_a_json_roundtrip(tool):
    original = _ann(
        tool,
        (5, 6),
        (70, 80),
        color="#80336699",  # mit Transparenz
        stroke=9,
        text="Text mit Umlauten äöü\nund Zeile 2" if tool in (Tool.TEXT, Tool.CALLOUT) else "",
        shadow=True,
        points=[QPoint(1, 2), QPoint(3, 4), QPoint(5, 6)] if tool is Tool.PEN else [],
        font_size=18 if tool in (Tool.TEXT, Tool.CALLOUT) else 0,
        bold=False if tool in (Tool.TEXT, Tool.CALLOUT) else True,
    )

    restored = annotation_from_dict(json.loads(json.dumps(annotation_to_dict(original))))

    assert restored == original


def test_json_is_compact_and_skips_unused_fields():
    data = annotation_to_dict(_ann(Tool.ARROW))
    assert set(data) == {"tool", "color", "stroke", "start", "end", "shadow"}
    assert data["tool"] == "ARROW"  # Name statt deutscher Beschriftung: bleibt bei Umbenennung gültig


@pytest.mark.parametrize(
    "broken",
    [
        {"tool": "GIBTS_NICHT", "color": "#ff0000", "stroke": 1, "start": [0, 0], "end": [1, 1]},
        {"tool": "ARROW", "color": "keine-farbe", "stroke": 1, "start": [0, 0], "end": [1, 1]},
        {"tool": "ARROW", "color": "#ff0000", "stroke": "dick", "start": [0, 0], "end": [1, 1]},
        {"tool": "ARROW", "color": "#ff0000", "stroke": 1, "start": [0], "end": [1, 1]},
        {"color": "#ff0000", "stroke": 1, "start": [0, 0], "end": [1, 1]},
    ],
)
def test_broken_drawing_is_reported_as_project_error(qapp, broken):
    with pytest.raises(ProjectError):
        annotation_from_dict(broken)


# --- Speichern und Laden --------------------------------------------------------------


def test_project_roundtrip_keeps_image_drawings_scale_and_effects(qapp, tmp_path):
    project = _sample_project(scale=1.25)
    project.capture.image.setPixelColor(7, 9, QColor("#123456"))
    path = tmp_path / "Test.snagitx"

    save_project(path, project)
    loaded = load_project(path)

    assert loaded.capture.scale == 1.25
    assert loaded.capture.image.size() == QSize(300, 200)
    assert loaded.capture.image.pixelColor(7, 9) == QColor("#123456")
    assert loaded.annotations == project.annotations
    assert loaded.effects == Effects(border=True, shadow=False)


def test_project_file_is_a_zip_with_three_parts_and_leaves_no_temporary_file(qapp, tmp_path):
    path = tmp_path / "Test.snagitx"

    save_project(path, _sample_project())

    with zipfile.ZipFile(path) as archive:
        assert sorted(archive.namelist()) == ["image.png", "project.json", "thumb.png"]
        manifest = json.loads(archive.read("project.json"))
    assert manifest["format"] == "snagitx" and manifest["version"] == FORMAT_VERSION
    assert (manifest["width"], manifest["height"]) == (300, 200)
    assert [p.name for p in tmp_path.iterdir()] == ["Test.snagitx"]


def test_stored_image_has_no_drawings_so_they_stay_editable(qapp, tmp_path):
    project = Project(Capture(_image(100, 100), 1.0), [_ann(Tool.RECTANGLE, (10, 10), (60, 60))])
    path = tmp_path / "x.snagitx"

    save_project(path, project)

    loaded = load_project(path)
    assert loaded.capture.image.pixelColor(10, 30) == QColor("white")  # Original ohne Zeichnung
    assert _red(render_image(loaded.capture, loaded.annotations).pixelColor(10, 30))


def test_blur_is_recomputed_from_the_original_after_loading(qapp, tmp_path):
    image = _image(200, 100)
    for x in range(200):
        for y in range(100):
            image.setPixelColor(x, y, QColor(255, 0, 0) if x < 100 else QColor(0, 0, 255))
    blur = _ann(Tool.BLUR, (80, 10), (120, 50))
    path = tmp_path / "blur.snagitx"

    save_project(path, Project(Capture(image, 1.0), [blur]))
    loaded = load_project(path)

    patch = loaded.annotations[0].patch
    assert patch is not None and patch.size() == QSize(41, 41)  # beide Eckpunkte zählen mit
    left, right = patch.pixelColor(2, 20), patch.pixelColor(38, 20)
    assert left.red() > right.red() and right.blue() > left.blue()


def test_save_overwrites_an_existing_project_atomically(qapp, tmp_path, monkeypatch):
    path = tmp_path / "Test.snagitx"
    save_project(path, Project(Capture(_image(50, 50, "red"), 1.0)))
    before = path.read_bytes()

    def fail(_image):
        raise ProjectError("Platte voll")

    monkeypatch.setattr(project_module, "image_to_png", fail)
    with pytest.raises(ProjectError):
        save_project(path, Project(Capture(_image(80, 80, "blue"), 1.0)))

    assert path.read_bytes() == before  # die alte Datei ist unversehrt
    assert load_project(path).capture.image.size() == QSize(50, 50)
    assert [p.name for p in tmp_path.iterdir()] == ["Test.snagitx"]  # kein .tmp übrig


def test_thumbnail_is_small_and_contains_the_drawings(qapp, tmp_path):
    project = Project(
        Capture(_image(1200, 800), 1.0), [_ann(Tool.RECTANGLE, (100, 100), (1100, 700), stroke=30)]
    )
    path = tmp_path / "big.snagitx"
    save_project(path, project)

    thumb = read_thumbnail(path)

    assert thumb.width() <= 480 and thumb.height() <= 320
    assert thumb.size().width() / thumb.size().height() == pytest.approx(1.5, abs=0.02)
    assert any(_red(thumb.pixelColor(x, thumb.height() // 2)) for x in range(thumb.width()))


def test_project_size_and_suffix_helpers(qapp, tmp_path):
    path = tmp_path / "a.snagitx"
    save_project(path, Project(Capture(_image(321, 123), 1.0)))

    assert project_size(path) == QSize(321, 123)
    assert not project_size(tmp_path / "gibt-es-nicht.snagitx").isValid()
    assert is_project(Path("x.SNAGITX")) and not is_project(Path("x.png"))


# --- Fehlerhafte Dateien ---------------------------------------------------------------


def _zip(path: Path, files: dict[str, bytes | str]) -> Path:
    with zipfile.ZipFile(path, "w") as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return path


def _manifest(**overrides) -> str:
    data = {"format": "snagitx", "version": 1, "scale": 1.0, "width": 10, "height": 10, "annotations": []}
    data.update(overrides)
    return json.dumps(data)


def _png_bytes() -> bytes:
    return project_module.image_to_png(_image(10, 10))


@pytest.mark.parametrize(
    ("make", "fragment"),
    [
        (lambda p: (p.write_bytes(b"das ist kein zip"), p)[1], "lässt sich nicht öffnen"),
        (lambda p: _zip(p, {"image.png": b"x"}), "project.json fehlt"),
        (lambda p: _zip(p, {"project.json": "{kaputt", "image.png": b"x"}), "nicht lesbar"),
        (lambda p: _zip(p, {"project.json": _manifest(format="anders"), "image.png": b"x"}), "keine SnagitTool"),
        (lambda p: _zip(p, {"project.json": '["liste"]'}), "keine SnagitTool"),
        (lambda p: _zip(p, {"project.json": _manifest(version=99), "image.png": _png_bytes()}), "neueren Version"),
        (lambda p: _zip(p, {"project.json": _manifest()}), "unvollständig"),
        (lambda p: _zip(p, {"project.json": _manifest(), "image.png": b"kein bild"}), "nicht lesbar"),
        (lambda p: _zip(p, {"project.json": _manifest(scale=0), "image.png": _png_bytes()}), "ungültige Bildskalierung"),
        (lambda p: _zip(p, {"project.json": _manifest(scale="viel"), "image.png": _png_bytes()}), "beschädigt"),
        (
            lambda p: _zip(
                p,
                {
                    "project.json": _manifest(annotations=[{"tool": "ARROW"}]),
                    "image.png": _png_bytes(),
                },
            ),
            "Zeichnung",
        ),
    ],
)
def test_unreadable_projects_raise_a_clear_error(qapp, tmp_path, make, fragment):
    path = make(tmp_path / "kaputt.snagitx")

    with pytest.raises(ProjectError) as error:
        load_project(path)

    assert fragment in str(error.value)


def test_missing_file_raises_project_error(qapp, tmp_path):
    with pytest.raises(ProjectError):
        load_project(tmp_path / "gibt-es-nicht.snagitx")


def test_broken_projects_do_not_break_thumbnail_size_or_library_helpers(qapp, tmp_path):
    broken = tmp_path / "kaputt.snagitx"
    broken.write_bytes(b"muell")

    assert read_thumbnail(broken).isNull()
    assert not project_size(broken).isValid()
    assert make_thumbnail(broken, QSize(200, 125)).isNull()
    assert load_entry_image(broken).isNull()
    assert not image_size(broken).isValid()


# --- Bibliothek ----------------------------------------------------------------------------


def test_library_lists_projects_next_to_images_and_marks_them(qapp, tmp_path):
    save_new_project(_sample_project(), tmp_path, now=datetime(2026, 5, 1, 10, 0))
    _png = tmp_path / "alt.png"
    _image(20, 20).save(str(_png))

    entries = {e.path.suffix: e for e in list_library(tmp_path)}

    assert set(entries) == {".snagitx", ".png"}
    assert entries[".snagitx"].is_project and not entries[".png"].is_project
    assert [e.name for e in filter_entries(list(entries.values()), "snagitx")] == [
        entries[".snagitx"].name
    ]


def test_temporary_leftovers_are_not_listed(qapp, tmp_path):
    (tmp_path / "halb.snagitx.tmp").write_bytes(b"x")
    assert list_library(tmp_path) == []


def test_new_projects_never_overwrite_each_other(qapp, tmp_path):
    now = datetime(2026, 5, 1, 10, 0, 0)

    first = save_new_project(Project(Capture(_image(), 1.0)), tmp_path, now=now)
    second = save_new_project(Project(Capture(_image(), 1.0)), tmp_path, now=now)

    assert first.name == "Aufnahme_2026-05-01_10-00-00.snagitx"
    assert second.name == "Aufnahme_2026-05-01_10-00-00_2.snagitx"


def test_library_renders_a_project_with_all_drawings_for_copying(qapp, tmp_path):
    path = save_new_project(
        Project(Capture(_image(100, 100), 1.0), [_ann(Tool.RECTANGLE, (10, 10), (60, 60))]), tmp_path
    )

    image = load_entry_image(path)

    assert image.size() == QSize(100, 100) and _red(image.pixelColor(10, 30))


def test_library_render_applies_saved_effects(qapp, tmp_path):
    path = save_new_project(
        Project(Capture(_image(100, 100), 1.0), [], Effects(border=True)), tmp_path
    )
    assert load_entry_image(path).size() == QSize(104, 104)  # 2 px Rahmen rundum


def test_projects_can_be_deleted_from_the_library_but_only_inside_it(qapp, tmp_path):
    library = tmp_path / "lib"
    inside = save_new_project(_sample_project(), library)
    outside = save_new_project(_sample_project(), tmp_path / "anderswo")

    delete_file(inside, library)
    assert not inside.exists()
    with pytest.raises(ValueError):
        delete_file(outside, library)
    assert outside.exists()


def test_library_window_shows_projects_with_preview_and_marker(qapp, tmp_path):
    folder = tmp_path / "lib"
    path = save_new_project(_sample_project(), folder, now=datetime(2026, 5, 1, 10, 0))
    stamp = datetime(2026, 5, 1, 10, 0).timestamp()
    os.utime(path, (stamp, stamp))
    window = LibraryWindow(folder)

    while window.load_pending_batch():
        pass

    item = window._list.item(0)
    assert "300 × 200 · bearbeitbar" in item.text()
    assert not item.icon().isNull()
    window.close()


def test_library_window_copy_puts_the_rendered_project_on_the_clipboard(qapp, tmp_path):
    folder = tmp_path / "lib"
    save_new_project(
        Project(Capture(_image(100, 100), 1.0), [_ann(Tool.RECTANGLE, (10, 10), (60, 60))]), folder
    )
    window = LibraryWindow(folder)
    QGuiApplication.clipboard().clear()
    window._list.item(0).setSelected(True)

    window._copy_selected()

    assert _red(QGuiApplication.clipboard().image().pixelColor(10, 30))
    window.close()


# --- Editor: Projekt öffnen, ändern, speichern ---------------------------------------------


@pytest.fixture
def library_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    return tmp_path / "lib"


def _open_project(path: Path) -> EditorWindow:
    project = load_project(path)
    return EditorWindow(project.capture, project=project, project_path=path)


def test_editor_opens_a_project_with_editable_drawings_and_effects(qapp, tmp_path):
    path = tmp_path / "p.snagitx"
    save_project(path, _sample_project())

    window = _open_project(path)

    canvas = window._canvas
    assert [a.tool for a in canvas.annotations] == [Tool.RECTANGLE, Tool.TEXT]
    assert canvas.annotations[1].text == "Größe: 5 €\nzweite Zeile"
    assert window._border_action.isChecked() and not window._shadow_action.isChecked()
    assert "p.snagitx" in window.windowTitle()
    assert not window.has_unsaved_changes()  # frisch geöffnet = nichts zu speichern
    window.close()


def test_drawings_of_a_loaded_project_can_be_selected_moved_and_saved_back(qapp, tmp_path):
    path = tmp_path / "p.snagitx"
    save_project(path, _sample_project())
    window = _open_project(path)
    canvas = window._canvas
    canvas.set_tool(Tool.SELECT)

    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 50))  # Rechteck-Rand
    QTest.mouseMove(canvas, QPoint(50, 90))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(50, 90))
    assert window.has_unsaved_changes()
    assert window._save_to_library() is True

    reloaded = load_project(path)
    assert reloaded.annotations[0].start == QPoint(50, 60)  # um (30, 40) verschoben
    assert not window.has_unsaved_changes()
    window.close()


def test_saving_again_updates_the_same_file_instead_of_creating_copies(qapp, library_dir):
    window = EditorWindow(Capture(_image(), 1.0))

    assert window._save_to_library()
    [first] = list(library_dir.glob("*.snagitx"))
    window._canvas._add(_ann(Tool.ELLIPSE))
    assert window._save_to_library()

    assert list(library_dir.glob("*.snagitx")) == [first]  # keine zweite Datei
    assert len(load_project(first).annotations) == 1
    assert window.project_path == first and first.name in window.windowTitle()
    window.close()


def test_a_capture_linked_to_its_file_saves_back_into_it(qapp, library_dir):
    stored = save_new_project(Project(Capture(_image(), 1.0)), library_dir)
    window = EditorWindow(Capture(_image(), 1.0), project_path=stored)
    window._canvas._add(_ann(Tool.LINE))

    window._save_to_library()

    assert list(library_dir.glob("*.snagitx")) == [stored]
    assert len(load_project(stored).annotations) == 1
    window.close()


def test_deleted_project_file_is_recreated_on_save(qapp, tmp_path):
    path = tmp_path / "weg.snagitx"
    save_project(path, _sample_project())
    window = _open_project(path)
    path.unlink()

    assert window._save_to_library()

    assert path.exists()
    window.close()


def test_save_failure_is_reported_and_keeps_the_window_dirty(qapp, library_dir, monkeypatch):
    warnings = []
    monkeypatch.setattr(
        editor_module.QMessageBox, "warning", staticmethod(lambda *a, **k: warnings.append(a[2]))
    )

    def fail(_folder_project, *_a, **_k):
        raise OSError("Platte voll")

    monkeypatch.setattr(editor_module, "save_new_project", fail)
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas._add(_ann(Tool.ELLIPSE))

    assert window._save_to_library() is False

    assert "Platte voll" in warnings[0] and window.has_unsaved_changes()
    window.close()


def test_full_cycle_capture_edit_save_reopen_edit_again(qapp, library_dir):
    stored = save_new_project(Project(Capture(_image(400, 300), 1.0)), library_dir)
    first = EditorWindow(Capture(_image(400, 300), 1.0), project_path=stored)
    first._canvas._add(_ann(Tool.ARROW, (10, 10), (100, 100)))
    first._canvas._add(_ann(Tool.TEXT, (50, 200), (50, 200), text="Notiz", font_size=20))
    first._save_to_library()
    first.close()

    second = _open_project(stored)
    second._canvas.annotations[1].text = "Notiz geändert"
    second._canvas._add(_ann(Tool.RECTANGLE))
    second._save_to_library()
    second.close()

    final = load_project(stored)
    assert [a.tool for a in final.annotations] == [Tool.ARROW, Tool.TEXT, Tool.RECTANGLE]
    assert final.annotations[1].text == "Notiz geändert"
    assert list(library_dir.glob("*.snagitx")) == [stored]


# --- Änderungen erkennen -------------------------------------------------------------------


def test_new_window_is_clean_and_every_change_makes_it_dirty(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    assert not window.has_unsaved_changes()

    window._canvas._add(_ann(Tool.RECTANGLE))
    assert window.has_unsaved_changes()
    window.close()


def test_copying_counts_as_handled_until_the_next_change(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas._add(_ann(Tool.RECTANGLE))

    window._copy()
    assert not window.has_unsaved_changes()

    window._canvas._add(_ann(Tool.LINE))
    assert window.has_unsaved_changes()
    window.close()


def test_effects_and_undo_count_as_changes(qapp):
    window = EditorWindow(Capture(_image(), 1.0))

    window._shadow_action.setChecked(True)
    assert window.has_unsaved_changes()

    window._mark_clean()
    window._canvas._add(_ann(Tool.RECTANGLE))
    window._mark_clean()
    window._canvas.undo()
    assert window.has_unsaved_changes()
    window.close()


def test_resizing_the_view_or_selecting_is_not_a_change(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas._add(_ann(Tool.RECTANGLE))
    window._mark_clean()

    window._canvas.set_zoom(2.0)
    window._canvas.selected = window._canvas.annotations[0]
    window._canvas.set_tool(Tool.PEN)

    assert not window.has_unsaved_changes()
    window.close()


# --- Nachfrage beim Schließen -----------------------------------------------------------------


@pytest.fixture
def ask(monkeypatch, library_dir):
    """Schaltet die Nachfrage ein und liefert eine Liste, in die die Fragen geschrieben werden."""
    monkeypatch.setattr(config, "ASK_TO_SAVE", True)
    state = {"answer": QMessageBox.StandardButton.Cancel, "asked": []}

    def question(*args, **_kwargs):
        state["asked"].append(args[2])
        return state["answer"]

    monkeypatch.setattr(editor_module.QMessageBox, "question", staticmethod(question))
    return state


def _dirty_window() -> EditorWindow:
    window = EditorWindow(Capture(_image(), 1.0))
    window.show()
    window._canvas._add(_ann(Tool.RECTANGLE))
    return window


def test_closing_without_changes_does_not_ask(qapp, ask):
    window = EditorWindow(Capture(_image(), 1.0))
    window.show()

    assert window.close() is True
    assert ask["asked"] == []


def test_closing_with_changes_asks_and_save_stores_a_project(qapp, ask, library_dir):
    ask["answer"] = QMessageBox.StandardButton.Save
    window = _dirty_window()

    assert window.close() is True

    assert len(ask["asked"]) == 1 and "weder gespeichert noch kopiert" in ask["asked"][0]
    [saved] = list(library_dir.glob("*.snagitx"))
    assert len(load_project(saved).annotations) == 1


def test_discard_closes_without_saving(qapp, ask, library_dir):
    ask["answer"] = QMessageBox.StandardButton.Discard
    window = _dirty_window()

    assert window.close() is True
    assert not library_dir.exists() or list(library_dir.glob("*.snagitx")) == []


def test_cancel_keeps_the_window_open(qapp, ask):
    ask["answer"] = QMessageBox.StandardButton.Cancel
    window = _dirty_window()

    assert window.close() is False
    assert window.isVisible() and window.has_unsaved_changes()
    window._mark_clean()
    window.close()


def test_failed_save_keeps_the_window_open_so_work_is_not_lost(qapp, ask, monkeypatch):
    ask["answer"] = QMessageBox.StandardButton.Save
    monkeypatch.setattr(editor_module.QMessageBox, "warning", staticmethod(lambda *a, **k: None))
    monkeypatch.setattr(
        editor_module, "save_new_project", lambda *a, **k: (_ for _ in ()).throw(OSError("voll"))
    )
    window = _dirty_window()

    assert window.close() is False
    assert window.isVisible()
    window._mark_clean()
    window.close()


def test_copy_and_close_does_not_ask(qapp, ask):
    window = _dirty_window()

    window._copy_and_close()

    assert ask["asked"] == [] and not window.isVisible()


def test_saved_window_does_not_ask_again(qapp, ask):
    window = _dirty_window()
    window._save_to_library()

    assert window.close() is True
    assert ask["asked"] == []


def test_setting_off_means_no_question(qapp, ask, monkeypatch):
    monkeypatch.setattr(config, "ASK_TO_SAVE", False)
    window = _dirty_window()

    assert window.close() is True
    assert ask["asked"] == []


def test_text_still_being_typed_counts_as_a_change_on_close(qapp, ask):
    ask["answer"] = QMessageBox.StandardButton.Discard
    window = EditorWindow(Capture(_image(), 1.0))
    window.show()
    canvas = window._canvas
    canvas.set_tool(Tool.TEXT)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    QTest.keyClicks(canvas._editor, "Offen")

    window.close()

    assert len(ask["asked"]) == 1


# --- Speichern-Dialog mit Projektformat ----------------------------------------------------------


@pytest.mark.parametrize(
    ("typed", "chosen", "expected_suffix"),
    [
        ("C:/x/bild", "PNG (*.png)", ".png"),
        ("C:/x/bild", "JPEG (*.jpg *.jpeg)", ".jpg"),
        ("C:/x/bild", "SnagitTool-Projekt, weiter bearbeitbar (*.snagitx)", ".snagitx"),
        ("C:/x/bild.png", "JPEG (*.jpg *.jpeg)", ".png"),  # eine getippte Endung gilt
    ],
)
def test_missing_suffix_is_added_from_the_chosen_file_type(typed, chosen, expected_suffix):
    assert Path(EditorWindow._with_suffix(typed, chosen)).suffix == expected_suffix


def _patch_save_dialog(monkeypatch, path: Path | None, chosen: str):
    """Ersetzt den Speichern-Dialog. `path=None` heißt: der Anwender bricht ab."""
    seen = {}

    def dialog(parent, title, start, filters):
        seen["filters"] = filters
        return ("" if path is None else str(path)), chosen

    monkeypatch.setattr(editor_module.QFileDialog, "getSaveFileName", staticmethod(dialog))
    return seen


def test_save_dialog_can_write_an_editable_project(qapp, tmp_path, monkeypatch, library_dir):
    target = tmp_path / "frei"
    seen = _patch_save_dialog(monkeypatch, target, "SnagitTool-Projekt, weiter bearbeitbar (*.snagitx)")
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas._add(_ann(Tool.ELLIPSE))

    window._save()

    assert "snagitx" in seen["filters"]
    assert len(load_project(tmp_path / "frei.snagitx").annotations) == 1
    assert not window.has_unsaved_changes()
    window.close()


def test_save_dialog_writes_png_and_jpeg_images(qapp, tmp_path, monkeypatch):
    window = EditorWindow(Capture(_image(120, 60), 1.0))

    _patch_save_dialog(monkeypatch, tmp_path / "a.png", "PNG (*.png)")
    window._save()
    _patch_save_dialog(monkeypatch, tmp_path / "b", "JPEG (*.jpg *.jpeg)")
    window._save()

    assert QImage(str(tmp_path / "a.png")).size() == QSize(120, 60)
    assert QImage(str(tmp_path / "b.jpg")).size() == QSize(120, 60)  # Endung kam vom Dateityp
    window.close()


def test_cancelled_save_dialog_changes_nothing(qapp, tmp_path, monkeypatch):
    _patch_save_dialog(monkeypatch, None, "PNG (*.png)")
    monkeypatch.setattr(config, "SAVE_DIR", tmp_path / "ziel")
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas._add(_ann(Tool.RECTANGLE))

    window._save()

    assert window.has_unsaved_changes()
    assert list((tmp_path / "ziel").iterdir()) == []  # nur der Ordner wurde angelegt, keine Datei
    window.close()


def test_default_format_decides_the_first_filter(qapp, tmp_path, monkeypatch):
    seen = _patch_save_dialog(monkeypatch, None, "")
    monkeypatch.setattr(config, "SAVE_DIR", tmp_path)
    window = EditorWindow(Capture(_image(), 1.0))

    monkeypatch.setattr(config, "DEFAULT_FORMAT", "jpg")
    window._save()
    assert seen["filters"].startswith("JPEG")

    monkeypatch.setattr(config, "DEFAULT_FORMAT", "png")
    window._save()
    assert seen["filters"].startswith("PNG")
    window.close()


