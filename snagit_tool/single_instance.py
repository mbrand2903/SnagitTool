"""Nur eine Instanz: Ein zweiter Start meldet sich bei der laufenden und beendet sich.

Sonst würden zwei Programme dieselben Hotkeys belegen und jede Aufnahme doppelt auslösen.
"""

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

SERVER_NAME = "SnagitTool-single-instance"
MESSAGE = b"show"
CONNECT_TIMEOUT_MS = 300


class SingleInstance(QObject):
    """Lokaler Server, über den ein zweiter Start die erste Instanz anstoßen kann."""

    activated = Signal()  # ein zweiter Start wurde versucht: Fenster zeigen

    def __init__(self, name: str = SERVER_NAME, parent: QObject | None = None):
        super().__init__(parent)
        self._name = name
        self._server: QLocalServer | None = None

    def notify_running(self) -> bool:
        """True, wenn schon eine Instanz läuft (sie wird dann zum Zeigen aufgefordert)."""
        socket = QLocalSocket()
        socket.connectToServer(self._name)
        if not socket.waitForConnected(CONNECT_TIMEOUT_MS):
            return False
        socket.write(MESSAGE)
        socket.flush()
        socket.waitForBytesWritten(CONNECT_TIMEOUT_MS)
        socket.disconnectFromServer()
        return True

    def listen(self) -> bool:
        """Wartet auf weitere Starts. Entfernt dabei einen verwaisten Server."""
        QLocalServer.removeServer(self._name)
        server = QLocalServer(self)
        if not server.listen(self._name):
            return False
        server.newConnection.connect(self._on_connection)
        self._server = server
        return True

    def _on_connection(self) -> None:
        assert self._server is not None
        while self._server.hasPendingConnections():
            socket = self._server.nextPendingConnection()
            socket.waitForReadyRead(CONNECT_TIMEOUT_MS)
            socket.readAll()
            socket.disconnectFromServer()
            socket.deleteLater()
            self.activated.emit()
