"""Simple flat bar charts for the year-in-review screen."""
from __future__ import annotations

import tkinter as tk
from typing import Sequence

from . import formatting, theme

class MonthChart(tk.Canvas):
    def __init__(self, master: tk.Misc, bg: str | None = None, height: int = 170):
        self._plays: list[int] = [0] * 12
        super().__init__(master, height=height, bg=bg or theme.PANEL,
                         highlightthickness=0, bd=0, takefocus=0)
        self.bind("<Configure>", lambda _e: self._redraw())

    def set_data(self, plays: Sequence[int], seconds: Sequence[float] | None = None) -> None:
        self._plays = list(plays)[:12] + [0] * max(0, 12 - len(plays))
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 10:
            return
        top, bottom = 18, height - 26
        baseline = bottom
        self.create_line(8, baseline, width - 8, baseline, fill=theme.BORDER)
        peak = max(self._plays) if any(self._plays) else 0
        slot = (width - 16) / 12
        bar_w = max(6, min(22, int(slot * 0.5)))
        for index, value in enumerate(self._plays):
            cx = 8 + slot * index + slot / 2
            ratio = value / peak if peak else 0
            if value:
                bar_h = max(3, ratio * (bottom - top))
                color = theme.ACCENT if value == peak else theme.BAR
                self.create_line(cx, baseline - 3, cx, baseline - 3 - bar_h,
                                 fill=color, width=bar_w)
            self.create_text(cx, baseline + 13, text=formatting.month_name(index),
                             font=theme.font(8), fill=theme.MUTED)
            if value == peak and peak:
                self.create_text(cx, baseline - bar_h - 9, text=f"{value:,}",
                                 font=theme.font(8, "bold"), fill=theme.ACCENT)


class HourChart(tk.Canvas):
    def __init__(self, master: tk.Misc, bg: str | None = None, height: int = 120):
        self._plays: list[int] = [0] * 24
        super().__init__(master, height=height, bg=bg or theme.PANEL,
                         highlightthickness=0, bd=0, takefocus=0)
        self.bind("<Configure>", lambda _e: self._redraw())

    def set_data(self, plays: Sequence[int]) -> None:
        self._plays = list(plays)[:24] + [0] * max(0, 24 - len(plays))
        self._redraw()

    def _redraw(self) -> None:
        self.delete("all")
        width = self.winfo_width()
        height = self.winfo_height()
        if width <= 10:
            return
        top, bottom = 12, height - 24
        peak = max(self._plays) if any(self._plays) else 0
        slot = (width - 8) / 24
        bar_w = max(3, min(11, int(slot * 0.55)))
        self.create_line(6, bottom, width - 6, bottom, fill=theme.BORDER)
        for hour, value in enumerate(self._plays):
            cx = 4 + slot * hour + slot / 2
            if value:
                ratio = value / peak if peak else 0
                bar_h = max(3, ratio * (bottom - top))
                color = theme.ACCENT if value == peak else theme.BAR
                self.create_line(cx, bottom - 2, cx, bottom - 2 - bar_h,
                                 fill=color, width=bar_w)
        for hour in (0, 6, 12, 18):
            cx = 4 + slot * hour + slot / 2
            label = {0: "12a", 6: "6a", 12: "12p", 18: "6p"}[hour]
            self.create_text(cx, bottom + 12, text=label, font=theme.font(8),
                             fill=theme.MUTED)
