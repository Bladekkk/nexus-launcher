"""Снимает скриншоты вкладок с живым сервером (PrintWindow — работает без видимого десктопа)."""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import time
from collections import deque
from pathlib import Path

from PIL import Image

from nexus import paths, servers

OUT = Path("docs/screenshots")
OUT.mkdir(parents=True, exist_ok=True)

DEMO_CFG = {
    "nickname": "Steve",
    "profiles": [{"id": "p1", "name": "Vanilla 1.21.4", "core": "vanilla", "version": "1.21.4"},
                 {"id": "p2", "name": "Fabric + моды", "core": "fabric", "version": "1.21.4"},
                 {"id": "p3", "name": "Forge 1.20.1", "core": "forge", "version": "1.20.1"}],
    "servers": [{"id": "shot_srv", "name": "Дружеский сервер", "core": "vanilla",
                 "version": "1.21.4", "min_ram": 1024, "max_ram": 1024, "port": 25577}],
    "selected_profile": "p1",
    "min_ram_mb": 2048,
    "max_ram_mb": 6144,
    "theme": "Mono",
    "on_launch": "hide",
}

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
PW_RENDERFULLCONTENT = 0x2


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG),
                ("biYPelsPerMeter", wt.LONG), ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


def grab(hwnd: int, name: str) -> None:
    rect = wt.RECT()
    user32.GetClientRect(hwnd, ctypes.byref(rect))
    w, h = rect.right, rect.bottom
    hdc = user32.GetDC(hwnd)
    mem = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, w, h)
    gdi32.SelectObject(mem, bmp)
    user32.PrintWindow(hwnd, mem, PW_RENDERFULLCONTENT)

    bi = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = ctypes.create_string_buffer(w * h * 4)
    gdi32.GetDIBits(mem, bmp, 0, h, buf, ctypes.byref(bi), 0)
    img = Image.frombuffer("RGBA", (w, h), buf, "raw", "BGRA", 0, 1).convert("RGB")
    img.save(OUT / f"{name}.png")
    print("saved", OUT / f"{name}.png", img.size)

    gdi32.DeleteObject(bmp)
    gdi32.DeleteDC(mem)
    user32.ReleaseDC(hwnd, hdc)


def main() -> None:
    real_load = paths.load_config
    paths.load_config = lambda: dict(DEMO_CFG)
    import nexus.ui as ui

    ui.App._load_versions = lambda self: None  # без mainloop поток с after падает

    srv = DEMO_CFG["servers"][0]
    lines: list[str] = []
    servers.start(srv, lines.append)
    deadline = time.time() + 180
    while time.time() < deadline and not any("Done (" in l for l in lines):
        time.sleep(0.5)
    if not any("Done (" in l for l in lines):
        raise SystemExit("сервер не стартовал:\n" + "\n".join(lines[-20:]))

    app = ui.App()
    hwnd = int(app.winfo_id())

    def shots(page: str, name: str, wait: float = 0.8) -> None:
        app.show(page)
        app.update()
        end = time.time() + wait
        while time.time() < end:
            app.update()
            time.sleep(0.05)
        grab(hwnd, name)

    try:
        shots("home", "01-home")
        shots("profiles", "02-profiles")
        shots("servers", "03-servers")
        app.console_buffers[srv["id"]] = deque(lines[-60:], maxlen=2000)
        app._open_server(srv)
        servers.command(srv, "list")
        end = time.time() + 4.5  # два тика монитора + ответ на list
        while time.time() < end:
            app.update()
            time.sleep(0.05)
        grab(hwnd, "04-server-panel")
        shots("settings", "05-settings")
        shots("logs", "06-logs")
    finally:
        paths.load_config = real_load
        servers.command(srv, "stop")
        t = time.time()
        while time.time() - t < 40 and servers.is_running(srv):
            time.sleep(0.5)
        servers.remove(srv)
        app.destroy()


if __name__ == "__main__":
    main()