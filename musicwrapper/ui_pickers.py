"""Small themed popups for choosing a recurring date and a time of day."""
from __future__ import annotations

import calendar
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Callable

from . import theme
from .ui_controls import RoundButton

# The calendar only returns a month and day, so a leap year keeps February 29
# selectable without showing a confusing year in the recurring schedule.
_REFERENCE_YEAR = 2024
_WEEKDAYS = ("Su", "Mo", "Tu", "We", "Th", "Fr", "Sa")
_MONTHS = tuple(calendar.month_name)


class _PickerPopup(tk.Toplevel):
    """A borderless popup that closes on Escape or a click outside."""

    def __init__(self, anchor: tk.Misc):
        super().__init__(anchor.winfo_toplevel())
        self._anchor = anchor
        self._closed = False
        self.withdraw()
        self.overrideredirect(True)
        try:
            self.transient(anchor.winfo_toplevel())
        except tk.TclError:
            pass
        self.configure(bg=theme.BORDER)
        shell = tk.Frame(self, bg=theme.BORDER)
        shell.pack(fill="both", expand=True)
        self.body = tk.Frame(shell, bg=theme.PANEL)
        self.body.pack(fill="both", expand=True, padx=1, pady=1)
        self.bind("<Escape>", lambda _event: self.close())
        self.bind("<Button-1>", self._outside_click, add="+")
        self.bind("<FocusOut>", self._focus_out, add="+")

    def _show(self) -> None:
        self.update_idletasks()
        width = max(self.winfo_reqwidth(), 160)
        height = max(self.winfo_reqheight(), 60)
        screen_w = self.winfo_screenwidth()
        screen_h = self.winfo_screenheight()
        x = self._anchor.winfo_rootx()
        y = self._anchor.winfo_rooty() + self._anchor.winfo_height() + 4
        if x + width > screen_w - 8:
            x = screen_w - width - 8
        if y + height > screen_h - 8:
            y = self._anchor.winfo_rooty() - height - 4
        x = max(8, x)
        y = max(8, y)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.deiconify()
        self.lift()
        try:
            self.grab_set()
        except tk.TclError:
            pass
        self.focus_force()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _outside_click(self, event) -> None:
        x = event.x_root - self.winfo_rootx()
        y = event.y_root - self.winfo_rooty()
        if not (0 <= x < self.winfo_width() and 0 <= y < self.winfo_height()):
            self.close()

    def _focus_out(self, _event) -> None:
        self.after(30, self._check_focus)

    def _check_focus(self) -> None:
        if self._closed:
            return
        try:
            focused = self.focus_displayof()
        except tk.TclError:
            focused = None
        if focused is None:
            self.close()
            return
        try:
            if focused.winfo_toplevel() is not self:
                self.close()
        except tk.TclError:
            self.close()


class DatePickerPopup(_PickerPopup):
    """A compact month grid that returns a recurring month and day."""

    def __init__(self, anchor: tk.Misc, month: int, day: int,
                 on_pick: Callable[[int, int], None]):
        super().__init__(anchor)
        self._month = month if 1 <= month <= 12 else 1
        self._selected_month = self._month
        self._selected_day = day
        self._on_pick = on_pick
        self.body.configure(padx=12, pady=10)
        self._build()
        self._render_days()
        self._show()

    def _build(self) -> None:
        header = tk.Frame(self.body, bg=theme.PANEL)
        header.pack(fill="x")
        self._nav_button(header, "\u2039", lambda: self._shift(-1)).pack(side="left")
        self.month_label = tk.Label(
            header, text="", bg=theme.PANEL, fg=theme.TEXT,
            font=theme.font(11, "bold", display=True), bd=0,
            highlightthickness=0,
        )
        self.month_label.pack(side="left", expand=True)
        self._nav_button(header, "\u203a", lambda: self._shift(1)).pack(side="right")

        tk.Label(
            self.body, text="Repeats every year", bg=theme.PANEL,
            fg=theme.MUTED, font=theme.font(8), bd=0, highlightthickness=0,
        ).pack(pady=(1, 6))

        weekdays = tk.Frame(self.body, bg=theme.PANEL)
        weekdays.pack()
        for index, name in enumerate(_WEEKDAYS):
            tk.Label(
                weekdays, text=name, bg=theme.PANEL, fg=theme.MUTED,
                font=theme.font(8, "bold"), width=3, bd=0,
                highlightthickness=0,
            ).grid(row=0, column=index, padx=0, pady=(0, 2))

        self._days = tk.Frame(self.body, bg=theme.PANEL)
        self._days.pack()

    def _nav_button(self, parent: tk.Misc, text: str, command) -> tk.Button:
        return tk.Button(
            parent, text=text, command=command, width=2, bd=0, relief="flat",
            overrelief="flat", bg=theme.PANEL, fg=theme.TEXT_SOFT,
            activebackground=theme.BUTTON_HOVER, activeforeground=theme.TEXT,
            font=theme.font(13, "bold", display=True), cursor="hand2",
            highlightthickness=0, takefocus=0,
        )

    def _shift(self, delta: int) -> None:
        self._month = (self._month - 1 + delta) % 12 + 1
        self._render_days()

    def _render_days(self) -> None:
        self.month_label.configure(text=_MONTHS[self._month])
        for child in self._days.winfo_children():
            child.destroy()
        weeks = calendar.Calendar(firstweekday=6).monthdayscalendar(
            _REFERENCE_YEAR, self._month
        )
        while len(weeks) < 6:
            weeks.append([0] * 7)
        today = datetime.now()
        for row, week in enumerate(weeks):
            for column, day in enumerate(week):
                if not day:
                    tk.Label(
                        self._days, text="", bg=theme.PANEL, width=3,
                        bd=0, highlightthickness=0,
                    ).grid(row=row, column=column, padx=0, pady=0)
                    continue
                selected = (
                    self._month == self._selected_month
                    and day == self._selected_day
                )
                is_today = day == today.day and self._month == today.month
                background = (
                    theme.ACCENT if selected
                    else theme.ACCENT_SOFT if is_today
                    else theme.PANEL
                )
                foreground = theme.WHITE if selected else theme.TEXT
                tk.Button(
                    self._days, text=str(day), width=3, bd=0, relief="flat",
                    overrelief="flat", bg=background, fg=foreground,
                    activebackground=theme.ACCENT_HOVER if selected else theme.SELECT,
                    activeforeground=theme.WHITE if selected else theme.TEXT,
                    font=theme.font(9, "bold" if selected else "normal"),
                    cursor="hand2", highlightthickness=0, takefocus=0,
                    command=lambda picked=day: self._pick(picked),
                ).grid(row=row, column=column, padx=0, pady=0)

    def _pick(self, day: int) -> None:
        try:
            self._on_pick(self._month, day)
        finally:
            self.close()


