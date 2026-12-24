"""Bibliothek: Aufnahmen in einem Ordner ablegen, auflisten, filtern, löschen.

Dieses Modul enthält nur Logik ohne Fenster, damit sie sich einfach testen lässt.
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import QFile, QSize, Qt
from PySide6.QtGui import QImage, QImageReader

from .project import SUFFIX as PROJECT_SUFFIX
from .project import (
    Project,
    ProjectError,
    is_project,
    load_project,
    project_size,
    read_thumbnail,
    save_project,
)

# Projekte (.snagitx) behalten ihre Zeichnungen, Bilder sind fertige Aufnahmen.
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", PROJECT_SUFFIX}


@dataclass(frozen=True)
class LibraryEntry:
    path: Path
    modified: datetime
    size_bytes: int

    @property
    def name(self) -> str:
        return self.path.name

    @property
    def is_project(self) -> bool:
        """Projekte lassen sich mit allen Zeichnungen weiterbearbeiten."""
        return is_project(self.path)

    @property
    def date_label(self) -> str:
        return f"{self.modified:%d.%m.%Y %H:%M}"


def list_library(folder: Path) -> list[LibraryEntry]:
    """Alle Bilder im Ordner, neueste zuerst. Unterordner werden ignoriert."""
    if not folder.is_dir():
        return []
    entries: list[LibraryEntry] = []
    for path in folder.iterdir():
        if not path.is_file() or path.suffix.lower() not in IMAGE_SUFFIXES:
            continue
        try:
            info = path.stat()
        except OSError:
            continue
        entries.append(LibraryEntry(path, datetime.fromtimestamp(info.st_mtime), info.st_size))
    entries.sort(key=lambda e: (e.modified, e.name), reverse=True)
    return entries


def filter_entries(entries: list[LibraryEntry], text: str) -> list[LibraryEntry]:
    """Jedes Suchwort muss im Dateinamen oder im Datum (TT.MM.JJJJ oder JJJJ-MM-TT) stehen."""
    words = text.lower().split()
    if not words:
        return list(entries)

    def haystack(entry: LibraryEntry) -> str:
        return f"{entry.name} {entry.date_label} {entry.modified:%Y-%m-%d}".lower()

    return [e for e in entries if all(word in haystack(e) for word in words)]


def unique_path(
    folder: Path, prefix: str, suffix: str, now: datetime | None = None
) -> Path:
    """Freier Dateiname `Präfix_Datum_Uhrzeit.Endung`; bei Gleichstand wird gezählt."""
    folder.mkdir(parents=True, exist_ok=True)
    stamp = f"{now or datetime.now():%Y-%m-%d_%H-%M-%S}"
    path = folder / f"{prefix}_{stamp}{suffix}"
    counter = 2
    while path.exists():
        path = folder / f"{prefix}_{stamp}_{counter}{suffix}"
        counter += 1
    return path


def save_image(
    image: QImage, folder: Path, prefix: str = "Aufnahme", now: datetime | None = None
) -> Path:
    """Legt `image` als PNG im Ordner ab. Der Name ist eindeutig, nichts wird überschrieben."""
    path = unique_path(folder, prefix, ".png", now)
    if not image.save(str(path), "PNG"):
        raise OSError(f"Bild konnte nicht gespeichert werden: {path}")
    return path


def save_new_project(
    project: Project, folder: Path, prefix: str = "Aufnahme", now: datetime | None = None
) -> Path:
    """Legt ein Projekt unter einem neuen, eindeutigen Namen in der Bibliothek ab."""
    path = unique_path(folder, prefix, PROJECT_SUFFIX, now)
    try:
        save_project(path, project)
    except ProjectError as error:
        raise OSError(str(error)) from error
    return path


def is_inside(path: Path, folder: Path) -> bool:
    """Liegt `path` (direkt oder tiefer) in `folder`? Schützt vor dem Löschen fremder Dateien."""
    try:
        resolved = path.resolve()
        root = folder.resolve()
    except OSError:
        return False
    return resolved != root and resolved.is_relative_to(root)


def move_to_trash(path: Path) -> None:
    """Verschiebt eine Datei in den Papierkorb. `OSError`, wenn das nicht geht."""
    file = QFile(str(path))
    if not file.moveToTrash():
        raise OSError(f"Nicht in den Papierkorb verschoben: {file.errorString()}")


def delete_file(path: Path, folder: Path) -> None:
    """Verschiebt eine Aufnahme in den Papierkorb, aber nur innerhalb der Bibliothek.

    Geht das nicht, bleibt die Datei liegen; endgültig gelöscht wird hier nichts.
    """
    if not is_inside(path, folder) or path.suffix.lower() not in IMAGE_SUFFIXES:
        raise ValueError(f"Kein Bibliothekseintrag: {path}")
    move_to_trash(path)


def image_size(path: Path) -> QSize:
    """Bildgröße aus dem Dateikopf, ohne das Bild zu laden."""
    if is_project(path):
        return project_size(path)
    return QImageReader(str(path)).size()


def load_entry_image(path: Path) -> QImage:
    """Das fertige Bild eines Eintrags; bei Projekten mit allen Zeichnungen gerendert.

    Leeres Bild, wenn die Datei nicht lesbar ist.
    """
    if not is_project(path):
        return QImage(str(path))
    # Erst hier importieren: der Editor kennt die Bibliothek, nicht umgekehrt.
    from .editor import apply_effects, render_image

    try:
        project = load_project(path)
    except ProjectError:
        return QImage()
    rendered = render_image(project.capture, project.annotations)
    return apply_effects(rendered, project.effects, project.capture.scale)


def make_thumbnail(path: Path, size: QSize) -> QImage:
    """Verkleinerte Vorschau; leeres Bild, wenn die Datei nicht lesbar ist."""
    if is_project(path):
        thumb = read_thumbnail(path)
        if thumb.isNull():
            return thumb
        return thumb.scaled(
            size, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation
        )
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    original = reader.size()
    if original.isValid():
        reader.setScaledSize(original.scaled(size, Qt.AspectRatioMode.KeepAspectRatio))
    return reader.read()
