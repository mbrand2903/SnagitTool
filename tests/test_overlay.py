import pytest
from PySide6.QtCore import QEvent, QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QImage, QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from snagit_tool.capture import Snapshot
from snagit_tool.overlay import MIN_SELECTION, RegionSelector, window_at


def _snapshot(origin=QPoint(0, 0), width=300, height=200) -> Snapshot:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor("white"))
    return Snapshot(image, origin, QRect(origin.x(), origin.y(), width, height), 1.0)


def _selector(windows=None, origin=QPoint(0, 0)):
    selector = RegionSelector(_snapshot(origin), windows)
    results = {"selected": [], "cancelled": 0}
    selector.selected.connect(results["selected"].append)
    selector.cancelled.connect(lambda: results.__setitem__("cancelled", results["cancelled"] + 1))
    selector.show()
    return selector, results


def _hover(selector, pos: QPoint) -> None:
    """Mausbewegung ohne gedrückte Taste (QTest.mouseMove liefert sie offscreen nicht)."""
    event = QMouseEvent(
        QEvent.Type.MouseMove,
        QPointF(pos),
        QPointF(pos),
        Qt.MouseButton.NoButton,
        Qt.MouseButton.NoButton,
        Qt.KeyboardModifier.NoModifier,
    )
    QApplication.sendEvent(selector, event)


def test_window_at_returns_topmost_match():
    top = QRect(50, 50, 100, 80)
    background = QRect(0, 0, 300, 200)

    assert window_at([top, background], QPoint(60, 60)) == top
    assert window_at([top, background], QPoint(250, 150)) == background
    assert window_at([top], QPoint(250, 150)) is None
    assert window_at([], QPoint(1, 1)) is None


def test_click_selects_the_window_under_the_mouse(qapp):
    selector, results = _selector([QRect(50, 50, 100, 80), QRect(0, 0, 300, 200)])

    QTest.mouseClick(selector, Qt.MouseButton.LeftButton, pos=QPoint(60, 60))

    assert results["selected"] == [QRect(50, 50, 100, 80)]
    assert results["cancelled"] == 0


def test_click_on_lower_window_selects_that_window(qapp):
    selector, results = _selector([QRect(50, 50, 100, 80), QRect(0, 0, 300, 200)])

    QTest.mouseClick(selector, Qt.MouseButton.LeftButton, pos=QPoint(250, 150))

    assert results["selected"] == [QRect(0, 0, 300, 200)]


def test_click_without_any_window_cancels(qapp):
    selector, results = _selector([])

    QTest.mouseClick(selector, Qt.MouseButton.LeftButton, pos=QPoint(100, 100))

    assert results["selected"] == []
    assert results["cancelled"] == 1


def test_drag_selects_the_dragged_area_even_over_a_window(qapp):
    selector, results = _selector([QRect(0, 0, 300, 200)])

    QTest.mousePress(selector, Qt.MouseButton.LeftButton, pos=QPoint(20, 30))
    QTest.mouseMove(selector, QPoint(120, 90))
    QTest.mouseRelease(selector, Qt.MouseButton.LeftButton, pos=QPoint(120, 90))

    assert results["selected"] == [QRect(20, 30, 101, 61)]


def test_window_rect_is_clipped_to_the_screen_and_translated_by_origin(qapp):
    # Der Desktop beginnt bei (100, 50); das Fenster ragt links über den Rand hinaus.
    selector, results = _selector([QRect(60, 80, 140, 100)], origin=QPoint(100, 50))

    QTest.mouseClick(selector, Qt.MouseButton.LeftButton, pos=QPoint(20, 40))

    # lokal: (-40, 30, 140, 100) auf (0, 0, 300, 200) begrenzt = (0, 30, 100, 100); global + Ursprung
    assert results["selected"] == [QRect(100, 80, 100, 100)]


def test_hover_highlights_window_and_leaving_clears_it(qapp):
    selector, _ = _selector([QRect(50, 50, 100, 80)])

    _hover(selector, QPoint(60, 60))
    assert selector._hover == QRect(50, 50, 100, 80)

    _hover(selector, QPoint(250, 150))
    assert selector._hover is None


@pytest.mark.parametrize("how", ["escape", "right_click"])
def test_escape_and_right_click_cancel(qapp, how):
    selector, results = _selector([QRect(0, 0, 300, 200)])

    if how == "escape":
        QTest.keyClick(selector, Qt.Key.Key_Escape)
    else:
        QTest.mouseClick(selector, Qt.MouseButton.RightButton, pos=QPoint(10, 10))

    assert results["cancelled"] == 1 and results["selected"] == []


def test_tiny_window_is_not_selected(qapp):
    tiny = QRect(10, 10, MIN_SELECTION - 1, MIN_SELECTION - 1)
    selector, results = _selector([tiny])

    QTest.mouseClick(selector, Qt.MouseButton.LeftButton, pos=QPoint(10, 10))

    assert results["selected"] == [] and results["cancelled"] == 1
