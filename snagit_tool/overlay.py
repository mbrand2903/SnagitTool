from PySide6.QtCore import QPoint, QRect, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QPainter, QPen
from PySide6.QtWidgets import (
    QDialog,
    QDialogButtonBox,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .capture import Snapshot
from .windows import WindowInfo

MIN_SELECTION = 3
HINT = "Fenster anklicken oder Bereich aufziehen  ·  Esc oder Rechtsklick bricht ab"


def window_at(windows: list[QRect], pos: QPoint) -> QRect | None:
    """Oberstes Fenster unter `pos`. `windows` ist von oben nach unten sortiert."""
    for rect in windows:
        if rect.contains(pos):
            return rect
    return None


class RegionSelector(QWidget):
    """Vollflächiges Overlay über dem eingefrorenen Desktop.

    Ziehen wählt einen Bereich, ein einfacher Klick das Fenster unter der Maus
    (`windows`: Fensterrechtecke in globalen logischen Koordinaten, oberstes zuerst).
    """

    selected = Signal(QRect)
    cancelled = Signal()

    def __init__(self, snapshot: Snapshot, windows: list[QRect] | None = None):
        super().__init__(
            None,
            Qt.WindowType.FramelessWindowHint | Qt.WindowType.WindowStaysOnTopHint,
        )
        self._snapshot = snapshot
        self._windows = windows or []
        self._start: QPoint | None = None
        self._end: QPoint | None = None
        self._hover: QRect | None = None
        self.setGeometry(snapshot.geometry)
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.setMouseTracking(True)
        self._hover = self._local_window(QCursor.pos() - snapshot.origin)

    def _local_window(self, pos: QPoint) -> QRect | None:
        """Fenster unter der Maus, in Koordinaten dieses Overlays und aufs Bild begrenzt."""
        origin = self._snapshot.origin
        rect = window_at(self._windows, pos + origin)
        if rect is None:
            return None
        return rect.translated(-origin.x(), -origin.y()).intersected(self.rect())

    def _selection(self) -> QRect:
        if self._start is None or self._end is None:
            return QRect()
        return QRect(self._start, self._end).normalized()

    def _paint_bright(self, painter: QPainter, area: QRect) -> None:
        s = self._snapshot.scale
        source = QRectF(area.x() * s, area.y() * s, area.width() * s, area.height() * s)
        painter.drawImage(QRectF(area), self._snapshot.image, source)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.drawImage(QRectF(self.rect()), self._snapshot.image)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 110))

        selection = self._selection()
        target = selection if not selection.isNull() else self._hover
        if target is not None and not target.isNull():
            self._paint_bright(painter, target)
            painter.setPen(QPen(QColor("white") if not selection.isNull() else QColor("#1e88e5"), 2))
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(target)

            font = QFont()
            font.setPointSize(10)
            painter.setFont(font)
            painter.setPen(QColor("white"))
            label_y = max(target.top() - 8, 16)
            painter.drawText(
                QPoint(target.left() + 4, label_y),
                f"{target.width()} × {target.height()}",
            )
        self._paint_hint(painter)
        painter.end()

    def _paint_hint(self, painter: QPainter) -> None:
        font = QFont()
        font.setPointSize(11)
        painter.setFont(font)
        metrics = painter.fontMetrics()
        width = metrics.horizontalAdvance(HINT) + 32
        box = QRect((self.width() - width) // 2, 16, width, metrics.height() + 16)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 190))
        painter.drawRoundedRect(box, 8, 8)
        painter.setPen(QColor("white"))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, HINT)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self._start = event.position().toPoint()
            self._end = self._start
            self.update()
        elif event.button() == Qt.MouseButton.RightButton:
            self._cancel()

    def mouseMoveEvent(self, event):
        pos = event.position().toPoint()
        if self._start is not None:
            self._end = pos
        else:
            self._hover = self._local_window(pos)
        self.update()

    def mouseReleaseEvent(self, event):
        if self._start is None or event.button() != Qt.MouseButton.LeftButton:
            return
        pos = event.position().toPoint()
        rect = QRect(self._start, pos).normalized()
        if rect.width() < MIN_SELECTION or rect.height() < MIN_SELECTION:
            # Einfacher Klick: das Fenster unter der Maus aufnehmen.
            rect = self._local_window(pos) or QRect()
            if rect.width() < MIN_SELECTION or rect.height() < MIN_SELECTION:
                self._cancel()
                return
        origin = self._snapshot.origin
        self.close()
        self.selected.emit(rect.translated(origin.x(), origin.y()))

    def keyPressEvent(self, event):
        if event.key() == Qt.Key.Key_Escape:
            self._cancel()
        else:
            super().keyPressEvent(event)

    def _cancel(self):
        self.close()
        self.cancelled.emit()


class WindowPickerDialog(QDialog):
    def __init__(self, windows: list[WindowInfo], parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("Fenster auswählen")
        self.resize(520, 420)
        self._windows = windows
        self.chosen: WindowInfo | None = None

        self._list = QListWidget(self)
        for index, info in enumerate(windows):
            item = QListWidgetItem(info.title)
            item.setData(Qt.ItemDataRole.UserRole, index)
            self._list.addItem(item)
        if windows:
            self._list.setCurrentRow(0)
        self._list.itemDoubleClicked.connect(lambda _item: self.accept())

        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(self._list)
        layout.addWidget(buttons)

    def accept(self):
        item = self._list.currentItem()
        if item is not None:
            self.chosen = self._windows[item.data(Qt.ItemDataRole.UserRole)]
        super().accept()
