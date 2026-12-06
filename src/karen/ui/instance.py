"""Single running KAREN per Windows user, plus the remote "turn off" command.

The first KAREN listens on a local (per-user) named pipe. Launching KAREN again
just brings the running window to the front; ``--quit`` tells it to turn off
completely. Only plain words from a fixed list are accepted.
"""

from __future__ import annotations

import getpass

from PySide6.QtCore import QObject, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

COMMANDS = ("show", "quit")


def server_name() -> str:
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = "user"
    return "KAREN-assistant-" + "".join(c for c in user if c.isalnum())[:40]


def send_command(command: str, *, name: str | None = None, timeout_ms: int = 1500) -> bool:
    """Send ``command`` to a running KAREN. Returns True if one was running."""
    if command not in COMMANDS:
        raise ValueError(f"Unknown command {command!r}")
    sock = QLocalSocket()
    sock.connectToServer(name or server_name())
    if not sock.waitForConnected(timeout_ms):
        return False
    sock.write(command.encode("ascii") + b"\n")
    sock.flush()
    sock.waitForBytesWritten(timeout_ms)
    sock.waitForReadyRead(timeout_ms)  # wait for the running KAREN's "ok" before hanging up
    sock.disconnectFromServer()
    return True


class InstanceServer(QObject):
    command = Signal(str)

    def __init__(self, name: str | None = None, parent=None) -> None:
        super().__init__(parent)
        self.name = name or server_name()
        self._server = QLocalServer(self)
        self._server.setSocketOptions(QLocalServer.UserAccessOption)  # only this Windows user
        self._server.newConnection.connect(self._accept)

    def listen(self) -> bool:
        if self._server.listen(self.name):
            return True
        QLocalServer.removeServer(self.name)  # stale pipe from a crashed instance
        return self._server.listen(self.name)

    def _accept(self) -> None:
        sock = self._server.nextPendingConnection()
        if sock is None:
            return

        def read():
            data = bytes(sock.readAll()).decode("ascii", "ignore").strip().lower()
            words = [w for w in data.split()[:4] if w in COMMANDS]
            if words:
                sock.write(b"ok\n")   # acknowledge so the sender can disconnect safely
                sock.flush()
            for word in words:
                self.command.emit(word)
        sock.readyRead.connect(read)
        sock.disconnected.connect(sock.deleteLater)
        if sock.bytesAvailable():   # data that arrived before readyRead was connected
            read()

    def close(self) -> None:
        self._server.close()
