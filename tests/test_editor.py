import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtCore import QPoint, QRect, QSize, Qt  # noqa: E402
from PySide6.QtGui import QAction, QColor, QGuiApplication, QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402

from snagit_tool.capture import Snapshot  # noqa: E402
from snagit_tool.editor import (  # noqa: E402
    Annotation,
    Canvas,
    Capture,
    Effects,
    EditorWindow,
    Tool,
    apply_effects,
    constrain,
    flatten_on_white,
    handle_at,
    hit_test,
    make_blur_patch,
    render_image,
    resize_with_handle,
    step_radius,
)


def _ann(tool, start, end, stroke=4, text=""):
    return Annotation(tool, QColor("red"), stroke, QPoint(*start), QPoint(*end), text)


def _is_red(pixel):
    return pixel.red() > 200 and pixel.green() < 80


@pytest.fixture
def canvas(qapp):
    return Canvas(Capture(_white(300, 200), 1.0))


def _white(width: int, height: int) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    return image


def test_render_keeps_image_size_and_draws_rectangle():
    capture = Capture(_white(200, 100), 1.0)
    annotation = Annotation(
        Tool.RECTANGLE, QColor("red"), 4, QPoint(10, 10), QPoint(50, 50)
    )

    out = render_image(capture, [annotation])

    assert out.size() == capture.image.size()
    pixel = out.pixelColor(10, 30)
    assert pixel.red() > 200 and pixel.green() < 80


def test_render_scales_annotations_with_device_pixel_ratio():
    capture = Capture(_white(400, 200), 2.0)
    annotation = Annotation(
        Tool.RECTANGLE, QColor("red"), 4, QPoint(10, 10), QPoint(50, 50)
    )

    out = render_image(capture, [annotation])

    pixel = out.pixelColor(20, 60)
    assert pixel.red() > 200 and pixel.green() < 80


def test_blur_patch_matches_rect_size():
    capture = Capture(_white(300, 200), 1.0)

    patch = make_blur_patch(capture, QRect(20, 30, 60, 40))

    assert patch.size() == QSize(60, 40)


def test_snapshot_crop_uses_origin_and_scale():
    snapshot = Snapshot(
        image=_white(400, 200),
        origin=QPoint(100, 50),
        geometry=QRect(100, 50, 200, 100),
        scale=2.0,
    )

    capture = snapshot.crop(QRect(110, 60, 20, 10))

    assert capture.image.size() == QSize(40, 20)
    assert capture.scale == 2.0


def test_render_ellipse_and_line_and_step(qapp):
    capture = Capture(_white(200, 120), 1.0)
    ellipse = _ann(Tool.ELLIPSE, (10, 10), (90, 50))
    line = _ann(Tool.LINE, (100, 100), (180, 100))
    step = _ann(Tool.STEP, (150, 40), (150, 40), text="1")

    out = render_image(capture, [ellipse, line, step])

    assert _is_red(out.pixelColor(50, 10))
    assert out.pixelColor(50, 30).red() > 240 and out.pixelColor(50, 30).green() > 240
    assert _is_red(out.pixelColor(140, 100))
    assert _is_red(out.pixelColor(150 + step_radius(4) - 3, 40))


def test_hit_test_outline_vs_fill(qapp):
    rect = _ann(Tool.RECTANGLE, (20, 20), (100, 80))
    assert hit_test(rect, QPoint(20, 50))
    assert not hit_test(rect, QPoint(60, 50))

    highlight = _ann(Tool.HIGHLIGHT, (20, 20), (100, 80))
    assert hit_test(highlight, QPoint(60, 50))
    assert not hit_test(highlight, QPoint(150, 50))

    ellipse = _ann(Tool.ELLIPSE, (0, 0), (100, 60))
    assert hit_test(ellipse, QPoint(50, 0))
    assert not hit_test(ellipse, QPoint(50, 30))

    line = _ann(Tool.LINE, (0, 0), (100, 0))
    assert hit_test(line, QPoint(50, 3))
    assert not hit_test(line, QPoint(50, 30))

    step = _ann(Tool.STEP, (50, 50), (50, 50), text="1")
    assert hit_test(step, QPoint(55, 50))
    assert not hit_test(step, QPoint(120, 50))

    text = _ann(Tool.TEXT, (10, 40), (10, 40), text="Hallo")
    assert hit_test(text, QPoint(12, 35))
    assert not hit_test(text, QPoint(250, 150))


