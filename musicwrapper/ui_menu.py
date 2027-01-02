"""In-window menu bar that follows the light/dark palette.

Windows draws native Tk menus itself, so their colours cannot be themed with
ttk styles.  This bar uses plain Tk widgets and a themed popup instead, which
means it switches to the dark palette with the rest of the window.
"""
from __future__ import annotations

import tkinter as tk
from typing import Callable, Sequence

from . import theme

Entry = tuple[str, Callable[[], None], str] | None
MenuSource = Sequence[Entry] | Callable[[], Sequence[Entry]]


class _Popup(tk.Toplevel):
    """A small themed dropdown owned by :class:`MenuBar`."""

    def __init__(self, bar: "MenuBar", button: tk.Widget,
                 entries: Sequence[Entry], on_close: Callable[[], None]):
        super().__init__(bar)
        self.withdraw()
        self.overrideredirect(True)
        self.configure(bg=theme.BORDER)
        self._bar = bar
        self._owner = bar.winfo_toplevel()
        self._on_close = on_close
        self._closed = False
        self._focus_after: str | None = None
        self._bindings: list[tuple[tk.Misc, str, str]] = []

        outer = tk.Frame(self, bg=theme.PANEL)
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        for entry in entries:
            if entry is None:
                tk.Frame(outer, bg=theme.BORDER_SOFT, height=1).pack(
                    fill="x", padx=6, pady=4
                )
                continue
            label, command, accelerator = entry
            row = tk.Frame(outer, bg=theme.PANEL)
            row.pack(fill="x")
            name = tk.Label(
                row, text=label, bg=theme.PANEL, fg=theme.TEXT,
                font=theme.font(9), anchor="w", padx=10, pady=5,
            )
            name.pack(side="left", fill="x", expand=True)
            hint = tk.Label(
                row, text=accelerator, bg=theme.PANEL, fg=theme.MUTED,
                font=theme.font(8), anchor="e", padx=10,
            )
            hint.pack(side="right")
            self._bind_row(row, (row, name, hint), command)

        self.update_idletasks()
        width = max(self.winfo_reqwidth(), 170)
        height = self.winfo_reqheight()
        x = button.winfo_rootx()
        y = button.winfo_rooty() + button.winfo_height()
        try:
            virtual_x = bar.winfo_vrootx()
            virtual_y = bar.winfo_vrooty()
            virtual_w = bar.winfo_vrootwidth()
            virtual_h = bar.winfo_vrootheight()
        except (tk.TclError, AttributeError):
            virtual_x = 0
            virtual_y = 0
            virtual_w = self.winfo_screenwidth()
            virtual_h = self.winfo_screenheight()
        x = max(virtual_x + 8, min(x, virtual_x + virtual_w - width - 8))
        y = max(virtual_y + 8, min(y, virtual_y + virtual_h - height - 8))
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.deiconify()
        self.lift()
        self.focus_force()
        self.bind("<Escape>", lambda _e: self._dismiss())
        self.bind("<FocusOut>", self._focus_out)
        self._bind_owner_events()

    # ------------------------------------------------------------------ rows
    def _bind_row(self, row: tk.Frame, widgets: tuple[tk.Widget, ...],
                  command: Callable[[], None]) -> None:
        for widget in widgets:
            widget.bind(
                "<Enter>", lambda _e, ws=widgets: self._highlight(ws, True)
            )
            widget.bind(
                "<Leave>", lambda _e, ws=widgets: self._highlight(ws, False)
            )
            widget.bind(
                "<Button-1>", lambda _e, c=command: self._choose(c)
            )

    def _highlight(self, widgets: tuple[tk.Widget, ...], active: bool) -> None:
        colour = theme.ACCENT_SOFT if active else theme.PANEL
        for widget in widgets:
            try:
                widget.configure(bg=colour)
            except tk.TclError:
                pass

    def _choose(self, command: Callable[[], None]) -> str:
        self._dismiss()
        command()
        return "break"

    # ------------------------------------------------------------------ close
    def _bind_owner_events(self) -> None:
        for sequence, callback in (
            ("<ButtonPress-1>", self._owner_clicked),
            ("<Configure>", self._owner_changed),
            ("<Unmap>", self._owner_unmapped),
        ):
            try:
                funcid = self._owner.bind(sequence, callback, add="+")
            except tk.TclError:
                continue
            if funcid:
                self._bindings.append((self._owner, sequence, funcid))

    def _unbind_owner_events(self) -> None:
        bindings, self._bindings = self._bindings, []
        for widget, sequence, funcid in bindings:
            try:
                widget.unbind(sequence, funcid)
            except tk.TclError:
                pass

    def _in_menu_bar(self, widget: tk.Misc) -> bool:
        target = str(self._bar)
        path = str(widget)
        return path == target or path.startswith(target + ".")

    def _owner_clicked(self, event) -> None:
        if self._closed:
            return
        widget = getattr(event, "widget", None)
        if not isinstance(widget, tk.Misc):
            return
        try:
            if self._in_menu_bar(widget):
                return
            if widget.winfo_toplevel() is not self._owner:
                return
        except tk.TclError:
            return
        self._dismiss()

    def _owner_changed(self, event) -> None:
        if not self._closed and event.widget is self._owner:
            self._dismiss()

    def _owner_unmapped(self, event) -> None:
        if not self._closed and event.widget is self._owner:
            self._dismiss()

    def _focus_out(self, _event=None) -> None:
        if self._closed or self._focus_after is not None:
            return
        try:
            self._focus_after = self.after_idle(self._check_focus)
        except tk.TclError:
            self._focus_after = None

    def _check_focus(self) -> None:
        self._focus_after = None
        if self._closed:
            return
        try:
            focused = self.focus_get()
        except (tk.TclError, KeyError):
            focused = None
        if focused is None:
            self._dismiss()
            return
        path = str(focused)
        own = str(self)
        if path != own and not path.startswith(own + "."):
            self._dismiss()

    def _dismiss(self) -> None:
        if self._closed:
            return
        self.close()
        self._on_close()

    def close(self) -> None:
        if self._closed:
            return
        self._closed = True
        self._unbind_owner_events()
        if self._focus_after is not None:
            try:
                self.after_cancel(self._focus_after)
            except tk.TclError:
                pass
            self._focus_after = None
        try:
            self.destroy()
        except tk.TclError:
            # 'can't delete Tcl command' can abort destroy() before the
            # window is actually destroyed - force it so the grab can't
            # leak and swallow every later click.
            try:
                self.tk.call("destroy", self._w)
            except tk.TclError:
                pass


