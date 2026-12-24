import logging
import sys
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

from PySide6.QtCore import QObject, QRect, QSettings, QTimer
from PySide6.QtGui import QAction, QGuiApplication, QImage
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QMenu,
    QMessageBox,
    QSystemTrayIcon,
    QWidget,
)

from . import autostart, config
from .capture import Snapshot, take_snapshot
from .capture_window import CaptureOptions, CaptureWindow, CountdownWidget
from .editor import Capture, EditorWindow
from .hotkeys import HotkeyListener
from .icon import make_icon
from .library import save_new_project
from .library_window import LibraryWindow
from .overlay import RegionSelector, WindowPickerDialog
from .project import Project, ProjectError, is_project, load_project
from .screens import layouts, window_rect_logical
from .settings import AppSettings, apply_settings, load_settings, save_settings, validate
from .settings_window import SettingsDialog
from .single_instance import SingleInstance
from .windows import bring_to_front, list_windows

ACTION_LABELS = {
    "region": "Bereich aufnehmen",
    "fullscreen": "Vollbild aufnehmen",
    "window": "Fenster aufnehmen",
}
CAPTURE_MODES = tuple(ACTION_LABELS)
MENU_DELAY_MS = 200
HIDE_DELAY_MS = 250  # Zeit, damit eigene Fenster verschwinden, bevor aufgenommen wird
# Läuft eine Aufnahme so lange ohne Auswahlrahmen, Countdown oder Dialog, gilt sie als
# hängengeblieben und eine neue darf starten.
STALE_SESSION_SECONDS = 30

log = logging.getLogger("snagit_tool")


