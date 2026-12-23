"""Scroll container, rounded button and a plain status toast."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from . import theme


def install_entry_arrow_navigation(root: tk.Misc) -> None:
    """Make Up/Down jump to the start/end of single-line text boxes."""
    try:
        if int(root.tk.call("info", "exists", "::musicwrapper_entry_nav")):
            return
        root.tk.call("set", "::musicwrapper_entry_nav", 1)
    except (tk.TclError, ValueError, TypeError):
        return

    def move(event, to_end: bool):
        widget = event.widget
        try:
            if str(widget.cget("state")) == "disabled":
                return None
            widget.selection_clear()
            widget.icursor("end" if to_end else 0)
            widget.xview("end" if to_end else 0)
        except tk.TclError:
            return None
        return "break"

    def move_start(event):
        return move(event, False)

    def move_end(event):
        return move(event, True)

    for class_name in ("Entry", "TEntry"):
        for sequence in ("<Up>", "<KP_Up>"):
            root.bind_class(class_name, sequence, move_start)
        for sequence in ("<Down>", "<KP_Down>"):
            root.bind_class(class_name, sequence, move_end)


class RoundButton(tk.Canvas):
    """A flat button with rounded corners (never a pill or a circle)."""

    def __init__(self, master: tk.Misc, text: str = "", icon=None,
                 command=None, kind: str = "normal",
                 surface: str = theme.PANEL, radius: int = 8,
                 font=None, pad_x: int | None = None,
                 pad_y: int | None = None,
                 repeat_delay: int | None = None,
                 repeat_interval: int = 35):
        self._text = text
        self._icon = icon
        self._command = command
        self._kind = kind
        self._surface = surface
        self._radius = radius
        self._pad_x = pad_x
        self._pad_y = pad_y
        self._repeat_delay = repeat_delay
        self._repeat_interval = max(15, int(repeat_interval))
        self._repeat_after: str | None = None
        self._repeated = False
        self._font = tkfont.Font(font=font or theme.font(9))
        self._hover = False
        self._pressed = False
        self._disabled = False
        self._size = self._measure()
        super().__init__(
            master, width=self._size[0], height=self._size[1], bg=surface,
            highlightthickness=0, bd=0, takefocus=1, cursor="hand2",
        )
        self.bind("<Button-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Key-space>", lambda _e: self._invoke())
        self.bind("<Return>", lambda _e: self._invoke())
        self.bind("<Destroy>", lambda _e: self._cancel_repeat(), add="+")
        self._draw()

    # ------------------------------------------------------------------ sizing
    def _measure(self) -> tuple[int, int]:
        text_w = self._font.measure(self._text) if self._text else 0
        text_h = self._font.metrics("linespace") if self._text else 0
        icon_w = self._icon.width() if self._icon is not None else 0
        icon_h = self._icon.height() if self._icon is not None else 0
        icon_style = self._kind.startswith("icon")
        pad_x = (7 if icon_style else 12) if self._pad_x is None else self._pad_x
        pad_y = 6 if self._pad_y is None else self._pad_y
        gap = 6 if (self._text and self._icon is not None) else 0
        width = pad_x * 2 + text_w + icon_w + gap
        height = max(text_h, icon_h, 18) + pad_y * 2
        return max(width, height), height

    def _round_points(self, x1: float, y1: float, x2: float, y2: float,
                      radius: float) -> list[float]:
        """Exact rounded-rectangle outline built from four quarter circles."""
        steps = 6
        corners = (
            (x1 + radius, y1 + radius, 180.0, 270.0),
            (x2 - radius, y1 + radius, 270.0, 360.0),
            (x2 - radius, y2 - radius, 0.0, 90.0),
            (x1 + radius, y2 - radius, 90.0, 180.0),
        )
        points: list[float] = []
        for cx, cy, start, end in corners:
            for step in range(steps + 1):
                angle = math.radians(start + (end - start) * step / steps)
                points.extend((cx + radius * math.cos(angle),
                               cy + radius * math.sin(angle)))
        return points

    # ------------------------------------------------------------------ drawing
    def _colors(self) -> tuple[str, str, str]:
        if self._disabled:
            if self._kind == "accent":
                return theme.mix(theme.ACCENT_BUTTON, theme.PANEL, 0.62), theme.mix(
                    theme.ACCENT_BUTTON, theme.PANEL, 0.62
                ), theme.ACCENT_BUTTON_TEXT
            return theme.BUTTON_DISABLED, theme.BUTTON_DISABLED, theme.FAINT
        if self._kind == "accent":
            base, hover, pressed = (
                theme.ACCENT_BUTTON, theme.ACCENT_BUTTON_HOVER,
                theme.ACCENT_BUTTON_PRESSED,
            )
            foreground, border = theme.ACCENT_BUTTON_TEXT, theme.ACCENT_BUTTON
        elif self._kind == "tool":
            base, hover, pressed = theme.SIDEBAR, theme.BUTTON_HOVER, theme.BUTTON_PRESSED
            foreground, border = theme.TEXT_SOFT, theme.SIDEBAR
        elif self._kind == "icon":
            base, hover, pressed = self._surface, theme.BUTTON_HOVER, theme.BUTTON_PRESSED
            foreground, border = theme.ICON, self._surface
        elif self._kind == "icon_active":
            base = hover = pressed = theme.ACCENT_SOFT
            foreground, border = theme.ACCENT_HOVER, theme.ACCENT_SOFT
        else:
            base, hover, pressed = theme.BUTTON_BG, theme.BUTTON_HOVER, theme.BUTTON_PRESSED
            foreground, border = theme.TEXT, theme.BORDER
        fill = pressed if self._pressed else (hover if self._hover else base)
        return fill, border, foreground

    def _draw(self) -> None:
        self.delete("all")
        width, height = self._size
        if width <= 2 or height <= 2:
            return
        fill, border, foreground = self._colors()
        radius = 0 if theme.SQUARE_BUTTONS else min(
            self._radius, (width - 2) / 2, (height - 2) / 2
        )
        if radius <= 0:
            self.create_rectangle(1, 1, width - 1, height - 1, fill=fill,
                                  outline=border, width=1)
        else:
            points = self._round_points(1, 1, width - 1, height - 1, radius)
            self.create_polygon(points, fill=fill, outline=border, width=1)

        text_w = self._font.measure(self._text) if self._text else 0
        icon_w = self._icon.width() if self._icon is not None else 0
        gap = 6 if (self._text and self._icon is not None) else 0
        content_w = text_w + icon_w + gap
        start = (width - content_w) / 2
        center_y = height / 2
        if self._icon is not None:
            self.create_image(start + icon_w / 2, center_y, image=self._icon)
        if self._text:
            self.create_text(
                start + icon_w + gap, center_y, text=self._text, anchor="w",
                fill=foreground, font=self._font,
            )

    # ------------------------------------------------------------------ public
    def set_icon(self, icon) -> None:
        self._icon = icon
        self._resize_and_draw()

    def set_text(self, text: str) -> None:
        self._text = text
        self._resize_and_draw()

    def _resize_and_draw(self) -> None:
        self._size = self._measure()
        self.configure(width=self._size[0], height=self._size[1])
        self._draw()

    def set_kind(self, kind: str) -> None:
        self._kind = kind
        self._draw()

    def state(self, states=None):
        if states is None:
            return ("disabled",) if self._disabled else ()
        if isinstance(states, str):
            states = [states]
        for flag in states:
            if flag == "disabled":
                self._disabled = True
            elif flag == "!disabled":
                self._disabled = False
        self.configure(cursor="arrow" if self._disabled else "hand2")
        self._draw()
        return ()

    def instate(self, states) -> bool:
        if isinstance(states, str):
            states = [states]
        for flag in states:
            if flag == "disabled" and self._disabled:
                return True
            if flag == "!disabled" and not self._disabled:
                return True
        return False

    def invoke(self) -> None:
        self._invoke()

    # ------------------------------------------------------------------ events
    def _cancel_repeat(self) -> None:
        if self._repeat_after is not None:
            try:
                self.after_cancel(self._repeat_after)
            except tk.TclError:
                pass
            self._repeat_after = None

    def _repeat_tick(self) -> None:
        self._repeat_after = None
        if not self._pressed or self._disabled:
            return
        self._repeated = True
        self._invoke()
        if self._pressed and not self._disabled:
            try:
                self._repeat_after = self.after(
                    self._repeat_interval, self._repeat_tick
                )
            except tk.TclError:
                self._repeat_after = None

    def _on_press(self, _event=None):
        if self._disabled:
            return "break"
        self._pressed = True
        self._repeated = False
        self._cancel_repeat()
        if self._repeat_delay is not None:
            try:
                self._repeat_after = self.after(
                    self._repeat_delay, self._repeat_tick
                )
            except tk.TclError:
                self._repeat_after = None
        self._draw()
        return "break"

    def _on_release(self, event=None):
        self._cancel_repeat()
        was_pressed = self._pressed
        was_repeated = self._repeated
        self._pressed = False
        self._repeated = False
        self._draw()
        if (was_pressed and not was_repeated and not self._disabled
                and event is not None):
            if 0 <= event.x <= self._size[0] and 0 <= event.y <= self._size[1]:
                self._invoke()
        return "break"

    def _invoke(self) -> None:
        if not self._disabled and self._command is not None:
            self._command()

    def _on_enter(self, _event=None):
        if not self._disabled:
            self._hover = True
            self._draw()

    def _on_leave(self, _event=None):
        self._hover = False
        self._pressed = False
        self._draw()


class PercentEditor:
    """Let a percentage label be clicked and edited in place."""

    def __init__(self, label: ttk.Label, getter, setter, font=None,
                 host: tk.Misc | None = None):
        self.label = label
        self._getter = getter
        self._setter = setter
        self._font = font
        self._host = host
        self._entry: tk.Entry | None = None
        label.configure(cursor="hand2")
        label.bind("<Button-1>", self._start, add="+")

    def _start(self, _event=None) -> str:
        if self._entry is not None:
            self._entry.focus_set()
            return "break"
        try:
            current = int(round(float(self._getter())))
        except (TypeError, ValueError):
            current = 0
        host = self._host or self.label.master
        label_w = max(1, self.label.winfo_width())
        label_h = max(1, self.label.winfo_height())
        width = max(24, label_w + 6)
        height = max(18, label_h + 2)
        try:
            label_x = self.label.winfo_rootx() - host.winfo_rootx()
            label_y = self.label.winfo_rooty() - host.winfo_rooty()
            host_w = host.winfo_width()
            host_h = host.winfo_height()
        except tk.TclError:
            label_x = label_y = 0
            host_w = host_h = 1
        # Grow to the left so the border never pokes past the right edge of
        # the parent panel (which clips child widgets on Windows).
        x = label_x + label_w - width
        y = label_y - max(0, (height - label_h) // 2)
        if host_w > 1:
            x = min(max(0, x), max(0, host_w - width))
            y = min(max(0, y), max(0, host_h - height))
        try:
            style = ttk.Style(host)
            select_bg = style.lookup(
                "TEntry", "selectbackground", ("focus", "!disabled")
            ) or theme.SELECT
            select_fg = style.lookup(
                "TEntry", "selectforeground", ("focus", "!disabled")
            ) or theme.TEXT
        except tk.TclError:
            select_bg, select_fg = theme.SELECT, theme.TEXT
        entry = tk.Entry(
            host,
            font=self._font or theme.font(9),
            bg=theme.PANEL, fg=theme.TEXT,
            insertbackground=theme.TEXT,
            selectbackground=select_bg, selectforeground=select_fg,
            selectborderwidth=0,
            relief="flat", bd=0, highlightthickness=1,
            highlightbackground=theme.BORDER, highlightcolor=theme.ACCENT,
            justify="right",
        )
        entry.insert(0, str(max(0, min(100, current))))
        entry.place(x=max(0, x), y=max(0, y), width=width, height=height)
        entry.bind("<Return>", self._commit)
        entry.bind("<KP_Enter>", self._commit)
        entry.bind("<Escape>", self._cancel)
        entry.bind("<FocusOut>", self._commit)
        self._entry = entry
        entry.select_range(0, "end")
        entry.icursor("end")
        entry.focus_set()
        return "break"

    def _finish(self, commit: bool) -> str:
        entry = self._entry
        if entry is None:
            return "break"
        self._entry = None
        text = entry.get().strip().rstrip("%").strip()
        try:
            entry.destroy()
        except tk.TclError:
            pass
        if not commit or not text:
            return "break"
        try:
            value = int(round(float(text)))
        except (TypeError, ValueError):
            return "break"
        self._setter(max(0, min(100, value)))
        return "break"

    def _commit(self, _event=None) -> str:
        return self._finish(True)

    def _cancel(self, _event=None) -> str:
        return self._finish(False)


class ScrollFrame(ttk.Frame):
    """A vertically scrollable frame with a standard scrollbar."""

    def __init__(self, master: tk.Misc, bg: str | None = None):
        super().__init__(master, style="TFrame")
        bg = bg or theme.BG
        self._bg = bg
        self.canvas = tk.Canvas(self, bg=bg, highlightthickness=0, bd=0, takefocus=0)
        self.inner = tk.Frame(self.canvas, bg=bg)
        self._window = self.canvas.create_window((0, 0), window=self.inner, anchor="nw")
        self.scrollbar = ttk.Scrollbar(self, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=self.scrollbar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        self.scrollbar.grid(row=0, column=1, sticky="ns")
        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)
        self.inner.bind("<Configure>", lambda _e: self._sync())
        self.canvas.bind("<Configure>", self._canvas_resized)
        self.canvas.bind("<MouseWheel>", self._wheel)
        self.inner.bind("<MouseWheel>", self._wheel)
        self.scrollbar.bind("<MouseWheel>", self._wheel)

    def _sync(self) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _canvas_resized(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        self._sync()

    def _wheel(self, event) -> str:
        delta = getattr(event, "delta", 0)
        if delta:
            steps = int(-delta / 120) * 3
            if steps == 0:
                steps = 3 if delta < 0 else -3
            self.canvas.yview_scroll(steps, "units")
        # Stop child widgets (comboboxes, spinboxes, sliders, etc.) from
        # handling the wheel themselves; in scrollable pages the wheel should
        # only move the page.
        return "break"

    def scroll_to_top(self) -> None:
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(0)

    def scroll_to_bottom(self) -> None:
        self.canvas.update_idletasks()
        self.canvas.yview_moveto(1.0)

    def bind_wheel(self, widget: tk.Misc | None = None) -> None:
        """Let the wheel work while the pointer is over any child widget."""
        target = widget or self.inner
        target.bind("<MouseWheel>", self._wheel, add="+")
        for child in target.winfo_children():
            self.bind_wheel(child)


class Toast(tk.Label):
    """A short-lived, flat status message."""

    def __init__(self, master: tk.Misc, bottom_offset: int = 100):
        super().__init__(master, text="", bg=theme.TOAST_BG, fg=theme.TOAST_FG,
                         font=theme.font(9), padx=14, pady=7, bd=0,
                         highlightthickness=0)
        self._bottom_offset = bottom_offset
        self._after: str | None = None
        self._visible = False

    def show(self, message: str, ms: int = 3200) -> None:
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
        self.configure(text=message)
        self.place(relx=0.5, rely=1.0, y=-self._bottom_offset, anchor="s")
        self.tk.call("raise", self._w)
        self._visible = True
        self._after = self.after(ms, self.hide)

    def hide(self) -> None:
        self._after = None
        self._visible = False
        try:
            self.place_forget()
        except tk.TclError:
            pass

    def destroy(self) -> None:
        if self._after is not None:
            try:
                self.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        super().destroy()
