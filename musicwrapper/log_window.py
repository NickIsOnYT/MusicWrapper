"""In-app debug log: a friendly, themed view over the Python logging stream."""
from __future__ import annotations

import logging
import threading
import tkinter as tk
from collections import deque
from tkinter import ttk
from typing import Any

from . import config, icons, theme, win_theme
from .ui_controls import RoundButton
from .windows import center_geometry

_RECORD_LIMIT = 5000
_LEVELS = (
    ("All", 0),
    ("Info", logging.INFO),
    ("Warnings", logging.WARNING),
    ("Errors", logging.ERROR),
)


class LogBus(logging.Handler):
    """Thread-safe ring buffer that the log window can read incrementally."""

    def __init__(self) -> None:
        super().__init__()
        self.records: deque[tuple[int, int, str]] = deque(maxlen=_RECORD_LIMIT)
        self._lock = threading.Lock()
        self._seq = 0

    def emit(self, record: logging.LogRecord) -> None:
        try:
            text = self.format(record)
        except Exception:
            text = record.getMessage()
        with self._lock:
            self._seq += 1
            self.records.append((self._seq, record.levelno, text))

    def snapshot(self) -> tuple[list[tuple[int, int, str]], int]:
        with self._lock:
            return list(self.records), self._seq

    def since(self, seq: int) -> tuple[list[tuple[int, int, str]], int]:
        with self._lock:
            return [item for item in self.records if item[0] > seq], self._seq

    def clear(self) -> None:
        with self._lock:
            self.records.clear()


_bus: LogBus | None = None


def log_bus() -> LogBus:
    """Return the shared log bus, installing it on the root logger once."""
    global _bus
    if _bus is None:
        _bus = LogBus()
        _bus.setLevel(logging.DEBUG)
        _bus.setFormatter(
            logging.Formatter(
                "%(asctime)s  %(levelname)-8s %(name)s: %(message)s",
                datefmt="%H:%M:%S",
            )
        )
    root = logging.getLogger()
    if _bus not in root.handlers:
        root.addHandler(_bus)
    return _bus


