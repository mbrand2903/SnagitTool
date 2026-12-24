"""Projektdatei `.snagitx`: Originalbild und alle Zeichnungen in einer Datei.

Damit bleiben Pfeile, Texte und Formen auch nach dem Schließen einzeln änderbar.
Die Datei ist ein ZIP-Archiv mit drei Teilen:

    project.json   Zeichnungen, Effekte, Bildgröße (lesbar und einfach erweiterbar)
    image.png      das Originalbild ohne Zeichnungen, in Gerätepixeln
    thumb.png      kleine Vorschau mit Zeichnungen für die Bibliothek
"""

import json
import os
import zipfile
import zlib
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QPoint, QSize, Qt
from PySide6.QtGui import QColor, QImage, QImageReader

from .model import (
    DEFAULT_FACTOR,
    MAX_FACTOR,
    MAX_FONT_SIZE,
    MAX_STROKE,
    MIN_FACTOR,
    MIN_STROKE,
    PATCH_TOOLS,
    Annotation,
    Capture,
    Effects,
    Tool,
    update_patch,
)

SUFFIX = ".snagitx"
# Grenzen beim Laden. Eine Datei kann beschädigt oder absichtlich präpariert sein; ohne Grenzen
# könnten einzelne Werte riesige Speicherbereiche anfordern.
MAX_SCALE = 16.0
MAX_COORD = 200_000
MAX_POINTS = 200_000
MAX_ANNOTATIONS = 20_000
MAX_IMAGE_PIXELS = 200_000_000  # ≈ 800 MB; größer ist auch eine Wand aus 8K-Monitoren nicht
FORMAT_NAME = "snagitx"
FORMAT_VERSION = 1
THUMB_SIZE = QSize(480, 320)
MANIFEST = "project.json"
IMAGE = "image.png"
THUMB = "thumb.png"


class ProjectError(Exception):
    """Die Datei ist keine lesbare Projektdatei. Die Meldung ist für Anwender gedacht."""


@dataclass
class Project:
    capture: Capture
    annotations: list[Annotation] = field(default_factory=list)
    effects: Effects = field(default_factory=Effects)
    transparent: bool = False  # Teile des Bildes sind wegradiert (durchsichtig)


# --- Zeichnungen <-> JSON ------------------------------------------------------------


def _point(p: QPoint) -> list[int]:
    return [p.x(), p.y()]


def annotation_to_dict(a: Annotation) -> dict:
    data = {
        "tool": a.tool.name,
        "color": a.color.name(QColor.NameFormat.HexArgb),
        "stroke": a.stroke,
        "start": _point(a.start),
        "end": _point(a.end),
        "shadow": a.shadow,
    }
    if a.text:
        data["text"] = a.text
    if a.points:
        data["points"] = [_point(p) for p in a.points]
    if a.tool in (Tool.TEXT, Tool.CALLOUT):
        data["font_size"] = a.font_size
        data["bold"] = a.bold
    if a.fill:
        data["fill"] = True
    if a.tool is Tool.MAGNIFY:
        data["factor"] = a.factor
    return data


def _to_point(pair) -> QPoint:
    """Punkt aus `[x, y]`. Abwegige Werte gelten als beschädigt, statt später riesige Bereiche anzufordern."""
    if not isinstance(pair, (list, tuple)) or len(pair) != 2:
        raise ValueError(f"Punkt {pair!r}")
    x, y = int(pair[0]), int(pair[1])
    if abs(x) > MAX_COORD or abs(y) > MAX_COORD:
        raise ValueError(f"Punkt {pair!r} liegt weit außerhalb des Bildes")
    return QPoint(x, y)


