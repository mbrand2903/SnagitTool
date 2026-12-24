import os
import sys
import traceback

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from snagit_tool import config, library  # noqa: E402


@pytest.fixture(scope="session")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture(scope="session", autouse=True)
def _no_unhandled_exceptions(qapp):
    """Fehler aus Qt-Callbacks (etwa ein Timer auf einem gelöschten Widget) sollen auffallen.

    PySide ruft bei unbehandelten Python-Fehlern in Slots und Timern `sys.excepthook` auf. Ohne
    diese Prüfung bleibt davon in einem normalen pytest-Lauf nichts sichtbar.
    """
    original = sys.excepthook
    errors = []

    def hook(kind, error, trace):
        errors.append("".join(traceback.format_exception(kind, error, trace)))

    sys.excepthook = hook
    try:
        yield
    finally:
        sys.excepthook = original
    assert not errors, "Unbehandelte Fehler in Qt-Callbacks:\n\n" + "\n\n".join(errors[:5])


@pytest.fixture(autouse=True)
def trashed(monkeypatch):
    """Tests legen nichts in den echten Papierkorb. Liefert die Liste der „gelöschten" Dateien."""
    paths = []

    def fake(path):
        path.unlink()
        paths.append(path)

    monkeypatch.setattr(library, "move_to_trash", fake)
    return paths


@pytest.fixture(autouse=True)
def _no_save_prompt(monkeypatch):
    """Der Editor fragt beim Schließen nach, wenn er Änderungen hat. Das würde Tests
    blockieren, die Fenster einfach schließen; Tests für die Nachfrage schalten es ein."""
    monkeypatch.setattr(config, "ASK_TO_SAVE", False)
