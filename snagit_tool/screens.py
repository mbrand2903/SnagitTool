"""Bildschirme und Fensterkoordinaten.

Windows liefert Fensterrechtecke in physischen Pixeln, Qt rechnet in logischen Pixeln. Bei
gemischten Skalierungen (etwa 100 % und 150 %) gibt es keinen gemeinsamen Faktor: Jeder Monitor
hat seinen eigenen. Diese Umrechnung passiert deshalb pro Monitor und nicht mit einer globalen
Skalierung.
"""

from dataclasses import dataclass

from PySide6.QtCore import QRect
from PySide6.QtGui import QGuiApplication

from .windows import WindowInfo, list_monitors


@dataclass(frozen=True)
class ScreenLayout:
    """Ein Bildschirm: Name, logischer Bereich (Qt) und physischer Bereich (Windows)."""

    name: str
    logical: QRect
    physical: QRect
    dpr: float


def layouts() -> list[ScreenLayout]:
    """Aktuelle Bildschirme mit beiden Koordinatensystemen, nach Name zugeordnet."""
    monitors = {monitor.name.casefold(): monitor for monitor in list_monitors()}
    result = []
    for screen in QGuiApplication.screens():
        dpr = screen.devicePixelRatio() or 1.0
        monitor = monitors.get(screen.name().casefold())
        if monitor is None:
            # Ohne Windows-Gegenstück bleibt nur der eigene Faktor; das ist der alte Zustand.
            logical = screen.geometry()
            physical = QRect(
                round(logical.x() * dpr),
                round(logical.y() * dpr),
                round(logical.width() * dpr),
                round(logical.height() * dpr),
            )
        else:
            physical = QRect(monitor.left, monitor.top, monitor.width, monitor.height)
        result.append(ScreenLayout(screen.name(), screen.geometry(), physical, dpr))
    return result


def _layout_for(rect: QRect, screen_layouts: list[ScreenLayout]) -> ScreenLayout | None:
    """Der Bildschirm mit dem größten Überlappungsbereich."""
    best = None
    best_area = 0
    for layout in screen_layouts:
        overlap = rect.intersected(layout.physical)
        area = max(0, overlap.width()) * max(0, overlap.height())
        if area > best_area:
            best, best_area = layout, area
    return best


def rect_to_logical(
    rect: QRect,
    screen_layouts: list[ScreenLayout],
    fallback_scale: float = 1.0,
) -> QRect:
    """Rechteck aus physischen Windows-Pixeln in logische Qt-Koordinaten umrechnen.

    `fallback_scale` gilt nur, wenn kein Monitor zugeordnet werden kann; dort wird wie früher
    mit einer einzigen Skalierung gerechnet.
    """
    scale = fallback_scale or 1.0
    if not screen_layouts:
        return QRect(
            round(rect.x() / scale),
            round(rect.y() / scale),
            round(rect.width() / scale),
            round(rect.height() / scale),
        )
    layout = _layout_for(rect, screen_layouts)
    if layout is None:
        scale = max((item.dpr for item in screen_layouts), default=scale)
        return QRect(
            round(rect.x() / scale),
            round(rect.y() / scale),
            round(rect.width() / scale),
            round(rect.height() / scale),
        )
    dpr = layout.dpr or 1.0
    return QRect(
        round(layout.logical.x() + (rect.x() - layout.physical.x()) / dpr),
        round(layout.logical.y() + (rect.y() - layout.physical.y()) / dpr),
        round(rect.width() / dpr),
        round(rect.height() / dpr),
    )


def window_rect_logical(
    info: WindowInfo,
    screen_layouts: list[ScreenLayout],
    fallback_scale: float = 1.0,
) -> QRect:
    """Fensterrechteck aus `list_windows()` in logischen Koordinaten."""
    return rect_to_logical(
        QRect(info.left, info.top, info.width, info.height), screen_layouts, fallback_scale
    )


__all__ = ["ScreenLayout", "layouts", "rect_to_logical", "window_rect_logical"]