class TimePickerPopup(_PickerPopup):
    """A minute-of-day slider with a small stepper for exact minutes."""

    def __init__(self, anchor: tk.Misc, hour: int, minute: int,
                 on_pick: Callable[[int, int], None]):
        super().__init__(anchor)
        self._hour = hour if 0 <= hour <= 23 else 0
        self._minute = minute if 0 <= minute <= 59 else 0
        self._on_pick = on_pick
        self._value = tk.DoubleVar(value=float(self._hour * 60 + self._minute))
        self.body.configure(padx=16, pady=12)
        self._build()
        self._show()
        try:
            self.scale.focus_set()
        except tk.TclError:
            pass

    def _build(self) -> None:
        tk.Label(
            self.body, text="Set time", bg=theme.PANEL, fg=theme.MUTED,
            font=theme.font(8, "bold"), bd=0, highlightthickness=0,
        ).pack(anchor="w")

        row = tk.Frame(self.body, bg=theme.PANEL)
        row.pack(fill="x", pady=(2, 0))
        RoundButton(
            row, text="\u2212", command=lambda: self._nudge(-1),
            kind="normal", surface=theme.PANEL, radius=6,
        ).pack(side="left")
        self.time_label = tk.Label(
            row, text=self._format(), bg=theme.PANEL, fg=theme.TEXT,
            font=theme.font(20, "bold", display=True), bd=0,
            highlightthickness=0,
        )
        self.time_label.pack(side="left", expand=True)
        RoundButton(
            row, text="+", command=lambda: self._nudge(1),
            kind="normal", surface=theme.PANEL, radius=6,
        ).pack(side="right")

        self.scale = ttk.Scale(
            self.body, from_=0, to=1439, orient="horizontal",
            variable=self._value, command=self._on_scale,
            style="Horizontal.TScale", length=300,
        )
        self.scale.pack(fill="x", pady=(6, 0))

        ticks = tk.Frame(self.body, bg=theme.PANEL)
        ticks.pack(fill="x")
        for text in ("00:00", "06:00", "12:00", "18:00", "23:59"):
            tk.Label(
                ticks, text=text, bg=theme.PANEL, fg=theme.FAINT,
                font=theme.font(7), bd=0, highlightthickness=0,
            ).pack(side="left", expand=True)

        actions = tk.Frame(self.body, bg=theme.PANEL)
        actions.pack(fill="x", pady=(12, 0))
        RoundButton(
            actions, text="Cancel", command=self.close, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="right")
        RoundButton(
            actions, text="Set time", command=self._confirm, kind="accent",
            surface=theme.PANEL, radius=8,
        ).pack(side="right", padx=(0, 6))

    def _format(self) -> str:
        return f"{self._hour:02d}:{self._minute:02d}"

    def _apply(self, total: int) -> None:
        total = max(0, min(1439, int(total)))
        self._hour, self._minute = divmod(total, 60)
        self.time_label.configure(text=self._format())

    def _on_scale(self, raw) -> None:
        try:
            self._apply(round(float(raw)))
        except (TypeError, ValueError):
            pass

    def _nudge(self, delta: int) -> None:
        total = max(0, min(1439, self._hour * 60 + self._minute + delta))
        self._value.set(float(total))
        self.scale.set(total)
        self._apply(total)

    def _confirm(self) -> None:
        try:
            self._on_pick(self._hour, self._minute)
        finally:
            self.close()