def annotation_from_dict(data: dict) -> Annotation:
    try:
        tool = Tool[data["tool"]]
        color = QColor(data["color"])
        if not color.isValid():
            raise ValueError(f"Farbe {data['color']!r}")
        raw_points = data.get("points", [])
        if len(raw_points) > MAX_POINTS:
            raise ValueError(f"mehr als {MAX_POINTS} Punkte")
        return Annotation(
            tool=tool,
            color=color,
            stroke=max(MIN_STROKE, min(MAX_STROKE, int(data["stroke"]))),
            start=_to_point(data["start"]),
            end=_to_point(data["end"]),
            text=str(data.get("text", "")),
            shadow=bool(data.get("shadow", False)),
            points=[_to_point(p) for p in raw_points],
            font_size=max(0, min(MAX_FONT_SIZE, int(data.get("font_size", 0)))),
            bold=bool(data.get("bold", True)),
            fill=bool(data.get("fill", False)),
            factor=max(MIN_FACTOR, min(MAX_FACTOR, float(data.get("factor", DEFAULT_FACTOR)))),
        )
    # OverflowError kommt von int(float("inf")): JSON erlaubt Infinity, int() nicht.
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise ProjectError(f"Eine Zeichnung in der Projektdatei ist beschädigt ({error}).") from error


# --- Bilder <-> Bytes ------------------------------------------------------------------


def image_to_png(image: QImage) -> bytes:
    buffer = QBuffer()
    buffer.open(QIODevice.OpenModeFlag.WriteOnly)
    if not image.save(buffer, "PNG"):
        raise ProjectError("Das Bild konnte nicht als PNG kodiert werden.")
    return bytes(buffer.data())


def image_from_png(data: bytes) -> QImage:
    """PNG dekodieren, aber erst nach einer Größenprüfung: ein präpariertes Bild soll keine
    riesigen Speicherbereiche anfordern."""
    buffer = QBuffer()
    buffer.setData(data)
    buffer.open(QIODevice.OpenModeFlag.ReadOnly)
    reader = QImageReader()
    reader.setFormat(b"PNG")
    reader.setDevice(buffer)
    size = reader.size()
    if size.isValid() and size.width() * size.height() > MAX_IMAGE_PIXELS:
        raise ProjectError("Das Bild in der Projektdatei ist zu groß.")
    image = reader.read()
    if image.isNull():
        raise ProjectError("Das Bild in der Projektdatei ist nicht lesbar.")
    return image


def _thumbnail(capture: Capture, annotations: list[Annotation], effects: Effects) -> QImage:
    # Erst hier importieren: der Editor kennt das Projektformat, nicht umgekehrt.
    from .editor import apply_effects, render_image

    rendered = apply_effects(render_image(capture, annotations), effects, capture.scale)
    return rendered.scaled(
        THUMB_SIZE, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
    )


# --- Speichern und Laden ---------------------------------------------------------------


