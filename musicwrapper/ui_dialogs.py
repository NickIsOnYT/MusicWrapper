"""Small themed dialogs used by the main window."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox, ttk
from typing import Any, Callable

from . import config, theme, win_theme
from .ui_controls import RoundButton, install_entry_arrow_navigation


def ask_confirm(parent: tk.Misc, title: str, message: str,
                confirm_text: str = "Remove", destructive: bool = True) -> bool:
    return bool(messagebox.askyesno(title, message, parent=parent, icon="warning"))


class _StringDialog(tk.Toplevel):
    """A modal single-line prompt that matches the rest of the interface."""

    def __init__(self, master: tk.Misc, title: str, message: str,
                 initial: str = "", confirm_text: str = "Save",
                 allow_empty: bool = False):
        super().__init__(master)
        install_entry_arrow_navigation(self)
        self._allow_empty = bool(allow_empty)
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
        if not value and not self._allow_empty:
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
               initial: str = "", confirm_text: str = "Save",
               allow_empty: bool = False) -> str | None:
    """Ask for one line of text. Returns None when cancelled."""
    dialog = _StringDialog(
        parent, title, message, initial, confirm_text, allow_empty=allow_empty
    )
    try:
        parent.wait_window(dialog)
    except tk.TclError:
        return dialog.result
    return dialog.result


class _TextDialog(tk.Toplevel):
    """A modal multi-line text editor used for per-track notes."""

    def __init__(self, master: tk.Misc, title: str, message: str,
                 initial: str = "", confirm_text: str = "Save"):
        super().__init__(master)
        self.result: str | None = None
        self.withdraw()
        self.title(title)
        self.configure(bg=theme.BG)
        self.minsize(420, 280)
        try:
            self.transient(master.winfo_toplevel())
        except tk.TclError:
            pass
        self._apply_icon()
        self._build(message, initial, confirm_text)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _event: self._cancel())
        self.bind("<Control-s>", lambda _event: self._accept())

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
        self.text.focus_set()
        try:
            self.text.mark_set("insert", "1.0")
            self.text.see("insert")
        except tk.TclError:
            pass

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

    def _build(self, message: str, initial: str, confirm_text: str) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=16)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        card.grid_rowconfigure(1, weight=1)
        card.grid_columnconfigure(0, weight=1)

        ttk.Label(card, text=message, style="Card.TLabel",
                  wraplength=520, justify="left").grid(
            row=0, column=0, sticky="w", pady=(0, 10)
        )
        frame = ttk.Frame(card, style="Card.TFrame")
        frame.grid(row=1, column=0, sticky="nsew")
        frame.grid_rowconfigure(0, weight=1)
        frame.grid_columnconfigure(0, weight=1)
        self.text = tk.Text(
            frame, wrap="word", bd=0, highlightthickness=1,
            highlightbackground=theme.BORDER, highlightcolor=theme.ACCENT,
            bg=theme.PANEL, fg=theme.TEXT,
            insertbackground=theme.TEXT,
            font=theme.font(10), padx=10, pady=8,
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(frame, orient="vertical",
                                  command=self.text.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.text.configure(yscrollcommand=scrollbar.set)
        if initial:
            self.text.insert("1.0", initial)

        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.grid(row=2, column=0, sticky="e", pady=(12, 0))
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
        width = min(560, max(440, int(self.winfo_reqwidth())))
        height = min(460, max(320, int(self.winfo_reqheight())))
        try:
            x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
            y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        except tk.TclError:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 2
        x = max(8, min(x, self.winfo_screenwidth() - width - 8))
        y = max(8, min(y, self.winfo_screenheight() - height - 8))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _accept(self) -> None:
        try:
            self.result = self.text.get("1.0", "end-1c")
        except tk.TclError:
            self.result = ""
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


def edit_text(parent: tk.Misc, title: str, message: str,
              initial: str = "", confirm_text: str = "Save") -> str | None:
    """Edit multi-line text. Returns the new text, or None when cancelled."""
    dialog = _TextDialog(parent, title, message, initial, confirm_text)
    try:
        parent.wait_window(dialog)
    except tk.TclError:
        return dialog.result
    return dialog.result


class _ChoiceDialog(tk.Toplevel):
    """A modal single-selection list used for small pickers."""

    def __init__(self, master: tk.Misc, title: str, message: str,
                 choices: list[tuple[str, Any]]):
        super().__init__(master)
        self.result: Any = None
        self._choices = list(choices)
        self.withdraw()
        self.title(title)
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        try:
            self.transient(master.winfo_toplevel())
        except tk.TclError:
            pass
        if config.LOGO_ICO.exists():
            try:
                self.iconbitmap(default=str(config.LOGO_ICO))
            except tk.TclError:
                pass
        self._build(message)
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.bind("<Escape>", lambda _event: self._cancel())
        self.bind("<Return>", lambda _event: self._accept())
        self.update_idletasks()
        parent = master.winfo_toplevel()
        width, height = max(460, self.winfo_reqwidth()), self.winfo_reqheight()
        try:
            x = parent.winfo_rootx() + max(
                0, (parent.winfo_width() - width) // 2
            )
            y = parent.winfo_rooty() + max(
                0, (parent.winfo_height() - height) // 2
            )
        except tk.TclError:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 2
        x = max(8, min(x, self.winfo_screenwidth() - width - 8))
        y = max(8, min(y, self.winfo_screenheight() - height - 8))
        self.geometry(f"+{x}+{y}")
        self.deiconify()
        self.lift()
        try:
            self.grab_set()
            win_theme.apply_window(self)
        except tk.TclError:
            pass
        self.listbox.focus_set()
        if self._choices:
            self.listbox.selection_set(0)
            self.listbox.activate(0)
        self.after(120, self._apply_native_theme)

    def _apply_native_theme(self) -> None:
        try:
            if self.winfo_exists():
                win_theme.apply_window(self)
        except Exception:
            pass

    def _build(self, message: str) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=16)
        card.pack(fill="both", expand=True, padx=14, pady=14)
        card.grid_columnconfigure(0, weight=1)
        ttk.Label(card, text=message, style="Card.TLabel").grid(
            row=0, column=0, sticky="w", pady=(0, 8)
        )
        row = ttk.Frame(card, style="Card.TFrame")
        row.grid(row=1, column=0, sticky="nsew")
        row.grid_rowconfigure(0, weight=1)
        row.grid_columnconfigure(0, weight=1)
        self.listbox = tk.Listbox(
            row, width=56, height=min(10, max(4, len(self._choices))),
            bg=theme.PANEL, fg=theme.TEXT, selectbackground=theme.SELECT,
            selectforeground=theme.TEXT, highlightthickness=0, bd=0,
            activestyle="none", font=theme.font(9),
        )
        self.listbox.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            row, orient="vertical", command=self.listbox.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.listbox.configure(yscrollcommand=scrollbar.set)
        for label, _value in self._choices:
            self.listbox.insert("end", label)
        self.listbox.bind(
            "<Double-1>", lambda _event: self._accept()
        )
        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.grid(row=2, column=0, sticky="e", pady=(12, 0))
        RoundButton(
            buttons, text="Cancel", command=self._cancel, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(0, 8))
        RoundButton(
            buttons, text="Use cover", command=self._accept, kind="accent",
            surface=theme.PANEL, radius=8,
        ).pack(side="left")

    def _accept(self) -> None:
        selection = self.listbox.curselection()
        if not selection:
            return
        index = int(selection[0])
        if 0 <= index < len(self._choices):
            self.result = self._choices[index][1]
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


def ask_choice(parent: tk.Misc, title: str, message: str,
               choices: list[tuple[str, Any]]) -> Any | None:
    """Pick one value from a list of ``(label, value)`` pairs."""
    if not choices:
        return None
    dialog = _ChoiceDialog(parent, title, message, choices)
    try:
        parent.wait_window(dialog)
    except tk.TclError:
        return dialog.result
    return dialog.result


class ListDialog(tk.Toplevel):
    """A themed table of selectable rows with one destructive action.

    Used by Settings for the sidecar metadata list and the list of tracks the
    user removed from the library.
    """

    def __init__(
        self,
        master: tk.Misc,
        title: str,
        heading: str,
        subtitle: str,
        columns: list[tuple[str, str, int]],
        rows: list[tuple[str, tuple[Any, ...]]],
        action_text: str,
        on_action: Callable[[list[str]], bool | int],
        empty_text: str = "Nothing to show.",
    ):
        super().__init__(master)
        self._on_action = on_action
        self._empty_text = empty_text
        self._columns = columns
        self._rows = rows

        self.withdraw()
        self.title(title)
        self.configure(bg=theme.BG)
        self.minsize(560, 360)
        try:
            self.transient(master.winfo_toplevel())
        except tk.TclError:
            pass
        self._apply_icon()
        self._build(heading, subtitle, action_text)
        self._populate()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _event: self._close())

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
        self.tree.focus_set()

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

    def _build(self, heading: str, subtitle: str, action_text: str) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=20, pady=(18, 10))
        ttk.Label(header, text=heading, style="Heading.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(
                header, text=subtitle, style="Muted.TLabel",
                wraplength=720, justify="left",
            ).pack(anchor="w", pady=(2, 0))

        card = ttk.Frame(self, style="Outlined.TFrame")
        card.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        card.grid_rowconfigure(0, weight=1)
        card.grid_columnconfigure(0, weight=1)

        self.tree = ttk.Treeview(
            card, columns=[key for key, _label, _width in self._columns],
            show="headings", selectmode="extended",
        )
        for key, label, width in self._columns:
            self.tree.heading(key, text=label, anchor="w")
            self.tree.column(key, width=width, minwidth=60, anchor="w",
                             stretch=key == self._columns[-1][0])
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            card, orient="vertical", command=self.tree.yview,
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)

        self.empty_label = ttk.Label(
            card, text=self._empty_text, style="CardMuted.TLabel",
        )

        footer = ttk.Frame(self, style="TFrame")
        footer.pack(fill="x", padx=20, pady=(0, 18))
        RoundButton(
            footer, text="Close", command=self._close, kind="normal",
            surface=theme.BG, radius=8,
        ).pack(side="right")
        self.action_button = RoundButton(
            footer, text=action_text, command=self._run_action,
            kind="normal", surface=theme.BG, radius=8,
        )
        self.action_button.pack(side="right", padx=(0, 8))
        self.count_label = ttk.Label(footer, text="", style="Muted.TLabel")
        self.count_label.pack(side="left")

    def _populate(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for iid, values in self._rows:
            self.tree.insert("", "end", iid=iid, values=values)
        self._sync_empty()

    def _sync_empty(self) -> None:
        has_rows = bool(self.tree.get_children())
        if has_rows:
            self.empty_label.grid_forget()
        else:
            self.empty_label.grid(row=0, column=0, sticky="nsew")
            self.empty_label.lift()
        count = len(self.tree.get_children())
        self.count_label.configure(
            text=f"{count:,} entr{'y' if count == 1 else 'ies'}"
        )
        try:
            self.action_button.state(["!disabled"] if has_rows else ["disabled"])
        except (tk.TclError, AttributeError):
            pass

    def _run_action(self) -> None:
        selected = list(self.tree.selection())
        if not selected:
            return
        try:
            changed = bool(self._on_action(selected))
        except Exception:
            return
        if not changed:
            return
        for iid in selected:
            if self.tree.exists(iid):
                self.tree.delete(iid)
        self._sync_empty()

    def _center(self, master: tk.Misc) -> None:
        parent = master.winfo_toplevel()
        width = min(820, max(560, int(self.winfo_reqwidth())))
        height = min(560, max(380, int(self.winfo_reqheight())))
        try:
            x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
            y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        except tk.TclError:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 2
        x = max(8, min(x, self.winfo_screenwidth() - width - 8))
        y = max(8, min(y, self.winfo_screenheight() - height - 8))
        self.geometry(f"{width}x{height}+{x}+{y}")

    def _close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass
