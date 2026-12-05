"""Менеджер туннелей: хостовой и гостевой сценарии."""
from __future__ import annotations

import logging
import threading

from .config import TCP_GUEST_LISTEN, TCP_SERVER
from .peer import Peer
from .signaling import pack_invite, unpack_invite, pack_response, unpack_response
from .tcp_bridge import TcpBridge

logger = logging.getLogger(__name__)


class TunnelError(Exception):
    pass


class TunnelHost:
    def __init__(self, server_port: int = TCP_SERVER) -> None:
        self._peer = Peer()
        self._bridge = TcpBridge(self._peer)
        self._server_port = server_port
        self._invite_token: str | None = None
        self._running = False
        self._thread: threading.Thread | None = None

    @property
    def invite(self) -> str | None:
        return self._invite_token

    def start(self, label: str = "server") -> str:
        """Запустить локальный сервер (должен быть уже запущен на порту TCP_SERVER),
        собрать оффер, вернуть приглашение."""
        if self._running:
            raise TunnelError("туннель уже запущен")

        def on_open():
            logger.debug("host: канал открыт")
            self._bridge.start_host(server_port=self._server_port)

        self._peer._open_cb = on_open
        self._peer._msg_cb = self._bridge.push_from_channel
        sdp = self._peer.create_offer()
        self._invite_token = pack_invite(label, sdp)
        self._running = True
        logger.info("host: приглашение создано")
        return self._invite_token

    def connect(self, response_token: str) -> None:
        """Установить соединение с гостем по его ответу."""
        if not self._running:
            raise TunnelError("сначала вызови start()")
        data = unpack_response(response_token)
        self._peer.handle_response(data["sdp"])
        logger.info("host: туннель установлен с %s", data.get("label", "guest"))

    def stop(self) -> None:
        self._running = False
        self._bridge.stop()
        self._peer.close()
        self._invite_token = None
        logger.info("host: туннель остановлен")


class TunnelGuest:
    def __init__(self, listen_port: int = TCP_GUEST_LISTEN) -> None:
        self._peer = Peer()
        self._bridge = TcpBridge(self._peer)
        self._listen_port = listen_port
        self._running = False
        self._label: str | None = None

    @property
    def local_port(self) -> int:
        return self._listen_port

    def connect(self, invite_token: str, label: str = "guest") -> str:
        """Обработать приглашение, вернуть ответный токен."""
        if self._running:
            raise TunnelError("туннель уже запущен")
        data = unpack_invite(invite_token)
        self._label = data.get("label", label)

        def on_open():
            logger.debug("guest: канал открыт, слушаем %d", self._listen_port)
            self._bridge.start_guest(listen_port=self._listen_port)

        self._peer._open_cb = on_open
        self._peer._msg_cb = self._bridge.push_from_channel
        answer_sdp = self._peer.handle_invite(data["sdp"])
        self._running = True
        token = pack_response(self._label, answer_sdp)
        logger.info("guest: ответ создан")
        return token

    def stop(self) -> None:
        self._running = False
        self._bridge.stop()
        self._peer.close()
        logger.info("guest: туннель остановлен")
