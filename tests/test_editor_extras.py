import json
from pathlib import Path

import pytest
from PySide6.QtCore import QByteArray, QMimeData, QPoint, QRect, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QImage
from PySide6.QtTest import QTest

from snagit_tool.editor import (
    CLIPBOARD_MIME,
    ERASER_FACTOR,
    PASTE_OFFSET,
    TOOL_GLYPHS,
    Canvas,
    EditorWindow,
    annotation_bounds,
    flatten_on_white,
    hit_test,
    render_image,
)
from snagit_tool.model import (
    DEFAULT_FACTOR,
    MAX_FACTOR,
    MIN_FACTOR,
    PATCH_TOOLS,
    Annotation,
    Capture,
    Tool,
    make_magnify_patch,
    update_patch,
)
from snagit_tool.project import (
    Project,
    annotation_from_dict,
    annotation_to_dict,
    load_project,
    save_project,
)


def _image(width=300, height=200, color="white", fmt=QImage.Format.Format_ARGB32) -> QImage:
    image = QImage(width, height, fmt)
    image.fill(QColor(color))
    return image


def _ann(tool, start=(10, 10), end=(80, 60), color="#e53935", stroke=4, **kwargs) -> Annotation:
    return Annotation(tool, QColor(color), stroke, QPoint(*start), QPoint(*end), **kwargs)


def _is_red(c: QColor) -> bool:
    return c.red() > 200 and c.green() < 90 and c.blue() < 90


def _is_blue(c: QColor) -> bool:
    return c.blue() > 200 and c.red() < 90 and c.green() < 90


@pytest.fixture
def canvas(qapp):
    QGuiApplication.clipboard().clear()
    return Canvas(Capture(_image(), 1.0))


def _clip_has_elements() -> bool:
    mime = QGuiApplication.clipboard().mimeData()
    return mime is not None and mime.hasFormat(CLIPBOARD_MIME)


def _drag(canvas, start, end, via=()):
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(*start))
    for point in via:
        QTest.mouseMove(canvas, QPoint(*point))
    QTest.mouseMove(canvas, QPoint(*end))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(*end))


# ===== Gefüllte Formen ============================================================


@pytest.mark.parametrize("tool", [Tool.RECTANGLE, Tool.ELLIPSE])
def test_filled_shape_is_solid_and_outline_shape_is_hollow(qapp, tool):
    capture = Capture(_image(200, 120), 1.0)
    hollow = _ann(tool, (20, 20), (120, 90))
    filled = _ann(tool, (20, 20), (120, 90), fill=True)

    assert render_image(capture, [hollow]).pixelColor(70, 55) == QColor("white")
    assert _is_red(render_image(capture, [filled]).pixelColor(70, 55))


def test_filled_shape_can_hide_content_like_a_redaction(qapp):
    capture = Capture(_image(100, 60, "black"), 1.0)
    cover = _ann(Tool.RECTANGLE, (5, 5), (95, 55), color="#ffffff", fill=True)

    out = render_image(capture, [cover])

    assert out.pixelColor(50, 30) == QColor("white")


def test_filled_shape_hit_test_covers_the_whole_area_but_hollow_only_the_edge(qapp):
    hollow = _ann(Tool.RECTANGLE, (20, 20), (100, 80))
    filled = _ann(Tool.RECTANGLE, (20, 20), (100, 80), fill=True)
    assert not hit_test(hollow, QPoint(60, 50)) and hit_test(filled, QPoint(60, 50))
    assert not hit_test(filled, QPoint(200, 150))

    hollow = _ann(Tool.ELLIPSE, (0, 0), (100, 60))
    filled = _ann(Tool.ELLIPSE, (0, 0), (100, 60), fill=True)
    assert not hit_test(hollow, QPoint(50, 30)) and hit_test(filled, QPoint(50, 30))
    assert not hit_test(filled, QPoint(150, 30))


def test_fill_default_applies_to_new_shapes(canvas):
    canvas.set_fill(True)
    canvas.set_tool(Tool.RECTANGLE)

    _drag(canvas, (20, 20), (90, 70))

    assert canvas.annotations[0].fill is True