def test_constrain_snaps_lines_and_squares_boxes():
    snapped = constrain(Tool.LINE, QPoint(0, 0), QPoint(100, 10))
    assert snapped.y() == 0 and snapped.x() > 90

    diagonal = constrain(Tool.ARROW, QPoint(0, 0), QPoint(50, 40))
    assert abs(diagonal.x() - diagonal.y()) <= 1

    square = constrain(Tool.RECTANGLE, QPoint(10, 10), QPoint(60, 30))
    assert square == QPoint(60, 60)
    assert constrain(Tool.RECTANGLE, QPoint(10, 10), QPoint(-20, 0)) == QPoint(-20, -20)
    assert constrain(Tool.TEXT, QPoint(0, 0), QPoint(7, 3)) == QPoint(7, 3)


def test_undo_redo_roundtrip(canvas):
    canvas._add(_ann(Tool.RECTANGLE, (10, 10), (50, 50)))
    canvas._add(_ann(Tool.LINE, (10, 10), (50, 50)))
    assert len(canvas.annotations) == 2

    canvas.undo()
    assert [a.tool for a in canvas.annotations] == [Tool.RECTANGLE]
    canvas.redo()
    assert [a.tool for a in canvas.annotations] == [Tool.RECTANGLE, Tool.LINE]

    canvas.undo()
    canvas._add(_ann(Tool.ELLIPSE, (0, 0), (20, 20)))
    canvas.redo()  # Redo-Verlauf wurde durch neue Aktion verworfen
    assert [a.tool for a in canvas.annotations] == [Tool.RECTANGLE, Tool.ELLIPSE]


def test_crop_shifts_annotations_and_undo_restores(canvas):
    canvas._add(_ann(Tool.RECTANGLE, (60, 50), (100, 90)))

    assert canvas.apply_crop(QRect(50, 40, 120, 100))

    assert canvas.capture.image.size() == QSize(120, 100)
    assert canvas.size() == QSize(120, 100)
    moved = canvas.annotations[0]
    assert moved.start == QPoint(10, 10) and moved.end == QPoint(50, 50)

    canvas.undo()
    assert canvas.capture.image.size() == QSize(300, 200)
    assert canvas.annotations[0].start == QPoint(60, 50)


def test_crop_rejects_empty_area(canvas):
    assert not canvas.apply_crop(QRect(500, 500, 20, 20))
    assert canvas.capture.image.size() == QSize(300, 200)


def test_step_numbers_count_up(canvas):
    canvas.set_tool(Tool.STEP)
    for x in (30, 80, 130):
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(x, 50))

    assert [a.text for a in canvas.annotations] == ["1", "2", "3"]


def test_select_drag_moves_annotation_and_undo_reverts(canvas):
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (100, 80)))
    canvas.set_tool(Tool.SELECT)

    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 50))
    QTest.mouseMove(canvas, QPoint(40, 70))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(40, 70))

    moved = canvas.annotations[0]
    assert moved.start == QPoint(40, 40) and moved.end == QPoint(120, 100)
    assert canvas.selected is moved

    canvas.undo()
    assert canvas.annotations[0].start == QPoint(20, 20)


def test_delete_and_recolor_selected(canvas):
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (100, 80)))
    canvas.set_tool(Tool.SELECT)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 50))

    canvas.set_color(QColor("blue"))
    assert canvas.annotations[0].color == QColor("blue")
    canvas.undo()
    assert canvas.annotations[0].color == QColor("red")

    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 50))
    canvas.delete_selected()
    assert canvas.annotations == []
    canvas.undo()
    assert len(canvas.annotations) == 1


