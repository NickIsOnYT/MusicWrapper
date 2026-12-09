"""Small themed dialogs used by the main window."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk

from . import config, theme, win_theme
from .ui_controls import RoundButton


def ask_confirm(parent: tk.Misc, title: str, message: str,
                confirm_text: str = "Remove", destructive: bool = True) -> bool:
    return bool(messagebox.askyesno(title, message, parent=parent, icon="warning"))


class _StringDialog(tk.Toplevel):
    """A modal single-line prompt that matches the rest of the interface."""

    def __init__(self, master: tk.Misc, title: str, message: str,
                 initial: str = "", confirm_text: str = "Save"):
        super().__init__(master)
        self.result: str | None = None
        self.withdraw()
        self.title(title)
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        try:
            self.transient(master.winfo_toplevel())
        except tk.TclError:
            pass
        self._apply_icon()

        self.value_var = tk.StringVar(value=initial)
        self._build(message, confirm_text)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _event: self._cancel())
        self.bind("<Return>", lambda _event: self._accept())

        self.update_idletasks()
        self._center(master)
        self.deiconify()
        self.lift()
        try:
            self.grab_set()
            win_theme.apply_window(self)
        except tk.TclError:
            pass
        self.after(120, self._apply_native_theme)
        self.entry.focus_set()
        self.entry.select_range(0, "end")

    def _apply_icon(self) -> None:
        if config.LOGO_ICO.exists():
            try:
                self.iconbitmap(default=str(config.LOGO_ICO))
            except tk.TclError:
                pass

    def _apply_native_theme(self) -> None:
        try:
            if self.winfo_exists():
                win_theme.apply_window(self)
        except Exception:
            pass

    def _build(self, message: str, confirm_text: str) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=18)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        card.grid_columnconfigure(0, weight=1)

        ttk.Label(card, text=message, style="Card.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.entry = ttk.Entry(card, textvariable=self.value_var, width=38)
        self.entry.grid(row=1, column=0, sticky="ew", pady=(10, 16))

        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.grid(row=2, column=0, sticky="e")
        RoundButton(
            buttons, text="Cancel", command=self._cancel, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(0, 8))
        RoundButton(
            buttons, text=confirm_text, command=self._accept, kind="accent",
            surface=theme.PANEL, radius=8,
        ).pack(side="left")

    def _center(self, master: tk.Misc) -> None:
        parent = master.winfo_toplevel()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        try:
            x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
            y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        except tk.TclError:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 2
        x = max(8, min(x, self.winfo_screenwidth() - width - 8))
        y = max(8, min(y, self.winfo_screenheight() - height - 8))
        self.geometry(f"+{x}+{y}")

    def _accept(self) -> None:
        value = self.value_var.get().strip()
        if not value:
            self.entry.focus_set()
            return
        self.result = value
        self._close()

    def _cancel(self) -> None:
        self.result = None
        self._close()

    def _close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass


def ask_string(parent: tk.Misc, title: str, message: str,
               initial: str = "", confirm_text: str = "Save") -> str | None:
    """Ask for one line of text. Returns None when cancelled or empty."""
    dialog = _StringDialog(parent, title, message, initial, confirm_text)
    try:
        parent.wait_window(dialog)
    except tk.TclError:
        return dialog.result
    return dialog.result