def test_fill_changes_the_selected_shape_and_can_be_undone(canvas):
    canvas._add(_ann(Tool.ELLIPSE))
    canvas.selected = canvas.annotations[0]

    canvas.set_fill(True)
    assert canvas.annotations[0].fill is True
    canvas.undo()
    assert canvas.annotations[0].fill is False


def test_fill_does_not_touch_other_selected_elements(canvas):
    canvas._add(_ann(Tool.LINE))
    canvas.selected = canvas.annotations[0]
    steps = len(canvas._undo)

    canvas.set_fill(True)

    assert canvas.annotations[0].fill is False and len(canvas._undo) == steps


def test_shadow_of_a_filled_shape_is_a_dark_filled_copy(qapp):
    capture = Capture(_image(200, 120), 1.0)
    shape = _ann(Tool.RECTANGLE, (20, 20), (100, 70), fill=True, shadow=True)

    out = render_image(capture, [shape])

    shadow = out.pixelColor(104, 60)  # rechts hinter dem Rand (bis 102), noch im Schatten (bis 105)
    assert shadow.red() < 240 and abs(shadow.red() - shadow.green()) < 10


def test_properties_panel_shows_and_changes_fill(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    canvas = window._canvas
    canvas._add(_ann(Tool.RECTANGLE, fill=True))

    canvas.selected = canvas.annotations[0]
    assert window._fill_box.isChecked()

    window._fill_box.setChecked(False)
    assert canvas.annotations[0].fill is False
    canvas.selected = None
    assert window._fill_box.isChecked() == canvas.fill
    window.close()


# ===== Lupe ==============================================================================


def _dot_image() -> QImage:
    image = _image(200, 100)
    for x in range(95, 105):
        for y in range(45, 55):
            image.setPixelColor(x, y, QColor("red"))
    return image


def _count_red(image: QImage) -> int:
    return sum(
        1
        for x in range(image.width())
        for y in range(image.height())
        if _is_red(image.pixelColor(x, y))
    )


def test_magnify_patch_shows_the_area_under_the_center_larger(qapp):
    capture = Capture(_dot_image(), 1.0)
    rect = QRect(QPoint(60, 20), QPoint(140, 80))  # Mitte (100, 50)

    patch = make_magnify_patch(capture, rect, 2.0)

    assert patch.size() == rect.size()
    # Der rote Punkt (100 Pixel) wird doppelt so breit und hoch: etwa 400 Pixel.
    assert _count_red(patch) > 3 * 100 and _count_red(patch) < 5 * 100


def test_higher_factor_magnifies_more(qapp):
    capture = Capture(_dot_image(), 1.0)
    rect = QRect(QPoint(60, 20), QPoint(140, 80))

    low = _count_red(make_magnify_patch(capture, rect, 2.0))
    high = _count_red(make_magnify_patch(capture, rect, 4.0))

    assert high > 3 * low


def test_factor_is_limited_to_a_sensible_range(qapp):
    capture = Capture(_dot_image(), 1.0)
    rect = QRect(QPoint(60, 20), QPoint(140, 80))

    assert _count_red(make_magnify_patch(capture, rect, 0.1)) == _count_red(
        make_magnify_patch(capture, rect, MIN_FACTOR)
    )
    assert _count_red(make_magnify_patch(capture, rect, 99)) == _count_red(
        make_magnify_patch(capture, rect, MAX_FACTOR)
    )


def test_part_of_the_lens_outside_the_image_stays_transparent(qapp):
    capture = Capture(_image(200, 100, "red"), 1.0)
    rect = QRect(QPoint(-40, 20), QPoint(40, 80))  # Mitte liegt am linken Bildrand

    patch = make_magnify_patch(capture, rect, 2.0)

    assert patch.pixelColor(5, 30).alpha() == 0  # links außerhalb: durchsichtig, nicht gestreckt
    assert _is_red(patch.pixelColor(75, 30))


def test_dragging_a_lens_creates_it_with_a_live_preview(canvas):
    canvas.set_tool(Tool.MAGNIFY)
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(40, 40))
    QTest.mouseMove(canvas, QPoint(120, 100))
    assert canvas._draft is not None and canvas._draft.patch is not None  # schon beim Ziehen sichtbar
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(120, 100))

    [lens] = canvas.annotations
    assert lens.tool is Tool.MAGNIFY and lens.factor == DEFAULT_FACTOR and lens.patch is not None


