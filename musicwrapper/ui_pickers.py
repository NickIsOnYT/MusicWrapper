"""Small themed popups for choosing a recurring date and a time of day."""
from __future__ import annotations

import calendar
import colorsys
import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Callable

from PIL import Image, ImageTk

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
                    theme.ACCENT_BUTTON if selected
                    else theme.ACCENT_SOFT if is_today
                    else theme.PANEL
                )
                foreground = (
                    theme.ACCENT_BUTTON_TEXT if selected else theme.TEXT
                )
                tk.Button(
                    self._days, text=str(day), width=3, bd=0, relief="flat",
                    overrelief="flat", bg=background, fg=foreground,
                    activebackground=(
                        theme.ACCENT_BUTTON_HOVER if selected else theme.SELECT
                    ),
                    activeforeground=(
                        theme.ACCENT_BUTTON_TEXT if selected else theme.TEXT
                    ),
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


class ColorPickerPopup(_PickerPopup):
    """A compact HSV picker with a saturation/value square and hue strip."""

    _SV_WIDTH = 196
    _SV_HEIGHT = 138
    _HUE_HEIGHT = 16

    def __init__(self, anchor: tk.Misc, color: str,
                 on_pick: Callable[[str], None],
                 title: str = "Accent colour"):
        super().__init__(anchor)
        self._on_pick = on_pick
        self._title = title
        self._hue, self._saturation, self._value = self._from_hex(color)
        self._sv_photo: ImageTk.PhotoImage | None = None
        self._hue_photo: ImageTk.PhotoImage | None = None
        self._sv_markers: list[int] = []
        self._hue_marker: int | None = None
        self.body.configure(padx=12, pady=10)
        self._build()
        self._render_hue()
        self._render_sv()
        self._update_preview()
        self._show()

    @staticmethod
    def _from_hex(color: str) -> tuple[float, float, float]:
        normalised = theme.normalise_hex(color) or theme.DEFAULT_ACCENT
        red = int(normalised[1:3], 16) / 255.0
        green = int(normalised[3:5], 16) / 255.0
        blue = int(normalised[5:7], 16) / 255.0
        return colorsys.rgb_to_hsv(red, green, blue)

    def _hex(self) -> str:
        red, green, blue = colorsys.hsv_to_rgb(
            self._hue, self._saturation, self._value
        )
        return "#{0:02x}{1:02x}{2:02x}".format(
            round(red * 255), round(green * 255), round(blue * 255)
        )

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        tk.Label(
            self.body, text=self._title, bg=theme.PANEL, fg=theme.MUTED,
            font=theme.font(8, "bold"), bd=0, highlightthickness=0,
        ).pack(anchor="w")

        self.sv_canvas = tk.Canvas(
            self.body, width=self._SV_WIDTH, height=self._SV_HEIGHT,
            bg=theme.PANEL, bd=0, highlightthickness=1,
            highlightbackground=theme.BORDER, cursor="hand2",
        )
        self.sv_canvas.pack(pady=(5, 8))
        self.sv_canvas.bind("<Button-1>", self._sv_click)
        self.sv_canvas.bind("<B1-Motion>", self._sv_drag)

        self.hue_canvas = tk.Canvas(
            self.body, width=self._SV_WIDTH, height=self._HUE_HEIGHT,
            bg=theme.PANEL, bd=0, highlightthickness=1,
            highlightbackground=theme.BORDER, cursor="hand2",
        )
        self.hue_canvas.pack()
        self.hue_canvas.bind("<Button-1>", self._hue_click)
        self.hue_canvas.bind("<B1-Motion>", self._hue_drag)

        preview = tk.Frame(self.body, bg=theme.PANEL)
        preview.pack(fill="x", pady=(10, 0))
        self.swatch = tk.Canvas(
            preview, width=46, height=24, bd=0, highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        self.swatch.pack(side="left")
        self._hex_var = tk.StringVar()
        self.hex_entry = ttk.Entry(
            preview, textvariable=self._hex_var, width=9,
            font=theme.mono(9),
        )
        self.hex_entry.pack(side="left", padx=(8, 0))
        self.hex_entry.bind("<Return>", self._commit_hex)
        self.hex_entry.bind("<FocusOut>", self._commit_hex)
        self.hex_entry.bind("<KeyRelease>", self._preview_hex)

        actions = tk.Frame(self.body, bg=theme.PANEL)
        actions.pack(fill="x", pady=(12, 0))
        RoundButton(
            actions, text="Cancel", command=self.close, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="right")
        RoundButton(
            actions, text="Use colour", command=self._confirm, kind="accent",
            surface=theme.PANEL, radius=8,
        ).pack(side="right", padx=(0, 6))

    # ------------------------------------------------------------------ drawing
    def _render_hue(self) -> None:
        image = Image.new("RGB", (self._SV_WIDTH, self._HUE_HEIGHT))
        pixels = []
        for _y in range(self._HUE_HEIGHT):
            for x in range(self._SV_WIDTH):
                red, green, blue = colorsys.hsv_to_rgb(
                    x / max(1, self._SV_WIDTH - 1), 1.0, 1.0
                )
                pixels.append((round(red * 255), round(green * 255),
                               round(blue * 255)))
        image.putdata(pixels)
        self._hue_photo = ImageTk.PhotoImage(image, master=self)
        self.hue_canvas.delete("all")
        self.hue_canvas.create_image(0, 0, image=self._hue_photo, anchor="nw")
        x = self._hue * max(1, self._SV_WIDTH - 1)
        self._hue_marker = self.hue_canvas.create_rectangle(
            max(0, x - 2), 0, min(self._SV_WIDTH - 1, x + 2), self._HUE_HEIGHT,
            outline=theme.TEXT, width=2,
        )

    def _render_sv(self) -> None:
        # The square is generated at half resolution and smoothly enlarged; that
        # is visually identical for a gradient and keeps hue dragging smooth.
        width = max(2, self._SV_WIDTH // 2)
        height = max(2, self._SV_HEIGHT // 2)
        image = Image.new("RGB", (width, height))
        pixels = []
        for y in range(height):
            value = 1.0 - y / max(1, height - 1)
            for x in range(width):
                saturation = x / max(1, width - 1)
                red, green, blue = colorsys.hsv_to_rgb(
                    self._hue, saturation, value
                )
                pixels.append((round(red * 255), round(green * 255),
                               round(blue * 255)))
        image.putdata(pixels)
        image = image.resize((self._SV_WIDTH, self._SV_HEIGHT), Image.BILINEAR)
        self._sv_photo = ImageTk.PhotoImage(image, master=self)
        self.sv_canvas.delete("all")
        self.sv_canvas.create_image(0, 0, image=self._sv_photo, anchor="nw")
        self._draw_sv_marker()

    def _draw_sv_marker(self) -> None:
        x = self._saturation * max(1, self._SV_WIDTH - 1)
        y = (1.0 - self._value) * max(1, self._SV_HEIGHT - 1)
        radius = 5
        self._sv_markers = [
            self.sv_canvas.create_oval(
                x - radius, y - radius, x + radius, y + radius,
                outline=theme.WHITE, width=2,
            ),
            self.sv_canvas.create_oval(
                x - radius - 1, y - radius - 1, x + radius + 1, y + radius + 1,
                outline=theme.TEXT, width=1,
            ),
        ]

    def _move_sv_marker(self) -> None:
        x = self._saturation * max(1, self._SV_WIDTH - 1)
        y = (1.0 - self._value) * max(1, self._SV_HEIGHT - 1)
        radius = 5
        if len(self._sv_markers) >= 2:
            self.sv_canvas.coords(
                self._sv_markers[0], x - radius, y - radius,
                x + radius, y + radius,
            )
            self.sv_canvas.coords(
                self._sv_markers[1], x - radius - 1, y - radius - 1,
                x + radius + 1, y + radius + 1,
            )

    def _move_hue_marker(self) -> None:
        if self._hue_marker is not None:
            x = self._hue * max(1, self._SV_WIDTH - 1)
            self.hue_canvas.coords(
                self._hue_marker, max(0, x - 2), 0,
                min(self._SV_WIDTH - 1, x + 2), self._HUE_HEIGHT,
            )

    # ------------------------------------------------------------------ events
    def _sv_click(self, event) -> str:
        self._set_sv(event.x, event.y)
        return "break"

    def _sv_drag(self, event) -> str:
        self._set_sv(event.x, event.y)
        return "break"

    def _set_sv(self, x: int, y: int) -> None:
        self._saturation = max(
            0.0, min(1.0, x / max(1, self._SV_WIDTH - 1))
        )
        self._value = 1.0 - max(
            0.0, min(1.0, y / max(1, self._SV_HEIGHT - 1))
        )
        self._move_sv_marker()
        self._update_preview()

    def _hue_click(self, event) -> str:
        self._set_hue(event.x)
        return "break"

    def _hue_drag(self, event) -> str:
        self._set_hue(event.x)
        return "break"

    def _set_hue(self, x: int) -> None:
        self._hue = max(0.0, min(1.0, x / max(1, self._SV_WIDTH - 1)))
        self._move_hue_marker()
        self._render_sv()
        self._update_preview()

    def _update_preview(self) -> None:
        color = self._hex()
        self.swatch.configure(bg=color)
        self._hex_var.set(color.upper())

    def _preview_hex(self, _event=None) -> None:
        """Update swatch and canvases live while typing, if the value is valid."""
        normalised = theme.normalise_hex(self._hex_var.get().strip())
        if normalised is None:
            return
        self._hue, self._saturation, self._value = self._from_hex(normalised)
        self._render_sv()
        self._move_hue_marker()
        self.swatch.configure(bg=normalised)

    def _commit_hex(self, _event=None) -> None:
        """Parse the entry text and sync the picker; revert if invalid."""
        normalised = theme.normalise_hex(self._hex_var.get().strip())
        if normalised is None:
            # Revert to the current picker colour.
            self._hex_var.set(self._hex().upper())
            return
        self._hue, self._saturation, self._value = self._from_hex(normalised)
        self._render_sv()
        self._move_hue_marker()
        self.swatch.configure(bg=normalised)
        self._hex_var.set(normalised.upper())

    def _confirm(self) -> None:
        self._commit_hex()
        try:
            self._on_pick(self._hex())
        finally:
            self.close()
