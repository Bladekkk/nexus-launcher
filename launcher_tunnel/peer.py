"""Управление WebRTC-соединением и DataChannel в фоновом asyncio-потоке."""
from __future__ import annotations

import asyncio
import logging
import threading
from typing import Callable

from aiortc import (
    RTCConfiguration,
    RTCIceServer,
    RTCPeerConnection,
    RTCSessionDescription,
)

from .config import CONNECT_TIMEOUT, DC_LABEL, DC_CHUNK, STUN_SERVERS

logger = logging.getLogger(__name__)


def _new_pc() -> RTCPeerConnection:
    """RTCPeerConnection со STUN: собирает srflx-кандидаты (публичный адрес),
    без них соединение возможно только внутри локальной сети."""
    servers = [RTCIceServer(urls=s["urls"]) for s in STUN_SERVERS]
    return RTCPeerConnection(RTCConfiguration(iceServers=servers))


class PeerError(Exception):
    pass


class Peer:
    def __init__(
        self,
        on_open: Callable[[], None] | None = None,
        on_message: Callable[[bytes], None] | None = None,
        on_close: Callable[[], None] | None = None,
    ) -> None:
        self._loop = asyncio.new_event_loop()
        self._thread = threading.Thread(target=self._loop.run_forever, daemon=True)
        self._thread.start()
        self._pc: RTCPeerConnection | None = None
        self._dc: object | None = None
        self._connected = False
        self._closing = False
        self._open_cb = on_open
        self._msg_cb = on_message
        self._close_cb = on_close
        # событие, на которое ждёт host при handle_response
        self._connected_evt = threading.Event()

    def _submit(self, coro, timeout=None):
        fut = asyncio.run_coroutine_threadsafe(coro, self._loop)
        return fut.result(timeout=timeout)

    @property
    def connected(self) -> bool:
        return self._connected

    @property
    def channel(self):
        return self._dc

    def _setup_dc(self, ch) -> None:
        self._dc = ch
        ch.binaryType = "arraybuffer"

        @ch.on("open")
        def _open():
            logger.debug("DataChannel открыт")
            self._connected = True
            self._connected_evt.set()
            if self._open_cb:
                self._open_cb()

        @ch.on("message")
        def _msg(data):
            if self._msg_cb:
                self._msg_cb(data)

        @ch.on("close")
        def _close():
            logger.debug("DataChannel закрыт")
            self._connected = False
            if self._close_cb:
                self._close_cb()

        # у отвечающей стороны канал может быть уже открыт до регистрации on("open")
        if ch.readyState == "open":
            _open()

    async def _async_create_offer(self) -> str:
        self._pc = _new_pc()
        ch = self._pc.createDataChannel(
            DC_LABEL, ordered=True
        )
        self._setup_dc(ch)
        offer = await self._pc.createOffer()
        await self._pc.setLocalDescription(offer)
        # дождаться сбора ICE (включая host-кандидаты)
        deadline = asyncio.get_event_loop().time() + CONNECT_TIMEOUT
        while self._pc.iceGatheringState != "complete":
            if self._pc.iceGatheringState == "failed":
                raise PeerError("не удалось собрать ICE-кандидаты")
            if asyncio.get_event_loop().time() > deadline:
                raise PeerError("таймаут сбора ICE кандидатов")
            await asyncio.sleep(0.05)
        return self._pc.localDescription.sdp

    async def _async_handle_answer(self, offer_sdp: str) -> None:
        self._pc = _new_pc()

        @self._pc.on("datachannel")
        def _on_dc(ch):
            self._setup_dc(ch)

        await self._pc.setRemoteDescription(
            RTCSessionDescription(sdp=offer_sdp, type="offer")
        )
        answer = await self._pc.createAnswer()
        await self._pc.setLocalDescription(answer)
        deadline = asyncio.get_event_loop().time() + CONNECT_TIMEOUT
        while self._pc.iceGatheringState != "complete":
            if self._pc.iceGatheringState == "failed":
                raise PeerError("не удалось собрать ICE-кандидаты ответа")
            if asyncio.get_event_loop().time() > deadline:
                raise PeerError("таймаут ICE ответа")
            await asyncio.sleep(0.05)

    async def _async_set_remote(self, answer_sdp: str) -> None:
        if self._pc is None:
            raise PeerError("peer не инициализирован — вызови create_offer сначала")
        await self._pc.setRemoteDescription(
            RTCSessionDescription(sdp=answer_sdp, type="answer")
        )

    def create_offer(self) -> str:
        """Создать оффер и вернуть полный SDP со всеми кандидатами."""
        return self._submit(self._async_create_offer(), timeout=CONNECT_TIMEOUT)

    def handle_invite(self, offer_sdp: str) -> str:
        """Гость: обработать приглашение, вернуть ответный SDP."""
        self._submit(self._async_handle_answer(offer_sdp), timeout=CONNECT_TIMEOUT)
        assert self._pc is not None
        return self._pc.localDescription.sdp

    def handle_response(self, answer_sdp: str) -> None:
        """Хост: установить ответ гостя, дождаться открытия канала."""
        self._submit(self._async_set_remote(answer_sdp), timeout=CONNECT_TIMEOUT)
        # ждать пока DataChannel откроется (макс 15с — ICE + DTLS)
        if not self._connected_evt.wait(timeout=CONNECT_TIMEOUT):
            raise PeerError("DataChannel не открылся — проверьте сеть и тип NAT")

    async def _async_send(self, data: bytes) -> None:
        ch = self._dc
        if ch is None:
            raise PeerError("канал не открыт")
        # ponytail: простой backpressure — ждём если буфер переполнен
        offset = 0
        while offset < len(data):
            while ch.bufferedAmount > DC_CHUNK * 4:
                await asyncio.sleep(0.01)
            end = min(offset + DC_CHUNK, len(data))
            ch.send(data[offset:end])
            offset = end

    def send(self, data: bytes) -> None:
        """Отправить данные из любого потока (aiortc требует свой event loop)."""
        if self._dc is None or not self._connected:
            raise PeerError("канал не открыт")
        self._submit(self._async_send(data), timeout=CONNECT_TIMEOUT)

    def close(self) -> None:
        self._closing = True
        if self._loop.is_running():
            try:
                asyncio.run_coroutine_threadsafe(self._async_close(), self._loop).result(timeout=10)
            except Exception:
                pass
        try:
            self._loop.call_soon_threadsafe(self._loop.stop)
            self._thread.join(timeout=5)
        except Exception:
            pass

    async def _async_close(self):
        try:
            if self._dc:
                self._dc.close()
        except Exception:
            pass
        try:
            if self._pc:
                await self._pc.close()
        except Exception:
            pass
        self._pc = None
        self._dc = None
        self._connected = False