def test_new_lens_uses_the_factor_from_the_panel_default(canvas):
    canvas.set_magnify_factor(4.0)
    canvas.set_tool(Tool.MAGNIFY)

    _drag(canvas, (40, 40), (120, 100))

    assert canvas.annotations[0].factor == 4.0


def test_moving_a_lens_changes_what_it_magnifies(qapp):
    image = _image(300, 100)
    for x in range(300):
        for y in range(100):
            image.setPixelColor(x, y, QColor("red") if x < 150 else QColor("blue"))
    canvas = Canvas(Capture(image, 1.0))
    lens = _ann(Tool.MAGNIFY, (20, 20), (80, 70))
    canvas._add(lens)
    update_patch(canvas.capture, lens)
    canvas.set_tool(Tool.SELECT)
    assert _is_red(lens.patch.pixelColor(30, 25))

    _drag(canvas, (50, 45), (230, 45))  # die Lupe um 180 Pixel nach rechts schieben

    assert _is_blue(canvas.annotations[0].patch.pixelColor(30, 25))


def test_changing_the_factor_of_a_selected_lens_updates_it_and_is_undoable(canvas):
    canvas.capture.image.fill(QColor("white"))
    lens = _ann(Tool.MAGNIFY, (60, 40), (140, 100))
    canvas._add(lens)
    update_patch(canvas.capture, lens)
    canvas.selected = lens
    before = lens.patch.copy()

    canvas.set_magnify_factor(5.0)

    assert lens.factor == 5.0 and lens.patch is not None
    canvas.undo()
    assert canvas.annotations[0].factor == DEFAULT_FACTOR


def test_factor_panel_follows_the_selected_lens(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    canvas = window._canvas
    lens = _ann(Tool.MAGNIFY, factor=3.5)
    canvas._add(lens)

    canvas.selected = lens
    assert window._factor_spin.value() == 3.5

    window._factor_spin.setValue(6.0)
    assert canvas.annotations[0].factor == 6.0
    canvas.selected = None
    assert window._factor_spin.value() == canvas.magnify_factor
    window.close()


def test_lens_is_drawn_with_a_border_and_its_magnified_content(qapp):
    capture = Capture(_dot_image(), 1.0)
    lens = _ann(Tool.MAGNIFY, (60, 20), (140, 80), color="#0000ff", stroke=4)
    update_patch(capture, lens)

    out = render_image(capture, [lens])

    assert _is_blue(out.pixelColor(60, 50))  # Rand der Lupe
    assert _is_red(out.pixelColor(107, 50))  # vergrößerter Punkt (90–110), jenseits des Originals (95–105)


def test_shadow_of_a_lens_is_dark_and_does_not_repeat_the_magnified_image(qapp):
    capture = Capture(_dot_image(), 1.0)
    lens = _ann(Tool.MAGNIFY, (60, 20), (140, 80), color="#0000ff", shadow=True)
    update_patch(capture, lens)

    out = render_image(capture, [lens])

    shadow = out.pixelColor(143, 50)  # rechts neben der Lupe
    assert shadow.red() < 245 and not _is_red(shadow) and abs(shadow.red() - shadow.green()) < 10


def test_lens_hit_test_and_handles_behave_like_other_boxes(qapp):
    from snagit_tool.editor import handle_at

    lens = _ann(Tool.MAGNIFY, (20, 20), (100, 80))
    assert hit_test(lens, QPoint(60, 50)) and not hit_test(lens, QPoint(150, 50))
    assert handle_at(lens, QPoint(100, 80)) == "br"


def test_lens_follows_when_the_image_is_resized(qapp):
    canvas = Canvas(Capture(_dot_image(), 1.0))
    lens = _ann(Tool.MAGNIFY, (60, 20), (140, 80))
    canvas._add(lens)
    update_patch(canvas.capture, lens)

    canvas.resize_image(50)

    assert canvas.annotations[0].patch.size() == QSize(41, 31)


def test_lens_and_fill_survive_the_project_file(qapp, tmp_path):
    capture = Capture(_dot_image(), 1.0)
    lens = _ann(Tool.MAGNIFY, (60, 20), (140, 80), factor=3.0)
    box = _ann(Tool.RECTANGLE, (5, 5), (30, 30), fill=True)
    path = tmp_path / "x.snagitx"

    save_project(path, Project(capture, [lens, box]))
    loaded = load_project(path)

    assert loaded.annotations[0].factor == 3.0 and loaded.annotations[1].fill is True
    assert loaded.annotations[0].patch is not None  # aus dem Originalbild neu berechnet
    assert annotation_from_dict(annotation_to_dict(lens)).factor == 3.0


def test_stored_factor_outside_the_range_is_clamped_on_load(qapp):
    data = annotation_to_dict(_ann(Tool.MAGNIFY, factor=4.0))
    data["factor"] = 900

    assert annotation_from_dict(data).factor == MAX_FACTOR


def test_patch_tools_are_blur_and_magnify():
    assert set(PATCH_TOOLS) == {Tool.BLUR, Tool.MAGNIFY}


# ===== Radierer ===========================================================================


def _alpha(canvas, x, y) -> int:
    return canvas.capture.image.pixelColor(x, y).alpha()


def test_eraser_makes_the_dragged_path_transparent_and_nothing_else(canvas):
    canvas.set_tool(Tool.ERASER)

    _drag(canvas, (50, 100), (150, 100))

    assert _alpha(canvas, 100, 100) == 0 and _alpha(canvas, 60, 100) == 0
    assert _alpha(canvas, 100, 100 + 20) == 255  # weit genug entfernt: unberührt
    assert _alpha(canvas, 40, 100) == 255 and _alpha(canvas, 170, 100) == 255
    assert canvas.annotations == [] and canvas.selected is None


def test_eraser_width_follows_the_stroke_and_has_a_minimum(canvas):
    canvas.set_stroke(10)
    assert canvas.eraser_width() == 10 * ERASER_FACTOR
    canvas.set_stroke(1)
    assert canvas.eraser_width() == 6


def test_wider_stroke_erases_a_wider_band(qapp):
    narrow = Canvas(Capture(_image(), 1.0))
    wide = Canvas(Capture(_image(), 1.0))
    narrow.set_stroke(2)
    wide.set_stroke(20)
    for c in (narrow, wide):
        c.set_tool(Tool.ERASER)
        _drag(c, (50, 100), (150, 100))

    assert _alpha(narrow, 100, 100 + 15) == 255
    assert _alpha(wide, 100, 100 + 15) == 0


def test_click_without_moving_erases_a_dot(canvas):
    canvas.set_tool(Tool.ERASER)

    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))

    assert _alpha(canvas, 100, 100) == 0 and _alpha(canvas, 100, 100 + 20) == 255


