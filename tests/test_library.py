import os
from datetime import datetime

import pytest
from PySide6.QtCore import QSize
from PySide6.QtGui import QColor, QImage

from snagit_tool import config
from snagit_tool.editor import Capture, EditorWindow
from snagit_tool.library import (
    delete_file,
    filter_entries,
    image_size,
    is_inside,
    list_library,
    make_thumbnail,
    save_image,
)
from snagit_tool.library_window import LibraryWindow


def _image(width=120, height=60, color="red") -> QImage:
    image = QImage(width, height, QImage.Format.Format_ARGB32)
    image.fill(QColor(color))
    return image


def _touch(path, mtime: datetime):
    path.write_bytes(b"x")
    stamp = mtime.timestamp()
    os.utime(path, (stamp, stamp))


def test_save_image_creates_folder_and_never_overwrites(tmp_path):
    folder = tmp_path / "lib" / "unter"
    now = datetime(2026, 11, 21, 9, 30, 15)

    first = save_image(_image(), folder, now=now)
    second = save_image(_image(), folder, now=now)
    third = save_image(_image(), folder, "Bearbeitet", now=now)

    assert first.name == "Aufnahme_2026-11-21_09-30-15.png"
    assert second.name == "Aufnahme_2026-11-21_09-30-15_2.png"
    assert third.name == "Bearbeitet_2026-11-21_09-30-15.png"
    assert QImage(str(first)).size() == QSize(120, 60)


def test_save_image_raises_when_target_is_not_writable(tmp_path):
    blocker = tmp_path / "datei"
    blocker.write_text("kein Ordner")

    with pytest.raises(OSError):
        save_image(_image(), blocker / "lib")


def test_list_library_sorts_newest_first_and_skips_non_images(tmp_path):
    _touch(tmp_path / "alt.png", datetime(2026, 1, 1, 10, 0))
    _touch(tmp_path / "neu.JPG", datetime(2026, 6, 1, 10, 0))
    _touch(tmp_path / "mitte.jpeg", datetime(2026, 3, 1, 10, 0))
    _touch(tmp_path / "notizen.txt", datetime(2026, 9, 1, 10, 0))
    (tmp_path / "ordner.png").mkdir()

    names = [e.name for e in list_library(tmp_path)]

    assert names == ["neu.JPG", "mitte.jpeg", "alt.png"]
    assert list_library(tmp_path / "gibt-es-nicht") == []


def test_filter_matches_name_and_both_date_formats(tmp_path):
    _touch(tmp_path / "Rechnung.png", datetime(2026, 3, 5, 14, 20))
    _touch(tmp_path / "Fehler.png", datetime(2026, 11, 21, 8, 0))
    entries = list_library(tmp_path)

    assert [e.name for e in filter_entries(entries, "")] == ["Fehler.png", "Rechnung.png"]
    assert [e.name for e in filter_entries(entries, "rechnung")] == ["Rechnung.png"]
    assert [e.name for e in filter_entries(entries, "05.03.2026")] == ["Rechnung.png"]
    assert [e.name for e in filter_entries(entries, "2026-11-21")] == ["Fehler.png"]
    assert [e.name for e in filter_entries(entries, "fehler 21.11")] == ["Fehler.png"]
    assert filter_entries(entries, "fehler rechnung") == []


def test_delete_file_only_inside_library_and_only_images(tmp_path):
    library = tmp_path / "lib"
    library.mkdir()
    inside = save_image(_image(), library)
    outside = tmp_path / "fremd.png"
    outside.write_bytes(b"x")
    note = library / "notiz.txt"
    note.write_text("bleibt")

    delete_file(inside, library)
    assert not inside.exists()

    for forbidden in (outside, note, library, library / ".." / "fremd.png"):
        with pytest.raises(ValueError):
            delete_file(forbidden, library)
    assert outside.exists() and note.exists()

    assert is_inside(library / "a.png", library)
    assert not is_inside(library, library)
    assert not is_inside(tmp_path / "lib2" / "a.png", library)


