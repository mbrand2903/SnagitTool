"""Capture-Fenster: Aufnahmeart und Optionen wählen, großer roter Aufnahme-Knopf."""

from dataclasses import dataclass

from PySide6.QtCore import QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QCheckBox,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QSpinBox,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from . import config
from .keys import format_hotkey

MODES = (
    ("region", "Bereich"),
    ("fullscreen", "Vollbild"),
    ("window", "Fenster"),
)
MODE_IDS = tuple(mode for mode, _label in MODES)
MIN_DELAY = 1
MAX_DELAY = 60

@dataclass(frozen=True)
class CaptureOptions:
    mode: str = "region"
    preview_in_editor: bool = True
    copy_to_clipboard: bool = False
    include_cursor: bool = False
    delay_enabled: bool = False
    delay_seconds: int = 5

    @property
    def effective_delay(self) -> int:
        """Wartezeit in Sekunden, 0 wenn die Verzögerung aus ist."""
        return self.delay_seconds if self.delay_enabled else 0


def load_options(settings: QSettings) -> CaptureOptions:
    default = CaptureOptions()

    def flag(key: str, fallback: bool) -> bool:
        return settings.value(key, fallback, type=bool)

    mode = settings.value("mode", default.mode, type=str)
    seconds = settings.value("delay_seconds", default.delay_seconds, type=int)
    return CaptureOptions(
        mode=mode if mode in MODE_IDS else default.mode,
        preview_in_editor=flag("preview_in_editor", default.preview_in_editor),
        copy_to_clipboard=flag("copy_to_clipboard", default.copy_to_clipboard),
        include_cursor=flag("include_cursor", default.include_cursor),
        delay_enabled=flag("delay_enabled", default.delay_enabled),
        delay_seconds=max(MIN_DELAY, min(MAX_DELAY, seconds)),
    )


def save_options(settings: QSettings, options: CaptureOptions) -> None:
    settings.setValue("mode", options.mode)
    settings.setValue("preview_in_editor", options.preview_in_editor)
    settings.setValue("copy_to_clipboard", options.copy_to_clipboard)
    settings.setValue("include_cursor", options.include_cursor)
    settings.setValue("delay_enabled", options.delay_enabled)
    settings.setValue("delay_seconds", options.delay_seconds)
    settings.sync()


def capture_hotkey_label() -> str:
    for combo, action in config.HOTKEYS.items():
        if action == "capture":
            return format_hotkey(combo)
    return ""


