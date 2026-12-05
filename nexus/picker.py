"""Попап-выбор версии: кнопка + всплывающая панель с поиском и прокруткой."""
from __future__ import annotations

import customtkinter as ctk


class VersionPicker(ctk.CTkFrame):
    """ctk.CTkComboBox растягивает дропдаун на весь экран и не листается колесом."""

    def __init__(self, parent, p: dict, values, on_change=None, placeholder="Поиск версии…") -> None:
        super().__init__(parent, fg_color="transparent")
        self.p, self.values, self.on_change = p, list(values), on_change
        self.placeholder = placeholder
        self.value = self.values[0] if self.values else ""
        self.popup = None
        self.btn = ctk.CTkButton(self, text=self.value or "—", height=38, anchor="w",
                                 fg_color=p["panel"], hover_color=p["border"],
                                 text_color=p["text"], font=ctk.CTkFont(size=13),
                                 command=self.open)
        self.btn.pack(fill="x")

    def get(self) -> str:
        return self.value

    def set(self, value: str) -> None:
        self.value = value
        if self.btn.winfo_exists():
            self.btn.configure(text=value or "—")

    def configure_values(self, values) -> None:
        self.values = list(values)
        if self.value not in self.values:
            self.set(self.values[0] if self.values else "")

    def open(self) -> None:
        if self.popup is not None and self.popup.winfo_exists():
            self._close()
            return
        p = self.p
        win = ctk.CTkToplevel(self)
        self.popup = win
        win.overrideredirect(True)
        win.configure(fg_color=p["border"])
        win.attributes("-topmost", True)

        inner = ctk.CTkFrame(win, fg_color=p["panel"], corner_radius=10)
        inner.pack(fill="both", expand=True, padx=1, pady=1)

        search = ctk.CTkEntry(inner, height=32, placeholder_text=self.placeholder,
                              fg_color=p["card"], border_color=p["border"],
                              font=ctk.CTkFont(size=12))
        search.pack(fill="x", padx=8, pady=(8, 4))

        box = ctk.CTkScrollableFrame(inner, fg_color="transparent", height=280)
        box.pack(fill="both", expand=True, padx=4, pady=(0, 8))
        canvas = box._parent_canvas

        rows: list = []

        def fill(query: str = "") -> None:
            for w in rows:
                w.destroy()
            rows.clear()
            q = query.strip().lower()
            shown = [v for v in self.values if q in v.lower()][:200]
            if not shown:
                lbl = ctk.CTkLabel(box, text="ничего не найдено", text_color=p["muted"],
                                   font=ctk.CTkFont(size=12))
                lbl.pack(anchor="w", padx=10, pady=6)
                rows.append(lbl)
                return
            for v in shown:
                selected = v == self.value
                b = ctk.CTkButton(box, text=v, height=30, anchor="w", corner_radius=6,
                                  fg_color=p["accent"] if selected else "transparent",
                                  hover_color=p["card"],
                                  text_color="#14121f" if selected else p["text"],
                                  font=ctk.CTkFont(size=12),
                                  command=lambda x=v: self._pick(x))
                b.pack(fill="x", pady=1)
                rows.append(b)
            canvas.yview_moveto(0)

        def on_wheel(event) -> None:
            canvas.yview_scroll(int(-event.delta / 120), "units")

        search.bind("<KeyRelease>", lambda _e: fill(search.get()))
        for w in (box, canvas):
            w.bind("<MouseWheel>", on_wheel)

        fill()

        bx = self.btn.winfo_rootx()
        by = self.btn.winfo_rooty() + self.btn.winfo_height() + 2
        width = max(260, self.btn.winfo_width())
        h = 380
        if by + h > win.winfo_screenheight():
            by = max(0, self.btn.winfo_rooty() - h - 2)
        win.geometry(f"{width}x{h}+{bx}+{by}")
        win.update_idletasks()

        # Клик мимо панели закрывает её. <FocusOut> не годится: окно без рамки
        # не держит фокус, и любой клик внутри убивал панель до выбора.
        def on_click(event) -> None:
            x0, y0 = win.winfo_rootx(), win.winfo_rooty()
            if not (x0 <= event.x_root <= x0 + win.winfo_width()
                    and y0 <= event.y_root <= y0 + win.winfo_height()):
                self._close()

        win.bind("<Button-1>", on_click, add="+")
        win.bind("<Escape>", lambda _e: self._close())
        search.focus_set()
        try:
            win.grab_set()
        except Exception:
            pass

    def _close(self) -> None:
        win = self.popup
        self.popup = None
        if win is not None and win.winfo_exists():
            try:
                win.grab_release()
            except Exception:
                pass
            win.destroy()

    def _pick(self, value: str) -> None:
        self.set(value)
        if self.on_change is not None:
            self.on_change(value)
        self._close()