def test_handles_exist_for_lines_and_boxes_only(qapp):
    rect = _ann(Tool.RECTANGLE, (20, 20), (100, 80))
    assert handle_at(rect, QPoint(100, 80)) == "br"
    assert handle_at(rect, QPoint(21, 19)) == "tl"
    assert handle_at(rect, QPoint(60, 50)) is None

    line = _ann(Tool.LINE, (0, 0), (50, 50))
    assert handle_at(line, QPoint(50, 50)) == "end"

    step = _ann(Tool.STEP, (50, 50), (50, 50), text="1")
    assert handle_at(step, QPoint(50, 50)) is None


def test_resize_with_handle_moves_only_dragged_corner():
    rect = _ann(Tool.RECTANGLE, (20, 20), (100, 80))
    resize_with_handle(rect, "br", QPoint(150, 120))
    assert rect.start == QPoint(20, 20) and rect.end == QPoint(150, 120)
    resize_with_handle(rect, "tl", QPoint(10, 5))
    assert rect.start == QPoint(10, 5) and rect.end == QPoint(150, 120)
    resize_with_handle(rect, "tr", QPoint(160, 15))
    assert rect.start == QPoint(10, 15) and rect.end == QPoint(160, 120)


def test_drag_handle_resizes_selected_and_undo_reverts(canvas):
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (100, 80)))
    canvas.set_tool(Tool.SELECT)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 50))
    assert canvas.selected is not None

    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(100, 80))
    QTest.mouseMove(canvas, QPoint(140, 120))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(140, 120))

    box = canvas.annotations[0]
    assert box.start == QPoint(20, 20) and box.end == QPoint(140, 120)
    canvas.undo()
    assert canvas.annotations[0].end == QPoint(100, 80)


def test_deleting_a_step_renumbers_the_rest(canvas):
    canvas.set_tool(Tool.STEP)
    for x in (30, 80, 130):
        QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(x, 50))
    canvas.set_tool(Tool.SELECT)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(80, 50))

    canvas.delete_selected()

    assert [a.text for a in canvas.annotations] == ["1", "2"]
    canvas.undo()
    assert [a.text for a in canvas.annotations] == ["1", "2", "3"]


def test_callout_draws_box_and_tail_and_is_hit(qapp):
    capture = Capture(_white(200, 120), 1.0)
    callout = _ann(Tool.CALLOUT, (20, 20), (120, 70), text="Hallo")

    out = render_image(capture, [callout])

    assert _is_red(out.pixelColor(25, 25))
    assert _is_red(out.pixelColor(40, 75))  # Sprechblasen-Zipfel unterhalb des Kastens
    assert hit_test(callout, QPoint(70, 45))
    assert not hit_test(callout, QPoint(150, 100))


def test_annotation_shadow_draws_offset_gray(qapp):
    capture = Capture(_white(200, 120), 1.0)
    plain = _ann(Tool.RECTANGLE, (20, 20), (100, 80))
    shadowed = _ann(Tool.RECTANGLE, (20, 20), (100, 80))
    shadowed.shadow = True

    without = render_image(capture, [plain])
    with_shadow = render_image(capture, [shadowed])

    assert without.pixelColor(103, 50).red() > 240
    assert with_shadow.pixelColor(103, 50).red() < 240


def test_effects_grow_image_and_flatten_removes_alpha(qapp):
    image = _white(100, 50)

    framed = apply_effects(image, Effects(border=True))
    assert framed.size() == QSize(104, 54)

    shadowed = apply_effects(image, Effects(shadow=True))
    assert shadowed.size().width() > 100 and shadowed.pixelColor(0, 0).alpha() == 0
    assert flatten_on_white(shadowed).pixelColor(0, 0) == QColor("white")

    both = apply_effects(image, Effects(border=True, shadow=True))
    assert both.width() > framed.width()


