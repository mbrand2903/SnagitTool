"""Die Daten einer Aufnahme: Bild, Zeichnungen und Effekte, ohne Fenster oder Oberfläche.

Der Editor zeichnet sie, `project.py` speichert und lädt sie.
"""

from dataclasses import dataclass, field
from enum import Enum

from PySide6.QtCore import QPoint, QRect, QRectF, QSize, Qt
from PySide6.QtGui import QColor, QImage, QPainter

BLUR_FACTOR = 12


class Tool(Enum):
    SELECT = "Auswahl"
    PEN = "Stift"
    ARROW = "Pfeil"
    LINE = "Linie"
    RECTANGLE = "Rechteck"
    ELLIPSE = "Ellipse"
    HIGHLIGHT = "Markierung"
    BLUR = "Unschärfe"
    MAGNIFY = "Lupe"
    TEXT = "Text"
    CALLOUT = "Sprechblase"
    STEP = "Schritt"
    ERASER = "Radierer"
    CROP = "Zuschneiden"


# Diese Elemente zeigen einen Ausschnitt des Originalbildes (`Annotation.patch`) und
# müssen neu berechnet werden, sobald sich Element oder Bild darunter ändern.
PATCH_TOOLS = (Tool.BLUR, Tool.MAGNIFY)
# Untergrenze für die Größe eines Lupen-Ausschnitts. Sie darf nicht größer als das Bild werden;
# auf sehr großen Aufnahmen (etwa 8K) wäre eine Lupe in Bildgröße sonst unmöglich.
MAX_PATCH_PIXELS = 25_000_000
MIN_FACTOR = 1.5
MAX_FACTOR = 8.0
DEFAULT_FACTOR = 2.0

# Grenzen für Elemente. Sie gelten beim Zeichnen, beim Skalieren und beim Laden von Projekten.
MIN_STROKE = 1
MAX_STROKE = 100
MIN_FONT_SIZE = 4
MAX_FONT_SIZE = 300


@dataclass(frozen=True)
class Capture:
    """Aufnahme in physischen Pixeln; `scale` = Gerätepixel pro logischem Pixel."""

    image: QImage
    scale: float


@dataclass
class Annotation:
    tool: Tool
    color: QColor
    stroke: int
    start: QPoint
    end: QPoint
    text: str = ""
    patch: QImage | None = None
    # Welchen Teil des Rechtecks `patch` bedeckt, als Anteile von 0 bis 1. Ragt eine Unschärfe
    # über den Bildrand, ist das nur der Teil im Bild; None = das ganze Rechteck.
    patch_area: QRectF | None = None
    shadow: bool = False
    points: list[QPoint] = field(default_factory=list)
    font_size: int = 0  # Punkt; 0 = aus der Strichstärke abgeleitet (ältere Elemente)
    bold: bool = True
    fill: bool = False  # Rechteck und Ellipse mit Farbe ausfüllen
    factor: float = DEFAULT_FACTOR  # Vergrößerung der Lupe


@dataclass(frozen=True)
class Effects:
    """Bildeffekte, die erst beim Kopieren/Speichern angewendet werden."""

    border: bool = False
    shadow: bool = False


def make_magnify_patch(capture: Capture, rect: QRect, factor: float) -> QImage:
    """Vergrößerter Ausschnitt für eine Lupe über `rect` (logische Koordinaten).

    Gezeigt wird der Bereich in der Mitte des Rechtecks, `factor`-mal kleiner als das
    Rechteck selbst. Verschiebt man die Lupe, wandert dieser Ausschnitt mit.
    """
    s = capture.scale
    factor = max(MIN_FACTOR, min(MAX_FACTOR, factor))
    width, height = rect.width() / factor, rect.height() / factor
    center_x = rect.x() + rect.width() / 2
    center_y = rect.y() + rect.height() / 2
    source = QRect(
        round((center_x - width / 2) * s),
        round((center_y - height / 2) * s),
        max(1, round(width * s)),
        max(1, round(height * s)),
    )
    target = QSize(max(1, round(rect.width() * s)), max(1, round(rect.height() * s)))
    # Vor dem Anlegen prüfen, nicht danach: eine absurd große Lupe (etwa aus einer defekten
    # Datei) soll gar nichts anfordern. Eine Lupe darf aber so groß wie das Bild sein, auch
    # wenn das Bild mehr als MAX_PATCH_PIXELS Pixel hat (8K, mehrere Monitore).
    limit = max(MAX_PATCH_PIXELS, capture.image.width() * capture.image.height())
    if (
        target.width() * target.height() > limit
        or source.width() * source.height() > limit
    ):
        return QImage()
    # Was außerhalb des Bildes liegt, bleibt durchsichtig statt verzerrt gestreckt zu werden.
    window = QImage(source.size(), QImage.Format.Format_ARGB32)
    window.fill(Qt.GlobalColor.transparent)
    painter = QPainter(window)
    painter.drawImage(QPoint(0, 0), capture.image, source)
    painter.end()
    return window.scaled(
        target, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
    )


def update_patch(capture: Capture, a: Annotation) -> None:
    """Berechnet den Bildausschnitt von Unschärfe oder Lupe neu."""
    rect = QRect(a.start, a.end).normalized()
    if a.tool is Tool.BLUR:
        a.patch = make_blur_patch(capture, rect)
        a.patch_area = _blur_area(capture, rect)
    elif a.tool is Tool.MAGNIFY:
        a.patch = make_magnify_patch(capture, rect, a.factor)


def _physical_rect(capture: Capture, rect: QRect) -> QRect:
    s = capture.scale
    return QRect(
        round(rect.x() * s),
        round(rect.y() * s),
        max(1, round(rect.width() * s)),
        max(1, round(rect.height() * s)),
    )


def _blur_area(capture: Capture, rect: QRect) -> QRectF | None:
    """Anteil von `rect`, der im Bild liegt (siehe `Annotation.patch_area`)."""
    full = _physical_rect(capture, rect)
    inside = full.intersected(capture.image.rect())
    if inside == full:
        return None
    return QRectF(
        (inside.x() - full.x()) / full.width(),
        (inside.y() - full.y()) / full.height(),
        inside.width() / full.width(),
        inside.height() / full.height(),
    )


def make_blur_patch(capture: Capture, rect: QRect) -> QImage:
    """Verpixelter Ausschnitt des Bildes unter `rect` (logische Koordinaten).

    Nur der Teil im Bild; leer, wenn `rect` ganz außerhalb liegt.
    """
    physical = _physical_rect(capture, rect).intersected(capture.image.rect())
    if physical.isEmpty():  # `copy` mit leerem Rechteck lieferte sonst das ganze Bild
        return QImage()
    patch = capture.image.copy(physical)
    small = patch.scaled(
        max(1, patch.width() // BLUR_FACTOR),
        max(1, patch.height() // BLUR_FACTOR),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
    return small.scaled(
        patch.width(),
        patch.height(),
        Qt.AspectRatioMode.IgnoreAspectRatio,
        Qt.TransformationMode.SmoothTransformation,
    )
