import json
import math
import time
from dataclasses import dataclass, replace
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import (
    QByteArray,
    QMimeData,
    QPoint,
    QPointF,
    QRect,
    QRectF,
    QSize,
    Qt,
    QTimer,
    Signal,
)
from PySide6.QtGui import (
    QAction,
    QActionGroup,
    QBrush,
    QColor,
    QFont,
    QFontMetrics,
    QGuiApplication,
    QImage,
    QKeySequence,
    QPainter,
    QPainterPath,
    QPen,
    QPixmap,
    QPolygonF,
    QTextOption,
)
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDockWidget,
    QFileDialog,
    QGridLayout,
    QInputDialog,
    QDoubleSpinBox,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QToolBar,
    QVBoxLayout,
    QWidget,
)

from . import config
from .library import is_inside, save_new_project
from .model import (  # noqa: F401  (Capture, Effects, BLUR_FACTOR werden von außen aus dem Editor importiert)
    BLUR_FACTOR,
    DEFAULT_FACTOR,
    MAX_FACTOR,
    MAX_FONT_SIZE,
    MAX_STROKE,
    MIN_FACTOR,
    MIN_FONT_SIZE,
    MIN_STROKE,
    PATCH_TOOLS,
    Annotation,
    Capture,
    Effects,
    Tool,
    make_blur_patch,
    make_magnify_patch,
    update_patch,
)
from .project import SUFFIX as PROJECT_SUFFIX
from .project import (
    Project,
    ProjectError,
    annotation_from_dict,
    annotation_to_dict,
    save_project,
)
from .text_edit import MIN_WIDTH, OFFSET, InlineTextEdit

MIN_DRAG = 3
MAX_HISTORY = 100
HISTORY_IMAGE_BUDGET = 256 * 1024 * 1024  # Byte, die Bilder im Rückgängig-Verlauf höchstens belegen
HANDLE_SIZE = 8
BORDER_WIDTH = 2
SHADOW_MARGIN = 24
CALLOUT_TAIL = 16
BUTTON_RED = (
    "QToolButton { background: #e53935; color: white; font-weight: bold; border: none;"
    " border-radius: 4px; padding: 6px 14px; }"
    "QToolButton:hover { background: #ef5350; } QToolButton:pressed { background: #c62828; }"
)
BUTTON_BLUE = (
    "QToolButton { background: #1e88e5; color: white; font-weight: bold; border: none;"
    " border-radius: 4px; padding: 6px 14px; }"
    "QToolButton:hover { background: #42a5f5; } QToolButton:pressed { background: #1565c0; }"
)
BUTTON_GRAY_OUTLINE = (
    "QToolButton { color: #37474f; font-weight: bold; border: 1px solid #90a4ae;"
    " border-radius: 4px; padding: 5px 12px; }"
    "QToolButton:hover { background: #eceff1; } QToolButton:pressed { background: #cfd8dc; }"
)
BUTTON_BLUE_OUTLINE = (
    "QToolButton { color: #1e88e5; font-weight: bold; border: 1px solid #1e88e5;"
    " border-radius: 4px; padding: 5px 12px; }"
    "QToolButton:hover { background: #e3f2fd; } QToolButton:pressed { background: #bbdefb; }"
)
SHADOW_OFFSET = QPoint(3, 3)
ERASER_FACTOR = 3  # Radierbreite = Strichstärke × dieser Faktor
# Ändert man eine Eigenschaft so schnell hintereinander, ist das nur ein Schritt für Rückgängig.
MERGE_SECONDS = 1.0
PASTE_OFFSET = 16  # so weit liegt ein eingefügtes Element neben dem Original
CLIPBOARD_MIME = "application/x-snagittool-elements"
PEN_MIN_STEP = 1.5
DEFAULT_FONT_SIZE = 14  # Punkt, Vorgabe für neue Texte und Sprechblasen
MIN_ZOOM = 0.1
MAX_ZOOM = 8.0
ZOOM_STEP = 1.25
QUICK_COLORS = (
    "#e53935", "#fb8c00", "#fdd835", "#43a047",
    "#1e88e5", "#8e24aa", "#212121", "#ffffff",
)  # fmt: skip


BOX_TOOLS = (Tool.RECTANGLE, Tool.ELLIPSE, Tool.HIGHLIGHT, Tool.BLUR, Tool.MAGNIFY, Tool.CALLOUT)

# Mit Kantenglättung gezeichnet. Rechteckige Elemente nicht: deren Kanten liegen genau auf dem
# Pixelraster und würden bei ungerader Strichstärke nur verwaschen.
SMOOTH_TOOLS = (Tool.PEN, Tool.ARROW, Tool.LINE, Tool.ELLIPSE, Tool.CALLOUT, Tool.STEP)

TOOL_GLYPHS = {
    Tool.SELECT: "↖",
    Tool.PEN: "✎",
    Tool.ARROW: "➚",
    Tool.LINE: "╱",
    Tool.RECTANGLE: "▭",
    Tool.ELLIPSE: "◯",
    Tool.HIGHLIGHT: "▮",
    Tool.BLUR: "▒",
    Tool.MAGNIFY: "⌕",
    Tool.TEXT: "A",
    Tool.CALLOUT: "▢",
    Tool.STEP: "①",
    Tool.ERASER: "⌫",
    Tool.CROP: "⛶",
}


def translate_annotation(a: Annotation, delta: QPoint) -> None:
    a.start = a.start + delta
    a.end = a.end + delta
    a.points = [p + delta for p in a.points]


def scale_annotation(a: Annotation, factor: float) -> None:
    """Skaliert ein Element mit dem Bild: Lage, Strichstärke und Schriftgröße.

    Sonst würden Rahmen und Text bei „Größe ändern" im Verhältnis zum Bild dicker beziehungsweise
    größer oder dünner und kleiner.
    """

    def scaled(p: QPoint) -> QPoint:
        return QPoint(round(p.x() * factor), round(p.y() * factor))

    a.start = scaled(a.start)
    a.end = scaled(a.end)
    a.points = [scaled(p) for p in a.points]
    a.stroke = max(MIN_STROKE, min(MAX_STROKE, round(a.stroke * factor)))
    if a.font_size:  # 0 heißt „aus der Strichstärke abgeleitet": das folgt dem Strich von selbst
        a.font_size = max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, round(a.font_size * factor)))


@dataclass
class State:
    """Verlaufseintrag für Rückgängig/Wiederholen (Bild und Annotationen).

    Wichtig: Das Bild (`capture.image`) wird nicht kopiert, sondern mit dem Live-Zustand
    geteilt. Ein Bild in einem Verlaufseintrag darf deshalb nie verändert werden. Wer das
    Bild ändern will (Radierer), muss erst eine Kopie anlegen und diese ändern.
    """

    capture: Capture
    annotations: list[Annotation]


def font_size_of(a: Annotation) -> int:
    """Schriftgröße in Punkt. Ohne eigene Angabe richtet sie sich nach der Strichstärke."""
    return a.font_size or max(8, a.stroke * 3)


def make_font(size: int, bold: bool) -> QFont:
    font = QFont()
    font.setPointSize(size)
    font.setBold(bold)
    return font


def text_font(a: Annotation) -> QFont:
    return make_font(font_size_of(a), a.bold)


def _contrast(color: QColor) -> QColor:
    return QColor("black") if color.lightness() > 170 else QColor("white")


def step_radius(stroke: int) -> int:
    return max(12, stroke * 3 + 6)


def text_rect(a: Annotation) -> QRect:
    """Rechteck des (auch mehrzeiligen) Textes. `start` liegt auf der Grundlinie der ersten Zeile."""
    metrics = QFontMetrics(text_font(a))
    lines = a.text.split("\n")
    return QRect(
        a.start.x(),
        a.start.y() - metrics.ascent(),
        max(metrics.horizontalAdvance(line) for line in lines),
        metrics.height() + (len(lines) - 1) * metrics.lineSpacing(),
    )


def annotation_bounds(a: Annotation) -> QRect:
    """Umgebendes Rechteck in logischen Koordinaten (für die Auswahlanzeige)."""
    if a.tool is Tool.TEXT:
        return text_rect(a).adjusted(-2, -2, 2, 2)
    if a.tool is Tool.STEP:
        r = step_radius(a.stroke)
        return QRect(a.start.x() - r, a.start.y() - r, 2 * r, 2 * r)
    pad = a.stroke // 2 + 2
    if a.tool is Tool.PEN and a.points:
        xs = [p.x() for p in a.points]
        ys = [p.y() for p in a.points]
        return QRect(QPoint(min(xs), min(ys)), QPoint(max(xs), max(ys))).adjusted(
            -pad, -pad, pad, pad
        )
    if a.tool is Tool.ARROW:
        pad += max(12, a.stroke * 4)
    bounds = QRect(a.start, a.end).normalized().adjusted(-pad, -pad, pad, pad)
    if a.tool is Tool.CALLOUT:
        bounds.adjust(0, 0, 0, CALLOUT_TAIL)
    return bounds


def _dist_to_segment(p: QPoint, a: QPoint, b: QPoint) -> float:
    dx, dy = b.x() - a.x(), b.y() - a.y()
    length_sq = dx * dx + dy * dy
    if length_sq == 0:
        return math.hypot(p.x() - a.x(), p.y() - a.y())
    t = ((p.x() - a.x()) * dx + (p.y() - a.y()) * dy) / length_sq
    t = max(0.0, min(1.0, t))
    return math.hypot(p.x() - (a.x() + t * dx), p.y() - (a.y() + t * dy))


