from dataclasses import dataclass

from PySide6.QtCore import QPoint, QPointF, QRect, Qt
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QImage, QPainter, QPen, QPolygonF

from .model import Capture

# Umriss des Standard-Mauszeigers, Spitze bei (0, 0), in logischen Pixeln.
CURSOR_SHAPE = ((0, 0), (0, 16), (4, 12), (7, 19), (9, 18), (6, 11), (11, 11))


@dataclass(frozen=True)
class Snapshot:
    """Eingefrorenes Bild des gesamten virtuellen Desktops.

    `geometry` und `origin` sind logische Koordinaten, das Bild selbst liegt
    in physischen Pixeln vor (`scale` = Gerätepixel pro logischem Pixel).
    """

    image: QImage
    origin: QPoint
    geometry: QRect
    scale: float

    def crop(self, rect: QRect) -> Capture:
        s = self.scale
        local = rect.translated(-self.origin.x(), -self.origin.y())
        physical = QRect(
            round(local.x() * s),
            round(local.y() * s),
            round(local.width() * s),
            round(local.height() * s),
        )
        image = self.image.copy(physical.intersected(self.image.rect()))
        return Capture(image, s)


def draw_cursor(image: QImage, position: QPoint, origin: QPoint, scale: float) -> None:
    """Zeichnet einen Mauszeiger an `position` (logisch, global) in das Desktop-Bild."""
    tip = QPointF((position.x() - origin.x()) * scale, (position.y() - origin.y()) * scale)
    outline = QPolygonF([QPointF(tip.x() + x * scale, tip.y() + y * scale) for x, y in CURSOR_SHAPE])
    painter = QPainter(image)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    pen = QPen(QColor("black"))
    pen.setWidthF(max(1.0, scale))
    pen.setJoinStyle(Qt.PenJoinStyle.MiterJoin)
    painter.setPen(pen)
    painter.setBrush(QColor("white"))
    painter.drawPolygon(outline)
    painter.end()


def take_snapshot(include_cursor: bool = False) -> Snapshot:
    screens = QGuiApplication.screens()
    geometry = QRect()
    for screen in screens:
        geometry = geometry.united(screen.geometry())
    scale = max(screen.devicePixelRatio() for screen in screens)

    image = QImage(
        round(geometry.width() * scale),
        round(geometry.height() * scale),
        QImage.Format.Format_ARGB32,
    )
    image.fill(Qt.GlobalColor.black)

    painter = QPainter(image)
    for screen in screens:
        area = screen.geometry()
        target = QRect(
            round((area.x() - geometry.x()) * scale),
            round((area.y() - geometry.y()) * scale),
            round(area.width() * scale),
            round(area.height() * scale),
        )
        painter.drawPixmap(target, screen.grabWindow(0))
    painter.end()

    if include_cursor:
        draw_cursor(image, QCursor.pos(), geometry.topLeft(), scale)

    return Snapshot(image, geometry.topLeft(), geometry, scale)
