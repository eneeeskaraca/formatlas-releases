"""Forward Windows launches to a single UI in the current user session."""

import hashlib
import json
import os
from pathlib import Path
from time import monotonic, sleep

from PySide6.QtCore import QLockFile, QStandardPaths, QTimer, Signal
from PySide6.QtNetwork import QLocalServer, QLocalSocket

from .i18n import tr


class LaunchServer(QLocalServer):
    requested = Signal(list)

    def __init__(self, directory=None):
        super().__init__()
        if directory is None:
            directory = Path(QStandardPaths.writableLocation(QStandardPaths.StandardLocation.AppLocalDataLocation))
        directory.mkdir(parents=True, exist_ok=True)
        session = os.environ.get("SESSIONNAME", "Console")
        key = hashlib.sha256(f"{directory}:{session}".casefold().encode()).hexdigest()[:32]
        self.name = "Formatlas-" + key
        self.lock = QLockFile(str(directory / (self.name + ".lock")))
        self.lock.setStaleLockTime(0)
        self.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.newConnection.connect(self._accept)

    def start_or_forward(self, arguments):
        # Windows allows multiple listeners on the same pipe. Elect one before listening.
        deadline = monotonic() + 4
        while True:
            if self.lock.tryLock(0):
                if self.listen(self.name):
                    return True
                self.lock.unlock()
                raise OSError(self.errorString())
            client = QLocalSocket()
            client.connectToServer(self.name)
            if client.waitForConnected(200):
                client.write(json.dumps(arguments).encode("ascii") + b"\n")
                client.flush()
                if client.bytesToWrite() and not client.waitForBytesWritten(2000):
                    raise OSError(client.errorString())
                client.disconnectFromServer()
                return False
            if monotonic() >= deadline:
                raise OSError(tr("Açık Formatlas penceresine ulaşılamadı."))
            sleep(0.05)

    def _accept(self):
        while self.hasPendingConnections():
            peer = self.nextPendingConnection()
            peer.setReadBufferSize(512 * 1024)
            peer.readyRead.connect(self._read)
            peer.disconnected.connect(peer.deleteLater)
            QTimer.singleShot(5000, peer, peer.abort)
            if peer.canReadLine():
                self._receive(peer)

    def _read(self):
        self._receive(self.sender())

    def _receive(self, peer):
        if not peer.canReadLine():
            return
        data = bytes(peer.readLine())
        peer.abort()
        try:
            arguments = json.loads(data)
        except (ValueError, RecursionError):
            return
        if isinstance(arguments, list) and all(isinstance(arg, str) for arg in arguments):
            self.requested.emit(arguments)
