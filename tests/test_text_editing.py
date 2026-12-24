import pytest
from PySide6.QtCore import QEvent, QPoint, QRect, Qt
from PySide6.QtGui import QColor, QFontMetrics, QImage, QKeyEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QWidget

from snagit_tool.editor import (
    Annotation,
    Canvas,
    Capture,
    EditorWindow,
    Tool,
    font_size_of,
    render_image,
    text_font,
    text_rect,
)
from snagit_tool.text_edit import OFFSET, InlineTextEdit

CTRL = Qt.KeyboardModifier.ControlModifier


def _white(width=300, height=200) -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    return image


def _is_red(color: QColor) -> bool:
    return color.red() > 200 and color.green() < 90


def _has_red(image: QImage, area: QRect) -> bool:
    return any(
        _is_red(image.pixelColor(x, y))
        for x in range(area.left(), area.right())
        for y in range(area.top(), area.bottom())
    )


@pytest.fixture
def canvas(qapp):
    return Canvas(Capture(_white(), 1.0))


def _type(canvas, text, commit=True):
    """Tippt `text` in das offene Eingabefeld (\\n = Enter) und übernimmt es mit Strg+Enter."""
    editor = canvas._editor
    assert editor is not None, "es ist kein Eingabefeld offen"
    for char in text:
        if char == "\n":
            QTest.keyClick(editor, Qt.Key.Key_Return)
        elif ord(char) < 128:
            QTest.keyClicks(editor, char)
        else:
            # QTest.keyClicks stürzt bei Umlauten ab (Fehler im Testwerkzeug); ein echtes
            # Tastenereignis mit Text verhält sich wie die Eingabe über die Tastatur.
            event = QKeyEvent(
                QEvent.Type.KeyPress, 0, Qt.KeyboardModifier.NoModifier, char
            )
            QApplication.sendEvent(editor, event)
    if commit:
        QTest.keyClick(editor, Qt.Key.Key_Return, CTRL)


def _click(canvas, x, y):
    QTest.mouseClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(x, y))


def _text_annotations(canvas):
    return [a for a in canvas.annotations if a.tool is Tool.TEXT]


def _plain_text(text, **kwargs) -> Annotation:
    return Annotation(Tool.TEXT, QColor("red"), 4, QPoint(10, 40), QPoint(10, 40), text, **kwargs)


# --- Neuer Text -----------------------------------------------------------------


def test_click_with_text_tool_opens_an_inline_field_instead_of_a_dialog(canvas):
    canvas.set_tool(Tool.TEXT)

    _click(canvas, 40, 50)

    assert canvas.is_editing_text()
    assert isinstance(canvas._editor, InlineTextEdit)
    assert canvas._editor.parent() is canvas  # sitzt direkt im Bild
    assert canvas.annotations == []  # noch nichts angelegt


def test_typed_text_is_added_where_the_click_was_and_stays_selected(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 40, 50)

    _type(canvas, "Hallo")

    [text] = _text_annotations(canvas)
    assert text.text == "Hallo"
    assert text_rect(text).topLeft() == QPoint(40, 50)  # obere linke Ecke = Klickstelle
    assert canvas.selected is text
    assert not canvas.is_editing_text()


def test_german_umlauts_and_special_characters_can_be_typed(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 20, 20)

    _type(canvas, "Größe: 5 € für Müller äöü ß")

    [text] = _text_annotations(canvas)
    assert text.text == "Größe: 5 € für Müller äöü ß"


def test_enter_makes_a_new_line_and_ctrl_enter_commits(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 20, 20)

    _type(canvas, "Zeile eins\nZeile zwei")

    [text] = _text_annotations(canvas)
    assert text.text == "Zeile eins\nZeile zwei"
    one_line = _plain_text("Zeile eins", font_size=text.font_size, bold=text.bold)
    assert text_rect(text).height() > text_rect(one_line).height()  # zwei Zeilen sind höher


def test_escape_discards_the_new_text(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 20, 20)
    _type(canvas, "verwerfen", commit=False)

    QTest.keyClick(canvas._editor, Qt.Key.Key_Escape)

    assert _text_annotations(canvas) == []
    assert not canvas.is_editing_text()