class LogWindow(tk.Toplevel):
    """A live view of the Python log with level filtering and copy/clear tools."""

    def __init__(self, app: Any, geometry: str | None = None,
                 focus: bool = True, level: int | None = None):
        super().__init__(app.root)
        self.app = app
        self.bus = log_bus()
        self._seen = 0
        self._poll_after: str | None = None
        self._closed = False
        self._geometry = geometry or "820x560"

        self.withdraw()
        self.title(f"{config.APP_NAME} Debug Log")
        self.configure(bg=theme.BG)
        screen_w = int(self.winfo_screenwidth())
        screen_h = int(self.winfo_screenheight())
        self.minsize(min(520, max(320, screen_w - 32)),
                     min(320, max(240, screen_h - 80)))
        self.maxsize(screen_w, screen_h)
        self.geometry(center_geometry(self, self._geometry))
        try:
            self.transient(app.root)
        except tk.TclError:
            pass
        self._apply_icon()

        self.level_var = tk.StringVar(value=self._level_label(level or 0))
        self.autoscroll_var = tk.BooleanVar(value=True)
        self._build()
        self._reload()
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())
        for sequence in ("<Map>", "<FocusIn>", "<FocusOut>"):
            self.bind(sequence, self._apply_native_theme, add="+")

        self.deiconify()
        self.lift()
        try:
            self.update_idletasks()
            win_theme.apply_window(self)
        except Exception:
            pass
        self.after(120, self._apply_native_theme)
        if focus:
            self.focus_force()
        self._poll_after = self.after(300, self._poll)

    # ------------------------------------------------------------------ layout
    def _apply_icon(self) -> None:
        icons.apply_window_icon(self)

    def _apply_native_theme(self, _event=None) -> None:
        try:
            if self.winfo_exists():
                win_theme.apply_window(self)
        except Exception:
            pass
        if _event is not None:
            try:
                self.after(220, win_theme.apply_window, self)
            except Exception:
                pass

    def _build(self) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=20, pady=(18, 10))
        ttk.Label(header, text="Debug log", style="Heading.TLabel").pack(
            anchor="w"
        )
        toolbar = ttk.Frame(self, style="TFrame")
        toolbar.pack(fill="x", padx=20, pady=(0, 10))
        ttk.Label(toolbar, text="Show", style="Muted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        self.level_box = ttk.Combobox(
            toolbar, textvariable=self.level_var, state="readonly", width=10,
            values=[name for name, _level in _LEVELS],
        )
        self.level_box.pack(side="left")
        self.level_box.bind("<<ComboboxSelected>>", self._level_changed)
        tk.Checkbutton(
            toolbar, text="Follow output", variable=self.autoscroll_var,
            bg=theme.BG, fg=theme.TEXT, activebackground=theme.BG,
            activeforeground=theme.TEXT, selectcolor=theme.PANEL,
            bd=0, highlightthickness=0, font=theme.font(9),
        ).pack(side="left", padx=(14, 0))

        RoundButton(
            toolbar, text="Close", command=self.close, kind="normal",
            surface=theme.BG, radius=8,
        ).pack(side="right")
        RoundButton(
            toolbar, text="Open log file", command=self._open_log_file,
            kind="normal", surface=theme.BG, radius=8,
        ).pack(side="right", padx=(0, 6))
        RoundButton(
            toolbar, text="Copy", command=self._copy, kind="normal",
            surface=theme.BG, radius=8,
        ).pack(side="right", padx=(0, 6))
        RoundButton(
            toolbar, text="Clear", command=self._clear, kind="normal",
            surface=theme.BG, radius=8,
        ).pack(side="right", padx=(0, 6))

        card = ttk.Frame(self, style="Outlined.TFrame")
        card.pack(fill="both", expand=True, padx=20, pady=(0, 18))
        card.grid_rowconfigure(0, weight=1)
        card.grid_columnconfigure(0, weight=1)
        self.text = tk.Text(
            card, bg=theme.PANEL, fg=theme.TEXT, insertbackground=theme.TEXT,
            selectbackground=theme.SELECT, selectforeground=theme.TEXT,
            font=theme.mono(9), wrap="word", bd=0, relief="flat",
            padx=10, pady=8, state="disabled",
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(card, orient="vertical", command=self.text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=scrollbar.set)
        self.text.tag_configure("debug", foreground=theme.FAINT)
        self.text.tag_configure("info", foreground=theme.TEXT)
        self.text.tag_configure("warning", foreground=theme.ACCENT)
        self.text.tag_configure("error", foreground=theme.RED)

    # ------------------------------------------------------------------ data
    def _level_label(self, level: int) -> str:
        for name, value in _LEVELS:
            if value == level:
                return name
        return "All"

    def _threshold(self) -> int:
        label = self.level_var.get()
        for name, value in _LEVELS:
            if name == label:
                return value
        return 0

    def _tag(self, levelno: int) -> str:
        if levelno >= logging.ERROR:
            return "error"
        if levelno >= logging.WARNING:
            return "warning"
        if levelno >= logging.INFO:
            return "info"
        return "debug"

    def _reload(self) -> None:
        records, self._seen = self.bus.snapshot()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")
        for _seq, levelno, message in records:
            self._append(levelno, message, follow=False)
        self._scroll_end()

    def _poll(self) -> None:
        self._poll_after = None
        if self._closed:
            return
        records, self._seen = self.bus.since(self._seen)
        for _seq, levelno, message in records:
            self._append(levelno, message, follow=False)
        if records:
            self._scroll_end()
        self._poll_after = self.after(300, self._poll)

    def _append(self, levelno: int, message: str, follow: bool = True) -> None:
        if levelno < self._threshold():
            return
        self.text.configure(state="normal")
        self.text.insert("end", message.rstrip() + "\n", self._tag(levelno))
        self.text.configure(state="disabled")
        if follow:
            self._scroll_end()

    def _scroll_end(self) -> None:
        if self.autoscroll_var.get():
            self.text.see("end")

    # ------------------------------------------------------------------ actions
    def _level_changed(self, _event=None) -> None:
        self._reload()

    def _clear(self) -> None:
        self.bus.clear()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.configure(state="disabled")

    def _copy(self) -> None:
        selection = ""
        try:
            selection = self.text.get("sel.first", "sel.last")
        except tk.TclError:
            pass
        content = selection or self.text.get("1.0", "end-1c")
        self.clipboard_clear()
        self.clipboard_append(content)
        try:
            self.app.toast("Debug log copied to the clipboard.", 1800)
        except Exception:
            pass

    def _open_log_file(self) -> None:
        path = str(config.LOG_PATH)
        try:
            self.app.reveal_path(path)
        except Exception:
            try:
                import os
                import subprocess
                import sys

                if sys.platform == "darwin":
                    subprocess.Popen(["open", path])
                elif os.name == "nt":
                    os.startfile(path)  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(["xdg-open", path])
            except Exception:
                self.app.toast("The log file is not available yet.")

    # ------------------------------------------------------------------ close
    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self.app.close_log_window(self)

    def destroy(self) -> None:
        self._closed = True
        if self._poll_after is not None:
            try:
                self.after_cancel(self._poll_after)
            except tk.TclError:
                pass
            self._poll_after = None
        super().destroy()
