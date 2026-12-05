from __future__ import annotations

import json
import shutil
import sys
import threading
import time
from collections import deque
from pathlib import Path
from tkinter import Canvas, filedialog, messagebox
from uuid import uuid4

import customtkinter as ctk

from . import core, monitor, paths, servers, theme, updater
from .picker import VersionPicker

try:
    import launcher_tunnel as tunnel_manager
except ImportError:  # aiortc may be unavailable on some installs
    tunnel_manager = None  # type: ignore[assignment]

FALLBACK_VERSIONS = ["26.3", "1.21.4", "1.21.1", "1.20.6", "1.20.1", "1.19.4", "1.18.2", "1.16.5", "1.12.2", "1.8.9"]
CORE_LABELS = {"vanilla": "Vanilla", "forge": "Forge", "neoforge": "NeoForge",
               "fabric": "Fabric", "quilt": "Quilt", "paper": "Paper"}
BEHAVIOURS = {"Ничего не делать": "none", "Скрыть окно": "hide", "Закрыть лаунчер": "close"}
BEHAVIOURS_REV = {v: k for k, v in BEHAVIOURS.items()}
DIFFICULTIES = ["peaceful", "easy", "normal", "hard"]
GAMEMODES = ["survival", "creative", "adventure", "spectator"]


def _server_extra(srv: dict) -> list:
    q = servers.query(srv)
    online = f"{q['online']} / {q['max']}" if q else "—"
    t = servers.tps(srv)
    return [("Онлайн", online), ("TPS", f"{t:.1f}" if t is not None else "—")]


def _blend(fg: str, bg: str, k: float) -> str:
    """Смешивает hex-цвета — в TkCanvas нет альфа-канала."""
    a = [int(fg[i:i + 2], 16) for i in (1, 3, 5)]
    b = [int(bg[i:i + 2], 16) for i in (1, 3, 5)]
    return "#" + "".join(f"{round(x * k + y * (1 - k)):02x}" for x, y in zip(a, b))