def test_each_erase_stroke_is_one_undo_step(canvas):
    canvas.set_tool(Tool.ERASER)
    _drag(canvas, (50, 50), (150, 50))
    _drag(canvas, (50, 150), (150, 150))
    assert _alpha(canvas, 100, 50) == 0 and _alpha(canvas, 100, 150) == 0

    canvas.undo()
    assert _alpha(canvas, 100, 50) == 0 and _alpha(canvas, 100, 150) == 255
    canvas.undo()
    assert _alpha(canvas, 100, 50) == 255
    canvas.redo()
    assert _alpha(canvas, 100, 50) == 0


def test_eraser_works_on_an_opaque_image_format(qapp):
    canvas = Canvas(Capture(_image(fmt=QImage.Format.Format_RGB32), 1.0))
    canvas.set_tool(Tool.ERASER)

    _drag(canvas, (50, 100), (150, 100))

    assert canvas.capture.image.format() == QImage.Format.Format_ARGB32
    assert _alpha(canvas, 100, 100) == 0


def test_eraser_uses_device_pixels_on_scaled_screens(qapp):
    canvas = Canvas(Capture(_image(400, 200), 2.0))  # 200 × 100 logische Pixel
    canvas.set_tool(Tool.ERASER)

    _drag(canvas, (50, 50), (90, 50))

    assert _alpha(canvas, 140, 100) == 0  # logisch (70, 50) = Gerätepixel (140, 100)
    assert _alpha(canvas, 140, 100 + 40) == 255