class MenuBar(tk.Frame):
    """A themed replacement for the native menu bar."""

    def __init__(self, master: tk.Misc,
                 menus: Sequence[tuple[str, MenuSource]]):
        super().__init__(master, bg=theme.BG)
        self._popup: _Popup | None = None
        self._open_button: tk.Label | None = None
        self._buttons: list[tk.Label] = []

        self.grid_columnconfigure(0, weight=1)
        row = tk.Frame(self, bg=theme.BG)
        row.grid(row=0, column=0, sticky="ew")
        for label, entries in menus:
            button = tk.Label(
                row, text=label, bg=theme.BG, fg=theme.TEXT_SOFT,
                font=theme.font(9), padx=10, pady=5, bd=0,
                highlightthickness=0, cursor="hand2",
            )
            button.pack(side="left")
            button.bind(
                "<Button-1>",
                lambda _e, b=button, source=entries: self._toggle(b, source),
            )
            button.bind(
                "<Enter>", lambda _e, b=button: self._hover(b, True)
            )
            button.bind(
                "<Leave>", lambda _e, b=button: self._hover(b, False)
            )
            self._buttons.append(button)

        tk.Frame(self, bg=theme.BORDER, height=1).grid(
            row=1, column=0, sticky="ew"
        )

    # ------------------------------------------------------------------ state
    def _hover(self, button: tk.Label, active: bool) -> None:
        if button is self._open_button:
            return
        button.configure(
            bg=theme.BUTTON_HOVER if active else theme.BG,
            fg=theme.TEXT if active else theme.TEXT_SOFT,
        )

    def _set_active(self, button: tk.Label | None) -> None:
        self._open_button = button
        for candidate in self._buttons:
            if candidate is button:
                candidate.configure(bg=theme.ACCENT_SOFT, fg=theme.TEXT)
            else:
                candidate.configure(bg=theme.BG, fg=theme.TEXT_SOFT)

    def _toggle(self, button: tk.Label, source: MenuSource) -> None:
        was_open = self._open_button is button and self._popup is not None
        self._close()
        if not was_open:
            self._open(button, source)

    def _open(self, button: tk.Label, source: MenuSource) -> None:
        entries = source() if callable(source) else source
        if not entries:
            return
        self._set_active(button)
        self._popup = _Popup(self, button, entries, self._close)

    def _close(self) -> None:
        popup, self._popup = self._popup, None
        self._set_active(None)
        if popup is not None:
            popup.close()

    def close_popup(self) -> None:
        """Dismiss any open dropdown, e.g. before menu entries change."""
        self._close()