class Meter(ctk.CTkFrame):
    """Полосы CPU/RAM и спарклайн загрузки одного процесса (вместе с детьми)."""
    # TODO: заставить онлайн и тпс нормально выглядеть, вынести названия туда же куда CPU и RAM

    def __init__(self, parent, p: dict, title: str, pid_getter, interval: int = 1500,
                 points: int = 48, extra=None) -> None:
        super().__init__(parent, corner_radius=12, fg_color=p["card"])
        self.p, self.pid_getter, self.interval = p, pid_getter, interval
        self.extra = extra  # () -> [(имя, значение)]  — например онлайн/TPS
        # как в диспетчере задач: график сразу во всю ширину, просто плоский
        self.hist: deque[float] = deque([0.0] * points, maxlen=points)
        self.total_ram = monitor.system_ram_mb()

        ctk.CTkLabel(self, text=title, font=ctk.CTkFont(size=13, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(12, 6))
        grid = ctk.CTkFrame(self, fg_color="transparent")
        grid.pack(fill="x", padx=16)
        self.cpu_val, self.cpu_bar = self._row(grid, 0, "CPU")
        self.ram_val, self.ram_bar = self._row(grid, 1, "RAM")
        self.extra_vals: list = []
        if extra:
            for i in range(2, 4):
                ctk.CTkLabel(grid, text="", width=36, anchor="w", font=ctk.CTkFont(size=12),
                             text_color=p["muted"]).grid(row=i, column=0, sticky="w")
                val = ctk.CTkLabel(grid, text="—", width=124, anchor="w",
                                   font=ctk.CTkFont(size=12), text_color=p["text"])
                val.grid(row=i, column=1, sticky="w")
                self.extra_vals.append(val)

        self.canvas = Canvas(self, height=40, bg=p["card"], highlightthickness=0, bd=0)
        self.canvas.pack(fill="x", padx=16, pady=(10, 12))
        self.canvas.bind("<Configure>", lambda _e: self._draw_spark())
        self._extra_tick = 0
        self.tick()

    def _row(self, parent, row: int, name: str):
        p = self.p
        ctk.CTkLabel(parent, text=name, width=36, anchor="w",
                     font=ctk.CTkFont(size=12), text_color=p["muted"]).grid(row=row, column=0, sticky="w")
        val = ctk.CTkLabel(parent, text="—", width=124, anchor="w",
                           font=ctk.CTkFont(size=12), text_color=p["text"])
        val.grid(row=row, column=1, sticky="w")
        bar = ctk.CTkProgressBar(parent, height=8, corner_radius=4,
                                 progress_color=p["accent"], fg_color=p["border"])
        bar.set(0)
        bar.grid(row=row, column=2, sticky="ew", padx=(8, 0), pady=3)
        parent.grid_columnconfigure(2, weight=1)
        return val, bar

    def tick(self) -> None:
        if not self.winfo_exists():
            return
        p = self.p
        s = monitor.stats([self.pid_getter()])
        total = self.total_ram
        if s["procs"]:
            pct = s["pct"]
            txt = f"{pct:.1f}%" if pct < 10 else f"{pct:.0f}%"
            self.cpu_val.configure(text=txt, text_color=p["text"])
            self.ram_val.configure(text=f"{s['mb'] / 1024:.2f} / {total / 1024:.1f} ГБ",
                                   text_color=p["text"])
            self.cpu_bar.set(min(1.0, s["pct"] / 100.0))
            self.ram_bar.set(min(1.0, s["mb"] / total))
            self.hist.append(s["pct"])
        else:
            self.cpu_val.configure(text="не запущен", text_color=p["muted"])
            self.ram_val.configure(text="—", text_color=p["muted"])
            self.cpu_bar.set(0)
            self.ram_bar.set(0)
            self.hist = deque([0.0] * self.hist.maxlen, maxlen=self.hist.maxlen)
        if self.extra and self.extra_vals:
            # ponytail: пинг сервера — сетевой запрос, раз в ~6с вместо 1.5с
            self._extra_tick += 1
            if self._extra_tick == 1 or self._extra_tick % 4 == 0:
                rows = list(self.extra())
                for lbl, (name, value) in zip(self.extra_vals, rows):
                    lbl.configure(text=f"{name}: {value}")
        self._draw_spark()
        self.after(self.interval, self.tick)

    def _draw_spark(self) -> None:
        """Спарклайн в стиле диспетчера задач: новые замеры прижаты к правому краю,
        нижняя граница шкалы 5%, чтобы 1-10% не выглядели ровной полкой."""
        c = self.canvas
        c.delete("all")
        w, h = c.winfo_width(), int(c["height"])
        hist = list(self.hist)
        if w < 12 or len(hist) < 2:
            return
        scale = max(2.0, min(100.0, max(hist) * 1.3))
        step = w / (self.hist.maxlen - 1)
        x0 = w - (len(hist) - 1) * step
        pts: list[float] = []
        for i, v in enumerate(hist):
            pts += [x0 + i * step, h - 2 - min(h - 4, v / scale * (h - 4))]
        line = list(pts)
        for frac in (0.25, 0.5, 0.75):  # сетка, чтобы пустой график читался
            y = 2 + frac * (h - 4)
            c.create_line(0, y, w, y, fill=_blend(self.p["border"], self.p["card"], 0.6))
        pts += [w, h, x0, h]
        c.create_polygon(*pts, fill=_blend(self.p["accent"], self.p["card"], 0.28), outline="")
        c.create_line(*line, fill=self.p["accent"], width=2, smooth=True)


class App(ctk.CTk):
    def __init__(self) -> None:
        super().__init__()
        ctk.set_appearance_mode("dark")
        self.cfg = paths.load_config()
        lim = core.ram_limit_mb()
        if self.cfg["max_ram_mb"] > lim:
            self.cfg["max_ram_mb"] = lim
        if self.cfg["min_ram_mb"] > self.cfg["max_ram_mb"]:
            self.cfg["min_ram_mb"] = self.cfg["max_ram_mb"]
        self.p = theme.palette(self.cfg["theme"])
        core.start_session_log()
        core.subscribe(self._on_log)

        self.log_buffer: deque[str] = deque(maxlen=5000)
        self.console_buffers: dict[str, deque[str]] = {}
        self.versions = FALLBACK_VERSIONS
        self._update_available: dict | None = None
        self._tunnel_active: dict | None = None
        self._tunnel_session: object | None = None
        self.page = "home"

        self.title("Nexus Launcher")
        base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
        icon = base / "nexus.ico"
        if icon.exists():
            try:
                self.iconbitmap(str(icon))
            except OSError:
                pass
        self.geometry("1000x660")
        self.minsize(880, 560)
        self.configure(fg_color=self.p["bg"])
        self._apply_alpha()
        self._center()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self._build()
        self._flush_logs()
        threading.Thread(target=self._load_versions, daemon=True).start()
        threading.Thread(target=self._check_update, daemon=True).start()
        self.after(2000, self._poll_game_state)

    # --- infra -------------------------------------------------------------

    def _center(self) -> None:
        self.update_idletasks()
        w, h = 1000, 660
        x = (self.winfo_screenwidth() - w) // 2
        y = (self.winfo_screenheight() - h) // 2
        self.geometry(f"{w}x{h}+{x}+{y}")

    def _on_log(self, line: str) -> None:
        self.log_buffer.append(line)

    def _flush_logs(self) -> None:
        if self.log_buffer and getattr(self, "log_box", None) and self.log_box.winfo_exists():
            chunk = "\n".join(self.log_buffer)
            self.log_buffer.clear()
            self.log_box.configure(state="normal")
            self.log_box.insert("end", chunk + "\n")
            if int(self.log_box.index("end-1c").split(".")[0]) > 4000:
                self.log_box.delete("1.0", "2000.0")
            self.log_box.see("end")
            self.log_box.configure(state="disabled")
        self.after(250, self._flush_logs)

    def _check_update(self) -> None:
        rel = updater.latest_release()
        if rel is None:
            return
        self._update_url = rel["url"]
        if updater.is_newer(rel["tag"]):
            self._update_available = rel  # after() из чужого потока теряется — покажем из опроса

    def _show_update(self) -> None:
        rel = self._update_available
        if rel is None or not hasattr(self, "update_box") or not self.update_box.winfo_exists():
            return
        if self.update_box.winfo_ismapped():
            return
        self.update_hint.configure(text=f"Доступна новая версия {rel['tag']}")
        self.update_box.grid(row=0, column=0, sticky="ew", pady=(0, 10))

    def _open_release(self) -> None:
        import webbrowser
        webbrowser.open(self._update_url)

    def _load_versions(self) -> None:
        import minecraft_launcher_lib as mll
        cache = paths.ROOT / "versions.json"
        ids: list[str] = []
        if cache.exists() and time.time() - cache.stat().st_mtime < 86400:
            try:
                import json
                ids = json.loads(cache.read_text(encoding="utf-8"))
            except ValueError:
                ids = []
        if not ids:
            try:
                ids = [v["id"] for v in mll.utils.get_version_list() if v["type"] == "release"]
                (paths.ROOT / "versions.json").write_text(__import__("json").dumps(ids), encoding="utf-8")
            except Exception as e:
                core.log(f"список версий не получен: {e}")
                return
        self.versions = ids

        def apply() -> None:
            for name in ('prof_ver', 'srv_ver'):
                widget = getattr(self, name, None)
                if widget is not None and widget.winfo_exists():
                    widget.configure_values(self.versions)

        self.after(0, apply)

    def save(self) -> None:
        paths.save_config(self.cfg)

    def _poll_game_state(self) -> None:
        pid = core.game_pid()
        was_running = hasattr(self, "_game_was_running") and self._game_was_running
        self._game_was_running = pid is not None
        # update button only if state changed, or we're on home page
        if self.page == "home" and (pid is not None or was_running):
            self._update_play_btn()
        if hasattr(self, "game_meter") and pid is not None:
            pass  # Meter reads core.game_pid() in its own tick already
        srv = getattr(self, "server_view", None)
        if srv and hasattr(self, "srv_power_btn") and self.srv_power_btn.winfo_exists():
            self._refresh_server_status(srv)
        self._show_update()
        self.after(2000, self._poll_game_state)

    def _on_close(self) -> None:
        self.save()
        self.destroy()

    def _rebuild(self, page: str | None = None, full: bool = False) -> None:
        self.page = page or self.page
        if full or not hasattr(self, "content") or not self.content.winfo_exists():
            for child in self.winfo_children():
                child.destroy()
            self._build()
            return
        # пересобираем только контент, боковое меню не трогаем — переключение вдвое дешевле
        for child in self.content.winfo_children():
            child.destroy()
        self._build_page()
        for key, btn in self.nav_buttons.items():
            btn.configure(fg_color=self.p["card"] if key == self.page else "transparent",
                          text_color=self.p["accent"] if key == self.page else self.p["text"])

    # --- layout ------------------------------------------------------------

    def _build(self) -> None:
        p = self.p
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)

        side = ctk.CTkFrame(self, width=180, corner_radius=0, fg_color=p["panel"])
        side.grid(row=0, column=0, sticky="nsw")
        side.grid_propagate(False)
        ctk.CTkLabel(side, text="✦ NEXUS", font=ctk.CTkFont(size=20, weight="bold"),
                     text_color=p["accent"]).pack(pady=(24, 28), padx=20, anchor="w")
        self.nav_buttons = {}
        for key, label in (("home", "Главная"), ("tunnel", "Туннель"), ("profiles", "Сборки"),
                           ("logs", "Логи"), ("servers", "Серверы"), ("settings", "Настройки")):
            b = ctk.CTkButton(side, text=label, anchor="w", height=38, corner_radius=8,
                              fg_color=p["card"] if key == self.page else "transparent",
                              hover_color=p["card"],
                              text_color=p["accent"] if key == self.page else p["text"],
                              font=ctk.CTkFont(size=14),
                              command=lambda k=key: self.show(k))
            b.pack(fill="x", padx=12, pady=3)
            self.nav_buttons[key] = b

        # низ боковой панели: версия всегда + плашка обновления, когда оно есть
        foot = ctk.CTkFrame(side, fg_color="transparent")
        foot.pack(side="bottom", fill="x", padx=12, pady=(0, 12))
        foot.grid_columnconfigure(0, weight=1)
        self.update_box = ctk.CTkFrame(foot, corner_radius=10, fg_color=p["card"],
                                       border_width=1, border_color=p["border"])
        self.update_box.grid_columnconfigure(0, weight=1)
        self.update_hint = ctk.CTkLabel(self.update_box, text="", font=ctk.CTkFont(size=11),
                                        text_color=p["accent"], wraplength=132)
        self.update_hint.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 6))
        self.update_btn = ctk.CTkButton(self.update_box, text="Обновить", height=30, corner_radius=8,
                                        fg_color=p["accent"], hover_color=p["accent_hover"],
                                        text_color="#14121f", font=ctk.CTkFont(size=12),
                                        command=self._open_release)
        self.update_btn.grid(row=1, column=0, sticky="ew", padx=8, pady=(0, 8))
        self.version_label = ctk.CTkLabel(foot, text=updater.APP_VERSION, anchor="w",
                                          font=ctk.CTkFont(size=11), text_color=p["muted"])
        self.version_label.grid(row=2, column=0, sticky="ew")
        self._update_url = f"https://github.com/{updater.REPO}/releases"

        self.content = ctk.CTkFrame(self, corner_radius=0, fg_color=p["bg"])
        self.content.grid(row=0, column=1, sticky="nsew")
        self._build_page()

    def _build_page(self) -> None:
        builders = {"home": self._page_home, "tunnel": self._page_tunnel,
                    "profiles": self._page_profiles, "logs": self._page_logs,
                    "servers": self._page_servers, "settings": self._page_settings}
        builders[self.page]()
        if self.page == "home":
            self._refresh_home()

    def show(self, key: str) -> None:
        if key == self.page and key != "servers":
            return
        self._rebuild(key)

    def _card(self, parent, **kw) -> ctk.CTkFrame:
        p = self.p
        return ctk.CTkFrame(parent, corner_radius=12, fg_color=p["card"], **kw)

    def _title(self, parent, text: str) -> None:
        ctk.CTkLabel(parent, text=text, font=ctk.CTkFont(size=22, weight="bold"),
                     text_color=self.p["text"]).pack(anchor="w", padx=28, pady=(24, 10))

    def _selected_profile(self) -> dict | None:
        pid = self.cfg.get("selected_profile")
        return next((pr for pr in self.cfg["profiles"] if pr["id"] == pid), None)

    # --- home --------------------------------------------------------------

    # --- tunnel ------------------------------------------------------------

    def _page_tunnel(self) -> None:
        if tunnel_manager is None:
            p, c = self.p, self.content
            self._title(c, "Туннели")
            ctk.CTkLabel(c, text="aiortc не установлен — туннель недоступен",
                         font=ctk.CTkFont(size=14), text_color=p["muted"]).pack(padx=20, pady=20)
            return
        p, c = self.p, self.content
        self._title(c, "Туннели")

        head = ctk.CTkFrame(c, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(0, 6))
        ctk.CTkLabel(head, text="Подключения к чужим серверам и раздача своего — напрямую, без VPN.",
                     font=ctk.CTkFont(size=12), text_color=p["muted"]).pack(side="left")
        ctk.CTkButton(head, text="Добавить подключение", width=180, height=34,
                      fg_color=p["accent"], hover_color=p["accent_hover"], text_color="#14121f",
                      command=self._tunnel_add).pack(side="right")

        lst = ctk.CTkScrollableFrame(c, fg_color="transparent")
        lst.pack(fill="both", expand=True, padx=20, pady=(0, 16))
        conns = self.cfg.setdefault("tunnels", [])
        if not conns:
            ctk.CTkLabel(lst, text="Подключений пока нет. Нажмите «Добавить подключение».",
                         text_color=p["muted"], font=ctk.CTkFont(size=13)).pack(anchor="w", pady=10)
        for conn in conns:
            self._tunnel_row(lst, conn)

    def _tunnel_row(self, parent, conn: dict) -> None:
        p = self.p
        active = self._tunnel_active is not None and self._tunnel_active.get("id") == conn["id"]
        row = self._card(parent)
        row.pack(fill="x", pady=4)

        role = "Хост" if conn["role"] == "host" else "Гость"
        ctk.CTkLabel(row, text=conn["name"], font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=p["text"]).pack(side="left", padx=(16, 8), pady=12)
        ctk.CTkLabel(row, text=role, font=ctk.CTkFont(size=12),
                     text_color=p["muted"]).pack(side="left")
        state = "● подключено" if active else ""
        ctk.CTkLabel(row, text=state, font=ctk.CTkFont(size=12),
                     text_color=p["ok"]).pack(side="left", padx=10)

        ctk.CTkButton(row, text="Удалить", width=80, height=30, fg_color="transparent",
                      hover_color=p["danger"], text_color=p["danger"],
                      command=lambda c=conn: self._tunnel_delete(c)).pack(side="right", padx=(4, 12))
        if active:
            ctk.CTkButton(row, text="Остановить", width=110, height=30, fg_color=p["panel"],
                          hover_color=p["border"],
                          command=self._tunnel_stop).pack(side="right", padx=4)
        else:
            ctk.CTkButton(row, text="Открыть", width=100, height=30, fg_color=p["panel"],
                          hover_color=p["border"],
                          command=lambda c=conn: self._tunnel_open(c)).pack(side="right", padx=4)

    # --- добавление подключения --------------------------------------------

    def _tunnel_add(self) -> None:
        p = self.p
        win = ctk.CTkToplevel(self)
        win.title("Новое подключение")
        win.geometry("460x430")
        win.configure(fg_color=p["bg"])
        win.transient(self)

        ctk.CTkLabel(win, text="Добавить подключение", font=ctk.CTkFont(size=18, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=20, pady=(18, 10))

        ctk.CTkLabel(win, text="Я:", font=ctk.CTkFont(size=12), text_color=p["muted"]
                     ).pack(anchor="w", padx=20)
        role_var = ctk.StringVar(value="host")
        seg = ctk.CTkSegmentedButton(win, values=["Хост", "Гость"], variable=role_var,
                                     selected_color=p["accent"], selected_hover_color=p["accent_hover"],
                                     unselected_color=p["panel"], unselected_hover_color=p["border"],
                                     text_color=p["text"])
        seg.pack(fill="x", padx=20, pady=(4, 12))
        seg.set("Хост")

        ctk.CTkLabel(win, text="Название подключения", font=ctk.CTkFont(size=12),
                     text_color=p["muted"]).pack(anchor="w", padx=20)
        name = ctk.CTkEntry(win, height=38, placeholder_text="Сервер у Пети",
                            fg_color=p["panel"], border_color=p["border"])
        name.pack(fill="x", padx=20, pady=(4, 12))

        hint = ctk.CTkLabel(win, text="", font=ctk.CTkFont(size=11), text_color=p["muted"],
                            wraplength=400, justify="left")
        hint.pack(anchor="w", padx=20, pady=(0, 12))

        def update_hint(_v=None):
            if role_var.get() == "Хост":
                hint.configure(text="Хост раздаёт свой сервер. После создания сохраните файл "
                                    "приглашения и отправьте гостю.")
            else:
                hint.configure(text="Гость подключается к серверу друга. Импортируйте файл "
                                    "приглашения от хоста.")
        seg.configure(command=update_hint)
        update_hint()

        def create():
            nm = name.get().strip()
            if not nm:
                messagebox.showwarning("Подключение", "Введите название.", parent=win)
                return
            role = "host" if role_var.get() == "Хост" else "guest"
            key = tunnel_manager.generate_key()
            conn = {"id": uuid4().hex[:8], "name": nm, "role": role, "key": key}
            self.cfg.setdefault("tunnels", []).append(conn)
            self.save()
            win.destroy()
            self._rebuild("tunnel")
            self._tunnel_open(conn)

        ctk.CTkButton(win, text="Создать", height=38, fg_color=p["accent"],
                      hover_color=p["accent_hover"], text_color="#14121f",
                      command=create).pack(fill="x", padx=20, pady=(4, 8))
        ctk.CTkButton(win, text="Отмена", height=34, fg_color=p["panel"],
                      hover_color=p["border"], command=win.destroy
                      ).pack(fill="x", padx=20, pady=(0, 18))
        win.after(80, lambda: (win.grab_set(), name.focus_set()))

    def _tunnel_delete(self, conn: dict) -> None:
        if not messagebox.askyesno("Удалить", f"Удалить подключение «{conn['name']}»?"):
            return
        if self._tunnel_active is not None and self._tunnel_active.get("id") == conn["id"]:
            self._tunnel_stop()
        self.cfg["tunnels"] = [c for c in self.cfg.get("tunnels", []) if c["id"] != conn["id"]]
        self.save()
        self._rebuild("tunnel")

    # --- экран подключения --------------------------------------------------

    def _tunnel_open(self, conn: dict) -> None:
        if self._tunnel_active is not None and self._tunnel_active.get("id") != conn["id"]:
            messagebox.showwarning("Подключение",
                                   "Одновременно можно использовать только одно подключение.\n"
                                   "Сначала остановите текущее.")
            return
        p, c = self.p, self.content
        for w in c.winfo_children():
            w.destroy()

        head = ctk.CTkFrame(c, fg_color="transparent")
        head.pack(fill="x", padx=20, pady=(24, 10))
        ctk.CTkButton(head, text="← Назад", width=90, height=32, fg_color=p["panel"],
                      hover_color=p["border"], command=lambda: self._rebuild("tunnel")
                      ).pack(side="left")
        ctk.CTkLabel(head, text=conn["name"], font=ctk.CTkFont(size=22, weight="bold"),
                     text_color=p["text"]).pack(side="left", padx=14)

        self.tunnel_status = ctk.CTkLabel(c, text="", font=ctk.CTkFont(size=12),
                                          text_color=p["muted"], wraplength=760, justify="left")
        self.tunnel_status.pack(anchor="w", padx=28, pady=(0, 8))

        if conn["role"] == "host":
            self._tunnel_host_ui(c, conn)
        else:
            self._tunnel_guest_ui(c, conn)

    def _tunnel_host_ui(self, c, conn: dict) -> None:
        p = self.p
        card = self._card(c)
        card.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(card, text="1. Отдайте ключ гостю", font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text="Создайте файл приглашения и отправьте его гостю любым способом.",
                     font=ctk.CTkFont(size=12), text_color=p["muted"]).pack(anchor="w", padx=16)
        ctk.CTkButton(card, text="Отдать ключ гостю (сохранить файл)", height=38,
                      fg_color=p["accent"], hover_color=p["accent_hover"], text_color="#14121f",
                      command=lambda: self._tunnel_host_invite(conn)
                      ).pack(fill="x", padx=16, pady=(10, 14))

        card2 = self._card(c)
        card2.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(card2, text="2. Импортируйте ответ гостя", font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card2, text="Гость пришлёт файл ответа — выберите его, чтобы поднять туннель.",
                     font=ctk.CTkFont(size=12), text_color=p["muted"]).pack(anchor="w", padx=16)
        ctk.CTkButton(card2, text="Импортировать ответ гостя", height=38,
                      fg_color=p["accent"], hover_color=p["accent_hover"], text_color="#14121f",
                      command=lambda: self._tunnel_host_import(conn)
                      ).pack(fill="x", padx=16, pady=(10, 14))

    def _tunnel_guest_ui(self, c, conn: dict) -> None:
        p = self.p
        card = self._card(c)
        card.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(card, text="1. Импортируйте приглашение хоста", font=ctk.CTkFont(size=14, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card, text="Выберите файл, который прислал хост. После этого сохраните "
                                "файл ответа и отправьте его обратно.",
                     font=ctk.CTkFont(size=12), text_color=p["muted"]).pack(anchor="w", padx=16)
        ctk.CTkButton(card, text="Импортировать приглашение", height=38,
                      fg_color=p["accent"], hover_color=p["accent_hover"], text_color="#14121f",
                      command=lambda: self._tunnel_guest_import(conn)
                      ).pack(fill="x", padx=16, pady=(10, 14))

    def _tunnel_set_status(self, text: str, ok: bool = False) -> None:
        if hasattr(self, "tunnel_status") and self.tunnel_status.winfo_exists():
            self.tunnel_status.configure(text=text, text_color=self.p["ok"] if ok else self.p["muted"])

    def _save_dialog(self, conn: dict, suffix: str, payload: str) -> bool:
        path = filedialog.asksaveasfilename(
            title="Сохранить файл",
            defaultextension=".json",
            initialfile=f"{conn['name']}-{suffix}.json",
            filetypes=[("JSON", "*.json")])
        if not path:
            return False
        Path(path).write_text(payload, encoding="utf-8")
        return True

    def _load_dialog(self) -> dict | None:
        path = filedialog.askopenfilename(title="Выберите файл", filetypes=[("JSON", "*.json")])
        if not path:
            return None
        return json.loads(Path(path).read_text(encoding="utf-8"))

    def _tunnel_host_invite(self, conn: dict) -> None:
        if self._tunnel_session is not None:
            messagebox.showwarning("Туннель", "Приглашение уже создано. Импортируйте ответ гостя "
                                              "или остановите подключение.")
            return
        tunnel_manager.set_key(conn["key"])
        try:
            host = tunnel_manager.TunnelHost()
            token = host.start(conn["name"])
        except Exception as exc:
            messagebox.showerror("Туннель", str(exc))
            return
        payload = json.dumps({
            "type": "nexus-tunnel",
            "version": 1,
            "role": "invite",
            "name": conn["name"],
            "key": conn["key"],
            "token": token,
        }, ensure_ascii=False, indent=1)
        if not self._save_dialog(conn, "приглашение", payload):
            host.stop()
            return
        self._tunnel_active = conn
        self._tunnel_session = host
        self._tunnel_set_status("Файл приглашения сохранён. Отправьте его гостю, "
                                "затем импортируйте ответ.", ok=True)

    def _tunnel_host_import(self, conn: dict) -> None:
        session = self._tunnel_session
        if session is None or self._tunnel_active is None or self._tunnel_active.get("id") != conn["id"]:
            messagebox.showwarning("Туннель", "Сначала сохраните файл приглашения.")
            return
        try:
            data = self._load_dialog()
        except Exception as exc:
            messagebox.showerror("Туннель", f"Не удалось прочитать файл: {exc}")
            return
        if data is None:
            return
        if data.get("type") != "nexus-tunnel" or data.get("role") != "answer":
            messagebox.showerror("Туннель", "Это не файл ответа гостя.")
            return
        tunnel_manager.set_key(conn["key"])
        self._tunnel_set_status("Устанавливаю соединение…")
        result = {}

        def worker():
            try:
                session.connect(data["token"])
                result["ok"] = True
            except Exception as exc:  # noqa: BLE001
                result["err"] = str(exc)

        threading.Thread(target=worker, daemon=True).start()

        def poll():
            if not result:
                self.after(200, poll)
                return
            if result.get("ok"):
                self._tunnel_set_status(
                    "Туннель установлен. Гость подключается к localhost:25566", ok=True)
            else:
                self._tunnel_set_status(f"Ошибка: {result.get('err')}")
        poll()

    def _tunnel_guest_import(self, conn: dict) -> None:
        try:
            data = self._load_dialog()
        except Exception as exc:
            messagebox.showerror("Туннель", f"Не удалось прочитать файл: {exc}")
            return
        if data is None:
            return
        if data.get("type") != "nexus-tunnel" or data.get("role") != "invite":
            messagebox.showerror("Туннель", "Это не файл приглашения хоста.")
            return
        tunnel_manager.set_key(data.get("key", conn["key"]))
        try:
            guest = tunnel_manager.TunnelGuest()
            answer = guest.connect(data["token"], conn["name"])
        except Exception as exc:
            messagebox.showerror("Туннель", str(exc))
            return
        payload = json.dumps({
            "type": "nexus-tunnel",
            "version": 1,
            "role": "answer",
            "name": conn["name"],
            "token": answer,
        }, ensure_ascii=False, indent=1)
        if not self._save_dialog(conn, "ответ", payload):
            guest.stop()
            return
        self._tunnel_active = conn
        self._tunnel_session = guest
        self._tunnel_set_status("Файл ответа сохранён. Отправьте его хосту. "
                                "После этого подключайтесь к localhost:25566", ok=True)

    def _tunnel_stop(self) -> None:
        session = getattr(self, "_tunnel_session", None)
        if session is not None:
            try:
                session.stop()
            except Exception:
                pass
        self._tunnel_session = None
        self._tunnel_active = None
        if self.page == "tunnel":
            self._rebuild("tunnel")

    def _page_home(self) -> None:
        p, c = self.p, self.content
        self._title(c, "Главная")

        box = ctk.CTkFrame(c, fg_color="transparent")
        box.pack(fill="both", expand=True, padx=20, pady=6)

        nick_card = self._card(box)
        nick_card.pack(fill="x", pady=6)
        ctk.CTkLabel(nick_card, text="Ник", font=ctk.CTkFont(size=13),
                     text_color=p["muted"]).pack(anchor="w", padx=16, pady=(12, 2))
        self.nick_entry = ctk.CTkEntry(nick_card, height=38, font=ctk.CTkFont(size=14),
                                       fg_color=p["panel"], border_color=p["border"])
        self.nick_entry.insert(0, self.cfg["nickname"])
        self.nick_entry.pack(fill="x", padx=16, pady=(0, 14))

        prof_card = self._card(box)
        prof_card.pack(fill="x", pady=6)
        head = ctk.CTkFrame(prof_card, fg_color="transparent")
        head.pack(fill="x", padx=16, pady=(12, 2))
        ctk.CTkLabel(head, text="Сборка", font=ctk.CTkFont(size=13),
                     text_color=p["muted"]).pack(side="left")
        self.prof_info = ctk.CTkLabel(head, text="", font=ctk.CTkFont(size=12),
                                      text_color=p["muted"])
        self.prof_info.pack(side="right")
        self.prof_menu = VersionPicker(prof_card, p, [],
                                       on_change=self._on_profile_select,
                                       placeholder="Поиск сборки…")
        self.prof_menu.pack(fill="x", padx=16, pady=(0, 14))

        self.play_btn = ctk.CTkButton(box, text="Играть", height=52, corner_radius=10,
                                      font=ctk.CTkFont(size=18, weight="bold"),
                                      fg_color=p["accent"], hover_color=p["accent_hover"],
                                      text_color="#14121f", command=self._play)
        self.play_btn.pack(fill="x", pady=(14, 8))

        row = ctk.CTkFrame(box, fg_color="transparent")
        row.pack(fill="x", pady=4)
        for i, (label, kind) in enumerate((("📁  Моды", "mods"), ("📁  Текстуры", "resourcepacks"))):
            b = ctk.CTkButton(row, text=label, height=44, anchor="w",
                              font=ctk.CTkFont(size=14), fg_color=p["card"], hover_color=p["border"],
                              text_color=p["text"],
                              command=lambda k=kind: self._open_profile_folder(k))
            b.grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 6, 6 if i == 0 else 0))
            row.grid_columnconfigure(i, weight=1)
            setattr(self, f"btn_{kind}", b)

        self.status_label = ctk.CTkLabel(box, text="Готов к запуску", font=ctk.CTkFont(size=12),
                                         text_color=p["muted"])
        self.status_label.pack(anchor="w", pady=(10, 0))

        self.game_meter = Meter(box, p, "Нагрузка игры", core.game_pid)
        self.game_meter.pack(fill="x", pady=6)

    def _refresh_home(self) -> None:
        if not hasattr(self, "play_btn"):
            return
        self._update_play_btn()
        self.nick_entry.delete(0, "end")
        self.nick_entry.insert(0, self.cfg["nickname"])
        names = [pr["name"] for pr in self.cfg["profiles"]]
        self.prof_menu.configure_values(names)
        prof = self._selected_profile()
        if prof:
            self.prof_menu.set(prof["name"])
            self.prof_info.configure(
                text=f"{CORE_LABELS.get(prof['core'], prof['core'])} · {prof['version']}")
        else:
            self.prof_menu.set(names[0] if names else "— нет сборок —")
            self.prof_info.configure(text="")
        self._update_folder_buttons()

    def _update_folder_buttons(self) -> None:
        prof = self._selected_profile()
        self.btn_mods.configure(state="normal" if prof and prof["core"] in core.CORE_SUPPORTS_MODS
                                else "disabled")
        self.btn_resourcepacks.configure(state="normal" if prof else "disabled")

    def _on_profile_select(self, name: str) -> None:
        prof = next((pr for pr in self.cfg["profiles"] if pr["name"] == name), None)
        if prof:
            self.cfg["selected_profile"] = prof["id"]
            self.save()
        self._refresh_home()

    def _open_profile_folder(self, kind: str) -> None:
        prof = self._selected_profile()
        if prof:
            core.open_folder(core.profile_dir(prof) / kind)

    def _play(self) -> None:
        prof = self._selected_profile()
        nick = self.nick_entry.get().strip()
        if not prof:
            messagebox.showinfo("Нет сборки", "Создайте сборку во вкладке «Сборки».")
            return
        pid = core.game_pid()
        if pid is not None:
            core.stop_game()
            self._refresh_home()
            self.status_label.configure(text="Игра остановлена", text_color=self.p["ok"])
            return
        if not nick or len(nick) > 16:
            messagebox.showwarning("Ник", "Ник должен быть от 1 до 16 символов.")
            return
        self.cfg["nickname"] = nick
        self.cfg["selected_profile"] = prof["id"]
        self.save()
        self.play_btn.configure(state="disabled", text="Запуск…")
        self.status_label.configure(text="Подготовка…")
        threading.Thread(target=self._play_worker, args=(dict(prof), nick), daemon=True).start()

    def _update_play_btn(self) -> None:
        pid = core.game_pid()
        p = self.p
        if pid is not None:
            self.play_btn.configure(text="Закрыть", fg_color=p["danger"], hover_color=p["danger"],
                                    text_color="#14121f", state="normal")
        else:
            self.play_btn.configure(text="Играть", fg_color=p["accent"], hover_color=p["accent_hover"],
                                    text_color="#14121f", state="normal")

    def _play_worker(self, prof: dict, nick: str) -> None:
        try:
            if not core.is_installed(prof):
                self.after(0, lambda: self.status_label.configure(
                    text=f"Установка {CORE_LABELS[prof['core']]} {prof['version']}…"))
                core.install(prof)
                for pr in self.cfg["profiles"]:
                    if pr["id"] == prof["id"]:
                        pr.update(prof)
                self.save()
            self.after(0, lambda: self.status_label.configure(text="Запуск игры…"))
            core.launch(prof, nick, self.cfg["min_ram_mb"], self.cfg["max_ram_mb"])
            self.after(0, self._after_launch)
        except Exception as exc:
            core.log(str(exc))
            self.after(0, lambda m=str(exc): self._play_failed(m))

    def _play_failed(self, msg: str) -> None:
        self._update_play_btn()
        self.status_label.configure(text="Ошибка — см. вкладку «Логи»", text_color=self.p["danger"])
        messagebox.showerror("Ошибка запуска", msg)

    def _after_launch(self) -> None:
        self._update_play_btn()
        self.status_label.configure(text="Игра запущена", text_color=self.p["ok"])
        behaviour = self.cfg["on_launch"]
        if behaviour == "hide":
            self.iconify()
        elif behaviour == "close":
            self.save()
            self.destroy()

    # --- проверка «ядро × версия» -----------------------------------------

    @staticmethod
    def _core_ok(core_key: str, ver: str) -> bool:
        if core_key == "paper":
            return servers.paper_supports(ver)
        return core.core_supports(core_key, ver)

    def _warn_unsupported(self, core_key: str, ver: str) -> None:
        messagebox.showwarning(
            "Ядро не поддерживается",
            f"Для Minecraft {ver} нет сборки {CORE_LABELS[core_key]}."
            "\nВыберите другую версию или ядро Vanilla.")

    # --- profiles ----------------------------------------------------------

    def _page_profiles(self) -> None:
        p, c = self.p, self.content
        self._title(c, "Сборки")

        form = self._card(c)
        form.pack(fill="x", padx=20, pady=6)
        grid = ctk.CTkFrame(form, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=14)
        for i in range(3):
            grid.grid_columnconfigure(i, weight=1)

        ctk.CTkLabel(grid, text="Название", font=ctk.CTkFont(size=12),
                     text_color=p["muted"]).grid(row=0, column=0, sticky="w", padx=(0, 8))
        ctk.CTkLabel(grid, text="Ядро", font=ctk.CTkFont(size=12),
                     text_color=p["muted"]).grid(row=0, column=1, sticky="w", padx=8)
        ctk.CTkLabel(grid, text="Версия", font=ctk.CTkFont(size=12),
                     text_color=p["muted"]).grid(row=0, column=2, sticky="w", padx=(8, 0))

        self.prof_name = ctk.CTkEntry(grid, height=38, placeholder_text="Моя сборка",
                                      fg_color=p["panel"], border_color=p["border"])
        self.prof_name.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(2, 0))
        self.prof_core = ctk.CTkOptionMenu(grid, height=38, values=list(CORE_LABELS.values())[:5],
                                           fg_color=p["panel"], button_color=p["border"],
                                           dropdown_fg_color=p["panel"], dynamic_resizing=False)
        self.prof_core.grid(row=1, column=1, sticky="ew", padx=8, pady=(2, 0))
        self.prof_ver = VersionPicker(grid, p, self.versions)
        self.prof_ver.set(self.versions[0] if self.versions else "")
        self.prof_ver.grid(row=1, column=2, sticky="ew", padx=(8, 0), pady=(2, 0))

        ctk.CTkButton(form, text="Создать сборку", height=38, font=ctk.CTkFont(size=14),
                      fg_color=p["accent"], hover_color=p["accent_hover"], text_color="#14121f",
                      command=self._create_profile).pack(fill="x", padx=16, pady=(0, 14))

        self.list_frame = ctk.CTkScrollableFrame(c, fg_color="transparent")
        self.list_frame.pack(fill="both", expand=True, padx=20, pady=(6, 16))
        self._render_profiles()

    def _render_profiles(self) -> None:
        p = self.p
        for w in self.list_frame.winfo_children():
            w.destroy()
        if not self.cfg["profiles"]:
            ctk.CTkLabel(self.list_frame, text="Сборок пока нет", text_color=p["muted"],
                         font=ctk.CTkFont(size=13)).pack(anchor="w", pady=10)
            return
        for prof in self.cfg["profiles"]:
            row = self._card(self.list_frame)
            row.pack(fill="x", pady=4)
            ctk.CTkLabel(row, text=prof["name"], font=ctk.CTkFont(size=14, weight="bold"),
                         text_color=p["text"]).pack(side="left", padx=16, pady=12)
            ctk.CTkLabel(row, text=f"{CORE_LABELS.get(prof['core'], prof['core'])} · {prof['version']}",
                         font=ctk.CTkFont(size=12), text_color=p["muted"]).pack(side="left", padx=4)
            ctk.CTkButton(row, text="Удалить", width=90, height=30, fg_color="transparent",
                          hover_color=p["border"], text_color=p["danger"],
                          command=lambda pr=prof: self._delete_profile(pr)).pack(side="right", padx=12)

    def _create_profile(self) -> None:
        name = self.prof_name.get().strip()
        ver = self.prof_ver.get().strip()
        core_key = {v: k for k, v in CORE_LABELS.items()}[self.prof_core.get()]
        if not name:
            messagebox.showwarning("Сборка", "Введите название сборки.")
            return
        if not ver:
            messagebox.showwarning("Сборка", "Выберите версию игры.")
            return
        if any(pr["name"].lower() == name.lower() for pr in self.cfg["profiles"]):
            messagebox.showwarning("Сборка", "Сборка с таким названием уже существует.")
            return
        if not self._core_ok(core_key, ver):
            self._warn_unsupported(core_key, ver)
            return
        prof = {"id": uuid4().hex[:8], "name": name, "core": core_key, "version": ver}
        self.cfg["profiles"].append(prof)
        self.cfg["selected_profile"] = prof["id"]
        self.save()
        core.log(f"создана сборка «{name}» ({core_key} {ver})")
        self.prof_name.delete(0, "end")
        self._render_profiles()

    def _delete_profile(self, prof: dict) -> None:
        if not messagebox.askyesno("Удаление", f"Удалить сборку «{prof['name']}» вместе с файлами?"):
            return
        core.delete_profile(prof)
        self.cfg["profiles"] = [pr for pr in self.cfg["profiles"] if pr["id"] != prof["id"]]
        if self.cfg["selected_profile"] == prof["id"]:
            self.cfg["selected_profile"] = self.cfg["profiles"][0]["id"] if self.cfg["profiles"] else None
        self.save()
        self._render_profiles()

    # --- logs --------------------------------------------------------------

    def _page_logs(self) -> None:
        p, c = self.p, self.content
        self._title(c, "Логи")

        bar = ctk.CTkFrame(c, fg_color="transparent")
        bar.pack(fill="x", padx=20, pady=(0, 6))
        for text, cmd in (("Сохранить…", self._save_logs), ("Открыть папку", lambda: core.open_folder(paths.LOGS)),
                          ("Очистить", self._clear_logs)):
            ctk.CTkButton(bar, text=text, width=120, height=32, fg_color=p["card"],
                          hover_color=p["border"], command=cmd).pack(side="left", padx=(0, 6))

        self.log_box = ctk.CTkTextbox(c, corner_radius=12, fg_color=p["panel"], border_color=p["border"],
                                      border_width=1, font=ctk.CTkFont(family="Consolas", size=12),
                                      text_color=p["muted"], state="disabled", wrap="word")
        self.log_box.pack(fill="both", expand=True, padx=20, pady=(0, 16))

    def _save_logs(self) -> None:
        path = filedialog.asksaveasfilename(defaultextension=".log", initialdir=str(paths.LOGS),
                                           initialfile=f"nexus-{time.strftime('%Y%m%d-%H%M%S')}.log",
                                           filetypes=[("Лог", "*.log"), ("Все файлы", "*.*")])
        if path:
            Path(path).write_text(self.log_box.get("1.0", "end"), encoding="utf-8")
            core.log(f"логи сохранены: {path}")

    def _clear_logs(self) -> None:
        self.log_box.configure(state="normal")
        self.log_box.delete("1.0", "end")
        self.log_box.configure(state="disabled")

    # --- servers -----------------------------------------------------------

    def _page_servers(self) -> None:
        self._render_server_list()

    def _render_server_list(self) -> None:
        p, c = self.p, self.content
        for w in c.winfo_children():
            w.destroy()
        self.server_view = None
        self._title(c, "Серверы")

        form = self._card(c)
        form.pack(fill="x", padx=20, pady=6)
        grid = ctk.CTkFrame(form, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=14)
        for i in range(3):
            grid.grid_columnconfigure(i, weight=1)
        labels = ["Название", "Ядро", "Версия"]
        for i, t in enumerate(labels):
            ctk.CTkLabel(grid, text=t, font=ctk.CTkFont(size=12), text_color=p["muted"]).grid(
                row=0, column=i, sticky="w", padx=(0, 8) if i == 0 else 8)
        self.srv_name = ctk.CTkEntry(grid, height=38, placeholder_text="Локальный сервер",
                                      fg_color=p["panel"], border_color=p["border"])
        self.srv_name.grid(row=1, column=0, sticky="ew", padx=(0, 8), pady=(2, 0))
        self.srv_core = ctk.CTkOptionMenu(grid, height=38, values=[CORE_LABELS[k] for k in servers.CORES],
                                          fg_color=p["panel"], button_color=p["border"],
                                          dropdown_fg_color=p["panel"], dynamic_resizing=False)
        self.srv_core.grid(row=1, column=1, sticky="ew", padx=8, pady=(2, 0))
        self.srv_ver = VersionPicker(grid, p, self.versions)
        self.srv_ver.set(self.versions[0] if self.versions else "")
        self.srv_ver.grid(row=1, column=2, sticky="ew", padx=(8, 0), pady=(2, 0))

        ram = ctk.CTkFrame(form, fg_color="transparent")
        ram.pack(fill="x", padx=16, pady=(0, 4))
        self.srv_min = self._ram_slider(ram, "Мин. ОУ", 512, 2048, "min_ram")
        self.srv_max = self._ram_slider(ram, "Макс. ОУ", 2048, core.ram_limit_mb(), "max_ram")
        ctk.CTkButton(form, text="Создать сервер", height=38, font=ctk.CTkFont(size=14),
                      fg_color=p["accent"], hover_color=p["accent_hover"], text_color="#14121f",
                      command=self._create_server).pack(fill="x", padx=16, pady=(4, 14))

        lst = ctk.CTkScrollableFrame(c, fg_color="transparent")
        lst.pack(fill="both", expand=True, padx=20, pady=(6, 16))
        if not self.cfg.get("servers"):
            ctk.CTkLabel(lst, text="Серверов пока нет", text_color=p["muted"],
                         font=ctk.CTkFont(size=13)).pack(anchor="w", pady=10)
        for srv in self.cfg.get("servers", []):
            row = self._card(lst)
            row.pack(fill="x", pady=4)
            ctk.CTkLabel(row, text=srv["name"], font=ctk.CTkFont(size=14, weight="bold"),
                         text_color=p["text"]).pack(side="left", padx=16, pady=12)
            state = "● работает" if servers.is_running(srv) else ""
            ctk.CTkLabel(row, text=f"{CORE_LABELS.get(srv['core'], srv['core'])} · {srv['version']} {state}",
                          font=ctk.CTkFont(size=12),
                          text_color=p["ok"] if state else p["muted"]).pack(side="left", padx=4)
            ctk.CTkButton(row, text="Панель", width=100, height=30, fg_color=p["panel"],
                          hover_color=p["border"],
                          command=lambda s=srv: self._open_server(s)).pack(side="right", padx=12)

    def _ram_slider(self, parent, label: str, lo: int, hi: int, key: str) -> ctk.CTkSlider:
        p = self.p
        wrap = ctk.CTkFrame(parent, fg_color="transparent")
        wrap.pack(side="left", fill="x", expand=True, padx=(0, 12))
        head = ctk.CTkFrame(wrap, fg_color="transparent")
        head.pack(fill="x")
        ctk.CTkLabel(head, text=label, font=ctk.CTkFont(size=12),
                     text_color=p["muted"]).pack(side="left")
        val = ctk.CTkLabel(head, text=f"{lo} МБ", font=ctk.CTkFont(size=12),
                           text_color=p["text"])
        val.pack(side="right")
        sl = ctk.CTkSlider(wrap, from_=lo, to=hi, number_of_steps=(hi - lo) // 512,
                           progress_color=p["accent"], button_color=p["accent"],
                           button_hover_color=p["accent_hover"], fg_color=p["border"],
                           command=lambda v: val.configure(text=f"{int(v)} МБ"))
        sl.set(lo)
        sl.pack(fill="x", pady=(6, 0))
        sl._label = val  # type: ignore[attr-defined]
        return sl

    def _create_server(self) -> None:
        name = self.srv_name.get().strip()
        ver = self.srv_ver.get().strip()
        core_key = {v: k for k, v in CORE_LABELS.items()}[self.srv_core.get()]
        if not name or not ver:
            messagebox.showwarning("Сервер", "Заполните название и версию.")
            return
        if not self._core_ok(core_key, ver):
            self._warn_unsupported(core_key, ver)
            return
        mn = int(round(self.srv_min.get() / 512) * 512)  # type: ignore[attr-defined]
        mx = int(round(self.srv_max.get() / 512) * 512)  # type: ignore[attr-defined]
        srv = {"id": uuid4().hex[:8], "name": name, "core": core_key, "version": ver,
               "min_ram": mn, "max_ram": max(mx, mn), "port": 25565}
        self.cfg.setdefault("servers", []).append(srv)
        self.save()
        core.log(f"создан сервер «{name}» ({core_key} {ver})")
        self.srv_name.delete(0, "end")
        self._render_server_list()

    def _open_server(self, srv: dict) -> None:
        p, c = self.p, self.content
        for w in c.winfo_children():
            w.destroy()
        self.server_view = srv
        self._title(c, srv["name"])

        bar = ctk.CTkFrame(c, fg_color="transparent")
        bar.pack(fill="x", padx=20, pady=(0, 6))
        ctk.CTkButton(bar, text="← Назад", width=90, height=32, fg_color=p["card"],
                      hover_color=p["border"], command=self._render_server_list).pack(side="left", padx=(0, 6))
        mc = servers.mod_count(srv)
        ctk.CTkLabel(bar, text=f"{mc} модов добавлено" if mc else "моды не добавлены",
                     font=ctk.CTkFont(size=12), text_color=p["text"] if mc else p["muted"]
                     ).pack(side="left", padx=(0, 10))
        self.srv_status = ctk.CTkLabel(bar, text="", font=ctk.CTkFont(size=12), text_color=p["muted"])
        self.srv_status.pack(side="left", padx=8)
        self.srv_power_btn = ctk.CTkButton(bar, text="Запуск", width=110, height=32,
                                           fg_color=p["accent"], hover_color=p["accent_hover"],
                                           text_color="#14121f", command=lambda: self._toggle_server(srv))
        self.srv_power_btn.pack(side="right", padx=(6, 0))
        self.srv_restart_btn = ctk.CTkButton(bar, text="Рестарт", width=90, height=32,
                                             fg_color=p["card"], hover_color=p["border"],
                                             command=lambda: self._restart_server(srv))
        ctk.CTkButton(bar, text="Папка", width=80, height=32, fg_color=p["card"],
                      hover_color=p["border"],
                      command=lambda: core.open_folder(servers.server_dir(srv))).pack(side="right", padx=(6, 0))
        ctk.CTkButton(bar, text="Удалить", width=90, height=32, fg_color="transparent",
                      hover_color=p["border"], text_color=p["danger"],
                      command=lambda: self._delete_server(srv)).pack(side="right", padx=(6, 0))

        scroll = ctk.CTkScrollableFrame(c, fg_color="transparent")
        scroll.pack(fill="both", expand=True)

        self.srv_meter = Meter(scroll, p, "Нагрузка сервера", lambda s=srv: servers.pid(s),
                               extra=lambda s=srv: _server_extra(s))
        self.srv_meter.pack(fill="x", padx=20, pady=(0, 6))

        self.srv_console = ctk.CTkTextbox(scroll, corner_radius=12, fg_color="#0c0c14",
                                          border_color=p["border"], border_width=1,
                                          font=ctk.CTkFont(family="Consolas", size=12),
                                          text_color=p["muted"], state="disabled", wrap="word")
        self.srv_console.pack(fill="both", expand=True, padx=20, pady=(0, 6))
        self._render_console(srv)

        cmd_row = ctk.CTkFrame(scroll, fg_color="transparent")
        cmd_row.pack(fill="x", padx=20, pady=(0, 6))
        self.srv_cmd = ctk.CTkEntry(cmd_row, height=34, placeholder_text="команда для консоли, напр. list",
                                    fg_color=p["panel"], border_color=p["border"])
        self.srv_cmd.pack(side="left", fill="x", expand=True, padx=(0, 6))
        self.srv_cmd.bind("<Return>", lambda _e: self._send_command(srv))
        ctk.CTkButton(cmd_row, text="Отправить", width=110, height=34, fg_color=p["card"],
                      hover_color=p["border"], command=lambda: self._send_command(srv)).pack(side="left")

        props_card = self._card(scroll)
        props_card.pack(fill="x", padx=20, pady=(0, 8))
        props = servers.read_properties(srv)
        grid = ctk.CTkFrame(props_card, fg_color="transparent")
        grid.pack(fill="x", padx=16, pady=14)
        for i in range(4):
            grid.grid_columnconfigure(i, weight=1)

        def _label(r, c, text):
            ctk.CTkLabel(grid, text=text, font=ctk.CTkFont(size=12), text_color=p["muted"]).grid(
                row=r, column=c, sticky="w", padx=(0, 8) if c == 0 else 8)

        def _entry(r, c, default):
            e = ctk.CTkEntry(grid, height=32, fg_color=p["panel"], border_color=p["border"])
            e.insert(0, default)
            e.grid(row=r, column=c, sticky="ew", padx=8)
            return e

        _label(0, 0, "MOTD")
        self.p_motd = _entry(1, 0, props.get("motd", srv["name"]))
        _label(0, 1, "Порт")
        self.p_port = _entry(1, 1, props.get("server-port", str(srv.get("port", 25565))))
        _label(0, 2, "Сложность")
        self.p_diff = ctk.CTkOptionMenu(grid, height=32, values=DIFFICULTIES, fg_color=p["panel"],
                                        button_color=p["border"], dropdown_fg_color=p["panel"],
                                        dynamic_resizing=False)
        self.p_diff.set(props.get("difficulty", "normal"))
        self.p_diff.grid(row=1, column=2, sticky="ew", padx=8)
        _label(0, 3, "Online mode")
        self.p_online = ctk.CTkOptionMenu(grid, height=32, values=["true", "false"],
                                          fg_color=p["panel"], button_color=p["border"],
                                          dropdown_fg_color=p["panel"], dynamic_resizing=False)
        self.p_online.set(props.get("online-mode", "true"))
        self.p_online.grid(row=1, column=3, sticky="ew", padx=8)

        _label(2, 0, "Макс. игроков")
        self.p_maxplayers = _entry(3, 0, props.get("max-players", "20"))
        _label(2, 1, "Радиус обзора (чанк)")
        self.p_viewdist = _entry(3, 1, props.get("view-distance", "10"))
        _label(4, 1, "Радиус симуляции (чанк)")
        self.p_simdist = _entry(5, 1, props.get("simulation-distance", "10"))
        _label(2, 2, "Радиус защиты спавна")
        self.p_spawnprot = _entry(3, 2, props.get("spawn-protection", "16"))
        _label(2, 3, "Белый список")
        self.p_whitelist = ctk.CTkOptionMenu(grid, height=32, values=["true", "false"],
                                             fg_color=p["panel"], button_color=p["border"],
                                             dropdown_fg_color=p["panel"], dynamic_resizing=False)
        self.p_whitelist.set(props.get("white-list", "false"))
        self.p_whitelist.grid(row=3, column=3, sticky="ew", padx=8)

        _label(4, 0, "Режим игры")
        self.p_gamemode = ctk.CTkOptionMenu(grid, height=32, values=GAMEMODES, fg_color=p["panel"],
                                            button_color=p["border"], dropdown_fg_color=p["panel"],
                                            dynamic_resizing=False)
        self.p_gamemode.set(props.get("gamemode", "survival"))
        self.p_gamemode.grid(row=5, column=0, sticky="ew", padx=8)
        _label(4, 2, "Автосохранение (тики)")
        self.p_autosave = _entry(5, 2, props.get("auto-save-interval", "6000"))
        _label(4, 3, "PvP")
        self.p_pvp = ctk.CTkOptionMenu(grid, height=32, values=["true", "false"],
                                       fg_color=p["panel"], button_color=p["border"],
                                       dropdown_fg_color=p["panel"], dynamic_resizing=False)
        self.p_pvp.set(props.get("pvp", "true"))
        self.p_pvp.grid(row=5, column=3, sticky="ew", padx=8)

        ctk.CTkButton(grid, text="Сохранить", height=32, fg_color=p["panel"],
                      hover_color=p["border"], command=lambda: self._save_props(srv)).grid(
            row=8, column=0, columnspan=4, sticky="ew", pady=(10, 0))

        # Mod config editor (non-vanilla cores only)
        if srv.get("core", "vanilla") != "vanilla":
            mod_card = self._card(scroll)
            mod_card.pack(fill="x", padx=20, pady=(0, 16))
            hdr = ctk.CTkFrame(mod_card, fg_color="transparent")
            hdr.pack(fill="x", padx=16, pady=(12, 4))
            ctk.CTkLabel(hdr, text="Конфиги модов", font=ctk.CTkFont(size=13, weight="bold"),
                         text_color=p["text"]).pack(side="left")
            ctk.CTkLabel(hdr, text="(TOML / JSON)", font=ctk.CTkFont(size=11),
                         text_color=p["muted"]).pack(side="left", padx=6)
            mod_files = servers.mod_configs(srv)
            cfg_frame = ctk.CTkFrame(mod_card, fg_color="transparent")
            cfg_frame.pack(fill="x", padx=16, pady=(0, 10))

            if mod_files:
                rel_names = [str(f.relative_to(servers.server_dir(srv))) for f in mod_files]

                # Выбор конфига сверху — тот же поиск-попап, что и выбор версии
                self.mod_file_menu = VersionPicker(
                    cfg_frame, p, rel_names,
                    on_change=lambda name: self._load_mod_config(srv, name),
                    placeholder="Поиск конфига…")
                self.mod_file_menu.pack(fill="x", pady=(0, 8))

                # Редактор снизу, на всю ширину и высоту
                self.mod_editor = ctk.CTkTextbox(
                    cfg_frame,
                    height=240,
                    fg_color="#0c0c14",
                    border_color=p["border"],
                    border_width=1,
                    font=ctk.CTkFont(family="Consolas", size=15),
                    text_color=p["text"],
                    wrap="none"
                )
                self.mod_editor.pack(
                    fill="both",
                    expand=True,
                    pady=(0, 8)
                )

                self.mod_files_map = {
                    n: f for n, f in zip(rel_names, mod_files)
                }

                self._load_mod_config(srv, rel_names[0])

                # Кнопка сохранения внизу
                def _save_mod_cfg(_=None):
                    key = self.mod_file_menu.get()
                    f = self.mod_files_map.get(key)
                    if f:
                        f.write_text(
                            self.mod_editor.get("1.0", "end-1c"),
                            encoding="utf-8"
                        )
                        core.log(f"конфиг модов сохранён: {key}")

                ctk.CTkButton(
                    cfg_frame,
                    text="Сохранить конфиг",
                    height=32,
                    fg_color=p["panel"],
                    hover_color=p["border"],
                    command=_save_mod_cfg
                ).pack(fill="x")

            else:
                ctk.CTkLabel(mod_card, text="Конфиги модов появятся после первого запуска сервера",
                             text_color=p["muted"], font=ctk.CTkFont(size=12)).pack(
                    anchor="w", padx=16, pady=8)

    def _load_mod_config(self, srv: dict, name: str) -> None:
        f = self.mod_files_map.get(name)
        if not f:
            return
        self.mod_file_menu.set(name)
        try:
            text = f.read_text(encoding="utf-8", errors="replace")
        except Exception:
            text = "(ошибка чтения файла)"
        self.mod_editor.configure(state="normal")
        self.mod_editor.delete("1.0", "end")
        self.mod_editor.insert("end", text)

    def _render_console(self, srv: dict) -> None:
        self.srv_console.configure(state="normal")
        self.srv_console.delete("1.0", "end")
        self.srv_console.insert("end", "\n".join(self.console_buffers.get(srv["id"], deque())))
        self.srv_console.see("end")
        self.srv_console.configure(state="disabled")

    def _append_console(self, srv: dict, line: str) -> None:
        buf = self.console_buffers.setdefault(srv["id"], deque(maxlen=2000))
        buf.append(line)

        def push() -> None:
            if getattr(self, "server_view", None) is srv and hasattr(self, "srv_console"):
                self.srv_console.configure(state="normal")
                self.srv_console.insert("end", line + "\n")
                self.srv_console.see("end")
                self.srv_console.configure(state="disabled")
                self._refresh_server_status(srv)

        self.after(0, push)

    def _refresh_server_status(self, srv: dict) -> None:
        # winfo_exists — иначе после ухода со страницы сервера опрос падал в TclError
        if (getattr(self, "server_view", None) is srv and hasattr(self, "srv_status")
                and self.srv_status.winfo_exists()):
            alive = servers.is_running(srv)
            self.srv_status.configure(text="работает" if alive else "остановлен",
                                      text_color=self.p["ok"] if alive else self.p["muted"])
            p = self.p
            if hasattr(self, "srv_power_btn"):
                self.srv_power_btn.configure(
                    text="Стоп" if alive else "Запуск",
                    fg_color=p["card"] if alive else p["accent"],
                    hover_color=p["border"] if alive else p["accent_hover"],
                    text_color=p["danger"] if alive else "#14121f")
            if hasattr(self, "srv_restart_btn"):
                shown = bool(self.srv_restart_btn.winfo_ismapped())
                if alive and not shown:
                    self.srv_restart_btn.pack(side="right", padx=(6, 0))
                elif not alive and shown:
                    self.srv_restart_btn.pack_forget()

    def _toggle_server(self, srv: dict) -> None:
        if servers.is_running(srv):
            servers.stop(srv)
            self.srv_status.configure(text="останавливается…", text_color=self.p["muted"])
        else:
            self._start_server(srv)

    def _restart_server(self, srv: dict) -> None:
        if not servers.is_running(srv):
            return
        self.srv_status.configure(text="перезапуск…", text_color=self.p["muted"])

        def work() -> None:
            servers.stop(srv)
            for _ in range(120):
                if not servers.is_running(srv):
                    break
                time.sleep(0.5)
            else:
                servers.kill(srv)
                time.sleep(1)
            self.after(0, lambda: self._start_server(srv))

        threading.Thread(target=work, daemon=True).start()

    def _start_server(self, srv: dict) -> None:
        if servers.is_running(srv):
            return
        self.srv_power_btn.configure(state="disabled", text="Запуск…")

        def work() -> None:
            try:
                servers.start(srv, lambda line, s=srv: self._append_console(s, line))
                self.after(0, lambda: (self.srv_power_btn.configure(state="normal"),
                                       self._refresh_server_status(srv)))
            except Exception as exc:
                self.after(0, lambda m=str(exc): self._server_failed(m))

        threading.Thread(target=work, daemon=True).start()

    def _server_failed(self, msg: str) -> None:
        core.log(f"сервер: {msg}")
        if hasattr(self, "srv_power_btn"):
            self.srv_power_btn.configure(state="normal")
        if getattr(self, "server_view", None):
            self._refresh_server_status(self.server_view)
        messagebox.showerror("Ошибка сервера", msg)

    def _send_command(self, srv: dict) -> None:
        text = self.srv_cmd.get().strip()
        if not text:
            return
        self._append_console(srv, f"> {text}")
        try:
            servers.command(srv, text)
        except OSError:
            self._append_console(srv, "[нет активного сервера]")
        self.srv_cmd.delete(0, "end")

    def _save_props(self, srv: dict) -> None:
        port = self.p_port.get().strip()
        servers.write_properties(srv, {
            "motd": self.p_motd.get().strip() or srv["name"],
            "server-port": port if port.isdigit() else "25565",
            "difficulty": self.p_diff.get(),
            "online-mode": self.p_online.get(),
            "max-players": self.p_maxplayers.get().strip() or "20",
            "view-distance": self.p_viewdist.get().strip() or "10",
            "simulation-distance": self.p_simdist.get().strip() or "10",
            "spawn-protection": self.p_spawnprot.get().strip() or "16",
            "white-list": self.p_whitelist.get(),
            "gamemode": self.p_gamemode.get(),
            "auto-save-interval": self.p_autosave.get().strip() or "6000",
            "pvp": self.p_pvp.get(),
        })
        srv["port"] = int(port) if port.isdigit() else 25565
        self.save()
        core.log(f"настройки сервера «{srv['name']}» сохранены")

    def _delete_server(self, srv: dict) -> None:
        if not messagebox.askyesno("Удаление", f"Удалить сервер «{srv['name']}» и его мир?"):
            return
        servers.remove(srv)
        self.cfg["servers"] = [s for s in self.cfg.get("servers", []) if s["id"] != srv["id"]]
        self.console_buffers.pop(srv["id"], None)
        self.save()
        self._render_server_list()

    # --- settings ----------------------------------------------------------

    def _page_settings(self) -> None:
        p, c = self.p, self.content
        self._title(c, "Настройки")

        card = self._card(c)
        card.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(card, text="Память", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(14, 6))

        ram = ctk.CTkFrame(card, fg_color="transparent")
        ram.pack(fill="x", padx=16)
        lim = core.ram_limit_mb()
        self.set_min = self._ram_slider(ram, "Минимум", 512, lim, "min")
        self.set_max = self._ram_slider(ram, "Максимум", 1024, lim, "max")
        self.set_min.set(self.cfg["min_ram_mb"])
        self.set_max.set(self.cfg["max_ram_mb"])
        self.set_min._label.configure(text=f"{self.cfg['min_ram_mb']} MB")
        self.set_max._label.configure(text=f"{self.cfg['max_ram_mb']} MB")
        self.set_min.configure(command=lambda v: self._set_ram("min", v))
        self.set_max.configure(command=lambda v: self._set_ram("max", v))

        ctk.CTkLabel(card, text="", height=6).pack()
        ctk.CTkLabel(card, text="Оформление", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(6, 6))
        theme_row = ctk.CTkFrame(card, fg_color="transparent")
        theme_row.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkLabel(theme_row, text="Цветовая схема", font=ctk.CTkFont(size=13),
                     text_color=p["muted"]).pack(side="left")
        self.theme_menu = ctk.CTkOptionMenu(theme_row, width=170, height=34,
                                            values=theme.SCHEME_NAMES, fg_color=p["panel"],
                                            button_color=p["border"], dropdown_fg_color=p["panel"],
                                            dynamic_resizing=False, command=self._set_theme)
        self.theme_menu.set(self.cfg["theme"])
        self.theme_menu.pack(side="right")

        card2 = self._card(c)
        card2.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(card2, text="При запуске игры", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(14, 6))
        beh_row = ctk.CTkFrame(card2, fg_color="transparent")
        beh_row.pack(fill="x", padx=16, pady=(0, 14))
        ctk.CTkLabel(beh_row, text="Поведение лаунчера", font=ctk.CTkFont(size=13),
                     text_color=p["muted"]).pack(side="left")
        self.beh_menu = ctk.CTkOptionMenu(beh_row, width=200, height=34,
                                          values=list(BEHAVIOURS), fg_color=p["panel"],
                                          button_color=p["border"], dropdown_fg_color=p["panel"],
                                          dynamic_resizing=False, command=self._set_behaviour)
        self.beh_menu.set(BEHAVIOURS_REV.get(self.cfg["on_launch"], "Скрыть окно"))
        self.beh_menu.pack(side="right")

        card3 = self._card(c)
        card3.pack(fill="x", padx=20, pady=6)
        ctk.CTkLabel(card3, text="Данные", font=ctk.CTkFont(size=15, weight="bold"),
                     text_color=p["text"]).pack(anchor="w", padx=16, pady=(14, 4))
        ctk.CTkLabel(card3, text=str(paths.ROOT), font=ctk.CTkFont(size=12),
                     text_color=p["muted"]).pack(anchor="w", padx=16, pady=(0, 8))

        buttons_frame = ctk.CTkFrame(card3, fg_color="transparent")
        buttons_frame.pack(fill="x", padx=16, pady=(0, 14))

        buttons_frame.grid_columnconfigure(0, weight=1)
        buttons_frame.grid_columnconfigure(1, weight=1)

        ctk.CTkButton(
            buttons_frame,
            text="Открыть папку данных",
            height=34,
            fg_color=p["panel"],
            hover_color=p["border"],
            command=lambda: core.open_folder(paths.ROOT)
        ).grid(row=0, column=0, sticky="ew", padx=(0, 4))

        ctk.CTkButton(
            buttons_frame,
            text="Удалить данные",
            height=34,
            fg_color=p["panel"],
            hover_color=p["border"],
            text_color=p["danger"],
            command=self._wipe_data
        ).grid(row=0, column=1, sticky="ew", padx=(4, 0))

    def _wipe_data(self) -> None:
        if not messagebox.askyesno("Удалить данные",
                                   "Удалить все данные лаунчера?\n"
                                   "Профили, серверы, скачанные версии и Java будут стёрты."):
            return
        for child in paths.ROOT.iterdir():
            try:
                shutil.rmtree(child) if child.is_dir() else child.unlink()
            except OSError:
                pass  # ponytail: файлы, занятые запущенной игрой/сервером, остаются до перезапуска
        for d in (paths.GAME, paths.JAVA, paths.SERVERS, paths.LOGS):
            d.mkdir(parents=True, exist_ok=True)
        self.cfg = dict(paths.DEFAULTS)
        self.save()
        self.p = theme.palette(self.cfg["theme"])
        self._rebuild(full=True)
        self._apply_alpha()
        messagebox.showinfo("Данные лаунчера", "Данные лаунчера очищены")

    def _set_ram(self, which: str, value: float) -> None:
        value = int(round(value / 512) * 512)
        value = max(512, min(value, core.ram_limit_mb()))
        if which == "min":
            value = min(value, self.cfg["max_ram_mb"])
            self.cfg["min_ram_mb"] = value
            slider = self.set_min
        else:
            value = max(value, self.cfg["min_ram_mb"])
            self.cfg["max_ram_mb"] = value
            slider = self.set_max
        slider.set(value)
        slider._label.configure(text=f"{value} МБ")  # type: ignore[attr-defined]
        self.save()

    def _set_theme(self, name: str) -> None:
        self.cfg["theme"] = name
        self.save()
        self.p = theme.palette(name)
        self._rebuild(full=True)
        self._apply_alpha()

    def _apply_alpha(self) -> None:
        # ponytail: real blur needs win32 acrylic compositing; alpha is the cheap approximation
        try:
            self.attributes("-alpha", 0.95 if self.cfg["theme"] == "Night Sky" else 1.0)
        except Exception:
            pass

    def _set_behaviour(self, label: str) -> None:
        self.cfg["on_launch"] = BEHAVIOURS[label]
        self.save()


def run() -> None:
    app = App()
    app.mainloop()
