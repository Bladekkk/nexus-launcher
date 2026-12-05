"""Сбор и обмен сигнальной информацией без внешнего сервера.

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
# zlib сжимает JSON+SDP в ~5 раз, иначе base64-приглашение выходит на несколько КБ.


def _compact(sdp: str) -> str:
    # ponytail: оставляем IPv4 srflx + тот host-кандидат, через который STUN вышел
    # в интернет (raddr). Виртуальные адаптеры (Docker/VirtualBox) только раздувают
    # приглашение. Для IPv6-only сетей вернуть фильтр.
    nl = "\r\n" if "\r\n" in sdp else "\n"
    lines = sdp.split(nl)
    cands = [l for l in lines if l.startswith("a=candidate:")]

    def ip_of(line: str) -> str:
        parts = line.split()
        return parts[4] if len(parts) >= 5 else ""

    def typ_of(line: str) -> str:
        parts = line.split()
        return parts[parts.index("typ") + 1] if "typ" in parts and parts.index("typ") + 1 < len(parts) else ""

    srflx_raddr = None
    for line in cands:
        if typ_of(line) == "srflx":
            parts = line.split()
            if "raddr" in parts:
                srflx_raddr = parts[parts.index("raddr") + 1]
            break

    def keep(line: str) -> bool:
        if not line.startswith("a=candidate:"):
            return True
        ip, typ = ip_of(line), typ_of(line)
        if ":" in ip:  # IPv6
            return False
        if srflx_raddr and typ == "host" and ip != srflx_raddr:
            return False
        return True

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