def hit_test(a: Annotation, pos: QPoint) -> bool:
    """Trifft `pos` die Annotation? Umrisse zählen nur am Rand, Flächen ganz."""
    tol = max(6.0, a.stroke / 2 + 4)
    rect = QRect(a.start, a.end).normalized()

    if a.tool in (Tool.ARROW, Tool.LINE):
        return _dist_to_segment(pos, a.start, a.end) <= tol
    if a.tool is Tool.PEN:
        if len(a.points) == 1:
            return _dist_to_segment(pos, a.points[0], a.points[0]) <= tol
        return any(
            _dist_to_segment(pos, p, q) <= tol for p, q in zip(a.points, a.points[1:])
        )
    if a.tool is Tool.RECTANGLE:
        t = round(tol)
        outer = rect.adjusted(-t, -t, t, t)
        if a.fill:  # gefüllt: die ganze Fläche trifft
            return outer.contains(pos)
        inner = rect.adjusted(t, t, -t, -t)
        inside = inner.width() > 0 and inner.height() > 0 and inner.contains(pos)
        return outer.contains(pos) and not inside
    if a.tool is Tool.ELLIPSE:
        half_w, half_h = rect.width() / 2, rect.height() / 2
        if half_w <= 0 or half_h <= 0:
            return False
        cx, cy = rect.x() + half_w, rect.y() + half_h
        d = math.hypot((pos.x() - cx) / half_w, (pos.y() - cy) / half_h)
        if a.fill:
            return (d - 1) * min(half_w, half_h) <= tol
        return abs(d - 1) * min(half_w, half_h) <= tol
    if a.tool in (Tool.HIGHLIGHT, Tool.BLUR, Tool.MAGNIFY, Tool.CALLOUT):
        return rect.contains(pos)
    if a.tool is Tool.TEXT:
        return text_rect(a).adjusted(-4, -4, 4, 4).contains(pos)
    if a.tool is Tool.STEP:
        return math.hypot(pos.x() - a.start.x(), pos.y() - a.start.y()) <= step_radius(a.stroke)
    return False


# --- Anfasser zum Skalieren -------------------------------------------------


def handle_points(a: Annotation) -> dict[str, QPoint]:
    """Anfasser-Positionen: Endpunkte bei Linien, Ecken bei Rahmen-Werkzeugen."""
    if a.tool in (Tool.ARROW, Tool.LINE):
        return {"start": QPoint(a.start), "end": QPoint(a.end)}
    if a.tool in BOX_TOOLS:
        rect = QRect(a.start, a.end).normalized()
        tl, br = rect.topLeft(), rect.bottomRight()
        return {
            "tl": tl,
            "tr": QPoint(br.x(), tl.y()),
            "bl": QPoint(tl.x(), br.y()),
            "br": br,
        }
    return {}


def handle_at(a: Annotation, pos: QPoint, tolerance: float = HANDLE_SIZE) -> str | None:
    for name, point in handle_points(a).items():
        if abs(pos.x() - point.x()) <= tolerance and abs(pos.y() - point.y()) <= tolerance:
            return name
    return None


def normalize_box(a: Annotation) -> None:
    """Start = links oben, Ende = rechts unten (vor dem Ziehen eines Anfassers)."""
    if a.tool in BOX_TOOLS:
        rect = QRect(a.start, a.end).normalized()
        a.start, a.end = rect.topLeft(), rect.bottomRight()


def resize_with_handle(a: Annotation, handle: str, pos: QPoint) -> None:
    if handle == "start":
        a.start = QPoint(pos)
    elif handle == "end":
        a.end = QPoint(pos)
    else:
        if "l" in handle:
            a.start = QPoint(pos.x(), a.start.y())
        else:
            a.end = QPoint(pos.x(), a.end.y())
        if "t" in handle:
            a.start = QPoint(a.start.x(), pos.y())
        else:
            a.end = QPoint(a.end.x(), pos.y())


def constrain(tool: Tool, start: QPoint, end: QPoint) -> QPoint:
    """Umschalt-Taste: Linien/Pfeile in 45°-Schritten, Flächen quadratisch."""
    dx, dy = end.x() - start.x(), end.y() - start.y()
    if tool in (Tool.ARROW, Tool.LINE):
        if dx == 0 and dy == 0:
            return end
        step = math.pi / 4
        angle = round(math.atan2(dy, dx) / step) * step
        length = math.hypot(dx, dy)
        return QPoint(
            start.x() + round(length * math.cos(angle)),
            start.y() + round(length * math.sin(angle)),
        )
    if tool in (*BOX_TOOLS, Tool.CROP):
        side = max(abs(dx), abs(dy))
        return QPoint(
            start.x() + (side if dx >= 0 else -side),
            start.y() + (side if dy >= 0 else -side),
        )
    return end


# --- Zeichnen -----------------------------------------------------------------


def _stroke_pen(a: Annotation) -> QPen:
    pen = QPen(a.color)
    pen.setWidth(a.stroke)
    pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    return pen


def _draw_arrow(painter: QPainter, a: Annotation) -> None:
    start = QPointF(a.start)
    tip = QPointF(a.end)
    dx, dy = tip.x() - start.x(), tip.y() - start.y()
    length = math.hypot(dx, dy)
    if length < 1:
        return
    ux, uy = dx / length, dy / length
    head = max(12.0, a.stroke * 4.0)
    angle = math.radians(28)

    def rotated(theta: float) -> QPointF:
        bx, by = -ux, -uy
        rx = bx * math.cos(theta) - by * math.sin(theta)
        ry = bx * math.sin(theta) + by * math.cos(theta)
        return QPointF(tip.x() + rx * head, tip.y() + ry * head)

    painter.setPen(_stroke_pen(a))
    painter.drawLine(start, tip)
    painter.setBrush(a.color)
    painter.drawPolygon(QPolygonF([tip, rotated(angle), rotated(-angle)]))
    painter.setBrush(Qt.BrushStyle.NoBrush)


def pen_path(points: list[QPoint]) -> QPainterPath:
    """Glättet die Mauspunkte mit quadratischen Kurven durch die Mittelpunkte."""
    path = QPainterPath()
    if not points:
        return path
    path.moveTo(QPointF(points[0]))
    for current, following in zip(points[1:], points[2:]):
        mid = QPointF((current.x() + following.x()) / 2, (current.y() + following.y()) / 2)
        path.quadTo(QPointF(current), mid)
    path.lineTo(QPointF(points[-1]))
    return path


def _draw_pen(painter: QPainter, a: Annotation) -> None:
    if not a.points:
        return
    pen = _stroke_pen(a)
    pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    painter.setPen(pen)
    painter.setBrush(Qt.BrushStyle.NoBrush)
    if len(a.points) == 1:
        painter.drawPoint(a.points[0])
    else:
        painter.drawPath(pen_path(a.points))


def _draw_step(painter: QPainter, a: Annotation) -> None:
    r = step_radius(a.stroke)
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(a.color)
    painter.drawEllipse(QPointF(a.start), r, r)
    font = QFont()
    font.setBold(True)
    font.setPixelSize(round(r * 1.1))
    painter.setFont(font)
    painter.setPen(_contrast(a.color))
    painter.drawText(
        QRectF(a.start.x() - r, a.start.y() - r, 2 * r, 2 * r),
        Qt.AlignmentFlag.AlignCenter,
        a.text,
    )
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _draw_callout(painter: QPainter, a: Annotation) -> None:
    rect = QRect(a.start, a.end).normalized()
    painter.setPen(Qt.PenStyle.NoPen)
    painter.setBrush(a.color)
    painter.drawRoundedRect(rect, 8, 8)
    left, bottom = rect.left(), rect.bottom()
    painter.drawPolygon(
        QPolygonF(
            [
                QPointF(left + 14, bottom),
                QPointF(left + 36, bottom),
                QPointF(left + 10, bottom + CALLOUT_TAIL),
            ]
        )
    )
    if a.text:
        option = QTextOption(Qt.AlignmentFlag.AlignCenter)
        option.setWrapMode(QTextOption.WrapMode.WordWrap)
        painter.setFont(text_font(a))
        painter.setPen(_contrast(a.color))
        painter.drawText(QRectF(rect).adjusted(8, 6, -8, -6), a.text, option)
    painter.setBrush(Qt.BrushStyle.NoBrush)


def _patch_target(a: Annotation, rect: QRect) -> QRectF:
    """Wohin der Bildausschnitt gehört: der Teil von `rect`, den er bedeckt."""
    area = a.patch_area
    if area is None:
        return QRectF(rect)
    return QRectF(
        rect.x() + area.x() * rect.width(),
        rect.y() + area.y() * rect.height(),
        area.width() * rect.width(),
        area.height() * rect.height(),
    )


def _draw_shape(painter: QPainter, a: Annotation) -> None:
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, a.tool in SMOOTH_TOOLS)
    rect = QRect(a.start, a.end).normalized()
    if a.tool is Tool.ARROW:
        _draw_arrow(painter, a)
    elif a.tool is Tool.PEN:
        _draw_pen(painter, a)
    elif a.tool is Tool.LINE:
        painter.setPen(_stroke_pen(a))
        painter.drawLine(a.start, a.end)
    elif a.tool is Tool.RECTANGLE:
        painter.setPen(_stroke_pen(a))
        painter.setBrush(a.color if a.fill else Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
        painter.setBrush(Qt.BrushStyle.NoBrush)
    elif a.tool is Tool.ELLIPSE:
        painter.setPen(_stroke_pen(a))
        painter.setBrush(a.color if a.fill else Qt.BrushStyle.NoBrush)
        painter.drawEllipse(rect)
        painter.setBrush(Qt.BrushStyle.NoBrush)
    elif a.tool is Tool.MAGNIFY:
        if a.patch is not None:
            painter.drawImage(QRectF(rect), a.patch)
        elif a.fill:  # nur der Schatten einer Lupe: eine einfarbige Fläche
            painter.fillRect(rect, a.color)
        painter.setPen(_stroke_pen(a))
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)
    elif a.tool is Tool.HIGHLIGHT:
        fill = QColor(a.color)
        fill.setAlpha(90)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(fill)
        painter.drawRect(rect)
        painter.setBrush(Qt.BrushStyle.NoBrush)
    elif a.tool is Tool.BLUR:
        if a.patch is not None:
            if not a.patch.isNull():  # leer: liegt ganz außerhalb des Bildes
                painter.drawImage(_patch_target(a, rect), a.patch)
        else:
            pen = QPen(QColor("white"))
            pen.setStyle(Qt.PenStyle.DashLine)
            painter.setPen(pen)
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawRect(rect)
    elif a.tool is Tool.TEXT:
        option = QTextOption(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        option.setWrapMode(QTextOption.WrapMode.NoWrap)
        painter.setFont(text_font(a))
        painter.setPen(a.color)
        painter.drawText(QRectF(text_rect(a)), a.text, option)
    elif a.tool is Tool.CALLOUT:
        _draw_callout(painter, a)
    elif a.tool is Tool.STEP:
        _draw_step(painter, a)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)