def test_empty_or_blank_text_adds_nothing(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 20, 20)
    _type(canvas, "   ")
    assert _text_annotations(canvas) == []

    _click(canvas, 20, 20)
    canvas.commit_edit()  # nichts getippt
    assert _text_annotations(canvas) == []


def test_clicking_elsewhere_commits_the_text_and_opens_the_next_field(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 20, 20)
    _type(canvas, "Erster", commit=False)

    _click(canvas, 150, 100)

    assert [a.text for a in _text_annotations(canvas)] == ["Erster"]
    assert canvas.is_editing_text()  # das nächste Feld ist schon offen
    canvas.commit_edit()


def test_new_text_can_be_undone_and_redone(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 20, 20)
    _type(canvas, "Rückgängig")

    canvas.undo()
    assert _text_annotations(canvas) == []
    canvas.redo()
    assert [a.text for a in _text_annotations(canvas)] == ["Rückgängig"]


# --- Vorhandenen Text ändern -------------------------------------------------------


def _with_text(canvas, text="Alt", x=40, y=50):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, x, y)
    _type(canvas, text)
    [a] = _text_annotations(canvas)
    return a


def test_text_tool_click_on_existing_text_edits_it(canvas):
    original = _with_text(canvas, "Alt")
    point = text_rect(original).center()

    _click(canvas, point.x(), point.y())

    assert canvas.is_editing_text()
    assert canvas._editor.toPlainText() == "Alt"  # das Feld startet mit dem vorhandenen Text
    assert canvas._editing is original
    assert len(_text_annotations(canvas)) == 1  # kein zweiter Text darübergelegt


def test_changed_text_replaces_the_old_one_and_is_undoable(canvas):
    original = _with_text(canvas, "Alt")
    point = text_rect(original).center()
    _click(canvas, point.x(), point.y())

    _type(canvas, " und neu")

    assert original.text == "Alt und neu"
    canvas.undo()
    assert canvas.annotations[0].text == "Alt"


def test_double_click_with_select_tool_edits_text_in_place(canvas):
    original = _with_text(canvas, "Doppelklick")
    canvas.set_tool(Tool.SELECT)
    point = text_rect(original).center()

    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=point)

    assert canvas.is_editing_text()
    assert canvas._editor.toPlainText() == "Doppelklick"
    canvas.commit_edit()


def test_edit_selected_opens_the_field_for_the_selected_text(canvas):
    original = _with_text(canvas, "Auswahl")
    canvas.set_tool(Tool.SELECT)
    canvas.selected = original

    canvas.edit_selected()

    assert canvas.is_editing_text() and canvas._editor.toPlainText() == "Auswahl"
    canvas.commit_edit()


def test_edit_selected_does_nothing_for_other_elements(canvas):
    canvas._add(Annotation(Tool.RECTANGLE, QColor("red"), 4, QPoint(10, 10), QPoint(50, 50)))
    canvas.selected = canvas.annotations[0]

    canvas.edit_selected()

    assert not canvas.is_editing_text()


def test_clearing_all_text_removes_the_element_and_undo_brings_it_back(canvas):
    original = _with_text(canvas, "Weg")
    point = text_rect(original).center()
    _click(canvas, point.x(), point.y())
    canvas._editor.selectAll()
    QTest.keyClick(canvas._editor, Qt.Key.Key_Delete)

    canvas.commit_edit()

    assert _text_annotations(canvas) == []
    canvas.undo()
    assert [a.text for a in _text_annotations(canvas)] == ["Weg"]


def test_the_text_being_edited_is_not_drawn_twice(canvas):
    original = _with_text(canvas, "Doppelt")
    point = text_rect(original).center()

    _click(canvas, point.x(), point.y())

    assert canvas._editing is original  # paintEvent überspringt dieses Element
    canvas.commit_edit()
    assert canvas._editing is None


def test_unchanged_text_does_not_create_an_undo_step(canvas):
    original = _with_text(canvas, "Gleich")
    steps_before = len(canvas._undo)
    point = text_rect(original).center()
    _click(canvas, point.x(), point.y())

    canvas.commit_edit()

    assert len(canvas._undo) == steps_before


