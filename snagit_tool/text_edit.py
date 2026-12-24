"""Eingabefeld, das direkt im Bild an der Stelle des Textes erscheint."""

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QFont, QKeyEvent
from PySide6.QtWidgets import QFrame, QPlainTextEdit, QWidget

PADDING = 2  # Innenabstand des Textdokuments
BORDER = 1
OFFSET = PADDING + BORDER  # so weit liegt der Text im Feld vom Feldrand entfernt
MIN_WIDTH = 120  # Mindestbreite eines neuen Textfelds (Bildschirmpixel)


class InlineTextEdit(QPlainTextEdit):
    """Mehrzeiliges Textfeld mit Rahmen aus gestrichelter Linie.

    Enter macht eine neue Zeile. Strg+Enter oder ein Klick daneben übernimmt den Text,
    Esc verwirft die Änderung. Es meldet genau einmal `committed` oder `cancelled`.
    """

    committed = Signal(str)
    cancelled = Signal()

    def __init__(
        self,
        parent: QWidget,
        text: str,
        font: QFont,
        foreground: QColor,
        background: QColor,
        zoom: float = 1.0,
        wrap: bool = False,
        center: bool = False,
    ):
        super().__init__(parent)
        self._done = False
        self._autosize = not wrap
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setLineWrapMode(
            QPlainTextEdit.LineWrapMode.WidgetWidth if wrap else QPlainTextEdit.LineWrapMode.NoWrap
        )
        scaled = QFont(font)
        scaled.setPointSizeF(font.pointSizeF() * zoom)
        self.setFont(scaled)
        self.document().setDocumentMargin(PADDING)
        if center:
            option = self.document().defaultTextOption()
            option.setAlignment(Qt.AlignmentFlag.AlignHCenter)
            self.document().setDefaultTextOption(option)
        self.setStyleSheet(
            "QPlainTextEdit {"
            f" background: {background.name()}; color: {foreground.name()};"
            f" border: {BORDER}px dashed #1e88e5; }}"
        )
        self.setPlainText(text)
        cursor = self.textCursor()
        cursor.movePosition(cursor.MoveOperation.End)
        self.setTextCursor(cursor)
        if self._autosize:
            self.textChanged.connect(self.fit)

    def fit(self) -> None:
        """Passt die Größe dem Text an, damit nichts verdeckt oder abgeschnitten wird."""
        metrics = self.fontMetrics()
        lines = self.toPlainText().split("\n")
        width = max(metrics.horizontalAdvance(line) for line in lines)
        height = metrics.lineSpacing() * len(lines)
        self.resize(self.size_for(width, height))

    @staticmethod
    def size_for(text_width: int, text_height: int) -> QSize:
        """Feldgröße für einen Text dieser Größe, mit etwas Platz zum Weitertippen."""
        return QSize(
            max(MIN_WIDTH, text_width + 2 * OFFSET + 24),
            text_height + 2 * OFFSET + 2,
        )

    def finish(self, cancel: bool = False) -> None:
        if self._done:
            return
        self._done = True
        if cancel:
            self.cancelled.emit()
        else:
            self.committed.emit(self.toPlainText())

    def keyPressEvent(self, event: QKeyEvent) -> None:
        key = event.key()
        if key == Qt.Key.Key_Escape:
            self.finish(cancel=True)
            return
        if key in (Qt.Key.Key_Return, Qt.Key.Key_Enter) and (
            event.modifiers() & Qt.KeyboardModifier.ControlModifier
        ):
            self.finish()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event) -> None:
        super().focusOutEvent(event)
        self.finish()