def test_resize_image_scales_image_and_annotations(canvas):
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (100, 80)))

    assert canvas.resize_image(50)

    assert canvas.capture.image.size() == QSize(150, 100)
    assert canvas.size() == QSize(150, 100)
    box = canvas.annotations[0]
    assert box.start == QPoint(10, 10) and box.end == QPoint(50, 40)
    canvas.undo()
    assert canvas.capture.image.size() == QSize(300, 200)
    assert not canvas.resize_image(100)


def test_selection_signal_and_properties_sync(qapp):
    window = EditorWindow(Capture(_white(300, 200), 1.0))
    canvas = window._canvas
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (100, 80), stroke=9))
    canvas.annotations[0].shadow = True
    canvas.set_tool(Tool.SELECT)

    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 50))
    assert window._stroke_spin.value() == 9
    assert window._shadow_box.isChecked()

    canvas.set_tool(Tool.ARROW)  # Auswahl weg -> Standardwerte
    assert window._stroke_spin.value() == canvas.stroke
    assert not window._shadow_box.isChecked()


def _drag(canvas, points, modifier=Qt.KeyboardModifier.NoModifier):
    first, *rest = points
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, modifier, first)
    for point in rest:
        QTest.mouseMove(canvas, point)
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, modifier, rest[-1])


def test_pen_collects_points_and_hit_tests_the_stroke(canvas):
    canvas.set_tool(Tool.PEN)
    _drag(canvas, [QPoint(10, 10), QPoint(30, 12), QPoint(50, 30), QPoint(80, 30)])

    stroke = canvas.annotations[0]
    assert stroke.tool is Tool.PEN
    assert stroke.points[0] == QPoint(10, 10) and stroke.points[-1] == QPoint(80, 30)
    assert len(stroke.points) >= 4
    assert hit_test(stroke, QPoint(65, 31))
    assert not hit_test(stroke, QPoint(65, 80))


def test_pen_click_without_drag_adds_nothing(canvas):
    canvas.set_tool(Tool.PEN)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(40, 40))
    assert canvas.annotations == []


def test_pen_with_shift_draws_straight_snapped_line(canvas):
    canvas.set_tool(Tool.PEN)
    _drag(
        canvas,
        [QPoint(10, 10), QPoint(30, 40), QPoint(100, 14)],
        Qt.KeyboardModifier.ShiftModifier,
    )

    stroke = canvas.annotations[0]
    assert len(stroke.points) == 2
    assert stroke.points[0].y() == stroke.points[1].y() == 10


def test_pen_renders_and_moves_with_all_points(canvas):
    canvas.set_tool(Tool.PEN)
    _drag(canvas, [QPoint(10, 50), QPoint(60, 50), QPoint(120, 50)])
    canvas.set_tool(Tool.SELECT)
    _drag(canvas, [QPoint(60, 50), QPoint(60, 90)])

    stroke = canvas.annotations[0]
    assert all(p.y() == 90 for p in stroke.points)
    out = canvas.export_image()
    assert _is_red(out.pixelColor(60, 90))
    assert out.pixelColor(60, 50).red() > 240 and out.pixelColor(60, 50).green() > 240

    canvas.undo()
    assert all(p.y() == 50 for p in canvas.annotations[0].points)


def test_crop_and_resize_transform_pen_points(canvas):
    canvas.set_tool(Tool.PEN)
    _drag(canvas, [QPoint(60, 60), QPoint(100, 60), QPoint(140, 100)])

    canvas.apply_crop(QRect(50, 50, 200, 100))
    assert canvas.annotations[0].points[0] == QPoint(10, 10)

    canvas.resize_image(50)
    assert canvas.annotations[0].points[0] == QPoint(5, 5)