# --- Sprechblase ------------------------------------------------------------------


def _drag_callout(canvas):
    canvas.set_tool(Tool.CALLOUT)
    QTest.mousePress(canvas, Qt.MouseButton.LeftButton, pos=QPoint(20, 20))
    QTest.mouseMove(canvas, QPoint(140, 80))
    QTest.mouseRelease(canvas, Qt.MouseButton.LeftButton, pos=QPoint(140, 80))


def test_callout_text_is_typed_inside_the_bubble(canvas):
    _drag_callout(canvas)

    assert canvas.is_editing_text()
    assert canvas._editor.geometry().topLeft() == QPoint(20 - OFFSET, 20 - OFFSET)
    _type(canvas, "Hier klicken")

    [callout] = [a for a in canvas.annotations if a.tool is Tool.CALLOUT]
    assert callout.text == "Hier klicken"


def test_callout_without_text_is_not_created(canvas):
    _drag_callout(canvas)

    QTest.keyClick(canvas._editor, Qt.Key.Key_Escape)

    assert canvas.annotations == []


def test_existing_callout_can_be_edited_and_keeps_its_text_when_cleared(canvas):
    canvas._add(
        Annotation(Tool.CALLOUT, QColor("purple"), 4, QPoint(20, 20), QPoint(140, 80), "Alt")
    )
    callout = canvas.annotations[0]
    canvas.set_tool(Tool.SELECT)

    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(80, 50))
    _type(canvas, "!")
    assert callout.text == "Alt!"

    QTest.mouseDClick(canvas, Qt.MouseButton.LeftButton, pos=QPoint(80, 50))
    canvas._editor.selectAll()
    QTest.keyClick(canvas._editor, Qt.Key.Key_Delete)
    canvas.commit_edit()
    assert callout.text == "Alt!"  # eine leere Blase wird nicht gelöscht


# --- Schrift --------------------------------------------------------------------------


def test_font_size_and_bold_apply_to_new_text(canvas):
    canvas.set_font_size(30)
    canvas.set_bold(False)
    canvas.set_tool(Tool.TEXT)

    _click(canvas, 10, 10)
    _type(canvas, "Groß")

    [text] = _text_annotations(canvas)
    assert text.font_size == 30 and text.bold is False
    assert text_font(text).pointSize() == 30 and not text_font(text).bold()


def test_changing_the_font_of_a_selected_text_is_undoable(canvas):
    original = _with_text(canvas, "Größe")
    assert canvas.selected is original
    before = text_rect(original).width()

    canvas.set_font_size(40)

    assert original.font_size == 40 and text_rect(original).width() > before
    canvas.undo()
    assert canvas.annotations[0].font_size != 40


def test_bold_toggle_changes_selected_text_only(canvas):
    original = _with_text(canvas, "Fett")
    canvas._add(Annotation(Tool.RECTANGLE, QColor("red"), 4, QPoint(5, 5), QPoint(9, 9)))
    canvas.selected = original

    canvas.set_bold(False)

    assert original.bold is False
    assert canvas.annotations[1].bold is True  # das Rechteck bleibt unberührt


def test_font_changes_do_not_touch_a_selected_shape(canvas):
    canvas._add(Annotation(Tool.RECTANGLE, QColor("red"), 4, QPoint(5, 5), QPoint(60, 40)))
    canvas.selected = canvas.annotations[0]
    steps = len(canvas._undo)

    canvas.set_font_size(50)

    assert len(canvas._undo) == steps  # kein Verlaufseintrag, nichts verändert


def test_old_annotations_without_font_size_still_derive_it_from_the_stroke():
    legacy = Annotation(Tool.TEXT, QColor("red"), 5, QPoint(0, 20), QPoint(0, 20), "alt")
    assert legacy.font_size == 0 and font_size_of(legacy) == 15
    assert font_size_of(Annotation(Tool.TEXT, QColor("red"), 1, QPoint(0, 0), QPoint(0, 0))) == 8


# --- Darstellung und Export ----------------------------------------------------------


