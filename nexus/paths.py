from __future__ import annotations

import json
import os
import sys
from pathlib import Path


def app_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
    return base / "NexusLauncher"


ROOT = app_dir()
GAME = ROOT / "game"
JAVA = ROOT / "java"
SERVERS = ROOT / "servers"
LOGS = ROOT / "logs"
CONFIG = ROOT / "config.json"

for _p in (ROOT, GAME, JAVA, SERVERS, LOGS):
    _p.mkdir(parents=True, exist_ok=True)


DEFAULTS = {
    "nickname": "Steve",
    "profiles": [],
    "servers": [],
    "tunnels": [],
    "selected_profile": None,
    "min_ram_mb": 1024,
    "max_ram_mb": 4096,
    "theme": "Horizon",
    "on_launch": "hide",  # none | hide | close
}


def load_config() -> dict:
    try:
        data = json.loads(CONFIG.read_text(encoding="utf-8"))
        return {**DEFAULTS, **data}
    except (OSError, ValueError):
        return dict(DEFAULTS)


def save_config(cfg: dict) -> None:
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=1), encoding="utf-8")
    tmp.replace(CONFIG)