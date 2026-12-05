"""Сбор и обмен сигнальной информации без внешнего сервера.

Пользователь копирует приглашение/ответ текстом и отправляет через любой канал.
"""
from __future__ import annotations

import base64
import json
import time
import zlib

from . import security
from .config import OFFER_EXPIRE

# ICE-кандидаты уже лежат в SDP (строки a=candidate), поэтому отдельно их не храним.
# zlib сжимает JSON+SDP в ~10 раз, так что фильтровать ради размера не нужно.
# Но IPv6-кандидаты (ULA-адреса типа fde9:...) Windows выдаёт каждому хосту случайный
# префикс, и такие адреса между двумя машинами НЕ РАЗРОУТЫВАЮТСЯ НИ В КОЕМ СЛУЧАЕ —
# даже в одной локальной сети. Приоритет у всех host-кандидатов одинаковый, и ICE
# перебирает мёртвые IPv6-первые, съедая весь CONNECT_TIMEOUT.
# Поэтому оставляем IPv4 host + srflx + relay, отбрасываем только IPv6.


def _compact(sdp: str) -> str:
    nl = "\r\n" if "\r\n" in sdp else "\n"
    lines = sdp.split(nl)

    def keep(line: str) -> bool:
        # оставим всё, кроме IPv6-кандидатов
        if not line.startswith("a=candidate:"):
            return True
        parts = line.split()
        # parts[4] — это IP; если IPv6 (там ':'), выкидываем
        return len(parts) < 5 or ":" not in parts[4]

    return nl.join(l for l in lines if keep(l))


def _pack(data: dict) -> str:
    data = dict(data, sdp=_compact(data["sdp"]))
    payload = json.dumps(data, separators=(",", ":")).encode("utf-8")
    encrypted = security.encrypt(zlib.compress(payload, 9))  # nonce + ciphertext
    sig = security.sign(encrypted)                          # HMAC над шифрованным blob
    return base64.b64encode(encrypted + sig).decode("ascii")


def _unpack(token: str, role: str) -> dict:
    blob = base64.b64decode(token.strip())
    encrypted, sig = blob[:-32], blob[-32:]
    if not security.verify(encrypted, sig):
        raise ValueError("подпись не совпадает — ключ или данные изменены")
    data = json.loads(zlib.decompress(security.decrypt(encrypted)))
    if data.get("v") != 1 or data.get("role") != role:
        raise ValueError("неверная версия или роль")
    if data.get("fp") != security.fingerprint():
        raise ValueError("отпечаток ключа не совпадает — используйте другой ключ")
    return data


def pack_invite(label: str, sdp: str) -> str:
    """Собрать приглашение хоста: сжать, зашифровать, подписать, base64."""
    if security._key() is None:
        raise RuntimeError("не установлен ключ шифрования")
    return _pack({
        "v": 1,
        "role": "host",
        "label": label,
        "exp": int(time.time()) + OFFER_EXPIRE,
        "fp": security.fingerprint(),
        "sdp": sdp,
    })


def unpack_invite(token: str) -> dict:
    data = _unpack(token, "host")
    if data.get("exp", 0) < int(time.time()):
        raise ValueError("приглашение истекло — запросите новое")
    return data


def pack_response(label: str, sdp: str) -> str:
    """Собрать ответ гостя."""
    if security._key() is None:
        raise RuntimeError("не установлен ключ шифрования")
    return _pack({
        "v": 1,
        "role": "guest",
        "label": label,
        "fp": security.fingerprint(),
        "sdp": sdp,
    })


def unpack_response(token: str) -> dict:
    return _unpack(token, "guest")