def test_multiline_text_is_rendered_on_every_line(qapp):
    capture = Capture(_white(300, 160), 1.0)
    text = _plain_text("XXXXXXXX\nXXXXXXXX", font_size=20)
    rect = text_rect(text)
    line_height = QFontMetrics(text_font(text)).lineSpacing()

    out = render_image(capture, [text])

    first = QRect(rect.left(), rect.top(), rect.width(), line_height - 2)
    second = QRect(rect.left(), rect.top() + line_height + 2, rect.width(), line_height - 4)
    assert _has_red(out, first) and _has_red(out, second)


def test_export_includes_text_that_is_still_being_typed(canvas):
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 10, 10)
    _type(canvas, "MMMMMMMM", commit=False)

    image = canvas.export_image()  # wie „Kopieren" oder „Speichern"

    [text] = _text_annotations(canvas)
    assert text.text == "MMMMMMMM"
    assert _has_red(image, text_rect(text))


def test_zoom_places_the_field_correctly_and_commits_open_text(canvas):
    canvas.set_zoom(2.0)
    canvas.set_tool(Tool.TEXT)
    _click(canvas, 100, 60)  # entspricht Bildpunkt (50, 30)

    assert canvas._editor.pos() == QPoint(100 - OFFSET, 60 - OFFSET)
    assert canvas._editor.font().pointSizeF() == pytest.approx(canvas.font_size * 2)
    _type(canvas, "Zoom", commit=False)

    canvas.set_zoom(1.0)  # Zoomen übernimmt den offenen Text

    [text] = _text_annotations(canvas)
    assert text.text == "Zoom" and text_rect(text).topLeft() == QPoint(50, 30)
    assert not canvas.is_editing_text()


def test_editor_grows_with_the_text(qapp):
    parent = QWidget()  # muss referenziert bleiben, sonst wird das Feld mit gelöscht
    field = InlineTextEdit(parent, "", text_font(_plain_text("")), QColor("red"), QColor("white"))
    field.fit()
    small = field.size()

    field.setPlainText("sehr langer Text in einer Zeile\nund eine zweite Zeile")

    assert field.size().width() > small.width() and field.size().height() > small.height()


def test_editor_reports_exactly_one_result(qapp):
    parent = QWidget()
    field = InlineTextEdit(parent, "x", text_font(_plain_text("")), QColor("red"), QColor("white"))
    seen = []
    field.committed.connect(lambda t: seen.append(("ok", t)))
    field.cancelled.connect(lambda: seen.append(("cancel", "")))

    field.finish()
    field.finish(cancel=True)  # zweites Ergebnis wird ignoriert

    assert seen == [("ok", "x")]


# --- Fenster --------------------------------------------------------------------------


def test_font_controls_follow_the_selected_text_and_change_it(qapp):
    window = EditorWindow(Capture(_white(300, 200), 1.0))
    canvas = window._canvas
    canvas._add(_plain_text("Test", font_size=26, bold=False))
    canvas.set_tool(Tool.SELECT)

    canvas.selected = canvas.annotations[0]
    assert window._font_spin.value() == 26 and not window._bold_box.isChecked()

    window._font_spin.setValue(33)
    window._bold_box.setChecked(True)
    assert canvas.annotations[0].font_size == 33 and canvas.annotations[0].bold is True

    canvas.selected = None  # ohne Auswahl zeigt das Panel die Vorgaben für neuen Text
    assert window._font_spin.value() == canvas.font_size
    window.close()


def test_text_size_is_no_longer_tied_to_the_stroke_width(qapp):
    window = EditorWindow(Capture(_white(300, 200), 1.0))
    canvas = window._canvas
    canvas.set_tool(Tool.TEXT)
    canvas.set_stroke(30)  # sehr dick, soll die Schrift nicht aufblasen
    _click(canvas, 20, 20)
    _type(canvas, "Normal")

    [text] = _text_annotations(canvas)
    assert font_size_of(text) == canvas.font_size
    window.close()


def test_f2_is_registered_as_a_shortcut(qapp):
    window = EditorWindow(Capture(_white(100, 50), 1.0))
    shortcuts = {a.shortcut().toString() for a in window.actions()}
    assert "F2" in shortcuts
    window.close()