def test_transparent_areas_show_a_checkerboard_instead_of_the_old_content(qapp):
    canvas = Canvas(Capture(_image(100, 60, "red"), 1.0))
    canvas.set_tool(Tool.ERASER)
    canvas.set_stroke(10)
    _drag(canvas, (10, 30), (90, 30))

    shown = canvas.grab().toImage()

    colors = {shown.pixelColor(x, 30).name() for x in range(20, 80)}
    assert not any(_is_red(QColor(c)) for c in colors)
    assert "#ffffff" in colors and "#cfcfcf" in colors  # beide Felder des Schachbretts
    assert _is_red(shown.pixelColor(50, 5))  # unberührter Rest bleibt rot


def test_export_keeps_transparency_and_jpeg_flattens_it_to_white(canvas):
    canvas.capture.image.fill(QColor("red"))
    canvas.set_tool(Tool.ERASER)
    _drag(canvas, (50, 100), (150, 100))

    exported = canvas.export_image()

    assert exported.pixelColor(100, 100).alpha() == 0
    assert flatten_on_white(exported).pixelColor(100, 100) == QColor("white")


def test_blur_and_lens_are_recomputed_after_erasing_under_them(canvas):
    canvas.capture.image.fill(QColor("red"))
    lens = _ann(Tool.MAGNIFY, (60, 40), (140, 100))
    canvas._add(lens)
    update_patch(canvas.capture, lens)
    assert lens.patch.pixelColor(40, 30).alpha() == 255
    canvas.set_tool(Tool.ERASER)
    canvas.set_stroke(30)

    _drag(canvas, (50, 70), (150, 70))

    assert canvas.annotations[0].patch.pixelColor(40, 30).alpha() == 0


def test_erased_image_survives_the_project_file_and_shows_the_checkerboard_again(qapp, tmp_path):
    window = EditorWindow(Capture(_image(120, 80, "red"), 1.0))
    canvas = window._canvas
    canvas.set_tool(Tool.ERASER)
    _drag(canvas, (10, 40), (110, 40))
    path = tmp_path / "radiert.snagitx"
    save_project(path, window.current_project())
    window.close()

    project = load_project(path)
    reopened = EditorWindow(project.capture, project=project, project_path=path)

    assert project.transparent is True
    assert reopened._canvas.has_transparency is True
    assert reopened._canvas.capture.image.pixelColor(60, 40).alpha() == 0
    reopened.close()


def test_normal_project_is_not_marked_transparent(qapp, tmp_path):
    path = tmp_path / "normal.snagitx"
    save_project(path, Project(Capture(_image(50, 50), 1.0)))
    assert load_project(path).transparent is False


def test_erasing_counts_as_a_change(qapp):
    window = EditorWindow(Capture(_image(), 1.0))
    window._canvas.set_tool(Tool.ERASER)
    _drag(window._canvas, (50, 50), (100, 50))
    assert window.has_unsaved_changes()
    window.close()


# ===== Elemente kopieren, einfügen, ordnen ===================================================


def _text(text="Notiz", **kwargs):
    return _ann(Tool.TEXT, (40, 60), (40, 60), text=text, font_size=18, **kwargs)


def test_copy_puts_the_element_into_the_clipboard_for_other_windows(canvas):
    note = _text("Ärger mit Größe")
    canvas._add(note)
    canvas.selected = note

    assert canvas.copy_selected() is True

    mime = QGuiApplication.clipboard().mimeData()
    assert mime.hasFormat(CLIPBOARD_MIME)
    assert mime.text() == "Ärger mit Größe"  # Text lässt sich auch anderswo einfügen
    [element] = canvas.clipboard_elements()
    assert element == note
    assert element is not note  # eine Kopie, nicht dasselbe Objekt


def test_copy_without_selection_does_nothing(canvas):
    assert canvas.copy_selected() is False
    assert not _clip_has_elements()


def test_paste_adds_a_shifted_selected_copy_and_repeats_with_growing_offset(canvas):
    original = _ann(Tool.RECTANGLE, (20, 20), (80, 60))
    canvas._add(original)
    canvas.selected = original
    canvas.copy_selected()

    assert canvas.paste() is True
    first = canvas.annotations[1]
    assert first.start == QPoint(20 + PASTE_OFFSET, 20 + PASTE_OFFSET) and canvas.selected is first

    canvas.paste()
    assert canvas.annotations[2].start == QPoint(20 + 2 * PASTE_OFFSET, 20 + 2 * PASTE_OFFSET)
    assert original.start == QPoint(20, 20)  # das Original bleibt


