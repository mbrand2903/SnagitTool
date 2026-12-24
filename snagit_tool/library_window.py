import subprocess
import sys
from pathlib import Path

from PySide6.QtCore import QFileSystemWatcher, QPoint, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import (
    QAction,
    QColor,
    QDesktopServices,
    QGuiApplication,
    QIcon,
    QKeySequence,
    QPixmap,
)
from PySide6.QtWidgets import (
    QLineEdit,
    QListView,
    QListWidget,
    QListWidgetItem,
    QMainWindow,
    QMenu,
    QMessageBox,
    QToolBar,
    QWidget,
)

from .library import (
    LibraryEntry,
    delete_file,
    filter_entries,
    image_size,
    list_library,
    load_entry_image,
    make_thumbnail,
)

THUMB_SIZE = QSize(200, 125)
ITEM_SIZE = QSize(THUMB_SIZE.width() + 24, THUMB_SIZE.height() + 52)
BATCH = 6  # Vorschaubilder pro Durchlauf, damit das Fenster bedienbar bleibt
REFRESH_DELAY_MS = 300


class LibraryWindow(QMainWindow):
    """Übersicht aller Aufnahmen im Bibliotheksordner mit Vorschaubildern und Suche."""

    open_requested = Signal(str)

    def __init__(self, folder: Path, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("SnagitTool – Bibliothek")
        self._folder = folder
        self._entries: list[LibraryEntry] = []
        self._icons: dict[tuple[str, float], QIcon] = {}
        self._sizes: dict[tuple[str, float], QSize] = {}
        self._pending: list[tuple[QListWidgetItem, LibraryEntry]] = []

        placeholder = QPixmap(THUMB_SIZE)
        placeholder.fill(QColor("#e3e6ea"))
        self._placeholder = QIcon(placeholder)

        self._list = QListWidget()
        self._list.setViewMode(QListView.ViewMode.IconMode)
        self._list.setIconSize(THUMB_SIZE)
        self._list.setResizeMode(QListView.ResizeMode.Adjust)
        self._list.setMovement(QListView.Movement.Static)
        self._list.setUniformItemSizes(True)
        self._list.setWordWrap(True)
        self._list.setSpacing(8)
        self._list.setSelectionMode(QListWidget.SelectionMode.ExtendedSelection)
        self._list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self._list.itemActivated.connect(self._open_item)
        self._list.customContextMenuRequested.connect(self._show_context_menu)
        self._list.itemSelectionChanged.connect(self._update_actions)
        self.setCentralWidget(self._list)

        self._build_toolbar()
        self._update_actions()

        folder.mkdir(parents=True, exist_ok=True)
        self._watcher = QFileSystemWatcher([str(folder)], self)
        self._refresh_timer = QTimer(self)
        self._refresh_timer.setSingleShot(True)
        self._refresh_timer.setInterval(REFRESH_DELAY_MS)
        self._refresh_timer.timeout.connect(self.refresh)
        self._watcher.directoryChanged.connect(lambda _path: self._refresh_timer.start())
        # Auch der Lade-Timer gehört dem Fenster: wird es (etwa nach einem Ordnerwechsel) mit
        # deleteLater entfernt, darf kein kontextloser Single-Shot mehr auf seine Widgets zugreifen.
        self._load_timer = QTimer(self)
        self._load_timer.setSingleShot(True)
        self._load_timer.setInterval(0)
        self._load_timer.timeout.connect(self._load_step)

        self.resize(980, 640)
        self.refresh()

    # --- Aufbau ----------------------------------------------------------------

    def _build_toolbar(self) -> None:
        bar = QToolBar("Bibliothek")
        bar.setMovable(False)
        self.addToolBar(bar)

        def add(label: str, slot, shortcut=None) -> QAction:
            action = QAction(label, self)
            if shortcut is not None:
                action.setShortcut(shortcut)
            action.triggered.connect(slot)
            bar.addAction(action)
            self.addAction(action)
            return action

        self._open_action = add("Im Editor öffnen", self._open_selected)
        self._copy_action = add("Kopieren", self._copy_selected, QKeySequence.StandardKey.Copy)
        self._reveal_action = add("Im Explorer zeigen", self._reveal_selected)
        self._delete_action = add(
            "Löschen", self._delete_selected, QKeySequence.StandardKey.Delete
        )
        bar.addSeparator()
        add("Aktualisieren", self.refresh, QKeySequence.StandardKey.Refresh)
        add("Ordner öffnen", self._open_folder)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Suchen (Name oder Datum)…")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(260)
        self._search.textChanged.connect(lambda _text: self._rebuild())
        bar.addSeparator()
        bar.addWidget(self._search)
        focus_search = QAction(self)
        focus_search.setShortcut(QKeySequence.StandardKey.Find)
        focus_search.triggered.connect(self._search.setFocus)
        self.addAction(focus_search)

    # --- Inhalt ----------------------------------------------------------------

    def refresh(self) -> None:
        self._entries = list_library(self._folder)
        # Vorschaubilder und Größen gelöschter oder geänderter Dateien nicht ewig behalten.
        current = {self._key(e) for e in self._entries}
        self._icons = {k: v for k, v in self._icons.items() if k in current}
        self._sizes = {k: v for k, v in self._sizes.items() if k in current}
        self._rebuild()

    @staticmethod
    def _key(entry: LibraryEntry) -> tuple[str, float]:
        return (str(entry.path), entry.modified.timestamp())

    def _size_of(self, entry: LibraryEntry) -> QSize:
        """Bildgröße, pro Datei und Änderungszeit gemerkt: Tippen im Suchfeld öffnet keine Dateien."""
        key = self._key(entry)
        if key not in self._sizes:
            self._sizes[key] = image_size(entry.path)
        return self._sizes[key]

    def _rebuild(self) -> None:
        selected = set(self.selected_paths())
        self._list.clear()
        self._pending = []
        shown = filter_entries(self._entries, self._search.text())
        for entry in shown:
            size = self._size_of(entry)
            size_text = f"{size.width()} × {size.height()}" if size.isValid() else "?"
            if entry.is_project:
                size_text += " · bearbeitbar"
            item = QListWidgetItem(self._placeholder, f"{entry.date_label}\n{size_text}")
            item.setData(Qt.ItemDataRole.UserRole, str(entry.path))
            item.setToolTip(str(entry.path))
            item.setSizeHint(ITEM_SIZE)
            self._list.addItem(item)
            if entry.path in selected:
                item.setSelected(True)
            icon = self._icons.get(self._key(entry))
            if icon is not None:
                item.setIcon(icon)
            else:
                self._pending.append((item, entry))

        if self._entries and not shown:
            self.statusBar().showMessage("Keine Treffer")
        else:
            self.statusBar().showMessage(f"{len(shown)} von {len(self._entries)} Aufnahmen")
        if self._pending:
            self._load_timer.start()

    def _load_step(self) -> None:
        if self.load_pending_batch():
            self._load_timer.start()

    def load_pending_batch(self) -> bool:
        """Lädt die nächsten Vorschaubilder. True, solange noch welche fehlen."""
        for _ in range(BATCH):
            if not self._pending:
                return False
            item, entry = self._pending.pop(0)
            image = make_thumbnail(entry.path, THUMB_SIZE)
            if image.isNull():
                continue
            icon = QIcon(QPixmap.fromImage(image))
            self._icons[self._key(entry)] = icon
            item.setIcon(icon)
        return bool(self._pending)

    def visible_paths(self) -> list[Path]:
        return [
            Path(self._list.item(i).data(Qt.ItemDataRole.UserRole))
            for i in range(self._list.count())
        ]

    def selected_paths(self) -> list[Path]:
        return [Path(item.data(Qt.ItemDataRole.UserRole)) for item in self._list.selectedItems()]

    def _update_actions(self) -> None:
        count = len(self.selected_paths())
        self._open_action.setEnabled(count == 1)
        self._reveal_action.setEnabled(count == 1)
        self._copy_action.setEnabled(count == 1)
        self._delete_action.setEnabled(count >= 1)

    # --- Aktionen --------------------------------------------------------------

    def _open_item(self, item: QListWidgetItem) -> None:
        self.open_requested.emit(item.data(Qt.ItemDataRole.UserRole))

    def _open_selected(self) -> None:
        paths = self.selected_paths()
        if len(paths) == 1:
            self.open_requested.emit(str(paths[0]))

    def _copy_selected(self) -> None:
        paths = self.selected_paths()
        if len(paths) != 1:
            return
        image = load_entry_image(paths[0])  # bei Projekten mit allen Zeichnungen
        if image.isNull():
            QMessageBox.warning(self, "Fehler", f"Bild konnte nicht gelesen werden:\n{paths[0]}")
            return
        QGuiApplication.clipboard().setImage(image)
        self.statusBar().showMessage("In die Zwischenablage kopiert", 3000)

    def _reveal_selected(self) -> None:
        paths = self.selected_paths()
        if len(paths) != 1:
            return
        if sys.platform == "win32":
            subprocess.Popen(["explorer", f"/select,{paths[0]}"])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(paths[0].parent)))

    def _open_folder(self) -> None:
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self._folder)))

    def _delete_selected(self) -> None:
        paths = self.selected_paths()
        if not paths:
            return
        answer = QMessageBox.question(
            self,
            "Löschen",
            f"{len(paths)} Aufnahme(n) in den Papierkorb verschieben?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer == QMessageBox.StandardButton.Yes:
            failed = self.delete_paths(paths)
            if failed:
                QMessageBox.warning(
                    self, "Fehler", "Nicht in den Papierkorb verschoben:\n" + "\n".join(failed)
                )

    def delete_paths(self, paths: list[Path]) -> list[str]:
        """Verschiebt Aufnahmen ohne Rückfrage in den Papierkorb. Gibt die Namen zurück, bei denen es nicht ging."""
        failed = []
        for path in paths:
            try:
                delete_file(path, self._folder)
            except (OSError, ValueError):
                failed.append(path.name)
        self.refresh()
        return failed

    def build_context_menu(self, position: QPoint) -> QMenu | None:
        """Menü für einen Rechtsklick. Es wirkt auf den Eintrag unter der Maus.

        Gehört dieser nicht zur Auswahl, wird er allein ausgewählt, sonst bliebe die
        alte Auswahl bestehen und „Löschen" träfe einen anderen Eintrag. Gehört er zu
        einer Mehrfachauswahl, bleibt diese erhalten.
        """
        item = self._list.itemAt(position)
        if item is None:
            return None
        if not item.isSelected():
            self._list.clearSelection()
            item.setSelected(True)
        self._list.setCurrentItem(item)
        menu = QMenu(self)
        for action in (self._open_action, self._copy_action, self._reveal_action):
            menu.addAction(action)
        menu.addSeparator()
        menu.addAction(self._delete_action)
        return menu

    def _show_context_menu(self, position: QPoint) -> None:
        menu = self.build_context_menu(position)
        if menu is not None:
            try:
                menu.exec(self._list.viewport().mapToGlobal(position))
            finally:
                menu.deleteLater()  # sonst bleibt pro Rechtsklick ein verstecktes Menü liegen
