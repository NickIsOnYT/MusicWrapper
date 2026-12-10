"""Settings window content, including the Wrapped counting schedule."""
from __future__ import annotations

import tkinter as tk
from datetime import datetime
from tkinter import ttk
from typing import Any

from .. import config, icons, theme, wrapped_config
from ..thumbar import ThumbarButtons
from ..tray import TrayIcon
from ..ui_controls import RoundButton, ScrollFrame
from ..ui_pickers import DatePickerPopup, TimePickerPopup


class SettingsView(ttk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._wrapped_entries: list[tuple[ttk.Entry, tk.BooleanVar]] = []
        self._suppress_save = False
        self._picker: tk.Toplevel | None = None

        settings = wrapped_config.load(app.db)
        self.dark_var = tk.BooleanVar(value=theme.MODE == "dark")
        self.open_maximized = tk.BooleanVar(value=self._open_maximized_enabled())
        self.taskbar_controls = tk.BooleanVar(
            value=self._taskbar_controls_enabled()
        )
        self.close_to_tray = tk.BooleanVar(value=self._close_to_tray_enabled())
        self._taskbar_available = ThumbarButtons.available()
        self._tray_available = TrayIcon.available()

        self.start_enabled = tk.BooleanVar(value=settings.start_enabled)
        self.start_date = tk.StringVar(value=wrapped_config.format_md(settings.start, False))
        self.start_time = tk.StringVar(value=wrapped_config.format_time(settings.start))
        self.stop_enabled = tk.BooleanVar(value=settings.stop_enabled)
        self.stop_date = tk.StringVar(value=wrapped_config.format_md(settings.stop, False))
        self.stop_time = tk.StringVar(value=wrapped_config.format_time(settings.stop))
        self.popup_enabled = tk.BooleanVar(value=settings.popup_enabled)
        self.popup_date = tk.StringVar(value=wrapped_config.format_md(settings.popup, False))
        self.popup_time = tk.StringVar(value=wrapped_config.format_time(settings.popup))

        self._build()
        self._sync_wrapped_state()
        self._update_previews()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=24, pady=(20, 10))
        ttk.Label(header, text="Settings", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(header, text="Changes are saved automatically.",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 0))

        self.notebook = ttk.Notebook(self)
        self.notebook.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        self._appearance_tab()
        self._library_tab()
        self._playback_tab()
        self._wrapped_tab()
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _tab(self, title: str) -> ttk.Frame:
        frame = ttk.Frame(self.notebook, style="TFrame", padding=(16, 14))
        self.notebook.add(frame, text=title)
        return frame

    def _card(self, parent: tk.Misc, title: str, subtitle: str = "") -> ttk.Frame:
        card = ttk.Frame(parent, style="Outlined.TFrame", padding=16)
        card.pack(fill="x", pady=(0, 12))
        ttk.Label(card, text=title, style="CardTitle.TLabel").pack(anchor="w")
        if subtitle:
            ttk.Label(card, text=subtitle, style="CardMuted.TLabel",
                      wraplength=560, justify="left").pack(anchor="w", pady=(2, 8))
        body = ttk.Frame(card, style="Card.TFrame")
        body.pack(fill="x")
        return body

    def _appearance_tab(self) -> None:
        tab = self._tab("Appearance")
        body = self._card(tab, "Theme", "Applies to every MusicWrapper window.")
        ttk.Checkbutton(
            body, text="Dark mode", variable=self.dark_var,
            style="Settings.TCheckbutton", command=self._toggle_dark,
        ).pack(anchor="w")
        ttk.Label(body, text="Use dark colours across the app.",
                  style="CardMuted.TLabel").pack(anchor="w", pady=(2, 0))

        window = self._card(
            tab, "Window",
            "Choose how the main window opens, returns from the tray and "
            "appears in the taskbar preview.",
        )
        ttk.Checkbutton(
            window, text="Always open the main window maximized",
            variable=self.open_maximized, style="Settings.TCheckbutton",
            command=self._toggle_open_maximized,
        ).pack(anchor="w")
        ttk.Label(
            window,
            text="The main window fills the screen on startup. MusicWrapper "
                 "also remembers its normal size and position.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 0))

        taskbar_check = ttk.Checkbutton(
            window,
            text="Show previous, play/pause and next in the taskbar preview",
            variable=self.taskbar_controls, style="Settings.TCheckbutton",
            command=self._toggle_taskbar_controls,
        )
        taskbar_check.pack(anchor="w", pady=(12, 0))
        if self._taskbar_available:
            ttk.Label(
                window,
                text="Controls playback from the thumbnail shown when you "
                     "hover over MusicWrapper's taskbar button.",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))
        else:
            taskbar_check.state(["disabled"])
            ttk.Label(
                window,
                text="Taskbar preview controls require Windows and the "
                     "comtypes package.",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))

        tray = self._card(
            tab, "System tray",
            "Keep MusicWrapper running in the notification area when the "
            "window is closed. The tray menu can reopen it or quit for good.",
        )
        check = ttk.Checkbutton(
            tray, text="Close button hides MusicWrapper to the tray",
            variable=self.close_to_tray, style="Settings.TCheckbutton",
            command=self._toggle_close_to_tray,
        )
        check.pack(anchor="w")
        if self._tray_available:
            ttk.Label(
                tray, text="Click the tray icon to reopen MusicWrapper.",
                style="CardMuted.TLabel",
            ).pack(anchor="w", pady=(2, 0))
        else:
            check.state(["disabled"])
            ttk.Label(
                tray, text="The system tray needs the pystray package. "
                           "Install it with: pip install pystray",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))

    def _library_tab(self) -> None:
        tab = self._tab("Library")
        body = self._card(tab, "Music folders")
        ttk.Label(body, text="Data folder", style="Card.TLabel",
                  font=theme.font(9, "bold")).pack(anchor="w")
        ttk.Label(body, text=str(config.DATA_DIR), style="CardMuted.TLabel",
                  wraplength=560, justify="left").pack(anchor="w", pady=(2, 10))
        buttons = ttk.Frame(body, style="Card.TFrame")
        buttons.pack(anchor="w")
        add = RoundButton(
            buttons, text="Add folder\u2026",
            icon=icons.photo(buttons, "plus", 14, theme.ICON),
            command=self.app.add_folder_dialog, kind="normal",
            surface=theme.PANEL, radius=8,
        )
        add.pack(side="left", padx=(0, 6))
        rescan = RoundButton(
            buttons, text="Rescan all folders",
            icon=icons.photo(buttons, "repeat", 14, theme.ICON),
            command=self.app.rescan_all, kind="normal",
            surface=theme.PANEL, radius=8,
        )
        rescan.pack(side="left")

    def _playback_tab(self) -> None:
        tab = self._tab("Playback")
        body = self._card(tab, "VLC playback")
        if self.app.player is not None:
            status = "VLC is available."
        else:
            status = self.app.player_error or "Playback is unavailable."
        ttk.Label(body, text=status, style="CardMuted.TLabel",
                  wraplength=560, justify="left").pack(anchor="w")

    def _wrapped_tab(self) -> None:
        tab = self._tab("Wrapped")
        scroll = ScrollFrame(tab, bg=theme.BG)
        scroll.pack(fill="both", expand=True)
        body = ttk.Frame(scroll.inner, style="TFrame")
        body.pack(fill="both", expand=True, padx=2, pady=2)

        counting = self._card(
            body, "Counting window",
            "Set when a Wrapped year starts and stops counting plays. "
            "Dates repeat every year in local time.",
        )
        self._toggle_row(
            counting, "Use a custom start date and time",
            self.start_enabled, self.start_date, self.start_time,
        )
        self._toggle_row(
            counting, "Use a custom stop date and time",
            self.stop_enabled, self.stop_date, self.stop_time,
        )
        self.window_preview = ttk.Label(
            counting, text="", style="Card.TLabel", font=theme.font(9, "bold"),
            wraplength=560, justify="left",
        )
        self.window_preview.pack(anchor="w", pady=(10, 10))
        RoundButton(
            counting, text="Reset counting to calendar year",
            icon=icons.photo(counting, "repeat", 14, theme.ICON),
            command=self._reset_counting, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(anchor="w")

        notice = self._card(
            body, "Ready notification",
            "Show a popup when a Wrapped is ready. The popup can open the "
            "Wrapped window for that year.",
        )
        self._toggle_row(
            notice, "Show a popup when Wrapped is ready",
            self.popup_enabled, self.popup_date, self.popup_time,
        )
        self.popup_preview = ttk.Label(
            notice, text="", style="CardMuted.TLabel",
            wraplength=560, justify="left",
        )
        self.popup_preview.pack(anchor="w", pady=(10, 0))

        self.wrapped_error = ttk.Label(
            body, text="", style="Muted.TLabel", foreground=theme.RED,
            wraplength=560, justify="left",
        )
        self.wrapped_error.pack(anchor="w", pady=(0, 10))

        notes = self._card(body, "Notes")
        ttk.Label(
            notes,
            text="Plays outside the counting window stay in your history but "
                 "do not count toward that Wrapped year.\n\n"
                 "A start in December with a stop in November counts December "
                 "with the following Wrapped, for example a window of "
                 "12-01 00:00 to 11-30 23:59.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w")

        scroll.bind_wheel()

    def _toggle_row(self, parent: tk.Misc, text: str, enabled: tk.BooleanVar,
                    date_var: tk.StringVar, time_var: tk.StringVar) -> None:
        ttk.Checkbutton(
            parent, text=text, variable=enabled,
            style="Settings.TCheckbutton", command=self._wrapped_toggled,
        ).pack(anchor="w")
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(anchor="w", padx=(22, 0), pady=(3, 10))
        ttk.Label(row, text="Date", style="CardMuted.TLabel").pack(side="left")
        date_entry = ttk.Entry(row, textvariable=date_var, width=8,
                               justify="center")
        date_entry.pack(side="left", padx=(6, 10))
        ttk.Label(row, text="Time", style="CardMuted.TLabel").pack(side="left")
        time_entry = ttk.Entry(row, textvariable=time_var, width=7,
                               justify="center")
        time_entry.pack(side="left", padx=(6, 0))
        ttk.Label(row, text="(Click to pick \u00b7 MM-DD, HH:MM)", style="CardMuted.TLabel").pack(
            side="left", padx=(10, 0)
        )
        date_entry.bind(
            "<ButtonRelease-1>",
            lambda _event, entry=date_entry, var=date_var:
                self._open_date_picker(entry, var),
            add="+",
        )
        time_entry.bind(
            "<ButtonRelease-1>",
            lambda _event, entry=time_entry, var=time_var:
                self._open_time_picker(entry, var),
            add="+",
        )
        for entry in (date_entry, time_entry):
            entry.bind("<FocusOut>", lambda _e: self._save_wrapped())
            entry.bind("<Return>", lambda _e: self._save_wrapped())
            self._wrapped_entries.append((entry, enabled))

    # ------------------------------------------------------------------ public
    def selected_tab(self) -> int:
        try:
            return int(self.notebook.index(self.notebook.select()))
        except tk.TclError:
            return 0

    def select_tab(self, index: int) -> None:
        try:
            tabs = self.notebook.tabs()
            if tabs:
                self.notebook.select(tabs[max(0, min(int(index), len(tabs) - 1))])
        except (tk.TclError, ValueError):
            pass

    def refresh(self) -> None:
        """Reload the Wrapped schedule from storage without rebuilding widgets."""
        settings = wrapped_config.load(self.app.db)
        self._suppress_save = True
        try:
            self.start_enabled.set(settings.start_enabled)
            self.start_date.set(wrapped_config.format_md(settings.start, False))
            self.start_time.set(wrapped_config.format_time(settings.start))
            self.stop_enabled.set(settings.stop_enabled)
            self.stop_date.set(wrapped_config.format_md(settings.stop, False))
            self.stop_time.set(wrapped_config.format_time(settings.stop))
            self.popup_enabled.set(settings.popup_enabled)
            self.popup_date.set(wrapped_config.format_md(settings.popup, False))
            self.popup_time.set(wrapped_config.format_time(settings.popup))
        finally:
            self._suppress_save = False
        self._sync_wrapped_state()
        self._update_previews()

    # ------------------------------------------------------------------ actions
    def _on_tab_changed(self, _event=None) -> None:
        if hasattr(self, "wrapped_error"):
            self._save_wrapped()

    def _toggle_dark(self) -> None:
        self.app.set_theme_mode("dark" if self.dark_var.get() else "light")

    def _open_maximized_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("open_maximized", "0") or "0") == "1"
        except Exception:
            return False

    def _toggle_open_maximized(self) -> None:
        self.app.set_open_maximized(bool(self.open_maximized.get()))

    def _taskbar_controls_enabled(self) -> bool:
        try:
            return (
                self.app.db.get_setting("taskbar_controls", "1") or "1"
            ) == "1"
        except Exception:
            return True

    def _toggle_taskbar_controls(self) -> None:
        self.app.set_taskbar_controls(bool(self.taskbar_controls.get()))

    def _close_to_tray_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("close_to_tray", "0") or "0") == "1"
        except Exception:
            return False

    def _toggle_close_to_tray(self) -> None:
        self.app.set_close_to_tray(bool(self.close_to_tray.get()))

    def _wrapped_toggled(self) -> None:
        self._sync_wrapped_state()
        self._save_wrapped()

    def _sync_wrapped_state(self) -> None:
        for entry, enabled in self._wrapped_entries:
            try:
                entry.state(["!disabled"] if enabled.get() else ["disabled"])
            except tk.TclError:
                pass

    def _save_wrapped(self) -> bool:
        if self._suppress_save:
            return True
        try:
            if not self.winfo_exists():
                return True
        except tk.TclError:
            return True
        values: dict[str, str] = {}
        fields = (
            ("start", self.start_enabled, self.start_date, self.start_time,
             wrapped_config.DEFAULT_START_TEXT),
            ("stop", self.stop_enabled, self.stop_date, self.stop_time,
             wrapped_config.DEFAULT_STOP_TEXT),
            ("popup", self.popup_enabled, self.popup_date, self.popup_time,
             wrapped_config.DEFAULT_POPUP_TEXT),
        )
        for name, enabled, date_var, time_var, default in fields:
            raw = f"{date_var.get().strip()} {time_var.get().strip()}"
            parsed = wrapped_config.parse_md(raw, (0, 0, 0, 0))
            if parsed == (0, 0, 0, 0):
                if enabled.get():
                    self.wrapped_error.configure(
                        text="Use MM-DD for the date and HH:MM for the time."
                    )
                    return False
                raw = default
            else:
                raw = (f"{parsed[0]:02d}-{parsed[1]:02d} "
                       f"{parsed[2]:02d}:{parsed[3]:02d}")
            values[f"wrapped_{name}_enabled"] = "1" if enabled.get() else "0"
            values[f"wrapped_{name}"] = raw

        for key, value in values.items():
            self.app.db.set_setting(key, value)
        self.wrapped_error.configure(text="")
        self._update_previews()
        self.app.wrapped_settings_changed()
        return True

    def _close_picker(self) -> None:
        picker = self._picker
        self._picker = None
        if picker is None:
            return
        try:
            if picker.winfo_exists():
                picker.close()
        except tk.TclError:
            pass

    def _open_date_picker(self, entry: ttk.Entry, var: tk.StringVar) -> None:
        if entry.instate(["disabled"]):
            return
        self._close_picker()
        month, day = 1, 1
        try:
            month_text, day_text = var.get().strip().replace("/", "-").split("-")
            month, day = int(month_text), int(day_text)
            datetime(2024, month, day)
        except Exception:
            month, day = 1, 1

        def picked(month_value: int, day_value: int) -> None:
            var.set(f"{month_value:02d}-{day_value:02d}")
            self._picker = None
            self._save_wrapped()
            entry.after(30, entry.focus_set)

        self._picker = DatePickerPopup(entry, month, day, picked)

    def _open_time_picker(self, entry: ttk.Entry, var: tk.StringVar) -> None:
        if entry.instate(["disabled"]):
            return
        self._close_picker()
        hour, minute = 0, 0
        try:
            hour_text, minute_text = var.get().strip().split(":")
            hour, minute = int(hour_text), int(minute_text)
            datetime(2024, 1, 1, hour, minute)
        except Exception:
            hour, minute = 0, 0

        def picked(hour_value: int, minute_value: int) -> None:
            var.set(f"{hour_value:02d}:{minute_value:02d}")
            self._picker = None
            self._save_wrapped()
            entry.after(30, entry.focus_set)

        self._picker = TimePickerPopup(entry, hour, minute, picked)

    def _reset_counting(self) -> None:
        self._suppress_save = True
        try:
            self.start_enabled.set(False)
            self.start_date.set("01-01")
            self.start_time.set("00:00")
            self.stop_enabled.set(False)
            self.stop_date.set("01-01")
            self.stop_time.set("00:00")
        finally:
            self._suppress_save = False
        self._sync_wrapped_state()
        self._save_wrapped()

    def _update_previews(self) -> None:
        settings = wrapped_config.load(self.app.db)
        now = datetime.now()
        year = wrapped_config.current_year(now, settings)
        if hasattr(self, "window_preview"):
            self.window_preview.configure(
                text=f"{year} counting window: {wrapped_config.describe(year, settings)}"
            )
        if hasattr(self, "popup_preview"):
            upcoming = wrapped_config.next_popup(now, settings)
            if not settings.popup_enabled:
                text = "Ready popups are turned off."
            elif upcoming is None:
                text = "No upcoming notification."
            else:
                target, when = upcoming
                text = (f"Next popup: {when.strftime('%b')} {when.day}, "
                        f"{when.year} at {when:%H:%M} for Wrapped {target}.")
            self.popup_preview.configure(text=text)
