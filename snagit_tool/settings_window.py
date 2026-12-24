from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .keys import REJECTED_MESSAGE, build_combo, format_hotkey, is_valid_combo
from .settings import ACTIONS, FACTORY, FORMATS, AppSettings, validate

FORMAT_LABELS = {"png": "PNG (verlustfrei)", "jpg": "JPEG (kleinere Dateien)"}
NORMAL_STYLE = ""
ERROR_STYLE = "QLineEdit { border: 1px solid #e53935; }"


def _format_index(fmt: str) -> int:
    """Platz des Dateiformats in der Auswahlliste; unbekannte Werte (etwa aus config.py) → erstes."""
    return FORMATS.index(fmt) if fmt in FORMATS else 0


class HotkeyEdit(QLineEdit):
    """Feld, in dem man die gewünschte Tastenkombination einfach drückt.

    Entf oder Rücktaste schaltet die Taste ab, Esc verlässt das Feld ohne Änderung.
    """

    changed = Signal(str)
    rejected = Signal(str)

    def __init__(self, combo: str = "", parent: QWidget | None = None):
        super().__init__(parent)
        self.setReadOnly(True)
        self.setMinimumWidth(190)
        self.setPlaceholderText("Taste drücken…")
        self._combo = ""
        self.set_combo(combo)

    def combo(self) -> str:
        return self._combo

    def set_combo(self, combo: str) -> None:
        self._combo = combo
        self.setText(format_hotkey(combo) if combo else "")
        self.setStyleSheet(NORMAL_STYLE)

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()
        plain = modifiers == Qt.KeyboardModifier.NoModifier
        if plain and key in (Qt.Key.Key_Backspace, Qt.Key.Key_Delete):
            self.set_combo("")
            self.changed.emit("")
            return
        if plain and key == Qt.Key.Key_Escape:
            self.clearFocus()
            return
        combo = build_combo(modifiers, key, event.nativeVirtualKey())
        if combo is None:  # nur Strg/Umschalt/... gedrückt, auf die Haupttaste warten
            return
        if not is_valid_combo(combo):
            self.setStyleSheet(ERROR_STYLE)
            self.rejected.emit(REJECTED_MESSAGE)
            return
        self.set_combo(combo)
        self.changed.emit(combo)


class FolderRow(QWidget):
    """Ordnerpfad mit Auswahl-Knopf."""

    changed = Signal()

    def __init__(self, path: Path, title: str, parent: QWidget | None = None):
        super().__init__(parent)
        self._title = title
        self._edit = QLineEdit(str(path))
        self._edit.textChanged.connect(lambda _text: self.changed.emit())
        browse = QPushButton("Durchsuchen…")
        browse.clicked.connect(self._browse)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._edit, 1)
        layout.addWidget(browse)

    def path(self) -> Path:
        return Path(self._edit.text().strip())

    def set_path(self, path: Path) -> None:
        self._edit.setText(str(path))

    def _browse(self) -> None:
        start = str(self.path()) if self._edit.text().strip() else ""
        chosen = QFileDialog.getExistingDirectory(self, self._title, start)
        if chosen:
            self._edit.setText(str(Path(chosen)))