def test_thumbnail_keeps_aspect_ratio_and_size_comes_from_header(tmp_path):
    path = save_image(_image(800, 400), tmp_path)

    thumb = make_thumbnail(path, QSize(200, 125))

    assert thumb.size() == QSize(200, 100)
    assert image_size(path) == QSize(800, 400)
    assert make_thumbnail(tmp_path / "fehlt.png", QSize(200, 125)).isNull()


def _load_all(window: LibraryWindow) -> None:
    while window.load_pending_batch():
        pass


@pytest.fixture
def library(qapp, tmp_path):
    folder = tmp_path / "lib"
    for index, color in enumerate(("red", "green", "blue")):
        path = save_image(
            _image(300 + index, 200, color), folder, "Aufnahme", datetime(2026, 5, index + 1, 12, 0)
        )
        stamp = datetime(2026, 5, index + 1, 12, 0).timestamp()
        os.utime(path, (stamp, stamp))
    window = LibraryWindow(folder)
    yield window
    window.close()


def test_window_lists_newest_first_with_thumbnails(library):
    paths = library.visible_paths()

    assert [p.name for p in paths] == [
        "Aufnahme_2026-05-03_12-00-00.png",
        "Aufnahme_2026-05-02_12-00-00.png",
        "Aufnahme_2026-05-01_12-00-00.png",
    ]
    _load_all(library)
    assert all(not library._list.item(i).icon().isNull() for i in range(3))
    assert "302 × 200" in library._list.item(0).text()
    assert "3 von 3" in library.statusBar().currentMessage()


def test_window_search_filters_and_reports_no_hits(library):
    library._search.setText("2026-05-02")
    assert [p.name for p in library.visible_paths()] == ["Aufnahme_2026-05-02_12-00-00.png"]
    assert "1 von 3" in library.statusBar().currentMessage()

    library._search.setText("gibtsnicht")
    assert library.visible_paths() == []
    assert library.statusBar().currentMessage() == "Keine Treffer"

    library._search.clear()
    assert len(library.visible_paths()) == 3


def test_window_opens_selected_and_enables_actions_by_selection(library):
    opened = []
    library.open_requested.connect(opened.append)
    assert not library._delete_action.isEnabled()

    library._list.item(1).setSelected(True)
    assert library._open_action.isEnabled() and library._delete_action.isEnabled()
    library._open_selected()
    assert opened == [str(library.visible_paths()[1])]

    library._list.item(0).setSelected(True)  # zwei ausgewählt: Öffnen nicht eindeutig
    assert not library._open_action.isEnabled()
    assert library._delete_action.isEnabled()


def test_window_delete_removes_files_and_refreshes(library):
    victims = library.visible_paths()[:2]
    for path in victims:
        assert path.exists()

    failed = library.delete_paths(victims)

    assert failed == []
    assert all(not p.exists() for p in victims)
    assert len(library.visible_paths()) == 1
    assert "1 von 1" in library.statusBar().currentMessage()


def test_window_delete_refuses_files_outside_library(library, tmp_path):
    foreign = tmp_path / "fremd.png"
    foreign.write_bytes(b"x")

    assert library.delete_paths([foreign]) == ["fremd.png"]
    assert foreign.exists()


def test_window_picks_up_new_files_via_refresh(library):
    save_image(_image(), library._folder, "Neu", datetime(2026, 12, 1, 8, 0))
    library.refresh()

    assert len(library.visible_paths()) == 4
    assert library.visible_paths()[0].name.startswith("Neu_")


def test_window_keeps_selection_across_refresh(library):
    target = library.visible_paths()[1]
    library._list.item(1).setSelected(True)

    library.refresh()

    assert library.selected_paths() == [target]


def test_editor_saves_a_project_into_the_library(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    window = EditorWindow(Capture(_image(200, 100, "white"), 1.0))

    assert window._save_to_library() is True

    [saved] = list(config.LIBRARY_DIR.glob("*.snagitx"))
    assert [e.name for e in list_library(config.LIBRARY_DIR)] == [saved.name]
    assert image_size(saved) == QSize(200, 100)
    assert saved.name in window.statusBar().currentMessage()
    window.close()