def draw_annotation(painter: QPainter, a: Annotation) -> None:
    if a.shadow and a.tool not in (Tool.BLUR, Tool.HIGHLIGHT):
        ghost = replace(
            a,
            color=QColor(0, 0, 0, 90),
            start=a.start + SHADOW_OFFSET,
            end=a.end + SHADOW_OFFSET,
            points=[p + SHADOW_OFFSET for p in a.points],
            shadow=False,
            text="" if a.tool in (Tool.STEP, Tool.CALLOUT) else a.text,
            # Der Schatten einer Lupe ist eine dunkle Fläche, nicht noch einmal das Vergrößerte.
            patch=None if a.tool is Tool.MAGNIFY else a.patch,
            fill=True if a.tool is Tool.MAGNIFY else a.fill,
        )
        _draw_shape(painter, ghost)
    _draw_shape(painter, a)


def render_image(capture: Capture, annotations: list[Annotation]) -> QImage:
    out = capture.image.copy()
    painter = QPainter(out)
    painter.scale(capture.scale, capture.scale)
    for annotation in annotations:
        draw_annotation(painter, annotation)
    painter.end()
    return out


def apply_effects(image: QImage, effects: Effects, scale: float = 1.0) -> QImage:
    """Rahmen und Schlagschatten um das fertige Bild (physische Pixel)."""
    out = image
    if effects.border:
        b = max(1, round(BORDER_WIDTH * scale))
        framed = QImage(out.width() + 2 * b, out.height() + 2 * b, QImage.Format.Format_ARGB32)
        framed.fill(QColor("#555555"))
        painter = QPainter(framed)
        painter.drawImage(b, b, out)
        painter.end()
        out = framed
    if effects.shadow:
        m = max(4, round(SHADOW_MARGIN * scale))
        shadowed = QImage(out.width() + 2 * m, out.height() + 2 * m, QImage.Format.Format_ARGB32)
        shadowed.fill(Qt.GlobalColor.transparent)
        painter = QPainter(shadowed)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(0, 0, 0, 6))
        body = QRect(m, m, out.width(), out.height()).translated(m // 4, m // 3)
        for i in range(max(4, m // 2), 0, -1):
            painter.drawRect(body.adjusted(-i, -i, i, i))
        painter.drawImage(m, m, out)
        painter.end()
        out = shadowed
    return out


def flatten_on_white(image: QImage) -> QImage:
    """Transparenz auf Weiß setzen (für JPEG)."""
    flat = QImage(image.size(), QImage.Format.Format_RGB32)
    flat.fill(QColor("white"))
    painter = QPainter(flat)
    painter.drawImage(0, 0, image)
    painter.end()
    return flat


_checker_cache: QBrush | None = None


def _checker_brush() -> QBrush:
    """Schachbrettmuster hinter durchsichtigen Bildstellen. Wird nur einmal gebaut."""
    global _checker_cache
    if _checker_cache is None:
        tile = QPixmap(16, 16)
        tile.fill(QColor("#ffffff"))
        painter = QPainter(tile)
        painter.fillRect(0, 0, 8, 8, QColor("#cfcfcf"))
        painter.fillRect(8, 8, 8, 8, QColor("#cfcfcf"))
        painter.end()
        _checker_cache = QBrush(tile)
    return _checker_cache


def _copy_annotation(a: Annotation) -> Annotation:
    return replace(
        a,
        color=QColor(a.color),
        start=QPoint(a.start),
        end=QPoint(a.end),
        points=[QPoint(p) for p in a.points],
    )


class Canvas(QWidget):
    changed = Signal()  # Bildgröße hat sich geändert
    selection_changed = Signal(object)  # Annotation oder None
    modified = Signal()  # etwas wurde geändert (für das Sternchen im Fenstertitel)
    zoom_changed = Signal(float)
    zoom_requested = Signal(int, QPoint)  # Rad-Schritte, Position auf der Zeichenfläche

    def __init__(
        self,
        capture: Capture,
        parent: QWidget | None = None,
        annotations: list[Annotation] | None = None,
        effects: Effects | None = None,
        transparent: bool = False,
    ):
        super().__init__(parent)
        self._capture = capture
        # Hat der Radierer Stellen durchsichtig gemacht? Dann liegt ein Schachbrett unter dem Bild.
        self.has_transparency = transparent
        self.zoom = 1.0
        self._selected: Annotation | None = None
        self.annotations: list[Annotation] = list(annotations or [])
        # Zählt jede Änderung hoch, damit der Editor „ungespeicherte Änderungen" erkennt.
        self.revision = 0
        self.tool = Tool.ARROW
        self.color = QColor(config.DEFAULT_COLOR)
        self.stroke = config.DEFAULT_STROKE
        self.shadow = False
        self.fill = False
        self.magnify_factor = DEFAULT_FACTOR
        self.font_size = DEFAULT_FONT_SIZE
        self.bold = True
        self._erase_last: QPoint | None = None  # letzter Punkt des Radierstrichs
        self._paste_count = 0  # wie oft das Kopierte schon eingefügt wurde (für den Versatz)
        self._editor: InlineTextEdit | None = None
        self._editing: Annotation | None = None  # Element, dessen Text gerade im Feld steht
        self.effects = effects or Effects()
        self._undo: list[State] = []
        self._redo: list[State] = []
        # Letzte Eigenschaftsänderung (Name, Element, Zeitpunkt), um schnelle Folgen zusammenzufassen
        self._last_change: tuple[str, Annotation, float] | None = None
        self._draft: Annotation | None = None
        self._drag_last: QPoint | None = None
        self._drag_handle: str | None = None
        self._pending: State | None = None
        self._moved = False
        self._resize_to_capture()
        self.setCursor(Qt.CursorShape.CrossCursor)
        # Ein Klick auf die Fläche nimmt dem Textfeld den Fokus und übernimmt so den Text.
        self.setFocusPolicy(Qt.FocusPolicy.ClickFocus)

    @property
    def capture(self) -> Capture:
        return self._capture

    @property
    def selected(self) -> Annotation | None:
        return self._selected

    @selected.setter
    def selected(self, value: Annotation | None) -> None:
        self._selected = value
        self._last_change = None
        self.selection_changed.emit(value)

    def logical_size(self) -> QSize:
        """Bildgröße in logischen Pixeln (die Einheit der Annotationen)."""
        return QSize(
            round(self._capture.image.width() / self._capture.scale),
            round(self._capture.image.height() / self._capture.scale),
        )

    def _logical_rect(self) -> QRectF:
        size = self.logical_size()
        return QRectF(0, 0, size.width(), size.height())

    def _resize_to_capture(self) -> None:
        size = self.logical_size()
        self.setFixedSize(
            QSize(max(1, round(size.width() * self.zoom)), max(1, round(size.height() * self.zoom)))
        )
        self.changed.emit()

    def set_zoom(self, zoom: float) -> None:
        zoom = max(MIN_ZOOM, min(MAX_ZOOM, zoom))
        if abs(zoom - self.zoom) < 1e-6:
            return
        self.commit_edit()
        self.zoom = zoom
        self._resize_to_capture()
        self.zoom_changed.emit(zoom)
        self.update()

    def _pos(self, event) -> QPoint:
        """Mausposition in Bildkoordinaten (Zoom herausgerechnet)."""
        p = event.position()
        return QPoint(round(p.x() / self.zoom), round(p.y() / self.zoom))

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            steps = event.angleDelta().y() // 120
            if steps:
                self.zoom_requested.emit(int(steps), event.position().toPoint())
            event.accept()
        else:
            event.ignore()

    # --- Verlauf -----------------------------------------------------------

    def _state(self) -> State:
        return State(self._capture, [_copy_annotation(a) for a in self.annotations])

    def mark_changed(self) -> None:
        """Für Änderungen, die nicht im Verlauf stehen (zum Beispiel Rahmen und Schatten)."""
        self.revision += 1
        self.modified.emit()

    def _history_bytes(self) -> int:
        """Speicher der Bilder im Verlauf. Gleiche Bilder zählen nur einmal."""
        sizes = {}
        for image in (
            self._capture.image,
            *(s.capture.image for s in self._undo),
            *(s.capture.image for s in self._redo),
        ):
            sizes[image.cacheKey()] = image.sizeInBytes()
        return sum(sizes.values())

    def _trim_history(self) -> None:
        """Wirft die ältesten Schritte weg, wenn der Verlauf zu viel Speicher für Bilder braucht.

        Jeder Radierstrich hält eine ganze Bildkopie. Bei einem großen Screenshot würden
        viele Striche sonst Gigabyte belegen.
        """
        # Den letzten Schritt behalten wir immer, sonst ließe sich bei sehr großen Bildern nie
        # etwas rückgängig machen. Das Budget wird dann höchstens um ein Bild überschritten.
        while len(self._undo) > 1 and self._history_bytes() > HISTORY_IMAGE_BUDGET:
            del self._undo[0]

    def _commit_change(self, name: str, target: Annotation) -> None:
        """Verlaufseintrag vor dem Ändern einer Eigenschaft von `target`.

        Mehrere schnelle Änderungen derselben Eigenschaft (Pfeiltasten oder Mausrad im
        Zahlenfeld) ergeben zusammen einen Schritt, sonst wäre der Verlauf sofort voll.
        """
        now = time.monotonic()
        last = self._last_change
        if (
            last is not None
            and last[0] == name
            and last[1] is target
            and now - last[2] <= MERGE_SECONDS
        ):
            self.mark_changed()  # der Zustand davor steht schon im Verlauf
        else:
            self._commit(self._state())
        self._last_change = (name, target, now)

    def _commit(self, state: State) -> None:
        self._last_change = None
        self.revision += 1
        self._undo.append(state)
        if len(self._undo) > MAX_HISTORY:
            del self._undo[0]
        self._redo.clear()
        self._trim_history()
        self.modified.emit()

    def _restore(self, state: State) -> None:
        self.revision += 1
        self.modified.emit()
        self._capture = state.capture
        self.annotations = [_copy_annotation(a) for a in state.annotations]
        self.selected = None
        self._resize_to_capture()
        self.update()

    def undo(self) -> None:
        self.commit_edit()
        if self._undo:
            self._redo.append(self._state())
            self._restore(self._undo.pop())

    def redo(self) -> None:
        self.commit_edit()
        if self._redo:
            self._undo.append(self._state())
            self._restore(self._redo.pop())

    # --- Änderungen --------------------------------------------------------

    def set_tool(self, tool: Tool) -> None:
        self.commit_edit()
        self.tool = tool
        self.selected = None
        self.setCursor(
            Qt.CursorShape.ArrowCursor if tool is Tool.SELECT else Qt.CursorShape.CrossCursor
        )
        self.update()

    def set_color(self, color: QColor) -> None:
        self.commit_edit()
        self.color = QColor(color)
        if self._selected is not None and self._selected.color != self.color:
            self._commit(self._state())
            self._selected.color = QColor(color)
            self.update()

    def set_stroke(self, value: int) -> None:
        self.commit_edit()
        self.stroke = value
        if self._selected is not None and self._selected.stroke != value:
            self._commit_change("stroke", self._selected)
            self._selected.stroke = value
            self.update()

    def set_shadow(self, value: bool) -> None:
        self.commit_edit()
        self.shadow = value
        if self._selected is not None and self._selected.shadow != value:
            self._commit(self._state())
            self._selected.shadow = value
            self.update()

    def _selected_text(self) -> Annotation | None:
        a = self._selected
        return a if a is not None and a.tool in (Tool.TEXT, Tool.CALLOUT) else None

    def set_font_size(self, value: int) -> None:
        """Schriftgröße in Punkt für neue und das ausgewählte Text-Element."""
        self.commit_edit()
        self.font_size = value
        target = self._selected_text()
        if target is not None and font_size_of(target) != value:
            self._commit_change("font_size", target)
            target.font_size = value
            self.update()

    def set_bold(self, value: bool) -> None:
        self.commit_edit()
        self.bold = value
        target = self._selected_text()
        if target is not None and target.bold != value:
            self._commit(self._state())
            target.bold = value
            self.update()

    def delete_selected(self) -> None:
        if self._selected is None:
            return
        self._commit(self._state())
        self.annotations = [a for a in self.annotations if a is not self._selected]
        self.selected = None
        self._renumber_steps()
        self.update()

    def _renumber_steps(self) -> None:
        number = 0
        for a in self.annotations:
            if a.tool is Tool.STEP:
                number += 1
                a.text = str(number)

    def _add(self, annotation: Annotation) -> None:
        self._commit(self._state())
        self.annotations.append(annotation)
        self.update()

    def apply_crop(self, rect: QRect) -> bool:
        """Schneidet das Bild auf `rect` (logische Koordinaten) zu."""
        self.commit_edit()
        s = self._capture.scale
        physical = QRect(
            round(rect.x() * s),
            round(rect.y() * s),
            round(rect.width() * s),
            round(rect.height() * s),
        ).intersected(self._capture.image.rect())
        if physical.width() < 2 or physical.height() < 2:
            return False
        self._commit(self._state())
        self._capture = Capture(self._capture.image.copy(physical), s)
        offset = QPoint(round(physical.x() / s), round(physical.y() / s))
        for a in self.annotations:
            translate_annotation(a, -offset)
        self.selected = None
        self._resize_to_capture()
        self.update()
        return True

    def resize_image(self, percent: int) -> bool:
        """Skaliert Bild und Annotationen auf `percent` Prozent."""
        self.commit_edit()
        if percent == 100 or not 5 <= percent <= 800:
            return False
        f = percent / 100
        image = self._capture.image
        size = QSize(max(1, round(image.width() * f)), max(1, round(image.height() * f)))
        self._commit(self._state())
        scaled = image.scaled(
            size, Qt.AspectRatioMode.IgnoreAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
        self._capture = Capture(scaled, self._capture.scale)
        for a in self.annotations:
            scale_annotation(a, f)
            if a.tool in PATCH_TOOLS:
                update_patch(self._capture, a)
        self.selected = None
        self._resize_to_capture()
        self.update()
        return True

    def export_image(self) -> QImage:
        self.commit_edit()  # ein noch offener Text soll im Bild landen
        rendered = render_image(self._capture, self.annotations)
        return apply_effects(rendered, self.effects, self._capture.scale)

    # --- Zeichnen ----------------------------------------------------------

    def paintEvent(self, event):
        # Das Widget und alle Annotationen rechnen in logischen Pixeln; nur der
        # Zoom skaliert die Darstellung (der Export nutzt die Gerätepixel).
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, self.zoom < 1)
        painter.scale(self.zoom, self.zoom)
        if self.has_transparency:  # durchsichtige Stellen sieht man als Schachbrett
            painter.fillRect(self._logical_rect(), _checker_brush())
        painter.drawImage(self._logical_rect(), self._capture.image)
        for annotation in self.annotations:
            if annotation is self._editing:
                continue  # sein Text steht gerade im Eingabefeld
            draw_annotation(painter, annotation)
        if self._draft is not None:
            if self._draft.tool is Tool.CROP:
                self._paint_crop_preview(painter, self._draft)
            else:
                draw_annotation(painter, self._draft)
        if self._selected is not None:
            self._paint_selection(painter, self._selected)
        painter.end()

    def _paint_selection(self, painter: QPainter, annotation: Annotation) -> None:
        pen = QPen(QColor("#1e88e5"))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(annotation_bounds(annotation))
        solid = QPen(QColor("#1e88e5"))
        solid.setCosmetic(True)
        painter.setPen(solid)
        painter.setBrush(QColor("white"))
        half = 3 / self.zoom
        for point in handle_points(annotation).values():
            painter.drawRect(QRectF(point.x() - half, point.y() - half, 2 * half, 2 * half))
        painter.setBrush(Qt.BrushStyle.NoBrush)

    def _paint_crop_preview(self, painter: QPainter, draft: Annotation) -> None:
        rect = QRectF(QRect(draft.start, draft.end).normalized())
        outside = QPainterPath()
        outside.addRect(self._logical_rect())
        inside = QPainterPath()
        inside.addRect(rect)
        painter.fillPath(outside.subtracted(inside), QColor(0, 0, 0, 130))
        pen = QPen(QColor("white"))
        pen.setStyle(Qt.PenStyle.DashLine)
        pen.setCosmetic(True)
        painter.setPen(pen)
        painter.setBrush(Qt.BrushStyle.NoBrush)
        painter.drawRect(rect)

    # --- Maus --------------------------------------------------------------

    def _hit(self, pos: QPoint) -> Annotation | None:
        for annotation in reversed(self.annotations):
            if hit_test(annotation, pos):
                return annotation
        return None

    def _next_step_number(self) -> int:
        return sum(1 for a in self.annotations if a.tool is Tool.STEP) + 1

    def _new_annotation(self, tool: Tool, pos: QPoint, text: str = "") -> Annotation:
        return Annotation(
            tool,
            QColor(self.color),
            self.stroke,
            pos,
            pos,
            text,
            shadow=self.shadow,
            font_size=self.font_size,
            bold=self.bold,
            fill=self.fill,
            factor=self.magnify_factor,
        )

    # --- Text direkt im Bild bearbeiten ---------------------------------------

    def is_editing_text(self) -> bool:
        return self._editor is not None

    def commit_edit(self) -> None:
        """Übernimmt den Text, der gerade im Eingabefeld steht (falls eines offen ist)."""
        if self._editor is not None:
            self._editor.finish()

    def _open_editor(
        self,
        rect: QRect,
        text: str,
        font: QFont,
        foreground: QColor,
        background: QColor,
        on_commit,
        wrap: bool = False,
    ) -> None:
        """Öffnet das Eingabefeld über `rect` (Bildkoordinaten) und ruft `on_commit(text)` auf."""
        self.commit_edit()
        editor = InlineTextEdit(
            self, text, font, foreground, background, self.zoom, wrap=wrap, center=wrap
        )
        z = self.zoom
        editor.move(round(rect.x() * z) - OFFSET, round(rect.y() * z) - OFFSET)
        if wrap:
            editor.resize(round(rect.width() * z) + 2 * OFFSET, round(rect.height() * z) + 2 * OFFSET)
        else:
            editor.fit()
        self._editor = editor
        editor.committed.connect(lambda value: self._close_editor(on_commit, value))
        editor.cancelled.connect(lambda: self._close_editor(None, ""))
        editor.show()
        editor.setFocus()

    def _close_editor(self, on_commit, text: str) -> None:
        editor, self._editor = self._editor, None
        self._editing = None
        if editor is not None:
            editor.hide()
            editor.deleteLater()
        if on_commit is not None:
            on_commit(text)
        self.update()

    def _text_background(self, color: QColor) -> QColor:
        """Heller Untergrund fürs Eingabefeld, bei heller Textfarbe ein dunkler."""
        return QColor(35, 35, 35) if color.lightness() > 200 else QColor(255, 255, 255)

    def edit_annotation(self, a: Annotation) -> None:
        """Bearbeitet den Text eines Text- oder Sprechblasen-Elements direkt im Bild."""
        if a.tool is Tool.TEXT:
            rect = text_rect(a)
            foreground, background, wrap = a.color, self._text_background(a.color), False
        elif a.tool is Tool.CALLOUT:
            rect = QRect(a.start, a.end).normalized()
            foreground, background, wrap = _contrast(a.color), a.color, True
        else:
            return
        self.selected = a

        def commit(text: str) -> None:
            text = text.rstrip()
            if a.tool is Tool.TEXT and not text.strip():
                if any(item is a for item in self.annotations):  # leer = Element entfernen
                    self.delete_selected_item(a)
            elif text.strip() and text != a.text:
                self._commit(self._state())
                a.text = text

        self._open_editor(rect, a.text, text_font(a), foreground, background, commit, wrap=wrap)
        self._editing = a  # erst nach dem Öffnen setzen, `_open_editor` räumt den alten Stand ab
        self.update()

    def edit_selected(self) -> None:
        """Für F2: den Text des ausgewählten Elements bearbeiten."""
        if self._selected_text() is not None:
            self.edit_annotation(self._selected)

    def delete_selected_item(self, a: Annotation) -> None:
        self._commit(self._state())
        self.annotations = [item for item in self.annotations if item is not a]
        if self._selected is a:
            self.selected = None
        self._renumber_steps()

    def _begin_new_text(self, pos: QPoint) -> None:
        """Neues Textfeld: die obere linke Ecke des Textes liegt an der Klickstelle."""
        probe = self._new_annotation(Tool.TEXT, pos)
        font = text_font(probe)
        ascent = QFontMetrics(font).ascent()
        probe.start = probe.end = QPoint(pos.x(), pos.y() + ascent)

        def commit(text: str) -> None:
            text = text.rstrip()
            if text.strip():
                probe.text = text
                self._add(probe)
                self.selected = probe  # gleich weiter anpassbar: Farbe, Größe, Verschieben

        rect = QRect(pos, QSize(round(MIN_WIDTH / self.zoom), QFontMetrics(font).height()))
        self._open_editor(rect, "", font, probe.color, self._text_background(probe.color), commit)

    def _begin_new_callout(self, draft: Annotation) -> None:
        def commit(text: str) -> None:
            if text.strip():
                draft.text = text.strip()
                self._add(draft)

        rect = QRect(draft.start, draft.end).normalized()
        self._open_editor(
            rect, "", text_font(draft), _contrast(draft.color), draft.color, commit, wrap=True
        )

    # --- Maus --------------------------------------------------------------------

    def mousePressEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        self.commit_edit()
        pos = self._pos(event)
        if self.tool is Tool.SELECT:
            self._press_select(pos)
            return
        self.selected = None
        if self.tool is Tool.ERASER:
            self._begin_erase(pos)
            return
        if self.tool is Tool.TEXT:
            existing = self._hit(pos)
            if existing is not None and existing.tool in (Tool.TEXT, Tool.CALLOUT):
                self.edit_annotation(existing)  # auf vorhandenen Text klicken = bearbeiten
            else:
                self._begin_new_text(pos)
            return
        if self.tool is Tool.STEP:
            self._add(self._new_annotation(Tool.STEP, pos, str(self._next_step_number())))
            return
        self._draft = self._new_annotation(self.tool, pos)
        if self.tool is Tool.PEN:
            self._draft.points = [pos]

    def _press_select(self, pos: QPoint) -> None:
        if self._selected is not None:
            handle = handle_at(self._selected, pos, HANDLE_SIZE / self.zoom)
            if handle is not None:
                self._pending = self._state()
                normalize_box(self._selected)
                self._drag_handle = handle
                self._drag_last = pos
                self._moved = False
                return
        self.selected = self._hit(pos)
        if self._selected is not None:
            self._drag_last = pos
            self._pending = self._state()
            self._moved = False
        self.update()

    def mouseMoveEvent(self, event):
        pos = self._pos(event)
        if self._erase_last is not None:
            self._erase_to(pos)
        elif self._drag_last is not None and self._selected is not None:
            if self._drag_handle is not None:
                if pos != self._drag_last:
                    resize_with_handle(self._selected, self._drag_handle, pos)
                    self._drag_last = pos
                    self._moved = True
                    self._refresh_live_patch(self._selected)
                    self.update()
            else:
                delta = pos - self._drag_last
                if delta != QPoint(0, 0):
                    translate_annotation(self._selected, delta)
                    self._drag_last = pos
                    self._moved = True
                    self._refresh_live_patch(self._selected)
                    self.update()
        elif self._draft is not None:
            self._extend_draft(self._draft, pos, bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier))
            self._refresh_live_patch(self._draft)
            self.update()

    def _refresh_live_patch(self, a: Annotation) -> None:
        """Die Lupe zeigt schon beim Ziehen und Verschieben, was sie vergrößert."""
        if a.tool is Tool.MAGNIFY:
            update_patch(self._capture, a)

    @staticmethod
    def _extend_draft(draft: Annotation, pos: QPoint, shift: bool) -> None:
        if draft.tool is Tool.PEN:
            if shift:  # Umschalt: gerade Linie in 45°-Schritten
                draft.points = [draft.start, constrain(Tool.LINE, draft.start, pos)]
            elif (pos - draft.points[-1]).manhattanLength() >= PEN_MIN_STEP:
                draft.points.append(pos)
            draft.end = draft.points[-1]
            return
        draft.end = constrain(draft.tool, draft.start, pos) if shift else pos

    def mouseReleaseEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton:
            return
        if self._erase_last is not None:
            self._finish_erase()
            return
        if self._drag_last is not None:
            self._finish_drag()
            return
        if self._draft is None:
            return
        draft = self._draft
        self._draft = None
        self._extend_draft(
            draft, self._pos(event), bool(event.modifiers() & Qt.KeyboardModifier.ShiftModifier)
        )
        if draft.tool is Tool.PEN:
            bounds = annotation_bounds(replace(draft, stroke=0))
            if len(draft.points) < 2 or (bounds.width() < MIN_DRAG and bounds.height() < MIN_DRAG):
                self.update()
                return
            self._add(draft)
            return
        dx = abs(draft.end.x() - draft.start.x())
        dy = abs(draft.end.y() - draft.start.y())
        if dx < MIN_DRAG and dy < MIN_DRAG:
            self.update()
            return
        rect = QRect(draft.start, draft.end).normalized()
        if draft.tool is Tool.CROP:
            self.apply_crop(rect)
            return
        if draft.tool in PATCH_TOOLS:
            update_patch(self._capture, draft)
        elif draft.tool is Tool.CALLOUT:
            self._begin_new_callout(draft)  # der Text wird direkt in der Blase getippt
            return
        self._add(draft)

    def _finish_drag(self) -> None:
        self._drag_last = None
        self._drag_handle = None
        if self._moved and self._pending is not None and self._selected is not None:
            self._commit(self._pending)
            if self._selected.tool in PATCH_TOOLS:
                update_patch(self._capture, self._selected)
        self._pending = None
        self._moved = False
        self.update()

    def mouseDoubleClickEvent(self, event):
        if event.button() != Qt.MouseButton.LeftButton or self.tool is not Tool.SELECT:
            return
        target = self._hit(self._pos(event))
        if target is not None and target.tool in (Tool.TEXT, Tool.CALLOUT):
            self.edit_annotation(target)

    # --- Radierer ----------------------------------------------------------------------

    def eraser_width(self) -> int:
        """Breite des Radierers in Bildpixeln, aus der Strichstärke abgeleitet."""
        return max(6, self.stroke * ERASER_FACTOR)

    def _begin_erase(self, pos: QPoint) -> None:
        """Beginnt einen Radierstrich. Das Bild wird vorher kopiert, damit Rückgängig es zurückholt."""
        self._commit(self._state())  # der Verlauf behält das unveränderte Bild
        image = self._capture.image.copy()
        if image.format() != QImage.Format.Format_ARGB32:
            image = image.convertToFormat(QImage.Format.Format_ARGB32)  # nur dieses Format kennt „durchsichtig"
        self._capture = Capture(image, self._capture.scale)
        self._trim_history()  # die neue Kopie zählt jetzt mit, vorher war sie noch nicht da
        self.has_transparency = True
        self._erase_last = pos
        self._erase_segment(pos, pos)

    def _erase_to(self, pos: QPoint) -> None:
        if self._erase_last is not None and pos != self._erase_last:
            self._erase_segment(self._erase_last, pos)
            self._erase_last = pos

    def _erase_segment(self, a: QPoint, b: QPoint) -> None:
        s = self._capture.scale
        painter = QPainter(self._capture.image)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_Clear)
        pen = QPen()
        pen.setWidthF(self.eraser_width() * s)
        pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        painter.setPen(pen)
        start, end = QPointF(a.x() * s, a.y() * s), QPointF(b.x() * s, b.y() * s)
        if a == b:
            painter.drawPoint(start)
        else:
            painter.drawLine(start, end)
        painter.end()
        self.update()

    def _finish_erase(self) -> None:
        self._erase_last = None
        for a in self.annotations:  # Unschärfe und Lupe zeigen das Bild darunter, jetzt anders
            if a.tool in PATCH_TOOLS:
                update_patch(self._capture, a)
        self.update()

    # --- Füllung und Lupe ------------------------------------------------------------------

    def set_fill(self, value: bool) -> None:
        self.commit_edit()
        self.fill = value
        target = self._selected
        if target is not None and target.tool in (Tool.RECTANGLE, Tool.ELLIPSE) and target.fill != value:
            self._commit(self._state())
            target.fill = value
            self.update()

    def set_magnify_factor(self, value: float) -> None:
        self.commit_edit()
        value = max(MIN_FACTOR, min(MAX_FACTOR, float(value)))
        self.magnify_factor = value
        target = self._selected
        if target is not None and target.tool is Tool.MAGNIFY and target.factor != value:
            self._commit_change("factor", target)
            target.factor = value
            update_patch(self._capture, target)
            self.update()

    # --- Elemente kopieren, einfügen, ordnen -------------------------------------------------

    def copy_selected(self) -> bool:
        """Legt das ausgewählte Element in die Zwischenablage (auch für andere Editor-Fenster)."""
        a = self._selected
        if a is None:
            return False
        data = json.dumps([annotation_to_dict(a)], ensure_ascii=False).encode("utf-8")
        mime = QMimeData()
        mime.setData(CLIPBOARD_MIME, QByteArray(data))
        if a.text:
            mime.setText(a.text)  # Text lässt sich so auch in andere Programme einfügen
        QGuiApplication.clipboard().setMimeData(mime)
        self._paste_count = 0
        return True

    def clipboard_elements(self) -> list[Annotation]:
        """Die Elemente aus der Zwischenablage; leer, wenn dort keine oder defekte Daten liegen."""
        mime = QGuiApplication.clipboard().mimeData()
        if mime is None or not mime.hasFormat(CLIPBOARD_MIME):
            return []
        try:
            items = json.loads(bytes(mime.data(CLIPBOARD_MIME)).decode("utf-8"))
            return [annotation_from_dict(item) for item in items]
        except (ValueError, TypeError, ProjectError):
            return []

    def can_paste(self) -> bool:
        return bool(self.clipboard_elements())

    def paste(self, at: QPoint | None = None) -> bool:
        """Fügt die kopierten Elemente ein: an `at` oder leicht versetzt neben das Original."""
        elements = self.clipboard_elements()
        if not elements:
            return False
        self.commit_edit()
        self._paste_count += 1
        if at is not None:
            delta = at - annotation_bounds(elements[0]).topLeft()
        else:
            delta = QPoint(PASTE_OFFSET, PASTE_OFFSET) * self._paste_count
        self._commit(self._state())
        for element in elements:
            translate_annotation(element, delta)
            if element.tool in PATCH_TOOLS:
                update_patch(self._capture, element)  # das Bild darunter ist ein anderes
            self.annotations.append(element)
        self._renumber_steps()
        self.selected = elements[-1]
        self.update()
        return True

    def cut_selected(self) -> bool:
        if not self.copy_selected():
            return False
        self.delete_selected()
        return True

    def duplicate_selected(self) -> bool:
        a = self._selected
        if a is None:
            return False
        self.commit_edit()
        copy = _copy_annotation(a)
        translate_annotation(copy, QPoint(PASTE_OFFSET, PASTE_OFFSET))
        if copy.tool in PATCH_TOOLS:
            update_patch(self._capture, copy)
        self._commit(self._state())
        self.annotations.append(copy)
        self._renumber_steps()
        self.selected = copy
        self.update()
        return True

    def _reorder_selected(self, to_front: bool) -> bool:
        a = self._selected
        if a is None:
            return False
        index = next((i for i, item in enumerate(self.annotations) if item is a), None)
        if index is None or (to_front and index == len(self.annotations) - 1) or (
            not to_front and index == 0
        ):
            return False  # liegt schon ganz vorn beziehungsweise hinten
        self._commit(self._state())
        self.annotations.pop(index)
        self.annotations.insert(len(self.annotations) if to_front else 0, a)
        self._renumber_steps()
        self.update()
        return True

    def bring_to_front(self) -> bool:
        return self._reorder_selected(True)

    def send_to_back(self) -> bool:
        return self._reorder_selected(False)

    def build_context_menu(self, pos: QPoint) -> QMenu:
        """Menü für einen Rechtsklick an `pos` (Bildkoordinaten). Wählt das Element darunter aus."""
        self.selected = self._hit(pos)
        has_element = self._selected is not None
        menu = QMenu(self)

        def add(label: str, slot, enabled: bool = True) -> None:
            action = menu.addAction(label)
            action.setEnabled(enabled)
            action.triggered.connect(lambda _checked=False: slot())

        add("Kopieren\tStrg+C", self.copy_selected, has_element)
        add("Ausschneiden\tStrg+X", self.cut_selected, has_element)
        add("Duplizieren\tStrg+D", self.duplicate_selected, has_element)
        add("Einfügen\tStrg+V", lambda: self.paste(pos), self.can_paste())
        menu.addSeparator()
        add("Nach vorn", self.bring_to_front, has_element)
        add("Nach hinten", self.send_to_back, has_element)
        menu.addSeparator()
        add("Löschen\tEntf", self.delete_selected, has_element)
        return menu

    def contextMenuEvent(self, event) -> None:
        self.commit_edit()
        p = event.pos()
        pos = QPoint(round(p.x() / self.zoom), round(p.y() / self.zoom))
        menu = self.build_context_menu(pos)
        try:
            menu.exec(event.globalPos())
        finally:
            menu.deleteLater()  # sonst bleibt pro Rechtsklick ein verstecktes Menü liegen
        self.update()


class EditorWindow(QMainWindow):
    capture_requested = Signal()  # roter Knopf „Neue Aufnahme"
    library_requested = Signal()  # Knopf „Bibliothek"

    def __init__(
        self,
        capture: Capture,
        parent: QWidget | None = None,
        project: Project | None = None,
        project_path: Path | None = None,
    ):
        """`project`: gespeicherte Zeichnungen und Effekte, die weiterbearbeitet werden.

        `project_path`: Projektdatei, in die „In Bibliothek speichern" zurückschreibt.
        """
        super().__init__(parent)
        # Beim Schließen wirklich freigeben, samt Bild und Rückgängig-Verlauf. Sonst bliebe jedes
        # geschlossene Fenster im Speicher (das Programm hält eine Liste der Editoren).
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self._project_path = project_path
        if project is not None:
            capture = project.capture
        self._canvas = Canvas(
            capture,
            annotations=project.annotations if project else None,
            effects=project.effects if project else None,
            transparent=project.transparent if project else False,
        )
        self._clean_revision = self._canvas.revision  # Stand, der schon gespeichert ist
        self._update_title()

        scroll = QScrollArea()
        scroll.setWidget(self._canvas)
        scroll.setAlignment(Qt.AlignmentFlag.AlignCenter)
        scroll.setStyleSheet("QScrollArea { background: #d5d9df; }")
        self.setCentralWidget(scroll)
        self._scroll = scroll
        self._fitted_once = False
        # Timer als Kind des Fensters: Wird das Fenster geschlossen, verschwinden sie mit. Ein
        # kontextloses QTimer.singleShot würde danach auf gelöschte Widgets zugreifen.
        self._fit_timer = QTimer(self)
        self._fit_timer.setSingleShot(True)
        self._fit_timer.setInterval(0)
        self._fit_timer.timeout.connect(self._fit_if_larger)
        self._copy_label_timer = QTimer(self)
        self._copy_label_timer.setSingleShot(True)
        self._copy_label_timer.setInterval(1500)
        self._copy_label_timer.timeout.connect(self._reset_copy_label)

        self._build_action_bar()
        self._build_tool_bar()
        self._build_properties()
        self._build_status_bar()

        self._canvas.modified.connect(self._update_title)
        self._canvas.changed.connect(self._update_size_label)
        self._canvas.selection_changed.connect(self._sync_properties)
        self._canvas.zoom_requested.connect(self._zoom_at)
        self._canvas.zoom_changed.connect(self._update_zoom_label)
        self._update_size_label()
        self._update_zoom_label(self._canvas.zoom)
        self._sync_properties(None)

        self.resize(
            min(self._canvas.width() + 360, 1500),
            min(self._canvas.height() + 130, 900),
        )

    # --- Aufbau ------------------------------------------------------------

    def _add_action(
        self, bar: QToolBar, label: str, slot, shortcut=None, checkable: bool = False
    ) -> QAction:
        action = QAction(label, self)
        action.setCheckable(checkable)
        if shortcut is not None:
            action.setShortcut(shortcut)
        if checkable:
            action.toggled.connect(slot)
        else:
            action.triggered.connect(slot)
        bar.addAction(action)
        self.addAction(action)
        return action

    def _build_action_bar(self) -> None:
        bar = QToolBar("Aktionen")
        bar.setMovable(False)
        self.addToolBar(Qt.ToolBarArea.TopToolBarArea, bar)
        c = self._canvas
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)

        capture = self._add_action(bar, "●  Neue Aufnahme", lambda: self.capture_requested.emit())
        capture.setToolTip("Neue Aufnahme mit den Einstellungen des Capture-Fensters")
        self._style_button(bar, capture, BUTTON_RED)
        library = self._add_action(bar, "▤  Bibliothek", lambda: self.library_requested.emit())
        library.setToolTip("Bibliothek mit allen Aufnahmen öffnen (Strg+Umschalt+L)")
        self._style_button(bar, library, BUTTON_GRAY_OUTLINE)
        bar.addSeparator()

        self._add_action(bar, "Rückgängig", c.undo, QKeySequence.StandardKey.Undo)
        self._add_action(bar, "Wiederholen", c.redo, QKeySequence.StandardKey.Redo)
        self._add_action(bar, "Löschen", c.delete_selected, QKeySequence.StandardKey.Delete)
        bar.addSeparator()
        self._add_action(bar, "Größe ändern…", self._resize_dialog)
        self._border_action = self._add_action(
            bar, "Rahmen", self._toggle_border, checkable=True
        )
        self._shadow_action = self._add_action(
            bar, "Schatten", self._toggle_shadow, checkable=True
        )
        # Gespeicherte Effekte sind beim Öffnen schon eingeschaltet.
        self._border_action.setChecked(c.effects.border)
        self._shadow_action.setChecked(c.effects.shadow)

        spacer = QWidget()
        spacer.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        bar.addWidget(spacer)

        self._copy_action = self._add_action(bar, "Kopieren", self._copy)
        self._copy_action.setToolTip(
            "Das ganze Bild in die Zwischenablage kopieren. Strg+C macht dasselbe, außer ein "
            "Element ist mit dem Auswahl-Werkzeug markiert: dann wird nur dieses Element kopiert."
        )
        self._style_button(bar, self._copy_action, BUTTON_BLUE)
        copy_close = self._add_action(
            bar, "Kopieren && schließen", self._copy_and_close, QKeySequence("Ctrl+Shift+C")
        )
        copy_close.setToolTip("Kopieren und dieses Fenster schließen (Strg+Umschalt+C)")
        self._style_button(bar, copy_close, BUTTON_BLUE_OUTLINE)
        self._add_action(bar, "Speichern…", self._save, QKeySequence.StandardKey.Save)
        to_library = self._add_action(
            bar, "In Bibliothek speichern", self._save_to_library, QKeySequence("Ctrl+L")
        )
        to_library.setToolTip("Bearbeitete Fassung ohne Dialog in der Bibliothek ablegen (Strg+L)")

        # F2: Text des ausgewählten Elements bearbeiten (ohne eigenen Knopf).
        edit_text = QAction("Text bearbeiten", self)
        edit_text.setShortcut(Qt.Key.Key_F2)
        edit_text.triggered.connect(self._canvas.edit_selected)
        self.addAction(edit_text)

        # Elemente kopieren, ausschneiden, einfügen, duplizieren (auch über das Rechtsklick-Menü).
        for sequence, slot in (
            (QKeySequence.StandardKey.Copy, self._copy_smart),
            (QKeySequence.StandardKey.Cut, self._cut_element),
            (QKeySequence.StandardKey.Paste, self._paste_element),
            (QKeySequence("Ctrl+D"), self._duplicate_element),
        ):
            shortcut = QAction(self)
            shortcut.setShortcut(sequence)
            shortcut.triggered.connect(slot)
            self.addAction(shortcut)

    @staticmethod
    def _style_button(bar: QToolBar, action: QAction, css: str) -> None:
        button = bar.widgetForAction(action)
        if button is not None:
            button.setStyleSheet(css)

    def _build_tool_bar(self) -> None:
        bar = QToolBar("Werkzeuge")
        bar.setMovable(False)
        bar.setOrientation(Qt.Orientation.Vertical)
        bar.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.addToolBar(Qt.ToolBarArea.LeftToolBarArea, bar)

        group = QActionGroup(self)
        group.setExclusive(True)
        for tool in Tool:
            action = QAction(f"{TOOL_GLYPHS[tool]}  {tool.value}", self)
            action.setCheckable(True)
            action.triggered.connect(lambda _checked=False, t=tool: self._canvas.set_tool(t))
            group.addAction(action)
            bar.addAction(action)
            if tool is self._canvas.tool:
                action.setChecked(True)

    def _build_properties(self) -> None:
        panel = QWidget()
        layout = QVBoxLayout(panel)

        layout.addWidget(QLabel("<b>Schnellstile</b>"))
        grid = QGridLayout()
        for index, hex_color in enumerate(QUICK_COLORS):
            swatch = QPushButton()
            swatch.setFixedSize(30, 30)
            swatch.setStyleSheet(f"background: {hex_color}; border: 1px solid #888;")
            swatch.clicked.connect(
                lambda _checked=False, h=hex_color: self._apply_color(QColor(h))
            )
            grid.addWidget(swatch, index // 4, index % 4)
        layout.addLayout(grid)

        layout.addWidget(QLabel("<b>Farbe</b>"))
        self._color_preview = QPushButton("Farbe wählen…")
        self._color_preview.clicked.connect(self._pick_color)
        layout.addWidget(self._color_preview)

        layout.addWidget(QLabel("<b>Stärke</b>"))
        self._stroke_spin = QSpinBox()
        self._stroke_spin.setRange(MIN_STROKE, MAX_STROKE)
        self._stroke_spin.valueChanged.connect(self._canvas.set_stroke)
        layout.addWidget(self._stroke_spin)

        layout.addWidget(QLabel("<b>Schrift</b>"))
        self._font_spin = QSpinBox()
        self._font_spin.setRange(MIN_FONT_SIZE, MAX_FONT_SIZE)
        self._font_spin.setSuffix(" pt")
        self._font_spin.valueChanged.connect(self._canvas.set_font_size)
        layout.addWidget(self._font_spin)
        self._bold_box = QCheckBox("Fett")
        self._bold_box.toggled.connect(self._canvas.set_bold)
        layout.addWidget(self._bold_box)

        self._fill_box = QCheckBox("Füllen (Rechteck, Ellipse)")
        self._fill_box.toggled.connect(self._canvas.set_fill)
        layout.addWidget(self._fill_box)
        self._shadow_box = QCheckBox("Schatten")
        self._shadow_box.toggled.connect(self._canvas.set_shadow)
        layout.addWidget(self._shadow_box)

        layout.addWidget(QLabel("<b>Lupe</b>"))
        self._factor_spin = QDoubleSpinBox()
        self._factor_spin.setRange(MIN_FACTOR, MAX_FACTOR)
        self._factor_spin.setSingleStep(0.5)
        self._factor_spin.setDecimals(1)
        self._factor_spin.setSuffix(" ×")
        self._factor_spin.setToolTip("Vergrößerung der Lupe")
        self._factor_spin.valueChanged.connect(self._canvas.set_magnify_factor)
        layout.addWidget(self._factor_spin)

        layout.addStretch()

        dock = QDockWidget("Eigenschaften", self)
        dock.setFeatures(QDockWidget.DockWidgetFeature.NoDockWidgetFeatures)
        dock.setWidget(panel)
        dock.setFixedWidth(180)
        self.addDockWidget(Qt.DockWidgetArea.RightDockWidgetArea, dock)

    def _build_status_bar(self) -> None:
        bar = self.statusBar()
        self._size_label = QLabel()
        bar.addPermanentWidget(self._size_label)

        def button(text: str, slot, tip: str) -> QPushButton:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setFlat(True)
            b.clicked.connect(slot)
            bar.addPermanentWidget(b)
            return b

        button("−", lambda: self._zoom_center(-1), "Verkleinern (Strg+−)").setFixedWidth(28)
        self._zoom_label = QLabel()
        self._zoom_label.setMinimumWidth(48)
        self._zoom_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bar.addPermanentWidget(self._zoom_label)
        button("+", lambda: self._zoom_center(1), "Vergrößern (Strg++)").setFixedWidth(28)
        button("100 %", lambda: self._set_zoom_center(1.0), "Originalgröße (Strg+0)")
        button("Einpassen", self._fit, "An Fenster anpassen (Strg+9)")

        for sequence, slot in (
            (QKeySequence.StandardKey.ZoomIn, lambda: self._zoom_center(1)),
            (QKeySequence.StandardKey.ZoomOut, lambda: self._zoom_center(-1)),
            (QKeySequence("Ctrl+="), lambda: self._zoom_center(1)),
            (QKeySequence("Ctrl+0"), lambda: self._set_zoom_center(1.0)),
            (QKeySequence("Ctrl+9"), self._fit),
        ):
            action = QAction(self)
            action.setShortcut(sequence)
            action.triggered.connect(slot)
            self.addAction(action)

    # --- Zoom -----------------------------------------------------------------

    def _update_zoom_label(self, zoom: float) -> None:
        self._zoom_label.setText(f"{round(zoom * 100)} %")

    def _zoom_to(self, zoom: float, canvas_pos: QPoint) -> None:
        """Zoomt so, dass der Bildpunkt unter `canvas_pos` an seiner Stelle bleibt."""
        canvas = self._canvas
        old = canvas.zoom
        viewport_pos = canvas.mapTo(self._scroll.viewport(), canvas_pos)
        canvas.set_zoom(zoom)
        ratio = canvas.zoom / old
        bars = (
            (self._scroll.horizontalScrollBar(), canvas_pos.x(), viewport_pos.x()),
            (self._scroll.verticalScrollBar(), canvas_pos.y(), viewport_pos.y()),
        )
        for bar, canvas_coord, viewport_coord in bars:
            bar.setValue(round(canvas_coord * ratio - viewport_coord))

    def _zoom_at(self, steps: int, canvas_pos: QPoint) -> None:
        self._zoom_to(self._canvas.zoom * ZOOM_STEP**steps, canvas_pos)

    def _viewport_center(self) -> QPoint:
        return self._canvas.mapFrom(self._scroll.viewport(), self._scroll.viewport().rect().center())

    def _zoom_center(self, steps: int) -> None:
        self._zoom_at(steps, self._viewport_center())

    def _set_zoom_center(self, zoom: float) -> None:
        self._zoom_to(zoom, self._viewport_center())

    def fit_zoom(self) -> float:
        """Zoomfaktor, bei dem das ganze Bild in den sichtbaren Bereich passt."""
        size = self._canvas.logical_size()
        view = self._scroll.viewport().size()
        return min((view.width() - 4) / size.width(), (view.height() - 4) / size.height())

    def _fit(self) -> None:
        self._canvas.set_zoom(self.fit_zoom())
        self._scroll.horizontalScrollBar().setValue(0)
        self._scroll.verticalScrollBar().setValue(0)

    def showEvent(self, event):
        super().showEvent(event)
        if not self._fitted_once:
            self._fitted_once = True
            self._fit_timer.start()

    def _fit_if_larger(self) -> None:
        """Große Aufnahmen beim Öffnen auf Fenstergröße verkleinern."""
        if self.fit_zoom() < 1.0:
            self._fit()

    # --- Zusammenspiel ------------------------------------------------------

    def _set_color_preview(self, color: QColor) -> None:
        self._color_preview.setStyleSheet(
            f"background: {color.name()}; color: {_contrast(color).name()}; padding: 6px;"
        )

    def _sync_properties(self, annotation: Annotation | None) -> None:
        """Zeigt die Eigenschaften des ausgewählten Elements, sonst die Standardwerte."""
        color = annotation.color if annotation else self._canvas.color
        stroke = annotation.stroke if annotation else self._canvas.stroke
        shadow = annotation.shadow if annotation else self._canvas.shadow
        has_fill = annotation.fill if annotation else self._canvas.fill
        factor = (
            annotation.factor
            if annotation is not None and annotation.tool is Tool.MAGNIFY
            else self._canvas.magnify_factor
        )
        has_text = annotation is not None and annotation.tool in (Tool.TEXT, Tool.CALLOUT)
        font_size = font_size_of(annotation) if has_text else self._canvas.font_size
        bold = annotation.bold if has_text else self._canvas.bold
        self._set_color_preview(color)
        for widget, setter in (
            (self._stroke_spin, lambda: self._stroke_spin.setValue(stroke)),
            (self._shadow_box, lambda: self._shadow_box.setChecked(shadow)),
            (self._font_spin, lambda: self._font_spin.setValue(font_size)),
            (self._bold_box, lambda: self._bold_box.setChecked(bold)),
            (self._fill_box, lambda: self._fill_box.setChecked(has_fill)),
            (self._factor_spin, lambda: self._factor_spin.setValue(factor)),
        ):
            widget.blockSignals(True)
            setter()
            widget.blockSignals(False)

    def _update_size_label(self) -> None:
        image = self._canvas.capture.image
        self._size_label.setText(f"{image.width()} × {image.height()} px")

    def _apply_color(self, color: QColor) -> None:
        self._canvas.set_color(color)
        self._set_color_preview(color)

    def _pick_color(self) -> None:
        current = self._canvas.selected.color if self._canvas.selected else self._canvas.color
        color = QColorDialog.getColor(current, self, "Farbe wählen")
        if color.isValid():
            self._apply_color(color)

    def _toggle_border(self, checked: bool) -> None:
        if self._canvas.effects.border != checked:
            self._canvas.effects = replace(self._canvas.effects, border=checked)
            self._canvas.mark_changed()

    def _toggle_shadow(self, checked: bool) -> None:
        if self._canvas.effects.shadow != checked:
            self._canvas.effects = replace(self._canvas.effects, shadow=checked)
            self._canvas.mark_changed()

    def _resize_dialog(self) -> None:
        percent, ok = QInputDialog.getInt(
            self, "Größe ändern", "Skalierung in Prozent:", 100, 5, 800
        )
        if ok:
            self._canvas.resize_image(percent)

    # --- Gespeichert oder nicht ---------------------------------------------------

    def has_unsaved_changes(self) -> bool:
        """Wurde seit dem letzten Speichern oder Kopieren etwas geändert?"""
        return self._canvas.revision != self._clean_revision

    def _mark_clean(self) -> None:
        self._clean_revision = self._canvas.revision
        self._update_title()

    @property
    def project_path(self) -> Path | None:
        return self._project_path

    def _update_title(self) -> None:
        name = f" – {self._project_path.name}" if self._project_path else ""
        mark = " *" if self.has_unsaved_changes() else ""  # Sternchen: ungespeicherte Änderungen
        self.setWindowTitle(f"SnagitTool – Bearbeiten{name}{mark}")

    def closeEvent(self, event) -> None:
        self._canvas.commit_edit()  # ein noch offener Text zählt als Änderung
        if config.ASK_TO_SAVE and self.has_unsaved_changes():
            answer = QMessageBox.question(
                self,
                "SnagitTool",
                "Dieses Bild hat Änderungen, die weder gespeichert noch kopiert wurden.\n"
                "In der Bibliothek speichern, damit sie später weiterbearbeitet werden können?",
                QMessageBox.StandardButton.Save
                | QMessageBox.StandardButton.Discard
                | QMessageBox.StandardButton.Cancel,
                QMessageBox.StandardButton.Save,
            )
            if answer == QMessageBox.StandardButton.Cancel:
                event.ignore()
                return
            if answer == QMessageBox.StandardButton.Save and not self._save_to_library():
                event.ignore()  # Speichern ging schief: lieber offen lassen als Arbeit verlieren
                return
        event.accept()

    def _element_selected(self) -> bool:
        """Ist ein Element mit dem Auswahl-Werkzeug markiert? Dann meint Strg+C dieses Element."""
        return self._canvas.tool is Tool.SELECT and self._canvas.selected is not None

    def _copy_smart(self) -> None:
        if self._element_selected() and self._canvas.copy_selected():
            self.statusBar().showMessage("Element kopiert. Strg+V fügt es ein.", 4000)
        else:
            self._copy()

    def _cut_element(self) -> None:
        if self._element_selected() and self._canvas.cut_selected():
            self.statusBar().showMessage("Element ausgeschnitten. Strg+V fügt es ein.", 4000)

    def _paste_element(self) -> None:
        if self._canvas.paste():
            self.statusBar().showMessage("Element eingefügt", 3000)
        else:
            self.statusBar().showMessage("In der Zwischenablage liegt kein kopiertes Element.", 4000)

    def _duplicate_element(self) -> None:
        if self._element_selected() and self._canvas.duplicate_selected():
            self.statusBar().showMessage("Element dupliziert", 3000)

    def _copy(self) -> None:
        QGuiApplication.clipboard().setImage(self._canvas.export_image())
        self._mark_clean()  # kopiert = das Ergebnis liegt in der Zwischenablage
        self.statusBar().showMessage("In die Zwischenablage kopiert", 4000)
        # Kurze Rückmeldung direkt am Knopf, damit man sieht, dass es geklappt hat.
        self._copy_action.setText("✓  Kopiert")
        self._copy_label_timer.start()

    def _reset_copy_label(self) -> None:
        self._copy_action.setText("Kopieren")

    def _copy_and_close(self) -> None:
        self._copy()
        self.close()

    def current_project(self) -> Project:
        """Bild, Zeichnungen und Effekte, so wie sie jetzt im Editor stehen."""
        self._canvas.commit_edit()
        canvas = self._canvas
        return Project(
            canvas.capture, list(canvas.annotations), canvas.effects, canvas.has_transparency
        )

    def _save_to_library(self) -> bool:
        """Speichert als Projekt in der Bibliothek, ohne Dialog.

        Stammt das Bild aus einem Projekt (oder wurde schon gespeichert), wird dieselbe
        Datei aktualisiert, sonst entsteht eine neue. True bei Erfolg.
        """
        project = self.current_project()
        try:
            if self._project_path is not None:
                save_project(self._project_path, project)
                path = self._project_path
            else:
                path = save_new_project(project, config.LIBRARY_DIR)
        except (OSError, ProjectError) as error:
            QMessageBox.warning(self, "Fehler", f"Nicht gespeichert:\n{error}")
            return False
        self._project_path = path
        self._update_title()
        self._mark_clean()
        self.statusBar().showMessage(f"In Bibliothek gespeichert: {path.name}", 5000)
        return True

    @staticmethod
    def _with_suffix(path: str, selected_filter: str) -> str:
        """Ergänzt die Endung nach dem gewählten Dateityp, falls sie beim Tippen fehlte."""
        if Path(path).suffix:
            return path
        if "snagitx" in selected_filter:
            return path + PROJECT_SUFFIX
        return path + (".jpg" if "JPEG" in selected_filter else ".png")

    def _save(self) -> None:
        config.SAVE_DIR.mkdir(parents=True, exist_ok=True)
        use_jpeg = config.DEFAULT_FORMAT == "jpg"
        extension = "jpg" if use_jpeg else "png"
        default = config.SAVE_DIR / f"Screenshot_{datetime.now():%Y-%m-%d_%H-%M-%S}.{extension}"
        # Der erste Eintrag der Liste ist der vorgewählte Dateityp.
        filters = ["PNG (*.png)", "JPEG (*.jpg *.jpeg)"]
        if use_jpeg:
            filters.reverse()
        filters.append(f"SnagitTool-Projekt, weiter bearbeitbar (*{PROJECT_SUFFIX})")
        path, selected = QFileDialog.getSaveFileName(
            self, "Speichern", str(default), ";;".join(filters)
        )
        if not path:
            return
        path = self._with_suffix(path, selected)
        if path.lower().endswith(PROJECT_SUFFIX):
            try:
                save_project(Path(path), self.current_project())
            except (OSError, ProjectError) as error:
                QMessageBox.warning(self, "Fehler", f"Nicht gespeichert:\n{error}")
                return
            if is_inside(Path(path), config.LIBRARY_DIR):
                # In der Bibliothek gespeichert: ab jetzt ist das die Datei dieses Bildes, sonst
                # würde „In Bibliothek speichern" daneben eine zweite Kopie anlegen. Eine Kopie
                # an anderer Stelle bleibt ein Export und ändert nichts.
                self._project_path = Path(path)
            self._mark_clean()
            return
        image = self._canvas.export_image()
        if path.lower().endswith((".jpg", ".jpeg")):
            image = flatten_on_white(image)
        if not image.save(path):
            QMessageBox.warning(self, "Fehler", f"Datei konnte nicht gespeichert werden:\n{path}")
            return
        self._mark_clean()