class SettingsDialog(QDialog):
    def __init__(self, current: AppSettings, autostart: bool, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("SnagitTool – Einstellungen")
        self.setMinimumWidth(560)

        self._hotkey_edits: dict[str, HotkeyEdit] = {}
        keys_form = QFormLayout()
        for action, label in ACTIONS:
            edit = HotkeyEdit(current.hotkeys.get(action, ""))
            edit.changed.connect(self._refresh)
            edit.rejected.connect(self._show_message)
            keys_form.addRow(label, edit)
            self._hotkey_edits[action] = edit
        keys_hint = QLabel(
            "Ins Feld klicken und die Tasten drücken. Entf schaltet die Taste ab, Esc bricht ab.\n"
            "Einzelne Tasten wie Druck oder F9 gehören SnagitTool, solange es läuft: Windows "
            "öffnet dann zum Beispiel nicht mehr das Snipping Tool. Alt+Druck und Win+Druck "
            "bleiben bei Windows."
        )
        keys_hint.setWordWrap(True)
        keys_hint.setStyleSheet("color: #666;")
        keys_box = QGroupBox("Tastenkombinationen")
        keys_layout = QVBoxLayout(keys_box)
        keys_layout.addLayout(keys_form)
        keys_layout.addWidget(keys_hint)

        self._save_dir = FolderRow(current.save_dir, "Speicherordner wählen")
        self._library_dir = FolderRow(current.library_dir, "Bibliotheksordner wählen")
        for row in (self._save_dir, self._library_dir):
            row.changed.connect(self._refresh)
        folders_form = QFormLayout()
        folders_form.addRow("Speicherordner", self._save_dir)
        folders_form.addRow("Bibliothek", self._library_dir)
        folders_box = QGroupBox("Ordner")
        folders_box.setLayout(folders_form)

        self._auto_save = QCheckBox("Jede Aufnahme automatisch in der Bibliothek ablegen")
        self._auto_save.setChecked(current.auto_save)
        self._ask_to_save = QCheckBox(
            "Beim Schließen des Editors nachfragen, wenn Änderungen nicht gespeichert sind"
        )
        self._ask_to_save.setChecked(current.ask_to_save)
        self._show_on_start = QCheckBox("Capture-Fenster beim Start zeigen")
        self._show_on_start.setChecked(current.show_on_start)
        self._autostart = QCheckBox("Mit Windows starten (still im Infobereich)")
        self._autostart.setChecked(autostart)
        self._format = QComboBox()
        for fmt in FORMATS:
            self._format.addItem(FORMAT_LABELS[fmt], fmt)
        self._format.setCurrentIndex(_format_index(current.default_format))
        behavior_box = QGroupBox("Verhalten")
        behavior_layout = QVBoxLayout(behavior_box)
        for box in (self._auto_save, self._ask_to_save, self._show_on_start, self._autostart):
            behavior_layout.addWidget(box)
        format_row = QFormLayout()
        format_row.addRow("Beim Speichern vorschlagen", self._format)
        behavior_layout.addLayout(format_row)

        self._message = QLabel()
        self._message.setWordWrap(True)
        self._message.setStyleSheet("color: #c62828;")
        self._message.setVisible(False)

        self._buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        self._buttons.button(QDialogButtonBox.StandardButton.Save).setText("Speichern")
        self._buttons.button(QDialogButtonBox.StandardButton.Cancel).setText("Abbrechen")
        defaults = QPushButton("Standardwerte")
        defaults.clicked.connect(self.reset_to_defaults)
        self._buttons.addButton(defaults, QDialogButtonBox.ButtonRole.ResetRole)
        self._buttons.accepted.connect(self.accept)
        self._buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(keys_box)
        layout.addWidget(folders_box)
        layout.addWidget(behavior_box)
        layout.addWidget(self._message)
        layout.addWidget(self._buttons)

        for box in (self._auto_save, self._ask_to_save, self._show_on_start, self._autostart):
            box.toggled.connect(self._refresh)
        self._refresh()

    # --- Werte ----------------------------------------------------------------

    def settings(self) -> AppSettings:
        return AppSettings(
            hotkeys={action: edit.combo() for action, edit in self._hotkey_edits.items()},
            save_dir=self._save_dir.path(),
            library_dir=self._library_dir.path(),
            auto_save=self._auto_save.isChecked(),
            show_on_start=self._show_on_start.isChecked(),
            default_format=self._format.currentData(),
            ask_to_save=self._ask_to_save.isChecked(),
        )

    def autostart_enabled(self) -> bool:
        return self._autostart.isChecked()

    def problems(self) -> list[str]:
        return validate(self.settings())

    def reset_to_defaults(self) -> None:
        """Setzt alle Felder auf die Werkseinstellungen (Autostart bleibt wie er ist)."""
        for action, edit in self._hotkey_edits.items():
            edit.set_combo(FACTORY.hotkeys.get(action, ""))
        self._save_dir.set_path(FACTORY.save_dir)
        self._library_dir.set_path(FACTORY.library_dir)
        self._auto_save.setChecked(FACTORY.auto_save)
        self._ask_to_save.setChecked(FACTORY.ask_to_save)
        self._show_on_start.setChecked(FACTORY.show_on_start)
        self._format.setCurrentIndex(_format_index(FACTORY.default_format))
        self._refresh()

    # --- Rückmeldung ----------------------------------------------------------

    def _show_message(self, text: str) -> None:
        self._message.setText(text)
        self._message.setVisible(bool(text))

    def _refresh(self, *_args) -> None:
        problems = self.problems()
        self._show_message("\n".join(problems))
        self._buttons.button(QDialogButtonBox.StandardButton.Save).setEnabled(not problems)
        for action, edit in self._hotkey_edits.items():
            combo = edit.combo()
            clash = bool(combo) and (
                not is_valid_combo(combo)
                or sum(1 for other in self._hotkey_edits.values() if other.combo() == combo) > 1
            )
            edit.setStyleSheet(ERROR_STYLE if clash else NORMAL_STYLE)

    def accept(self) -> None:
        if self.problems():
            self._refresh()
            return
        super().accept()