def test_a_new_copy_restarts_the_offset_relative_to_the_copied_element(canvas):
    original = _ann(Tool.RECTANGLE, (20, 20), (80, 60))
    canvas._add(original)
    canvas.selected = original
    canvas.copy_selected()
    canvas.paste()
    canvas.paste()  # liegt jetzt bei +2 × Versatz und ist ausgewählt
    second = canvas.annotations[-1]
    assert second.start == QPoint(20 + 2 * PASTE_OFFSET, 20 + 2 * PASTE_OFFSET)

    canvas.copy_selected()  # kopiert dieses Element, der Zähler beginnt neu
    canvas.paste()

    assert canvas.annotations[-1].start == second.start + QPoint(PASTE_OFFSET, PASTE_OFFSET)


def test_paste_at_a_position_puts_the_top_left_corner_there(canvas):
    original = _ann(Tool.RECTANGLE, (20, 20), (80, 60))
    canvas._add(original)
    canvas.selected = original
    canvas.copy_selected()

    canvas.paste(at=QPoint(150, 120))

    pasted = canvas.annotations[-1]
    assert annotation_bounds(pasted).topLeft() == QPoint(150, 120)
    assert pasted.end - pasted.start == original.end - original.start  # Größe bleibt


def test_paste_works_in_another_editor_window_and_recomputes_image_dependent_parts(qapp):
    source = Canvas(Capture(_image(200, 100, "red"), 1.0))
    lens = _ann(Tool.MAGNIFY, (20, 20), (80, 60))
    source._add(lens)
    update_patch(source.capture, lens)
    source.selected = lens
    source.copy_selected()

    target = Canvas(Capture(_image(200, 100, "blue"), 1.0))  # anderes Bild
    assert target.paste() is True

    pasted = target.annotations[0]
    assert _is_blue(pasted.patch.pixelColor(10, 10))  # zeigt das Bild des Ziels, nicht das der Quelle


def test_cut_removes_the_element_and_paste_brings_it_back(canvas):
    note = _text()
    canvas._add(note)
    canvas.selected = note

    assert canvas.cut_selected() is True
    assert canvas.annotations == []

    canvas.paste()
    assert [a.text for a in canvas.annotations] == ["Notiz"]
    canvas.undo()
    canvas.undo()
    assert [a.text for a in canvas.annotations] == ["Notiz"]  # Ausschneiden ist rückgängig machbar


def test_duplicate_makes_a_shifted_copy_without_touching_the_clipboard(canvas):
    canvas.set_tool(Tool.SELECT)
    original = _ann(Tool.ELLIPSE, (30, 30), (90, 70), fill=True)
    canvas._add(original)
    canvas.selected = original
    QGuiApplication.clipboard().setText("bleibt")

    assert canvas.duplicate_selected() is True

    copy = canvas.annotations[1]
    assert copy.start == QPoint(30 + PASTE_OFFSET, 30 + PASTE_OFFSET) and copy.fill is True
    assert canvas.selected is copy
    assert QGuiApplication.clipboard().text() == "bleibt"
    canvas.undo()
    assert len(canvas.annotations) == 1


def test_duplicated_step_numbers_stay_consecutive(canvas):
    first = _ann(Tool.STEP, (30, 30), (30, 30), text="1")
    canvas._add(first)
    canvas._add(_ann(Tool.STEP, (80, 30), (80, 30), text="2"))
    canvas.selected = first

    canvas.duplicate_selected()

    assert [a.text for a in canvas.annotations] == ["1", "2", "3"]


def test_paste_without_usable_clipboard_data_changes_nothing(canvas):
    assert canvas.paste() is False  # leer

    QGuiApplication.clipboard().setImage(_image(20, 20))
    assert canvas.paste() is False  # nur ein Bild

    for broken in (b"keine json", b'{"a": 1}', b'[{"tool": "ARROW"}]', b"[1, 2]"):
        mime = QMimeData()
        mime.setData(CLIPBOARD_MIME, QByteArray(broken))
        QGuiApplication.clipboard().setMimeData(mime)
        assert canvas.clipboard_elements() == []
        assert canvas.paste() is False
    assert canvas.annotations == [] and not canvas._undo


