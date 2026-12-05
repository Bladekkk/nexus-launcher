"""Настройки туннеля: STUN, таймауты, ограничения."""
from __future__ import annotations

STUN_SERVERS = [
    {"urls": "stun:stun.l.google.com:19302"},
    {"urls": "stun:stun1.l.google.com:19302"},
    {"urls": "stun:stun.cloudflare.com:3478"},
    {"urls": "stun:global.stun.twilio.com:3478"},
]

# ponytail: без TURN; если NAT не проходит — пользователь увидит ошибку сразу
CONNECT_TIMEOUT = 30  # секунд на ICE handshake
OFFER_EXPIRE = 600    # приглашение живет 10 минут
DC_LABEL = "mc-tunnel"
DC_MAX_BUFFERED = 4 * 1024 * 1024  # 4 MB — защита от OOM
DC_CHUNK = 64 * 1024  # 64 KB фрагмент

TCP_HOST = "127.0.0.1"
TCP_GUEST_LISTEN = 25566
TCP_SERVER = 25565