def save_project(path: Path, project: Project) -> None:
    """Schreibt die Projektdatei. Die alte Datei bleibt erhalten, bis die neue fertig ist."""
    capture = project.capture
    manifest = {
        "format": FORMAT_NAME,
        "version": FORMAT_VERSION,
        "saved": datetime.now().isoformat(timespec="seconds"),
        "scale": capture.scale,
        "width": capture.image.width(),
        "height": capture.image.height(),
        "effects": {"border": project.effects.border, "shadow": project.effects.shadow},
        "transparent": project.transparent,
        "annotations": [annotation_to_dict(a) for a in project.annotations],
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        with zipfile.ZipFile(temporary, "w", zipfile.ZIP_STORED) as archive:
            archive.writestr(MANIFEST, json.dumps(manifest, ensure_ascii=False, indent=1))
            archive.writestr(IMAGE, image_to_png(capture.image))
            thumb = _thumbnail(capture, project.annotations, project.effects)
            archive.writestr(THUMB, image_to_png(thumb))
        os.replace(temporary, path)
    except (OSError, ProjectError):
        temporary.unlink(missing_ok=True)
        raise


def _read_part(archive: zipfile.ZipFile, name: str) -> bytes:
    """Liest einen Teil des Archivs. `KeyError`, wenn er fehlt, `ProjectError`, wenn er defekt ist."""
    try:
        return archive.read(name)
    # RuntimeError: verschlüsselt, NotImplementedError (Unterklasse): unbekannte Kompression.
    except (zipfile.BadZipFile, zlib.error, EOFError, OSError, RuntimeError) as error:
        raise ProjectError(f"Die Projektdatei ist beschädigt ({name} nicht lesbar).") from error


def _read_manifest(archive: zipfile.ZipFile) -> dict:
    try:
        manifest = json.loads(_read_part(archive, MANIFEST).decode("utf-8"))
    except KeyError as error:
        raise ProjectError("Das ist keine SnagitTool-Projektdatei (project.json fehlt).") from error
    except (ValueError, UnicodeDecodeError) as error:
        raise ProjectError("Die Projektdatei ist beschädigt (project.json nicht lesbar).") from error
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT_NAME:
        raise ProjectError("Das ist keine SnagitTool-Projektdatei.")
    version = manifest.get("version")
    if not isinstance(version, int) or version > FORMAT_VERSION:
        raise ProjectError(
            "Die Projektdatei stammt aus einer neueren Version von SnagitTool und "
            "lässt sich hier nicht öffnen."
        )
    return manifest


def _open_archive(path: Path) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as error:
        raise ProjectError(f"Die Datei lässt sich nicht öffnen: {error}") from error


def load_project(path: Path) -> Project:
    with _open_archive(path) as archive:
        manifest = _read_manifest(archive)
        # Zuerst die Skalierung prüfen, damit ein unsinniger Wert keine Bilddekodierung auslöst.
        try:
            raw_scale = manifest["scale"]
        except KeyError as error:
            raise ProjectError(f"Die Projektdatei ist unvollständig ({error}).") from error
        try:
            scale = float(raw_scale)
        except (TypeError, ValueError, OverflowError) as error:
            raise ProjectError(f"Die Projektdatei ist beschädigt ({error}).") from error
        if not 0 < scale <= MAX_SCALE:  # auch NaN und Infinity fallen hier durch
            raise ProjectError("Die Projektdatei enthält eine ungültige Bildskalierung.")
        try:
            image = image_from_png(_read_part(archive, IMAGE))
            raw_annotations = manifest.get("annotations", [])
            if len(raw_annotations) > MAX_ANNOTATIONS:
                raise ValueError(f"mehr als {MAX_ANNOTATIONS} Zeichnungen")
            annotations = [annotation_from_dict(d) for d in raw_annotations]
            effects_data = manifest.get("effects", {})
            if not isinstance(effects_data, dict):
                raise ValueError("Effekte")
        except KeyError as error:
            raise ProjectError(f"Die Projektdatei ist unvollständig ({error}).") from error
        except (TypeError, ValueError, OverflowError) as error:
            raise ProjectError(f"Die Projektdatei ist beschädigt ({error}).") from error
    capture = Capture(image, scale)
    for a in annotations:  # Unschärfe und Lupe werden aus dem Originalbild neu berechnet
        if a.tool in PATCH_TOOLS:
            update_patch(capture, a)
    return Project(
        capture,
        annotations,
        Effects(bool(effects_data.get("border", False)), bool(effects_data.get("shadow", False))),
        transparent=bool(manifest.get("transparent", False)),
    )


def read_thumbnail(path: Path) -> QImage:
    """Vorschau aus der Projektdatei; leeres Bild, wenn sie nicht lesbar ist."""
    try:
        with zipfile.ZipFile(path) as archive:
            return QImage.fromData(_read_part(archive, THUMB), "PNG")
    except (ProjectError, zipfile.BadZipFile, KeyError, OSError):
        return QImage()


def project_size(path: Path) -> QSize:
    """Bildgröße in Pixeln aus der Projektdatei, ohne das Bild zu laden. Ungültig bei Fehlern."""
    try:
        with zipfile.ZipFile(path) as archive:
            manifest = _read_manifest(archive)
            return QSize(int(manifest["width"]), int(manifest["height"]))
    except (ProjectError, zipfile.BadZipFile, KeyError, TypeError, ValueError, OSError):
        return QSize()


def is_project(path: Path) -> bool:
    return path.suffix.lower() == SUFFIX