def test_paste_is_undoable_in_one_step(canvas):
    original = _ann(Tool.LINE)
    canvas._add(original)
    canvas.selected = original
    canvas.copy_selected()
    canvas.paste()

    canvas.undo()

    assert len(canvas.annotations) == 1


def test_clipboard_data_is_plain_json_of_the_project_format(canvas):
    original = _ann(Tool.ARROW, (5, 6), (70, 80), color="#80336699", shadow=True)
    canvas._add(original)
    canvas.selected = original
    canvas.copy_selected()

    raw = bytes(QGuiApplication.clipboard().mimeData().data(CLIPBOARD_MIME)).decode("utf-8")

    assert json.loads(raw) == [annotation_to_dict(original)]


def test_bring_to_front_and_send_to_back_change_the_stacking_order(canvas):
    a, b, c = (_ann(Tool.RECTANGLE, (i * 10, 10), (i * 10 + 40, 50)) for i in range(3))
    for item in (a, b, c):
        canvas._add(item)
    canvas.selected = a

    def order():
        return [x.start.x() for x in canvas.annotations]  # a liegt bei 0, b bei 10, c bei 20

    assert canvas.bring_to_front() is True
    assert order() == [10, 20, 0]
    assert canvas.bring_to_front() is False  # liegt schon vorn

    assert canvas.send_to_back() is True
    assert order() == [0, 10, 20]
    assert canvas.send_to_back() is False

    canvas.undo()
    assert order() == [10, 20, 0]
    canvas.undo()
    assert order() == [0, 10, 20]  # wieder die Ausgangsreihenfolge


def test_reordering_without_selection_does_nothing(canvas):
    canvas._add(_ann(Tool.LINE))
    assert canvas.bring_to_front() is False and canvas.send_to_back() is False


# ----- Rechtsklick-Menü ---------------------------------------------------------------------


def _menu_actions(menu):
    return {a.text().split("\t")[0]: a for a in menu.actions() if a.text()}


def test_context_menu_on_an_element_selects_it_and_offers_all_actions(canvas):
    box = _ann(Tool.RECTANGLE, (20, 20), (100, 80), fill=True)
    canvas._add(box)

    menu = canvas.build_context_menu(QPoint(60, 50))

    actions = _menu_actions(menu)
    assert canvas.selected is box
    assert set(actions) == {
        "Kopieren", "Ausschneiden", "Duplizieren", "Einfügen", "Nach vorn", "Nach hinten", "Löschen",
    }  # fmt: skip
    assert actions["Kopieren"].isEnabled() and actions["Löschen"].isEnabled()
    assert not actions["Einfügen"].isEnabled()  # noch nichts kopiert


def test_context_menu_on_empty_area_only_allows_paste_when_something_was_copied(canvas):
    box = _ann(Tool.RECTANGLE, (20, 20), (100, 80), fill=True)
    canvas._add(box)
    canvas.selected = box
    canvas.copy_selected()

    menu = canvas.build_context_menu(QPoint(250, 180))

    actions = _menu_actions(menu)
    assert canvas.selected is None
    assert actions["Einfügen"].isEnabled()
    assert not any(actions[n].isEnabled() for n in ("Kopieren", "Ausschneiden", "Duplizieren", "Löschen"))


def test_context_menu_paste_uses_the_click_position(canvas):
    box = _ann(Tool.RECTANGLE, (20, 20), (100, 80), fill=True)
    canvas._add(box)
    canvas.selected = box
    canvas.copy_selected()

    _menu_actions(canvas.build_context_menu(QPoint(200, 140)))["Einfügen"].trigger()

    assert annotation_bounds(canvas.annotations[-1]).topLeft() == QPoint(200, 140)


def test_context_menu_entries_run_the_matching_operations(canvas):
    a = _ann(Tool.RECTANGLE, (20, 20), (100, 80), fill=True)
    b = _ann(Tool.RECTANGLE, (150, 20), (200, 80), fill=True)
    canvas._add(a)
    canvas._add(b)

    _menu_actions(canvas.build_context_menu(QPoint(60, 50)))["Nach vorn"].trigger()
    assert canvas.annotations[-1] is a

    _menu_actions(canvas.build_context_menu(QPoint(60, 50)))["Duplizieren"].trigger()
    assert len(canvas.annotations) == 3

    _menu_actions(canvas.build_context_menu(QPoint(60, 50)))["Löschen"].trigger()
    assert len(canvas.annotations) == 2