def setup_logging() -> Path:
    """Protokoll in `snagit_tool.log` (neben den Aufnahmen) und Fehler aus Slots darin festhalten."""
    path = config.SAVE_DIR / "snagit_tool.log"
    path.parent.mkdir(parents=True, exist_ok=True)
    log.setLevel(logging.INFO)
    # Nicht bei jedem Aufruf einen weiteren Eintrag anhängen (Tests, eingebettete Nutzung).
    already = any(
        isinstance(h, RotatingFileHandler) and Path(h.baseFilename) == path for h in log.handlers
    )
    if not already:
        handler = RotatingFileHandler(path, maxBytes=500_000, backupCount=2, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        log.addHandler(handler)

    def excepthook(kind, error, trace):
        log.error("Unbehandelter Fehler", exc_info=(kind, error, trace))
        sys.__excepthook__(kind, error, trace)

    sys.excepthook = excepthook
    return path


def describe_screens() -> list[str]:
    """Bildschirme mit Lage und Skalierung, fürs Protokoll. Hilft bei Fehlern mit mehreren Monitoren."""
    lines = []
    for index, screen in enumerate(QGuiApplication.screens()):
        g = screen.geometry()
        lines.append(
            f"Bildschirm {index}: {screen.name()} {g.width()}x{g.height()} bei ({g.x()}, {g.y()}), "
            f"Skalierung {screen.devicePixelRatio():g}"
        )
    return lines


class SnagitTool(QObject):
    def __init__(
        self,
        app: QApplication,
        settings: QSettings | None = None,
        start_hidden: bool = False,
    ):
        """`start_hidden`: nur ins Tray starten, ohne das Capture-Fenster zu zeigen (Autostart)."""
        super().__init__(app)
        self._app = app
        self._overlay: RegionSelector | None = None
        self._editors: set[EditorWindow] = set()
        self._library: LibraryWindow | None = None
        self._countdown: CountdownWidget | None = None
        self._busy = False
        self._busy_since = 0.0
        self._hidden_windows: list[QWidget] = []
        self._options = CaptureOptions()
        self._settings_open = False

        # Gespeicherte Einstellungen gelten, bevor Fenster und Hotkeys entstehen.
        self._store = settings or QSettings("SnagitTool", "SnagitTool")
        self._app_settings = load_settings(self._store)
        apply_settings(self._app_settings)

        self._capture_window = CaptureWindow(self._store)
        self._capture_window.capture_requested.connect(lambda: self.run("capture"))
        self._capture_window.library_requested.connect(self._show_library)
        self._capture_window.settings_requested.connect(self.open_settings)

        self._menu = QMenu()
        window_action = QAction("Capture-Fenster öffnen", self._menu)
        window_action.triggered.connect(self.show_capture_window)
        self._menu.addAction(window_action)
        self._menu.addSeparator()
        for action_id, label in ACTION_LABELS.items():
            action = QAction(label, self._menu)
            action.triggered.connect(
                lambda _checked=False, a=action_id: QTimer.singleShot(
                    MENU_DELAY_MS, lambda: self.run(a)
                )
            )
            self._menu.addAction(action)
        self._menu.addSeparator()
        library_action = QAction("Bibliothek öffnen", self._menu)
        library_action.triggered.connect(self._show_library)
        self._menu.addAction(library_action)
        settings_action = QAction("Einstellungen…", self._menu)
        settings_action.triggered.connect(self.open_settings)
        self._menu.addAction(settings_action)
        self._menu.addSeparator()
        quit_action = QAction("Beenden", self._menu)
        quit_action.triggered.connect(self.request_quit)
        self._menu.addAction(quit_action)

        self._tray = QSystemTrayIcon(make_icon(), self)
        self._tray.setToolTip("SnagitTool")
        self._tray.setContextMenu(self._menu)
        self._tray.activated.connect(self._on_tray_activated)
        self._tray.show()

        self._hotkeys = HotkeyListener(config.HOTKEYS)
        self._hotkeys.triggered.connect(self._on_hotkey)
        self._hotkeys.start()
        app.aboutToQuit.connect(self._hotkeys.stop)

        if config.SHOW_CAPTURE_WINDOW_ON_START and not start_hidden:
            self.show_capture_window()

    # --- Fenster ---------------------------------------------------------------

    def show_capture_window(self) -> None:
        self._present(self._capture_window)

    def request_quit(self) -> bool:
        """Beendet das Programm, fragt aber vorher bei Editoren mit ungespeicherten Änderungen.

        Bricht der Anwender bei einem Editor ab, läuft das Programm weiter. True, wenn beendet wird.
        """
        # Während einer Aufnahme (Countdown) sind die Editoren ausgeblendet. Erst zurückholen,
        # sonst gingen ihre ungespeicherten Änderungen ohne Nachfrage verloren.
        if self._busy:
            self._abort_session()
        for editor in list(self._editors):
            if editor.isVisible() and not editor.close():
                log.info("Beenden abgebrochen: %s hat ungespeicherte Änderungen", editor.windowTitle())
                self._present(editor)
                return False
        self._app.quit()
        return True

    # --- Einstellungen ---------------------------------------------------------

    def open_settings(self) -> None:
        if self._settings_open:  # schon geöffnet, nicht noch eines darüberlegen
            return
        self._settings_open = True
        try:
            dialog = SettingsDialog(self._app_settings, autostart.is_enabled())
            self._present(dialog)
            if dialog.exec() == QDialog.DialogCode.Accepted:
                self.apply_new_settings(dialog.settings(), dialog.autostart_enabled())
        finally:
            self._settings_open = False

    def apply_new_settings(self, new: AppSettings, autostart_wanted: bool) -> bool:
        """Speichert und übernimmt neue Einstellungen sofort. False, wenn etwas nicht ging."""
        problems = validate(new)
        if problems:
            log.warning("Einstellungen nicht übernommen: %s", problems)
            self._tray.showMessage("SnagitTool", "Einstellungen nicht gespeichert: " + problems[0])
            return False
        try:
            for folder in (new.save_dir, new.library_dir):
                folder.mkdir(parents=True, exist_ok=True)
        except OSError as error:
            log.exception("Ordner konnte nicht angelegt werden")
            self._tray.showMessage("SnagitTool", f"Ordner nicht nutzbar: {error}")
            return False

        old = self._app_settings
        save_settings(self._store, new)
        apply_settings(new)
        self._app_settings = new
        log.info("Einstellungen gespeichert")

        self._hotkeys.set_bindings(new.bindings)
        self._capture_window.refresh_hint()
        if new.library_dir != old.library_dir and self._library is not None:
            self._library.close()  # beim nächsten Öffnen wird der neue Ordner gezeigt
            self._library.deleteLater()
            self._library = None

        message = "Einstellungen gespeichert."
        if autostart_wanted != autostart.is_enabled():
            error = autostart.set_enabled(autostart_wanted)
            if error:
                log.error("Autostart: %s", error)
                message = error
        self._tray.showMessage("SnagitTool", message)
        return True

    @staticmethod
    def _present(window: QWidget) -> None:
        """Zeigt ein Fenster und holt es sicher nach vorn, auch aus dem Hintergrund."""
        if window.isMinimized():
            window.showNormal()
        else:
            window.show()
        window.raise_()
        window.activateWindow()
        try:
            bring_to_front(int(window.winId()))
        except Exception:
            log.exception("Fenster konnte nicht in den Vordergrund geholt werden")

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason == QSystemTrayIcon.ActivationReason.Trigger:
            self.show_capture_window()

    def _show_library(self) -> None:
        log.info("Bibliothek öffnen")
        try:
            if self._library is None:
                self._library = LibraryWindow(config.LIBRARY_DIR)
                self._library.open_requested.connect(self._open_from_library)
            self._present(self._library)
        except Exception:
            log.exception("Bibliothek konnte nicht geöffnet werden")
            self._tray.showMessage("SnagitTool", "Bibliothek konnte nicht geöffnet werden. Details in snagit_tool.log.")

    def _open_from_library(self, path: str) -> None:
        """Öffnet einen Bibliothekseintrag im Editor. Projekte mit allen Zeichnungen."""
        file = Path(path)
        if is_project(file):
            existing = self._editor_for(file)
            if existing is not None:  # nicht dieselbe Datei zweimal bearbeiten
                self._present(existing)
                return
            try:
                project = load_project(file)
            except ProjectError as error:
                log.warning("Projekt nicht lesbar: %s: %s", file, error)
                QMessageBox.warning(None, "SnagitTool", f"{file.name} lässt sich nicht öffnen.\n{error}")
                return
            self._open_editor(project.capture, project=project, project_path=file)
            return
        image = QImage(path)
        if image.isNull():
            QMessageBox.warning(None, "SnagitTool", f"Bild konnte nicht gelesen werden:\n{path}")
            return
        self._open_editor(Capture(image, 1.0))

    def _editor_for(self, path: Path) -> EditorWindow | None:
        for editor in self._editors:
            if editor.project_path == path and editor.isVisible():
                return editor
        return None

    def _open_editor(
        self,
        capture: Capture,
        project: Project | None = None,
        project_path: Path | None = None,
    ) -> None:
        editor = EditorWindow(capture, project=project, project_path=project_path)
        self._editors.add(editor)
        editor.destroyed.connect(lambda *_, e=editor: self._editors.discard(e))
        editor.capture_requested.connect(lambda: self.run("capture"))
        editor.library_requested.connect(self._show_library)
        self._present(editor)

    # --- Aufnahme --------------------------------------------------------------

    def _on_hotkey(self, action: str) -> None:
        """Eine globale Taste wurde gedrückt. Im Protokoll steht, dass sie ankam."""
        log.info("Taste gedrückt: %s", action)
        self.run(action)

    def run(self, action: str) -> None:
        log.info("Aktion: %s", action)
        if action == "library":
            self._show_library()
            return
        mode = self._capture_window.options().mode if action == "capture" else action
        if mode in CAPTURE_MODES:
            self._begin(mode)

    def _session_is_stale(self) -> bool:
        """Läuft schon eine Aufnahme, ohne dass etwas Sichtbares darauf wartet?"""
        waiting = self._overlay is not None or self._countdown is not None
        return time.monotonic() - self._busy_since > STALE_SESSION_SECONDS and not waiting

    def _cancel_countdown(self) -> None:
        log.info("Aufnahme während des Countdowns abgebrochen")
        self._tray.showMessage("SnagitTool", "Aufnahme abgebrochen.")
        self._abort_session()

    def _blocked_by_dialog(self, mode: str) -> bool:
        """Ist ein modaler Dialog des Programms offen? Dann darf keine Aufnahme starten.

        Ein solcher Dialog sperrt alle anderen Fenster: der Auswahlrahmen ließe sich nicht
        bedienen, und der Dialog landete im Bild.
        """
        modal = QApplication.activeModalWidget()
        if modal is None:
            return False
        log.info("Aufnahme '%s' nicht gestartet: Dialog offen (%s)", mode, modal.windowTitle())
        self._tray.showMessage(
            "SnagitTool", "Bitte zuerst das offene Fenster schließen, dann aufnehmen."
        )
        return True

    @staticmethod
    def _screen_layouts():
        """Bildschirme für die Umrechnung physischer Fensterkoordinaten; leer bei Fehlern."""
        try:
            return layouts()
        except Exception:
            log.exception("Bildschirmaufteilung nicht lesbar")
            return []

    def _begin(self, mode: str) -> None:
        """Startet eine Aufnahme mit den Einstellungen des Capture-Fensters."""
        if self._countdown is not None:
            self._cancel_countdown()  # die Aufnahmetaste noch einmal drücken bricht den Countdown ab
            return
        if self._blocked_by_dialog(mode):
            return
        if self._busy:
            if not self._session_is_stale():
                log.info("Aufnahme '%s' ignoriert: es läuft schon eine", mode)
                self._tray.showMessage("SnagitTool", "Eine Aufnahme läuft bereits.")
                return
            log.warning("Hängengebliebene Aufnahme zurückgesetzt")
            self._restore_windows()
        self._busy = True
        self._busy_since = time.monotonic()
        self._options = self._capture_window.options()
        log.info("Aufnahme startet: Modus=%s, Optionen=%s", mode, self._options)
        self._hide_windows()

        seconds = self._options.effective_delay
        if seconds > 0:
            countdown = CountdownWidget(seconds)
            countdown.finished.connect(lambda: self._after_countdown(mode))
            self._countdown = countdown
            countdown.start()
        else:
            QTimer.singleShot(HIDE_DELAY_MS, lambda: self._capture(mode))

    def _after_countdown(self, mode: str) -> None:
        if self._countdown is not None:
            self._countdown.deleteLater()
            self._countdown = None
        # Während des Countdowns kann der Anwender über das Tray-Menü Fenster öffnen. Die müssen
        # wieder verschwinden, und ein offener Dialog verhindert die Aufnahme.
        if self._blocked_by_dialog(mode):
            self._end_session()
            return
        self._hide_windows()
        QTimer.singleShot(HIDE_DELAY_MS, lambda: self._capture(mode))

    def _capture(self, mode: str) -> None:
        if not self._busy:  # die Sitzung wurde inzwischen abgebrochen
            return
        if self._blocked_by_dialog(mode):
            self._end_session()
            return
        handlers = {
            "region": self._capture_region,
            "fullscreen": self._capture_fullscreen,
            "window": self._capture_window_mode,
        }
        try:
            handlers[mode]()
        except Exception:
            log.exception("Aufnahme '%s' fehlgeschlagen", mode)
            self._tray.showMessage("SnagitTool", "Aufnahme fehlgeschlagen. Details in snagit_tool.log.")
            self._overlay = None
            self._end_session()

    def _capture_region(self) -> None:
        snapshot = take_snapshot(self._options.include_cursor)
        try:
            screen_layouts = self._screen_layouts()
            windows = [
                window_rect_logical(w, screen_layouts, snapshot.scale) for w in list_windows()
            ]
        except Exception:  # ohne Fensterliste geht die Bereichsauswahl trotzdem
            log.exception("Fensterliste nicht lesbar")
            windows = []
        overlay = RegionSelector(snapshot, windows)
        self._overlay = overlay
        overlay.selected.connect(lambda rect: self._on_region_selected(snapshot, rect))
        overlay.cancelled.connect(self._on_region_cancelled)
        overlay.show()
        overlay.activateWindow()
        overlay.raise_()
        overlay.setFocus()

    def _on_region_selected(self, snapshot: Snapshot, rect: QRect) -> None:
        log.info("Bereich gewählt: %s", rect)
        self._overlay = None
        self._finish(snapshot.crop(rect))

    def _on_region_cancelled(self) -> None:
        log.info("Auswahl abgebrochen (Esc, Rechtsklick oder Klick ins Leere)")
        self._overlay = None
        self._end_session()

    def _capture_fullscreen(self) -> None:
        snapshot = take_snapshot(self._options.include_cursor)
        self._finish(snapshot.crop(snapshot.geometry))

    def _capture_window_mode(self) -> None:
        snapshot = take_snapshot(self._options.include_cursor)
        screen_layouts = self._screen_layouts()
        windows = list_windows()
        if not windows:
            QMessageBox.information(None, "SnagitTool", "Keine aufnehmbaren Fenster gefunden.")
            self._end_session()
            return
        dialog = WindowPickerDialog(windows)
        dialog.exec()
        if dialog.chosen is None or dialog.result() != QDialog.DialogCode.Accepted:
            self._end_session()
            return
        rect = window_rect_logical(dialog.chosen, screen_layouts, snapshot.scale)
        self._finish(snapshot.crop(rect))

    def _store_capture(self, capture: Capture) -> Path | None:
        """Legt die Aufnahme als Projekt in der Bibliothek ab (noch ohne Zeichnungen)."""
        try:
            return save_new_project(Project(capture), config.LIBRARY_DIR)
        except OSError as error:
            self._tray.showMessage("SnagitTool", f"Nicht in der Bibliothek gespeichert: {error}")
            return None

    def _finish(self, capture: Capture) -> None:
        """Legt die Aufnahme ab, kopiert sie und zeigt sie je nach Optionen im Editor."""
        show_editor = True  # bei einem Fehler lieber den Editor zeigen als nichts
        stored: Path | None = None
        try:
            options = self._options
            stored = self._store_capture(capture) if config.AUTO_SAVE_CAPTURES else None
            if options.copy_to_clipboard:
                QGuiApplication.clipboard().setImage(capture.image)

            # Ohne Editor-Vorschau muss die Aufnahme irgendwo gelandet sein.
            show_editor = options.preview_in_editor or (
                stored is None and not options.copy_to_clipboard
            )
            if not show_editor:
                done = []
                if stored is not None:
                    done.append(f"gespeichert: {stored.name}")
                if options.copy_to_clipboard:
                    done.append("in die Zwischenablage kopiert")
                self._tray.showMessage("SnagitTool", "Aufnahme " + " und ".join(done))
        except Exception:
            log.exception("Aufnahme konnte nicht abgeschlossen werden")
            self._tray.showMessage("SnagitTool", "Fehler nach der Aufnahme. Details in snagit_tool.log.")
            show_editor = True  # die Aufnahme soll nicht verloren gehen
        finally:
            # Erst die ausgeblendeten Fenster zurückholen, dann den neuen Editor öffnen,
            # damit er ganz oben liegt.
            self._end_session()
        if show_editor:
            try:
                # Der Editor kennt die gespeicherte Datei und schreibt später dorthin zurück.
                self._open_editor(capture, project_path=stored)
            except Exception:
                log.exception("Editor konnte nicht geöffnet werden")
                self._tray.showMessage("SnagitTool", "Editor konnte nicht geöffnet werden.")

    def _our_windows(self) -> list[QWidget]:
        windows: list[QWidget] = [*self._editors]
        if self._library is not None:
            windows.append(self._library)
        windows.append(self._capture_window)
        return windows

    def _hide_windows(self) -> None:
        """Blendet alle eigenen Fenster aus, damit sie nicht mit aufgenommen werden.

        Additiv: Fenster, die während eines Countdowns wieder geöffnet wurden, kommen hinzu,
        ohne dass die vorher ausgeblendeten aus der Merkliste fallen.
        """
        for window in self._our_windows():
            if not window.isVisible():
                continue
            if window not in self._hidden_windows:
                self._hidden_windows.append(window)
            window.hide()

    def _restore_windows(self) -> None:
        for window in self._hidden_windows:
            try:
                window.show()
            except RuntimeError:  # inzwischen geschlossen und freigegeben (etwa die Bibliothek)
                log.warning("Ausgeblendetes Fenster war bereits geschlossen")
        self._hidden_windows = []

    def _abort_session(self) -> None:
        """Bricht eine laufende Aufnahme ab, ohne etwas aufzunehmen."""
        countdown, self._countdown = self._countdown, None
        if countdown is not None:
            countdown.cancel()
            countdown.deleteLater()
        overlay, self._overlay = self._overlay, None
        if overlay is not None:
            overlay.close()
        self._end_session()

    def _end_session(self) -> None:
        log.info("Aufnahme beendet")
        self._busy = False
        self._restore_windows()


def main(argv: list[str] | None = None) -> int:
    """Startet das Programm. `--tray`: ohne Capture-Fenster ins Tray (für den Autostart)."""
    argv = sys.argv[1:] if argv is None else argv
    start_hidden = "--tray" in argv

    log_path = setup_logging()
    app = QApplication(sys.argv[:1])
    app.setApplicationName("SnagitTool")
    app.setQuitOnLastWindowClosed(False)

    guard = SingleInstance()
    if guard.notify_running():
        log.info("SnagitTool läuft schon, die laufende Instanz zeigt ihr Fenster")
        return 0
    if not guard.listen():
        log.warning("Server für den Einzelstart nicht erreichbar, doppelte Instanzen möglich")

    log.info("SnagitTool startet (Protokoll: %s, versteckt: %s)", log_path, start_hidden)
    for line in describe_screens():
        log.info(line)
    if not QSystemTrayIcon.isSystemTrayAvailable():
        QMessageBox.critical(None, "SnagitTool", "Kein Infobereich (Tray) verfügbar.")
        return 1

    tool = SnagitTool(app, start_hidden=start_hidden)
    guard.activated.connect(tool.show_capture_window)
    return app.exec()
