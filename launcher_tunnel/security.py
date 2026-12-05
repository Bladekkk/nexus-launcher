"""Шифрование и HMAC для приглашений."""
from __future__ import annotations

import hashlib
import hmac
import secrets

from cryptography.hazmat.primitives.ciphers.aead import AESGCM

NONCE_SIZE = 12
KEY_SIZE = 16  # AES-128
# ponytail: общий ключ встраивается в приглашение как есть; пользователь передаёт его
# через доверительный канал (соцсеть/личный чат), длина 16 hex chars = 64 bit
_KEY = None


def generate_key() -> str:
    return secrets.token_hex(KEY_SIZE)


def set_key(key_hex: str) -> None:
    if len(key_hex) != KEY_SIZE * 2:
        raise ValueError("ключ должен быть 32 hex-символа (128 бит)")
    global _KEY
    _KEY = bytes.fromhex(key_hex)


def _key() -> bytes:
    if _KEY is None:
        raise RuntimeError("ключ шифрования не установлен; вызови set_key()")
    return _KEY


def encrypt(plaintext: bytes) -> bytes:
    nonce = secrets.token_bytes(NONCE_SIZE)
    ct = AESGCM(_key()).encrypt(nonce, plaintext, None)
    return nonce + ct


def decrypt(data: bytes) -> bytes:
    nonce, ct = data[:NONCE_SIZE], data[NONCE_SIZE:]
    return AESGCM(_key()).decrypt(nonce, ct, None)


def sign(payload: bytes) -> bytes:
    # ponytail: HMAC-SHA256 достаточно для проверки подлинности вручную обмениваемого приглашения
    return hmac.new(_key(), payload, hashlib.sha256).digest()


def verify(payload: bytes, sig: bytes) -> bool:
    expected = sign(payload)
    return secrets.compare_digest(expected, sig)


def fingerprint() -> str:
    """Короткий идентификатор ключа для проверки «в том ли ключе шифровали»."""
    return hashlib.sha256(_key()).hexdigest()[:16]