def test_zoom_resizes_canvas_and_maps_mouse_to_image_coordinates(canvas):
    canvas.set_zoom(2.0)
    assert canvas.size() == QSize(600, 400)

    canvas.set_tool(Tool.STEP)
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(100, 60))
    assert canvas.annotations[0].start == QPoint(50, 30)

    canvas.set_zoom(100)
    assert canvas.zoom == 8.0
    canvas.set_zoom(0.0001)
    assert canvas.zoom == 0.1
    assert canvas.logical_size() == QSize(300, 200)  # Bildgröße bleibt unberührt


def test_zoom_does_not_change_export(canvas):
    canvas._add(_ann(Tool.RECTANGLE, (20, 20), (100, 80)))
    before = canvas.export_image()
    canvas.set_zoom(3.0)
    assert canvas.export_image() == before


def test_canvas_paints_annotations_in_logical_pixels_on_hidpi(qapp):
    # Aufnahme mit Skalierung 2: 400x200 Gerätepixel = 200x100 logische Pixel.
    canvas = Canvas(Capture(_white(400, 200), 2.0))
    canvas._add(_ann(Tool.RECTANGLE, (10, 10), (50, 50)))

    shown = canvas.grab().toImage()

    assert canvas.size() == QSize(200, 100)
    assert _is_red(shown.pixelColor(10, 30))  # linke Kante bei x=10, nicht bei 20


def test_window_zoom_keeps_point_and_fit_shrinks_large_images(qapp):
    window = EditorWindow(Capture(_white(3000, 2000), 1.0))
    window.resize(900, 600)
    window.show()
    qapp.processEvents()

    window._fit()
    assert 0.1 <= window._canvas.zoom < 0.5
    assert window._zoom_label.text() == f"{round(window._canvas.zoom * 100)} %"

    window._set_zoom_center(1.0)
    assert window._canvas.zoom == 1.0
    window._zoom_center(1)
    assert window._canvas.zoom == pytest.approx(1.25)
    window.close()


def test_copy_puts_image_on_clipboard_and_gives_feedback(qapp):
    QGuiApplication.clipboard().clear()
    window = EditorWindow(Capture(_white(120, 60), 1.0))
    window.show()

    window._copy()

    copied = QGuiApplication.clipboard().image()
    assert copied.size() == QSize(120, 60)
    assert "kopiert" in window.statusBar().currentMessage()
    assert window._copy_action.text() == "✓  Kopiert"
    window.close()


def test_copy_and_close_copies_then_closes_the_window(qapp):
    QGuiApplication.clipboard().clear()
    window = EditorWindow(Capture(_white(80, 40), 1.0))
    window.show()

    window._copy_and_close()

    assert not window.isVisible()
    assert QGuiApplication.clipboard().image().size() == QSize(80, 40)


def test_copy_includes_annotations(qapp):
    window = EditorWindow(Capture(_white(200, 100), 1.0))
    window._canvas._add(_ann(Tool.RECTANGLE, (10, 10), (50, 50)))

    window._copy()

    assert _is_red(QGuiApplication.clipboard().image().pixelColor(10, 30))
    window.close()


def test_editor_has_prominent_capture_and_copy_buttons(qapp):
    window = EditorWindow(Capture(_white(100, 50), 1.0))
    window.show()
    seen = []
    window.capture_requested.connect(lambda: seen.append(True))

    labels = {a.text(): a for a in window.findChildren(QAction)}
    labels["●  Neue Aufnahme"].trigger()

    assert seen == [True]
    assert "Kopieren" in labels
    assert "Kopieren && schließen" in labels  # "&&" zeigt Qt als einzelnes "&" an
    window.close()



def test_editor_library_button_opens_library_and_saving_is_labelled_clearly(qapp):
    window = EditorWindow(Capture(_white(100, 50), 1.0))
    window.show()
    seen = []
    window.library_requested.connect(lambda: seen.append(True))

    labels = {a.text(): a for a in window.findChildren(QAction)}
    labels["▤  Bibliothek"].trigger()

    assert seen == [True]
    assert "In Bibliothek speichern" in labels  # klar vom Öffnen unterscheidbar
    assert "In Bibliothek" not in labels
    window.close()