class CaptureWindow(QWidget):
    capture_requested = Signal()
    library_requested = Signal()
    settings_requested = Signal()

    def refresh_hint(self) -> None:
        """Zeigt die aktuell eingestellte Taste für die Aufnahme unter dem roten Knopf."""
        hotkey = capture_hotkey_label()
        self._hint.setText(f"Taste: {hotkey}" if hotkey else "")

    def __init__(self, settings: QSettings, parent: QWidget | None = None):
        super().__init__(parent)
        self.setWindowTitle("SnagitTool")
        self._settings = settings
        self._loading = True

        self._mode_buttons: dict[str, QToolButton] = {}
        modes = QVBoxLayout()
        modes.addWidget(QLabel("<b>Aufnahmeart</b>"))
        for mode, label in MODES:
            button = QToolButton()
            button.setText(label)
            button.setCheckable(True)
            button.setAutoExclusive(True)
            button.setMinimumSize(110, 34)
            button.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
            button.toggled.connect(self._changed)
            modes.addWidget(button)
            self._mode_buttons[mode] = button
        modes.addStretch()

        self._preview = QCheckBox("Vorschau im Editor")
        self._clipboard = QCheckBox("In Zwischenablage kopieren")
        self._cursor = QCheckBox("Mauszeiger aufnehmen")
        self._delay = QCheckBox("Verzögerung")
        self._delay_seconds = QSpinBox()
        self._delay_seconds.setRange(MIN_DELAY, MAX_DELAY)
        self._delay_seconds.setSuffix(" s")
        delay_row = QHBoxLayout()
        delay_row.addWidget(self._delay)
        delay_row.addWidget(self._delay_seconds)
        delay_row.addStretch()

        options = QVBoxLayout()
        options.addWidget(QLabel("<b>Optionen</b>"))
        for box in (self._preview, self._clipboard, self._cursor):
            options.addWidget(box)
        options.addLayout(delay_row)
        options.addStretch()

        self._capture_button = QPushButton("Aufnahme")
        self._capture_button.setFixedSize(96, 96)
        self._capture_button.setStyleSheet(
            "QPushButton { background: #e53935; color: white; font-weight: bold;"
            " border: none; border-radius: 48px; }"
            "QPushButton:hover { background: #ef5350; }"
            "QPushButton:pressed { background: #c62828; }"
        )
        self._capture_button.setDefault(True)
        self._capture_button.clicked.connect(self.capture_requested)
        self._hint = QLabel()
        self._hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._hint.setStyleSheet("color: #666;")
        self.refresh_hint()
        action = QVBoxLayout()
        action.addStretch()
        action.addWidget(self._capture_button, alignment=Qt.AlignmentFlag.AlignCenter)
        action.addWidget(self._hint)
        action.addStretch()

        top = QHBoxLayout()
        top.addLayout(modes)
        top.addSpacing(12)
        top.addLayout(options)
        top.addSpacing(12)
        top.addLayout(action)

        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        line.setFrameShadow(QFrame.Shadow.Sunken)
        self._library_button = QPushButton("Bibliothek öffnen")
        self._library_button.clicked.connect(self.library_requested)
        self._settings_button = QPushButton("Einstellungen…")
        self._settings_button.clicked.connect(self.settings_requested)
        bottom = QHBoxLayout()
        bottom.addStretch()
        bottom.addWidget(self._settings_button)
        bottom.addWidget(self._library_button)

        layout = QVBoxLayout(self)
        layout.addLayout(top)
        layout.addWidget(line)
        layout.addLayout(bottom)

        for box in (self._preview, self._clipboard, self._cursor, self._delay):
            box.toggled.connect(self._changed)
        self._delay_seconds.valueChanged.connect(self._changed)
        self._delay.toggled.connect(self._delay_seconds.setEnabled)

        self.set_options(load_options(settings))
        self._loading = False
        self.setFixedSize(self.sizeHint())

    def options(self) -> CaptureOptions:
        mode = next(
            (m for m, button in self._mode_buttons.items() if button.isChecked()),
            CaptureOptions().mode,
        )
        return CaptureOptions(
            mode=mode,
            preview_in_editor=self._preview.isChecked(),
            copy_to_clipboard=self._clipboard.isChecked(),
            include_cursor=self._cursor.isChecked(),
            delay_enabled=self._delay.isChecked(),
            delay_seconds=self._delay_seconds.value(),
        )

    def set_options(self, options: CaptureOptions) -> None:
        was_loading = self._loading
        self._loading = True
        self._mode_buttons[options.mode].setChecked(True)
        self._preview.setChecked(options.preview_in_editor)
        self._clipboard.setChecked(options.copy_to_clipboard)
        self._cursor.setChecked(options.include_cursor)
        self._delay.setChecked(options.delay_enabled)
        self._delay_seconds.setValue(options.delay_seconds)
        self._delay_seconds.setEnabled(options.delay_enabled)
        self._loading = was_loading
        if not was_loading:
            self._changed()

    def _changed(self, *_args) -> None:
        if not self._loading:
            save_options(self._settings, self.options())


class CountdownWidget(QWidget):
    """Kleine Anzeige am oberen Bildschirmrand, die bis zur Aufnahme herunterzählt."""

    finished = Signal()

    def __init__(self, seconds: int, parent: QWidget | None = None):
        super().__init__(
            parent,
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowTransparentForInput,
        )
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating)
        self._remaining = max(1, seconds)
        self._label = QLabel()
        self._label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._label.setStyleSheet(
            "background: #212121; color: white; font-size: 20px; font-weight: bold;"
            " padding: 10px 24px; border-radius: 8px;"
        )
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self._label)
        self._timer = QTimer(self)
        self._timer.setInterval(1000)
        self._timer.timeout.connect(self._tick)
        self._update_text()

    @property
    def remaining(self) -> int:
        return self._remaining

    def text(self) -> str:
        return self._label.text()

    def cancel(self) -> None:
        """Bricht den Countdown ab, ohne das Signal `finished` zu senden."""
        self._timer.stop()
        self.hide()

    def start(self) -> None:
        self.adjustSize()
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            self.move(area.center().x() - self.width() // 2, area.top() + 24)
        self.show()
        self._timer.start()

    def _update_text(self) -> None:
        self._label.setText(f"Aufnahme in {self._remaining} s")

    def _tick(self) -> None:
        self._remaining -= 1
        if self._remaining <= 0:
            self._timer.stop()
            self.hide()
            self.finished.emit()
        else:
            self._update_text()
