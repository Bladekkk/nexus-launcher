"""TCP-прокси: локальный порт ↔ DataChannel."""
from __future__ import annotations

import logging
import socket
import threading
from typing import Callable

from .config import DC_CHUNK, TCP_HOST, TCP_SERVER, TCP_GUEST_LISTEN

logger = logging.getLogger(__name__)


class BridgeError(Exception):
    pass


class TcpBridge:
    """Соединяет TCP-сокет с WebRTC DataChannel в обе стороны.

    Хост: TCP → локальный Minecraft-сервер (25565).
    Гость: Minecraft-клиент → TCP (25566).
    """

    def __init__(self, peer, on_client_connected: Callable[[], None] | None = None):
        self._peer = peer
        self._on_client = on_client_connected
        self._listener: socket.socket | None = None
        self._active: socket.socket | None = None
        self._lock = threading.Lock()
        self._running = False
        self.listen_port = TCP_GUEST_LISTEN

    # --- гость -------------------------------------------------------------

    def start_guest(self, listen_host: str = TCP_HOST, listen_port: int = TCP_GUEST_LISTEN):
        if self._running:
            raise BridgeError("мост уже запущен")
        self.listen_port = listen_port
        self._listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        self._listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._listener.bind((listen_host, listen_port))
        self._listener.listen(1)
        self._listener.settimeout(1)
        self._running = True
        threading.Thread(target=self._accept_loop, daemon=True).start()
        logger.debug("TCP-мост слушает %s:%d", listen_host, listen_port)

    def _accept_loop(self):
        while self._running:
            try:
                client, addr = self._listener.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            logger.debug("клиент подключился %s", addr)
            with self._lock:
                old = self._active
                self._active = client
            if old is not None:
                self._shutdown(old)
            if self._on_client:
                self._on_client()
            threading.Thread(target=self._pump, args=(client,), daemon=True).start()

    # --- хост --------------------------------------------------------------

    def start_host(self, server_host: str = TCP_HOST, server_port: int = TCP_SERVER):
        if self._running:
            raise BridgeError("мост уже запущен")
        self._running = True
        threading.Thread(target=self._host_loop, args=(server_host, server_port), daemon=True).start()

    def _host_loop(self, host, port):
        deadline = __import__("time").time() + 30
        conn = None
        while self._running and __import__("time").time() < deadline:
            try:
                conn = socket.create_connection((host, port), timeout=2)
                break
            except OSError:
                __import__("time").sleep(0.5)
        if conn is None:
            logger.warning("не удалось подключиться к Minecraft-серверу %s:%d", host, port)
            return
        with self._lock:
            self._active = conn
        logger.debug("подключено к локальному серверу %s:%d", host, port)
        self._pump(conn)

    # --- общее -------------------------------------------------------------

    def _pump(self, sock: socket.socket) -> None:
        """TCP → DataChannel."""
        try:
            while self._running:
                data = sock.recv(DC_CHUNK)
                if not data:
                    break
                if not self._peer.connected:
                    break
                self._peer.send(data)
        except Exception as exc:  # ponytail: peer.send бросает PeerError
            logger.debug("мост остановлен: %s", exc)
        finally:
            with self._lock:
                if self._active is sock:
                    self._active = None
            self._shutdown(sock)

    def push_from_channel(self, data: bytes) -> None:
        """DataChannel → TCP."""
        with self._lock:
            sock = self._active
        if sock is None:
            return
        try:
            sock.sendall(data)
        except OSError:
            pass

    @staticmethod
    def _shutdown(sock: socket.socket) -> None:
        try:
            sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass
        try:
            sock.close()
        except OSError:
            pass

    def stop(self) -> None:
        self._running = False
        with self._lock:
            sock, self._active = self._active, None
            listener, self._listener = self._listener, None
        if sock is not None:
            self._shutdown(sock)
        if listener is not None:
            self._shutdown(listener)
