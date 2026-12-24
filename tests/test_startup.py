import uuid
from pathlib import Path

import pytest
from PySide6.QtCore import QObject, QSettings, Signal
from PySide6.QtGui import QImage
from PySide6.QtTest import QTest

from snagit_tool import app as app_module
from snagit_tool import config
from snagit_tool.icon import ICON_SIZES, draw_icon, make_icon
from snagit_tool.single_instance import SingleInstance

ROOT = Path(__file__).resolve().parent.parent


def _name() -> str:
    return f"SnagitTool-test-{uuid.uuid4().hex}"


# --- Nur eine Instanz -----------------------------------------------------------


def test_no_instance_running_means_notify_returns_false(qapp):
    assert SingleInstance(_name()).notify_running() is False


def test_second_start_notifies_the_first_instance(qapp):
    name = _name()
    first = SingleInstance(name)
    assert first.listen()
    activations = []
    first.activated.connect(lambda: activations.append(True))

    second = SingleInstance(name)
    assert second.notify_running() is True
    QTest.qWait(100)

    assert activations == [True]


def test_every_further_start_is_reported(qapp):
    name = _name()
    first = SingleInstance(name)
    first.listen()
    activations = []
    first.activated.connect(lambda: activations.append(True))

    for _ in range(3):
        assert SingleInstance(name).notify_running()
        QTest.qWait(60)

    assert len(activations) == 3


# --- Start mit und ohne Capture-Fenster ------------------------------------------


class _NoHotkeys(QObject):
    triggered = Signal(str)

    def __init__(self, _bindings):
        super().__init__()

    def start(self):
        pass

    def stop(self):
        pass


@pytest.fixture
def make_tool(qapp, tmp_path, monkeypatch):
    monkeypatch.setattr(app_module, "HotkeyListener", _NoHotkeys)
    monkeypatch.setattr(app_module, "bring_to_front", lambda _hwnd: True)
    monkeypatch.setattr(config, "LIBRARY_DIR", tmp_path / "lib")
    monkeypatch.setattr(config, "SHOW_CAPTURE_WINDOW_ON_START", True)
    created = []

    def make(**kwargs):
        settings = QSettings(str(tmp_path / f"s{len(created)}.ini"), QSettings.Format.IniFormat)
        tool = app_module.SnagitTool(qapp, settings, **kwargs)
        created.append(tool)
        return tool

    yield make
    for tool in created:
        tool._capture_window.close()


def test_normal_start_shows_the_capture_window(make_tool):
    assert make_tool()._capture_window.isVisible()


def test_tray_start_keeps_the_capture_window_hidden(make_tool):
    assert not make_tool(start_hidden=True)._capture_window.isVisible()


def test_hidden_start_can_still_open_the_window_later(make_tool):
    tool = make_tool(start_hidden=True)
    tool.show_capture_window()
    assert tool._capture_window.isVisible()


# --- main() -------------------------------------------------------------------------


class _FakeApp:
    def __init__(self, _argv):
        pass

    def setApplicationName(self, _name):
        pass

    def setQuitOnLastWindowClosed(self, _value):
        pass

    def exec(self):
        return 0


class _FakeGuard(QObject):
    activated = Signal()
    running = False

    def __init__(self):
        super().__init__()

    def notify_running(self):
        return _FakeGuard.running

    def listen(self):
        return True


@pytest.fixture
def patched_main(monkeypatch, tmp_path):
    monkeypatch.setattr(app_module, "setup_logging", lambda: tmp_path / "x.log")
    monkeypatch.setattr(app_module, "QApplication", _FakeApp)
    monkeypatch.setattr(app_module, "SingleInstance", _FakeGuard)
    monkeypatch.setattr(app_module.QSystemTrayIcon, "isSystemTrayAvailable", staticmethod(lambda: True))
    created = []

    class _Tool:
        def __init__(self, app, start_hidden=False):
            created.append(start_hidden)

        def show_capture_window(self):
            pass

    monkeypatch.setattr(app_module, "SnagitTool", _Tool)
    _FakeGuard.running = False
    return created


def test_main_starts_the_tool_with_capture_window_by_default(patched_main):
    assert app_module.main([]) == 0
    assert patched_main == [False]


def test_main_with_tray_flag_starts_hidden(patched_main):
    assert app_module.main(["--tray"]) == 0
    assert patched_main == [True]


def test_main_exits_without_a_second_tool_when_one_is_running(patched_main):
    _FakeGuard.running = True

    assert app_module.main([]) == 0
    assert patched_main == []  # es wurde kein zweites Programm erzeugt


# --- Icon ---------------------------------------------------------------------------


def test_icon_has_several_sizes_for_tray_and_desktop(qapp):
    icon = make_icon()
    sizes = {s.width() for s in icon.availableSizes()}
    assert set(ICON_SIZES) <= sizes
    assert draw_icon(32).size().width() == 32


def test_icon_file_for_the_shortcuts_exists_and_loads(qapp):
    path = ROOT / "assets" / "snagittool.ico"
    assert path.is_file()
    assert path.read_bytes()[:4] == b"\x00\x00\x01\x00"  # gültiger ICO-Kopf
    assert not QImage(str(path)).isNull()
