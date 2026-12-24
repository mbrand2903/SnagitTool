from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap

ICON_SIZES = (16, 24, 32, 48, 64, 128, 256)


def draw_icon(size: int = 64) -> QPixmap:
    """Das Programm-Symbol: blaues Quadrat mit gestricheltem Auswahlrahmen."""
    pixmap = QPixmap(size, size)
    pixmap.fill(Qt.GlobalColor.transparent)
    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing)
    painter.scale(size / 64, size / 64)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(QColor("#1e88e5"))
    painter.drawRoundedRect(4, 4, 56, 56, 12, 12)
    pen = QPen(QColor("white"), 4)
    pen.setStyle(Qt.PenStyle.DashLine)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    painter.drawRect(16, 18, 32, 28)
    painter.end()
    return pixmap


def make_icon() -> QIcon:
    """Symbol in mehreren Größen, damit es im Tray und auf dem Desktop scharf bleibt."""
    icon = QIcon()
    for size in ICON_SIZES:
        icon.addPixmap(draw_icon(size))
    return icon
