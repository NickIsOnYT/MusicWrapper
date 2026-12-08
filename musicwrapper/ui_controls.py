"""Small scroll container and a plain status toast."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from . import theme


class ScrollFrame(ttk.Frame):
    """A vertically scrollable frame with a standard scrollbar."""

    def __init__(self, master: tk.Misc, bg: str = theme.BG):
        super().__init__(master, style="TFrame")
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

    def _sync(self) -> None:
        self.canvas.configure(scrollregion=self.canvas.bbox("all"))

    def _canvas_resized(self, event) -> None:
        self.canvas.itemconfigure(self._window, width=event.width)
        self._sync()

    def _wheel(self, event) -> None:
        self.canvas.yview_scroll(int(-event.delta / 120) * 3, "units")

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
        super().__init__(master, text="", bg="#333333", fg="#FFFFFF",
                         font=theme.font(9), padx=14, pady=7, bd=0)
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
        self.place_forget()
