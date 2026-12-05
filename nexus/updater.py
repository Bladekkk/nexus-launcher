"""Проверка обновлений: сравнивает APP_VERSION с последним тегом релиза на GitHub.

Автообновления нет намеренно — только ссылка на страницу релиза.
"""
from __future__ import annotations

import json
import urllib.request

REPO = "Bladekkk/nexus-launcher"
APP_VERSION = ("v0.1.4")
_API = f"https://api.github.com/repos/{REPO}/releases/latest"


def _nums(tag: str) -> tuple[int, ...]:
    # ponytail: только цифры через точку; суффиксы вроде -beta отбрасываются
    out = []
    for part in tag.lstrip("vV").split("-")[0].split("."):
        out.append(int(part) if part.isdigit() else 0)
    return tuple(out)


def is_newer(latest: str, current: str = APP_VERSION) -> bool:
    return _nums(latest) > _nums(current)


def latest_release(timeout: float = 6.0) -> dict | None:
    """{tag, url} последнего релиза или None, если сети нет / репозиторий недоступен."""
    req = urllib.request.Request(_API, headers={
        "User-Agent": "NexusLauncher", "Accept": "application/vnd.github+json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
    except Exception:
        return None
    tag = data.get("tag_name")
    if not tag:
        return None
    return {"tag": tag, "url": data.get("html_url") or f"https://github.com/{REPO}/releases"}