def test_context_menu_works_with_zoom(canvas):
    canvas.set_zoom(2.0)
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (100, 80), fill=True))

    from PySide6.QtGui import QContextMenuEvent

    seen = []

    def fake_menu(pos):
        seen.append(pos)
        return _EmptyMenu(canvas)

    canvas.build_context_menu = fake_menu
    event = QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(120, 100), QPoint(120, 100))
    canvas.contextMenuEvent(event)

    assert seen == [QPoint(60, 50)]  # Bildschirmposition durch den Zoom geteilt


class _EmptyMenu:
    def __init__(self, parent):
        pass

    def exec(self, _pos):
        return None

    def deleteLater(self):
        pass


# ----- Tastenkürzel im Fenster ----------------------------------------------------------------


@pytest.fixture
def window(qapp):
    QGuiApplication.clipboard().clear()
    win = EditorWindow(Capture(_image(), 1.0))
    yield win
    win.close()


def test_ctrl_c_copies_the_selected_element_when_the_select_tool_is_active(window):
    canvas = window._canvas
    box = _ann(Tool.RECTANGLE)
    canvas._add(box)
    canvas.set_tool(Tool.SELECT)
    canvas.selected = box

    window._copy_smart()

    clip = QGuiApplication.clipboard()
    assert clip.mimeData().hasFormat(CLIPBOARD_MIME) and clip.image().isNull()
    assert "Element kopiert" in window.statusBar().currentMessage()


def test_ctrl_c_copies_the_whole_image_without_a_selected_element(window):
    window._canvas._add(_ann(Tool.RECTANGLE))
    window._canvas.set_tool(Tool.SELECT)

    window._copy_smart()

    assert QGuiApplication.clipboard().image().size() == QSize(300, 200)


def test_ctrl_c_copies_the_image_when_another_tool_is_active_even_with_a_selection(window):
    canvas = window._canvas
    note = _text()
    canvas._add(note)
    canvas.set_tool(Tool.TEXT)
    canvas.selected = note

    window._copy_smart()

    assert not QGuiApplication.clipboard().image().isNull()


def test_ctrl_x_v_and_d_work_through_the_window(window):
    canvas = window._canvas
    box = _ann(Tool.RECTANGLE, (20, 20), (80, 60))
    canvas._add(box)
    canvas.set_tool(Tool.SELECT)
    canvas.selected = box

    window._duplicate_element()
    assert len(canvas.annotations) == 2

    window._cut_element()
    assert len(canvas.annotations) == 1
    assert "ausgeschnitten" in window.statusBar().currentMessage()

    window._paste_element()
    assert len(canvas.annotations) == 2
    assert window.statusBar().currentMessage() == "Element eingefügt"


def test_paste_shortcut_explains_when_nothing_can_be_pasted(window):
    window._paste_element()

    assert "kein kopiertes Element" in window.statusBar().currentMessage()


def test_cut_and_duplicate_need_the_select_tool(window):
    canvas = window._canvas
    note = _text()
    canvas._add(note)
    canvas.set_tool(Tool.TEXT)
    canvas.selected = note

    window._cut_element()
    window._duplicate_element()

    assert len(canvas.annotations) == 1


def test_shortcuts_are_registered_on_the_window(window):
    shortcuts = {a.shortcut().toString() for a in window.actions()}
    assert {"Ctrl+C", "Ctrl+X", "Ctrl+V", "Ctrl+D", "F2"} <= shortcuts


# ===== Werkzeugleiste =======================================================================


def test_new_tools_appear_in_the_toolbar_with_glyphs(window):
    labels = [a.text() for a in window.findChildren(type(window._copy_action))]
    assert any("Lupe" in text for text in labels) and any("Radierer" in text for text in labels)
    assert all(tool in TOOL_GLYPHS for tool in Tool)  # jedes Werkzeug hat ein Zeichen in der Leiste


def test_the_eraser_and_lens_can_be_picked_from_the_toolbar(window):
    for name, tool in (("Lupe", Tool.MAGNIFY), ("Radierer", Tool.ERASER)):
        action = next(a for a in window.findChildren(type(window._copy_action)) if name in a.text())
        action.trigger()
        assert window._canvas.tool is tool
