"""Settings window content, including the Wrapped counting schedule."""
from __future__ import annotations

import math
import os
import tkinter as tk
import base64
import json
from datetime import datetime
from tkinter import filedialog, ttk
from typing import Any

from .. import (config, icons, media_keys, single_instance, theme,
                visualizer_config, wrapped_config)
from ..thumbar import ThumbarButtons
from ..tray import TrayIcon
from .. import win_theme
from ..ui_controls import RoundButton, ScrollFrame
from ..ui_dialogs import ListDialog, ask_confirm
from ..ui_pickers import ColorPickerPopup, DatePickerPopup, TimePickerPopup


class _PageStack(ttk.Frame):
    """A notebook-like page stack with no built-in tab strip.

    Settings uses a custom tab bar in its header, so the pages only need to be
    swapped in the content area.
    """

    def __init__(self, master: tk.Misc):
        super().__init__(master, style="TFrame")
        self._pages: list[tuple[tk.Misc, str]] = []
        self._selected: tk.Misc | None = None

    def add(self, page: tk.Misc, text: str = "") -> None:
        self._pages.append((page, text))
        page.pack_forget()
        if self._selected is None:
            self.select(page)

    def tabs(self) -> tuple[tk.Misc, ...]:
        return tuple(page for page, _text in self._pages)

    def select(self, page: tk.Misc | int | None = None) -> tk.Misc | None:
        if page is None:
            return self._selected
        if isinstance(page, int):
            page = self._pages[page][0]
        for child, _text in self._pages:
            if child is page:
                child.pack(fill="both", expand=True)
            else:
                child.pack_forget()
        self._selected = page
        self.event_generate("<<NotebookTabChanged>>")
        return page

    def index(self, page: tk.Misc) -> int:
        for index, (child, _text) in enumerate(self._pages):
            if child is page:
                return index
        return -1

    def tab(self, page: tk.Misc | int, option: str | None = None,
            **kwargs) -> str | dict[str, str]:
        if isinstance(page, int):
            page = self._pages[page][0]
        for child, text in self._pages:
            if child is page:
                if option == "text":
                    return text
                return {"text": text}
        return "" if option else {}


class _BackupRestoreDialog(tk.Toplevel):
    """Separate backup selection window with themed controls."""

    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master)
        self.app = app
        self.withdraw()
        self.title("Backup & Restore")
        self.configure(bg=theme.BG)
        self.minsize(520, 420)
        try:
            self.transient(master.winfo_toplevel())
        except tk.TclError:
            pass
        if config.LOGO_ICO.exists():
            try:
                self.iconbitmap(default=str(config.LOGO_ICO))
            except tk.TclError:
                pass

        self.include_settings = tk.BooleanVar(value=True)
        self.include_metadata = tk.BooleanVar(value=True)
        self.include_stats = tk.BooleanVar(value=True)
        self._build()
        self.protocol("WM_DELETE_WINDOW", self._close)
        self.bind("<Escape>", lambda _event: self._close())
        self.update_idletasks()
        parent = master.winfo_toplevel()
        width, height = 520, 420
        x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
        y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        self.geometry(f"{width}x{height}+{x}+{y}")
        self.deiconify()
        self.lift()
        try:
            self.grab_set()
            win_theme.apply_window(self)
        except tk.TclError:
            pass

    def _build(self) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=20, pady=(18, 10))
        ttk.Label(header, text="Backup & Restore",
                  style="Heading.TLabel").pack(anchor="w")
        ttk.Label(
            header,
            text="Choose what to include in a backup or restore.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(2, 0))

        card = ttk.Frame(self, style="Outlined.TFrame", padding=16)
        card.pack(fill="both", expand=True, padx=20, pady=(0, 12))
        ttk.Label(card, text="Data to include", style="CardTitle.TLabel").pack(
            anchor="w", pady=(0, 8)
        )
        ttk.Checkbutton(
            card, text="Settings and preferences",
            variable=self.include_settings, style="Settings.TCheckbutton",
        ).pack(anchor="w", pady=(0, 6))
        ttk.Checkbutton(
            card, text="Metadata sidecar data",
            variable=self.include_metadata, style="Settings.TCheckbutton",
        ).pack(anchor="w", pady=(0, 6))
        ttk.Label(
            card,
            text="Includes saved lyrics, track notes and WAV/unsupported-file metadata overrides.",
            style="CardMuted.TLabel", wraplength=440, justify="left",
        ).pack(anchor="w", padx=(22, 0), pady=(0, 10))
        ttk.Checkbutton(
            card, text="Wrapped listening statistics",
            variable=self.include_stats, style="Settings.TCheckbutton",
        ).pack(anchor="w")
        ttk.Label(
            card,
            text="Includes the raw listening history used to calculate Wrapped.",
            style="CardMuted.TLabel", wraplength=440, justify="left",
        ).pack(anchor="w", padx=(22, 0), pady=(3, 0))

        footer = ttk.Frame(self, style="TFrame")
        footer.pack(fill="x", padx=20, pady=(0, 18))
        RoundButton(
            footer, text="Close", command=self._close, kind="normal",
            surface=theme.BG, radius=8,
        ).pack(side="right")
        RoundButton(
            footer, text="Restore backup\u2026", command=self._restore,
            kind="normal", surface=theme.BG, radius=8,
        ).pack(side="right", padx=(0, 8))
        RoundButton(
            footer, text="Create backup\u2026", command=self._create,
            kind="accent", surface=theme.BG, radius=8,
        ).pack(side="right", padx=(0, 8))

    def _selected(self) -> tuple[bool, bool, bool]:
        return (
            bool(self.include_settings.get()),
            bool(self.include_metadata.get()),
            bool(self.include_stats.get()),
        )

    def _close(self) -> None:
        try:
            self.grab_release()
        except tk.TclError:
            pass
        try:
            self.destroy()
        except tk.TclError:
            pass

    def _create(self) -> None:
        settings, metadata, stats = self._selected()
        if not any((settings, metadata, stats)):
            self.app.toast("Select at least one data type to back up.")
            return
        path = filedialog.asksaveasfilename(
            parent=self, title="Create MusicWrapper Backup",
            defaultextension=".json",
            filetypes=[("JSON file", "*.json"), ("All files", "*.*")],
            initialfile=f"MusicWrapper-backup-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json",
        )
        if not path:
            return

        payload: dict[str, Any] = {
            "format": "MusicWrapperBackup",
            "version": 1,
            "created_at": datetime.now().isoformat(),
        }
        if settings:
            payload["settings"] = self.app.db.all_settings()
        if metadata:
            sidecars = self.app.db.sidecar_metadata()
            wav_entries: list[dict[str, Any]] = []
            for entry in self.app.wav_meta.entries():
                track = self.app.db.get_track(int(entry["track_id"]))
                wav_entries.append({
                    **entry,
                    "track_path": str(track["path"]) if track else "",
                })
            wav_art = [
                {"key": entry["key"], "data": base64.b64encode(entry["data"]).decode("ascii")}
                for entry in self.app.wav_meta.art_entries()
            ]
            payload["metadata"] = {
                **sidecars,
                "wav": wav_entries,
                "wav_art": wav_art,
            }
        if stats:
            payload["stats"] = {
                "plays": self.app.db.wrapped_plays("all"),
            }
        try:
            with open(path, "w", encoding="utf-8") as handle:
                json.dump(payload, handle, ensure_ascii=False, indent=2)
            self.app.toast(f"Backup created: {os.path.basename(path)}")
        except Exception as exc:
            self.app.toast(f"Could not create backup: {exc}")

    def _restore(self) -> None:
        settings, metadata, stats = self._selected()
        if not any((settings, metadata, stats)):
            self.app.toast("Select at least one data type to restore.")
            return
        path = filedialog.askopenfilename(
            parent=self, title="Restore MusicWrapper Backup",
            filetypes=[("JSON file", "*.json"), ("All files", "*.*")],
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as handle:
                payload = json.load(handle)
        except Exception as exc:
            self.app.toast(f"Could not read backup: {exc}")
            return
        if not isinstance(payload, dict) or payload.get("format") != "MusicWrapperBackup":
            self.app.toast("This is not a valid MusicWrapper backup.")
            return
        if not ask_confirm(
            self, "Restore backup",
            "Restore the selected data types from this backup?\n\n"
            "Existing values in the selected categories may be replaced.",
            confirm_text="Restore",
        ):
            return

        restored: list[str] = []
        try:
            if settings and isinstance(payload.get("settings"), dict):
                for key, value in payload["settings"].items():
                    self.app.db.set_setting(str(key), str(value))
                restored.append("settings")

            if metadata and isinstance(payload.get("metadata"), dict):
                data = payload["metadata"]
                tracks = self.app.db.all_tracks(include_missing=True)
                by_path: dict[str, int] = {}
                for track in tracks:
                    path_key = os.path.normcase(os.path.normpath(str(track["path"])))
                    by_path[path_key] = int(track["id"])

                for row in data.get("lyrics", []) or []:
                    track_path = str(row.get("track_path") or "")
                    track_id = by_path.get(os.path.normcase(os.path.normpath(track_path)))
                    if track_id is not None:
                        self.app.db.set_track_lyrics(
                            track_id, track_path, str(row.get("lines_json") or "[]")
                        )
                for row in data.get("notes", []) or []:
                    track_path = str(row.get("track_path") or "")
                    track_id = by_path.get(os.path.normcase(os.path.normpath(track_path)))
                    if track_id is not None:
                        self.app.db.set_track_note(
                            track_id, track_path, str(row.get("note_text") or "")
                        )

                art: dict[str, bytes] = {}
                for item in data.get("wav_art", []) or []:
                    try:
                        art[str(item["key"])] = base64.b64decode(str(item["data"]), validate=True)
                    except Exception:
                        continue
                for entry in data.get("wav", []) or []:
                    track_path = str(entry.get("track_path") or "")
                    track_id = by_path.get(os.path.normcase(os.path.normpath(track_path)))
                    if track_id is None:
                        continue
                    remove_art = entry.get("art_key") == ""
                    art_key = entry.get("art_key")
                    art_data = art.get(str(art_key)) if art_key else None
                    values = {
                        key: entry.get(key)
                        for key in ("title", "artist", "album", "genre", "year",
                                    "track_number", "disc_number")
                    }
                    self.app.wav_meta.save(
                        track_id, values, art_data=art_data,
                        remove_art=remove_art,
                    )
                restored.append("metadata sidecars")

            if stats and isinstance(payload.get("stats"), dict):
                plays = payload["stats"].get("plays", []) or []
                tracks = self.app.db.all_tracks(include_missing=True)
                by_path: dict[str, int] = {}
                for track in tracks:
                    path_key = os.path.normcase(os.path.normpath(str(track["path"])))
                    by_path[path_key] = int(track["id"])
                self.app.db.clear_all_wrapped()
                for play in plays:
                    track_path = str(play.get("path") or "")
                    track_id = by_path.get(os.path.normcase(os.path.normpath(track_path)))
                    if track_id is None:
                        continue
                    try:
                        started_at = float(play["started_at"])
                        listened = float(play.get("listened_seconds") or 0)
                    except (KeyError, TypeError, ValueError):
                        continue
                    play_id = self.app.db.add_play(track_id, started_at)
                    if listened > 0:
                        self.app.db.add_listened(play_id, listened)
                restored.append("Wrapped statistics")

            self.app.wrapped_settings_changed()
            self.app.toast("Restored " + ", ".join(restored) + ".")
        except Exception as exc:
            self.app.toast(f"Could not restore backup: {exc}")


class SettingsView(ttk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._wrapped_entries: list[tuple[ttk.Entry, tk.BooleanVar]] = []
        self._viz_controls: list[Any] = []
        self._viz_option_controls: list[Any] = []
        self._suppress_save = False
        self._suppress_viz_save = False
        self._viz_save_after: str | None = None
        self._picker: tk.Toplevel | None = None
        self._tab_scrolls: list[ScrollFrame] = []
        self._tab_buttons: list[tk.Button] = []

        settings = wrapped_config.load(app.db)
        viz = visualizer_config.load(app.db)
        self.dark_var = tk.BooleanVar(value=theme.MODE == "dark")
        self.font_var = tk.StringVar(value=theme.font_choice_label())
        self.extra_font_var = tk.StringVar(value=theme.extra_font_label())
        self.font_scale_var = tk.StringVar(value=str(theme.FONT_SCALE))
        self.open_maximized = tk.BooleanVar(value=self._open_maximized_enabled())
        self.taskbar_controls = tk.BooleanVar(
            value=self._taskbar_controls_enabled()
        )
        self.close_to_tray = tk.BooleanVar(value=self._close_to_tray_enabled())
        self.minimize_to_tray = tk.BooleanVar(
            value=self._minimize_to_tray_enabled()
        )
        self.tray_always = tk.BooleanVar(value=self._tray_always_enabled())
        self.square_artwork = tk.BooleanVar(value=theme.SQUARE_ARTWORK)
        self.square_buttons = tk.BooleanVar(value=theme.SQUARE_BUTTONS)
        self.visualizer_enabled = tk.BooleanVar(
            value=self._visualizer_enabled()
        )
        self.lyrics_enabled = tk.BooleanVar(
            value=self._lyrics_enabled()
        )
        self.lyrics_hide_info = tk.BooleanVar(
            value=self._lyrics_hide_info()
        )
        self.lyrics_refresh_button = tk.BooleanVar(
            value=self._lyrics_refresh_button()
        )
        self.lyrics_click_seek = tk.BooleanVar(
            value=self._lyrics_click_seek()
        )
        self.lyrics_disable_animations = tk.BooleanVar(
            value=self._lyrics_disable_animations()
        )
        self.speed_controls_enabled = tk.BooleanVar(
            value=self._speed_controls_enabled()
        )
        self.remember_current_track = tk.BooleanVar(
            value=(
                app.db.get_setting("remember_current_track", "0") or "0"
            ) == "1"
        )
        self.remember_queue = tk.BooleanVar(
            value=(app.db.get_setting("remember_queue", "0") or "0") == "1"
        )
        self.favorites_enabled = tk.BooleanVar(
            value=app.favorites_enabled
        )
        self.scan_on_startup = tk.BooleanVar(
            value=(app.db.get_setting("scan_on_startup", "1") or "1") == "1"
        )
        self.viz_min_freq = tk.IntVar(value=viz.min_freq)
        self.viz_max_freq = tk.IntVar(value=viz.max_freq)
        self.viz_max_height = tk.IntVar(value=viz.max_height)
        self.viz_fade_speed = tk.IntVar(value=viz.fade_speed)
        self.viz_sensitivity = tk.IntVar(value=viz.sensitivity)
        self.viz_bar_density = tk.IntVar(value=viz.bar_density)
        self.viz_show_bars = tk.BooleanVar(value=viz.show_bars)
        self.viz_show_peaks = tk.BooleanVar(value=viz.show_peaks)
        self.viz_show_baseline = tk.BooleanVar(value=viz.show_baseline)
        self.viz_two_tone = tk.BooleanVar(value=viz.two_tone)
        self.viz_high_level_highlight = tk.BooleanVar(
            value=viz.high_level_highlight
        )
        self.viz_rounded_bars = tk.BooleanVar(value=viz.rounded_bars)
        self.single_instance = tk.BooleanVar(
            value=self._single_instance_enabled()
        )
        self.media_keys = tk.BooleanVar(value=self._media_keys_enabled())
        self._taskbar_available = ThumbarButtons.available()
        self._tray_available = TrayIcon.available()
        self._single_instance_available = single_instance.available()
        self._media_keys_available = media_keys.available()
        self.retake_media_keys_button: RoundButton | None = None

        self.wrapped_tracking_enabled = tk.BooleanVar(
            value=settings.tracking_enabled
        )
        self.start_enabled = tk.BooleanVar(value=settings.start_enabled)
        self.start_date = tk.StringVar(value=wrapped_config.format_md(settings.start, False))
        self.start_time = tk.StringVar(value=wrapped_config.format_time(settings.start))
        self.stop_enabled = tk.BooleanVar(value=settings.stop_enabled)
        self.stop_date = tk.StringVar(value=wrapped_config.format_md(settings.stop, False))
        self.stop_time = tk.StringVar(value=wrapped_config.format_time(settings.stop))
        self.popup_enabled = tk.BooleanVar(value=settings.popup_enabled)
        self.popup_date = tk.StringVar(value=wrapped_config.format_md(settings.popup, False))
        self.popup_time = tk.StringVar(value=wrapped_config.format_time(settings.popup))
        self.ignore_missing = tk.BooleanVar(value=settings.ignore_missing)
        self.show_tracking_note = tk.BooleanVar(
            value=settings.show_tracking_note
        )
        self.wrapped_loop_counts_as_play = tk.BooleanVar(
            value=(app.db.get_setting("wrapped_loop_counts_as_play", "1") or "1")
            == "1"
        )
        self.play_threshold_mode = tk.StringVar(
            value=settings.play_threshold_mode
        )
        self.play_threshold_seconds = tk.StringVar(
            value=wrapped_config.format_amount(settings.play_threshold_seconds)
        )
        self.play_threshold_percent = tk.StringVar(
            value=wrapped_config.format_amount(settings.play_threshold_percent)
        )
        self.pause_enabled = tk.BooleanVar(value=settings.pause_enabled)
        self.pause_start = tk.StringVar(
            value=wrapped_config.format_md(settings.pause_start, False)
        )
        self.pause_stop = tk.StringVar(
            value=wrapped_config.format_md(settings.pause_stop, False)
        )
        self._component_vars = {
            key: tk.BooleanVar(value=settings.components.get(key, True))
            for key, _label in wrapped_config.COMPONENTS
        }

        self._build()
        self.bind("<Destroy>", self._on_destroy, add="+")
        self._sync_wrapped_state()
        self._sync_visualizer_state()
        self._update_previews()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=24, pady=(20, 10))
        left = ttk.Frame(header, style="TFrame")
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="Settings", style="Heading.TLabel").pack(anchor="w")
        self._tab_bar = ttk.Frame(header, style="TFrame")
        self._tab_bar.pack(side="right", anchor="n")

        self.notebook = _PageStack(self)
        self.notebook.pack(fill="both", expand=True, padx=18, pady=(0, 18))

        self._appearance_tab()
        self._library_tab()
        self._playback_tab()
        self._wrapped_tab()
        self._build_tab_bar()
        for scroll in self._tab_scrolls:
            scroll.bind_wheel()
        self.notebook.bind("<<NotebookTabChanged>>", self._on_tab_changed)

    def _tab(self, title: str, scrollable: bool = True) -> ttk.Frame:
        page = ttk.Frame(self.notebook, style="TFrame")
        self.notebook.add(page, text=title)
        if not scrollable:
            return page
        scroll = ScrollFrame(page, bg=theme.BG)
        scroll.pack(fill="both", expand=True)
        self._tab_scrolls.append(scroll)
        frame = ttk.Frame(scroll.inner, style="TFrame", padding=(16, 14))
        frame.pack(fill="both", expand=True)
        return frame

    def _build_tab_bar(self) -> None:
        for index, tab_id in enumerate(self.notebook.tabs()):
            text = self.notebook.tab(tab_id, "text")
            button = tk.Button(
                self._tab_bar, text=text, bd=0, relief="flat",
                highlightthickness=0, takefocus=0, cursor="hand2",
                font=theme.font(9, "bold"), padx=14, pady=7,
                command=lambda selected=index: self.select_tab(selected),
            )
            button.pack(side="left", padx=(0, 4))
            self._tab_buttons.append(button)
        self._sync_tab_buttons()

    def _sync_tab_buttons(self) -> None:
        selected = self.selected_tab()
        for index, button in enumerate(self._tab_buttons):
            active = index == selected
            try:
                button.configure(
                    bg=theme.TAB_SELECTED if active else theme.TAB_BG,
                    fg=theme.TEXT if active else theme.TEXT_SOFT,
                    activebackground=(
                        theme.TAB_SELECTED if active else theme.BUTTON_HOVER
                    ),
                    activeforeground=theme.TEXT,
                )
            except tk.TclError:
                pass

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
        body = self._card(tab, "Theme")
        ttk.Checkbutton(
            body, text="Dark mode", variable=self.dark_var,
            style="Settings.TCheckbutton", command=self._toggle_dark,
        ).pack(anchor="w")

        accent = ttk.Frame(body, style="Card.TFrame")
        accent.pack(anchor="w", fill="x", pady=(14, 0))
        ttk.Label(accent, text="Accent colour", style="Card.TLabel",
                  font=theme.font(9, "bold")).pack(anchor="w")
        ttk.Label(
            accent, text="Right-click the swatch to restore its default.",
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(2, 6))
        accent_row = ttk.Frame(accent, style="Card.TFrame")
        accent_row.pack(anchor="w")
        self.accent_box = tk.Canvas(
            accent_row, width=48, height=26, bg=theme.ACCENT, bd=0,
            highlightthickness=1, highlightbackground=theme.BORDER,
            cursor="hand2", takefocus=0,
        )
        self.accent_box.pack(side="left")
        self.accent_box.bind("<Button-1>", lambda _event: self._open_accent_picker())
        self.accent_box.bind("<Button-3>", lambda _event: self._reset_accent_color())
        self.accent_label = ttk.Label(
            accent_row, text=theme.ACCENT_COLOR.upper(), style="CardMuted.TLabel",
            font=theme.mono(9),
        )
        self.accent_label.pack(side="left", padx=(9, 10))
        RoundButton(
            accent_row, text="Choose\u2026", command=self._open_accent_picker,
            kind="normal", surface=theme.PANEL, radius=8,
        ).pack(side="left")

        font_card = self._card(tab, "Font")
        ttk.Label(font_card, text="Built-in fonts", style="Card.TLabel",
                  font=theme.font(9, "bold")).pack(anchor="w", pady=(0, 4))
        self.font_box = ttk.Combobox(
            font_card, textvariable=self.font_var,
            values=theme.font_choices(), state="readonly", width=32,
        )
        self.font_box.pack(anchor="w")
        self.font_box.bind("<<ComboboxSelected>>", self._font_selected)
        ttk.Label(font_card, text="Custom fonts", style="Card.TLabel",
                  font=theme.font(9, "bold")).pack(anchor="w", pady=(10, 4))
        ttk.Label(
            font_card,
            text=("User fonts appear first; installed fonts follow. Add .ttf, "
                  ".otf, or .ttc files to this folder, then refresh: "
                  f"{config.CUSTOM_FONT_DIR}"),
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(0, 6))
        self.extra_font_box = ttk.Combobox(
            font_card, textvariable=self.extra_font_var,
            values=[label for label, _family, _source in theme.EXTRA_FONT_OPTIONS],
            state="readonly", width=40,
        )
        self.extra_font_box.pack(anchor="w")
        self.extra_font_box.bind("<<ComboboxSelected>>", self._extra_font_selected)
        font_actions = ttk.Frame(font_card, style="Card.TFrame")
        font_actions.pack(anchor="w", pady=(6, 0))
        RoundButton(
            font_actions, text="Open font folder",
            command=self.app.open_custom_font_folder,
            kind="normal", surface=theme.PANEL, radius=8,
        ).pack(side="left")
        RoundButton(
            font_actions, text="Refresh fonts", command=self._refresh_fonts,
            kind="normal", surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(6, 0))
        RoundButton(
            font_actions, text="Reset font", command=self._reset_font_settings,
            kind="normal", surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(6, 0))
        size_row = ttk.Frame(font_card, style="Card.TFrame")
        size_row.pack(anchor="w", pady=(10, 0))
        ttk.Label(size_row, text="Font size", style="Card.TLabel",
                  font=theme.font(9, "bold")).pack(side="left", padx=(0, 8))
        self.font_scale_box = ttk.Spinbox(
            size_row, from_=70, to=160, increment=5, width=6,
            textvariable=self.font_scale_var,
        )
        self.font_scale_box.pack(side="left")
        ttk.Label(size_row, text="%", style="CardMuted.TLabel").pack(
            side="left", padx=(4, 0)
        )
        RoundButton(
            size_row, text="Apply", command=self._font_scale_changed,
            kind="normal", surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(8, 0))

        button = ttk.Frame(body, style="Card.TFrame")
        button.pack(anchor="w", fill="x", pady=(14, 0))
        ttk.Label(button, text="Button colour", style="Card.TLabel",
                  font=theme.font(9, "bold")).pack(anchor="w")
        ttk.Label(
            button, text="Right-click the swatch to restore its default.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 6))
        button_row = ttk.Frame(button, style="Card.TFrame")
        button_row.pack(anchor="w")
        self.button_box = tk.Canvas(
            button_row, width=48, height=26, bg=theme.ACCENT_BUTTON, bd=0,
            highlightthickness=1, highlightbackground=theme.BORDER,
            cursor="hand2", takefocus=0,
        )
        self.button_box.pack(side="left")
        self.button_box.bind("<Button-1>", lambda _event: self._open_button_picker())
        self.button_box.bind("<Button-3>", lambda _event: self._reset_button_color())
        self.button_label = ttk.Label(
            button_row,
            text=theme.ACCENT_BUTTON.upper(),
            style="CardMuted.TLabel", font=theme.mono(9),
        )
        self.button_label.pack(side="left", padx=(9, 10))
        RoundButton(
            button_row, text="Choose\u2026", command=self._open_button_picker,
            kind="normal", surface=theme.PANEL, radius=8,
        ).pack(side="left")

        shapes = self._card(tab, "Shapes")
        ttk.Checkbutton(
            shapes, text="Square cover art",
            variable=self.square_artwork, style="Settings.TCheckbutton",
            command=self._toggle_square_artwork,
        ).pack(anchor="w")
        ttk.Checkbutton(
            shapes, text="Square buttons",
            variable=self.square_buttons, style="Settings.TCheckbutton",
            command=self._toggle_square_buttons,
        ).pack(anchor="w", pady=(8, 0))

        window = self._card(tab, "Window")
        ttk.Checkbutton(
            window, text="Always open the main window maximized",
            variable=self.open_maximized, style="Settings.TCheckbutton",
            command=self._toggle_open_maximized,
        ).pack(anchor="w")
        taskbar_check = ttk.Checkbutton(
            window,
            text="Show previous, play/pause and next in the taskbar preview",
            variable=self.taskbar_controls, style="Settings.TCheckbutton",
            command=self._toggle_taskbar_controls,
        )
        taskbar_check.pack(anchor="w", pady=(12, 0))
        if not self._taskbar_available:
            taskbar_check.state(["disabled"])
            ttk.Label(
                window,
                text="Requires Windows and the comtypes package.",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))

        single_check = ttk.Checkbutton(
            window,
            text="Only allow one copy of MusicWrapper at a time",
            variable=self.single_instance, style="Settings.TCheckbutton",
            command=self._toggle_single_instance,
        )
        single_check.pack(anchor="w", pady=(12, 0))
        if self._single_instance_available:
            ttk.Label(
                window,
                text="A second launch focuses the existing window.",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))
        else:
            single_check.state(["disabled"])
            ttk.Label(
                window,
                text="Single-instance startup requires Windows.",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))

        tray = self._card(tab, "System tray")
        always_check = ttk.Checkbutton(
            tray, text="Show the tray icon as soon as MusicWrapper starts",
            variable=self.tray_always, style="Settings.TCheckbutton",
            command=self._toggle_tray_always,
        )
        always_check.pack(anchor="w")
        check = ttk.Checkbutton(
            tray, text="Close button hides MusicWrapper to the tray",
            variable=self.close_to_tray, style="Settings.TCheckbutton",
            command=self._toggle_close_to_tray,
        )
        check.pack(anchor="w", pady=(10, 0))
        minimize_check = ttk.Checkbutton(
            tray, text="Minimize button hides MusicWrapper to the tray",
            variable=self.minimize_to_tray, style="Settings.TCheckbutton",
            command=self._toggle_minimize_to_tray,
        )
        minimize_check.pack(anchor="w", pady=(8, 0))
        if not self._tray_available:
            always_check.state(["disabled"])
            check.state(["disabled"])
            minimize_check.state(["disabled"])
            ttk.Label(
                tray, text="The system tray needs the pystray package. "
                           "Install it with: pip install pystray",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))

    def _library_tab(self) -> None:
        tab = self._tab("Library")
        favorites = self._card(
            tab, "Favourites",
            "Saved favourites remain available when this feature is re-enabled.",
        )
        ttk.Checkbutton(
            favorites, text="Enable favourites",
            variable=self.favorites_enabled,
            command=lambda: self.app.set_favorites_enabled(
                self.favorites_enabled.get()
            ), style="Settings.TCheckbutton",
        ).pack(anchor="w")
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
        RoundButton(
            buttons, text="Open data folder",
            icon=icons.photo(buttons, "folder", 14, theme.ICON),
            command=self.app.open_data_folder, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(6, 0))
        ttk.Checkbutton(
            body,
            text="Scan music folders automatically when the program starts",
            variable=self.scan_on_startup,
            command=self._save_scan_on_startup,
            style="Settings.TCheckbutton",
        ).pack(anchor="w", pady=(10, 0))

        removed_card = self._card(
            tab, "Removed tracks",
            "Songs you remove from the library are remembered so folder scans "
            "do not add them back. Restore them here if you change your mind.",
        )
        self._removed_count_label = ttk.Label(
            removed_card, text="", style="CardMuted.TLabel",
        )
        self._removed_count_label.pack(anchor="w", pady=(0, 8))
        RoundButton(
            removed_card, text="Manage removed tracks\u2026",
            icon=icons.photo(removed_card, "repeat", 14, theme.ICON),
            command=self._manage_removed_tracks, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(anchor="w")
        self._refresh_removed_count()

        missing_card = self._card(
            tab, "Missing tracks",
            "Songs whose files are no longer on disk are hidden from the "
            "library but kept so Wrapped can include or exclude their history. "
            "Clearing them permanently deletes those tracks and listening "
            "history.",
        )
        self._missing_count_label = ttk.Label(
            missing_card, text="", style="CardMuted.TLabel",
        )
        self._missing_count_label.pack(anchor="w", pady=(0, 8))
        self._refresh_missing_count()
        missing_buttons = ttk.Frame(missing_card, style="Card.TFrame")
        missing_buttons.pack(anchor="w")
        RoundButton(
            missing_buttons, text="Manage missing tracks\u2026",
            icon=icons.photo(missing_buttons, "edit", 14, theme.ICON),
            command=self._manage_missing_tracks, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left")
        RoundButton(
            missing_buttons, text="Clear all missing tracks\u2026",
            icon=icons.photo(missing_buttons, "trash", 14, theme.RED),
            command=self._clear_missing_tracks, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(8, 0))

        reset = self._card(
            tab, "Factory reset",
            "Deletes your library, playlists, listening history and settings. "
            "Music files are untouched.",
        )
        ttk.Label(
            reset, text="This cannot be undone.",
            style="CardMuted.TLabel", foreground=theme.RED,
        ).pack(anchor="w", pady=(0, 10))
        RoundButton(
            reset, text="Reset all MusicWrapper data\u2026",
            icon=icons.photo(reset, "trash", 14, theme.RED),
            command=self._factory_reset, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(anchor="w")

        settings_reset = self._card(
            tab, "Reset settings",
            "Restore all appearance, visualizer and application preferences to "
            "their defaults. Your music library, playlists and listening history "
            "are not affected.",
        )
        RoundButton(
            settings_reset, text="Reset settings to defaults\u2026",
            icon=icons.photo(settings_reset, "repeat", 14, theme.ICON),
            command=self._reset_settings, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(anchor="w")

        wav_card = self._card(
            tab, "Metadata overrides",
            "WAV files and formats without writable tags store metadata edits in MusicWrapper, not in the audio files.",
        )
        self._wav_size_label = ttk.Label(
            wav_card, text="", style="CardMuted.TLabel",
        )
        self._wav_size_label.pack(anchor="w", pady=(0, 8))
        self._refresh_wav_size()
        wav_buttons = ttk.Frame(wav_card, style="Card.TFrame")
        wav_buttons.pack(anchor="w")
        RoundButton(
            wav_buttons, text="Manage overrides\u2026",
            icon=icons.photo(wav_buttons, "edit", 14, theme.ICON),
            command=self._manage_wav_metadata, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left")
        RoundButton(
            wav_buttons, text="Clear all metadata overrides\u2026",
            icon=icons.photo(wav_buttons, "trash", 14, theme.RED),
            command=self._clear_wav_metadata, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(8, 0))
        RoundButton(
            wav_buttons, text="Remove orphaned overrides\u2026",
            icon=icons.photo(wav_buttons, "trash", 14, theme.ICON),
            command=self._purge_orphan_wav_metadata, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(8, 0))

    def _save_scan_on_startup(self) -> None:
        self.app.db.set_setting(
            "scan_on_startup", "1" if self.scan_on_startup.get() else "0"
        )

    def _playback_tab(self) -> None:
        tab = self._tab("Playback")
        body = self._card(tab, "VLC playback")
        if self.app.player is not None:
            status = "VLC is available."
        else:
            status = self.app.player_error or "Playback is unavailable."
        ttk.Label(body, text=status, style="CardMuted.TLabel",
                  wraplength=560, justify="left").pack(anchor="w")

        startup = self._card(
            tab, "Startup",
            "Restore the currently selected song when MusicWrapper starts.",
        )
        ttk.Checkbutton(
            startup,
            text="Remember the currently playing song",
            variable=self.remember_current_track,
            style="Settings.TCheckbutton",
            command=self._remember_current_track_changed,
        ).pack(anchor="w")
        ttk.Label(
            startup,
            text=("The song opens paused. It is not added to Wrapped until "
                  "you press play."),
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 0))
        self.remember_queue_check = ttk.Checkbutton(
            startup,
            text="Restore the playback queue",
            variable=self.remember_queue,
            style="Settings.TCheckbutton",
            command=lambda: self.app.set_remember_queue(
                self.remember_queue.get()
            ),
        )
        self.remember_queue_check.pack(anchor="w", pady=(8, 0))
        self._sync_remember_track_controls()

        keys = self._card(tab, "Headset and keyboard media keys")
        check = ttk.Checkbutton(
            keys, text="Control playback with media keys",
            variable=self.media_keys, style="Settings.TCheckbutton",
            command=self._toggle_media_keys,
        )
        check.pack(anchor="w")
        if self._media_keys_available:
            ttk.Label(
                keys,
                text="Works in the background and takes over system media keys.",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))
            key_actions = ttk.Frame(keys, style="Card.TFrame")
            key_actions.pack(anchor="w", pady=(8, 0))
            self.retake_media_keys_button = RoundButton(
                key_actions, text="Retake media keys",
                icon=icons.photo(key_actions, "repeat", 14, theme.ICON),
                command=self._retake_media_keys, kind="normal",
                surface=theme.PANEL, radius=8,
            )
            self.retake_media_keys_button.pack(side="left")
            ttk.Label(
                key_actions,
                text="Use this if another app has claimed the media keys.",
                style="CardMuted.TLabel", wraplength=420, justify="left",
            ).pack(side="left", padx=(9, 0))
            self._sync_media_keys_controls()
        else:
            check.state(["disabled"])
            ttk.Label(
                keys, text="Media-key control requires Windows.",
                style="CardMuted.TLabel", wraplength=560, justify="left",
            ).pack(anchor="w", pady=(2, 0))

        now_playing = self._card(tab, "Fullscreen player")
        ttk.Checkbutton(
            now_playing,
            text="Show the speed slider",
            variable=self.speed_controls_enabled,
            style="Settings.TCheckbutton",
            command=self._toggle_speed_controls,
        ).pack(anchor="w")

        lyrics_card = self._card(tab, "Lyrics")
        ttk.Checkbutton(
            lyrics_card,
            text="Enable lyrics in the fullscreen player",
            variable=self.lyrics_enabled, style="Settings.TCheckbutton",
            command=self._toggle_lyrics,
        ).pack(anchor="w")
        ttk.Label(
            lyrics_card,
            text="Toggle lyrics from the fullscreen player's top-right button.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(
            lyrics_card,
            text="Hide cover art and song info when lyrics are shown",
            variable=self.lyrics_hide_info, style="Settings.TCheckbutton",
            command=self._toggle_lyrics_hide_info,
        ).pack(anchor="w", pady=(8, 0))
        ttk.Label(
            lyrics_card,
            text="Lyrics replace the cover art and song information.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(
            lyrics_card,
            text="Show a refresh lyrics button in the fullscreen player",
            variable=self.lyrics_refresh_button, style="Settings.TCheckbutton",
            command=self._toggle_lyrics_refresh_button,
        ).pack(anchor="w", pady=(8, 0))
        ttk.Label(
            lyrics_card,
            text="Reloads lyrics from the configured source.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(
            lyrics_card,
            text="Seek to a lyric when clicking it",
            variable=self.lyrics_click_seek, style="Settings.TCheckbutton",
            command=self._toggle_lyrics_click_seek,
        ).pack(anchor="w", pady=(8, 0))
        ttk.Label(
            lyrics_card,
            text="Off by default to avoid unintended seeking.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 0))
        ttk.Checkbutton(
            lyrics_card,
            text="Disable lyrics animations",
            variable=self.lyrics_disable_animations,
            style="Settings.TCheckbutton",
            command=self._toggle_lyrics_disable_animations,
        ).pack(anchor="w", pady=(8, 0))
        ttk.Label(
            lyrics_card,
            text="Jump straight to the active line without fading or smooth scrolling.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 0))

        visualizer = self._card(tab, "Visualizer")
        ttk.Checkbutton(
            visualizer,
            text="Enable the visualizer in the fullscreen player",
            variable=self.visualizer_enabled, style="Settings.TCheckbutton",
            command=self._toggle_visualizer,
        ).pack(anchor="w")
        ttk.Label(
            visualizer,
            text="Toggle the visualizer from the fullscreen player's top-right button.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(2, 10))

        viz_options = ttk.Frame(visualizer, style="Card.TFrame")
        viz_options.pack(fill="x", padx=(22, 0))
        viz_options.grid_columnconfigure(1, weight=1)

        self._viz_value_labels: dict[str, ttk.Label] = {}
        slider_specs = (
            ("min_freq", "Min frequency", self.viz_min_freq,
             visualizer_config.MIN_FREQ_BOUNDS, self._format_hz),
            ("max_freq", "Max frequency", self.viz_max_freq,
             visualizer_config.MAX_FREQ_BOUNDS, self._format_hz),
            ("max_height", "Max height", self.viz_max_height,
             visualizer_config.MAX_HEIGHT_BOUNDS, self._format_pct),
            ("fade_speed", "Fade speed", self.viz_fade_speed,
             visualizer_config.FADE_SPEED_BOUNDS, self._format_pct),
            ("sensitivity", "Sensitivity", self.viz_sensitivity,
             visualizer_config.SENSITIVITY_BOUNDS, self._format_pct),
            ("bar_density", "Bar density", self.viz_bar_density,
             visualizer_config.BAR_DENSITY_BOUNDS, self._format_pct),
        )
        for row_idx, (key, label_text, var, bounds, fmt) in enumerate(slider_specs):
            name_label = ttk.Label(
                viz_options, text=label_text, style="Card.TLabel",
            )
            name_label.grid(row=row_idx, column=0, sticky="w", padx=(0, 12), pady=3)
            scale = ttk.Scale(
                viz_options, from_=bounds[0], to=bounds[1], orient="horizontal",
                variable=var,
                command=lambda val, k=key: self._on_viz_slider(k, val),
            )
            scale.grid(row=row_idx, column=1, sticky="ew", pady=3)
            scale.bind("<ButtonRelease-1>",
                       lambda _e: self._flush_visualizer_save(), add="+")
            value_label = ttk.Label(
                viz_options, text=fmt(var.get()), style="CardMuted.TLabel",
                font=theme.mono(9), width=10, anchor="e",
            )
            value_label.grid(row=row_idx, column=2, sticky="e",
                             padx=(10, 0), pady=3)
            for widget in (name_label, scale, value_label):
                widget.bind(
                    "<Button-3>",
                    lambda _e, k=key: self._reset_viz_slider(k),
                    add="+",
                )
                widget.bind(
                    "<Button-2>",
                    lambda _e, k=key: self._reset_viz_slider(k),
                    add="+",
                )
            self._viz_value_labels[key] = value_label
            self._viz_controls.append(scale)

        elements_row = ttk.Frame(viz_options, style="Card.TFrame")
        elements_row.grid(row=len(slider_specs), column=0, columnspan=3,
                          sticky="ew")
        elements_row.grid_columnconfigure(0, weight=1)
        elements_row.grid_columnconfigure(1, weight=1)
        ttk.Label(
            elements_row, text="Visible elements", style="Card.TLabel",
            font=theme.font(9, "bold"),
        ).grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 4))

        element_checks = (
            ("Frequency bars", self.viz_show_bars),
            ("Peak caps", self.viz_show_peaks),
            ("Baseline", self.viz_show_baseline),
            ("Two-tone bar shading", self.viz_two_tone),
            ("High-level highlight", self.viz_high_level_highlight),
            ("Rounded bars", self.viz_rounded_bars),
        )
        for idx, (text, var) in enumerate(element_checks):
            check = ttk.Checkbutton(
                elements_row, text=text, variable=var,
                style="Settings.TCheckbutton",
                command=self._on_viz_option_changed,
            )
            check.grid(
                row=1 + idx // 2, column=idx % 2, sticky="w",
                padx=(0, 16), pady=2,
            )
            self._viz_option_controls.append(check)

        reset_viz = RoundButton(
            viz_options, text="Reset visualizer defaults",
            icon=icons.photo(viz_options, "repeat", 14, theme.ICON),
            command=self._reset_visualizer_defaults, kind="normal",
            surface=theme.PANEL, radius=8,
        )
        reset_viz.grid(row=len(slider_specs) + 1, column=0, columnspan=3,
                       sticky="w", pady=(10, 0))
        self._viz_controls.append(reset_viz)

    def _wrapped_tab(self) -> None:
        body = self._tab("Wrapped")

        enable_card = self._card(
            body, "Wrapped",
            "Track your listening history to generate a year-in-review summary.",
        )
        self._wrapped_tracking_check = ttk.Checkbutton(
            enable_card,
            text="Enable Wrapped and listening history",
            variable=self.wrapped_tracking_enabled,
            style="Settings.TCheckbutton",
            command=self._toggle_wrapped_tracking,
        )
        self._wrapped_tracking_check.pack(anchor="w")

        threshold = self._card(
            body, "Play counting",
            "Only count a play in Wrapped after enough of the song has been listened to.",
        )
        seconds_row = ttk.Frame(threshold, style="Card.TFrame")
        seconds_row.pack(anchor="w")
        ttk.Radiobutton(
            seconds_row, text="Count after", value="seconds",
            variable=self.play_threshold_mode,
            style="Settings.TRadiobutton",
            command=self._wrapped_options_changed,
        ).pack(side="left")
        self.play_threshold_seconds_box = ttk.Spinbox(
            seconds_row, from_=0, to=3600, increment=1, width=6,
            textvariable=self.play_threshold_seconds,
            command=self._wrapped_options_changed,
        )
        self.play_threshold_seconds_box.pack(side="left", padx=(6, 4))
        ttk.Label(
            seconds_row, text="seconds", style="CardMuted.TLabel"
        ).pack(side="left")
        percent_row = ttk.Frame(threshold, style="Card.TFrame")
        percent_row.pack(anchor="w", pady=(4, 0))
        ttk.Radiobutton(
            percent_row, text="Count after", value="percent",
            variable=self.play_threshold_mode,
            style="Settings.TRadiobutton",
            command=self._wrapped_options_changed,
        ).pack(side="left")
        self.play_threshold_percent_box = ttk.Spinbox(
            percent_row, from_=0, to=100, increment=5, width=6,
            textvariable=self.play_threshold_percent,
            command=self._wrapped_options_changed,
        )
        self.play_threshold_percent_box.pack(side="left", padx=(6, 4))
        ttk.Label(
            percent_row, text="% of the song", style="CardMuted.TLabel"
        ).pack(side="left")
        for box in (self.play_threshold_seconds_box,
                    self.play_threshold_percent_box):
            box.bind("<FocusOut>", lambda _e: self._save_wrapped())
            box.bind("<Return>", lambda _e: self._save_wrapped())
        ttk.Label(
            threshold,
            text="Set 0 to count every play regardless of listening time.",
            style="CardMuted.TLabel", wraplength=560, justify="left",
        ).pack(anchor="w", pady=(8, 0))

        counting = self._card(
            body, "Counting window",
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

        pause = self._card(
            body, "No tracking period",
            "Exclude plays in this date range from Wrapped.",
        )
        ttk.Checkbutton(
            pause, text="Ignore plays in a date range",
            variable=self.pause_enabled, style="Settings.TCheckbutton",
            command=self._wrapped_toggled,
        ).pack(anchor="w")
        pause_row = ttk.Frame(pause, style="Card.TFrame")
        pause_row.pack(anchor="w", padx=(22, 0), pady=(3, 8))
        ttk.Label(pause_row, text="From", style="CardMuted.TLabel").pack(
            side="left"
        )
        pause_start_entry = ttk.Entry(
            pause_row, textvariable=self.pause_start, width=8,
            justify="center",
        )
        pause_start_entry.pack(side="left", padx=(6, 10))
        ttk.Label(pause_row, text="to", style="CardMuted.TLabel").pack(
            side="left"
        )
        pause_stop_entry = ttk.Entry(
            pause_row, textvariable=self.pause_stop, width=8,
            justify="center",
        )
        pause_stop_entry.pack(side="left", padx=(6, 0))
        ttk.Label(
            pause_row, text="(Click to pick \u00b7 MM-DD)",
            style="CardMuted.TLabel",
        ).pack(side="left", padx=(10, 0))
        for entry, var in (
            (pause_start_entry, self.pause_start),
            (pause_stop_entry, self.pause_stop),
        ):
            entry.bind(
                "<ButtonRelease-1>",
                lambda _event, target=entry, value=var:
                    self._open_date_picker(target, value),
                add="+",
            )
            entry.bind("<FocusOut>", lambda _e: self._save_wrapped())
            entry.bind("<Return>", lambda _e: self._save_wrapped())
            self._wrapped_entries.append((entry, self.pause_enabled))
        self.pause_preview = ttk.Label(
            pause, text="", style="CardMuted.TLabel",
            wraplength=560, justify="left",
        )
        self.pause_preview.pack(anchor="w", pady=(8, 0))

        components = self._card(
            body, "Sections",
            "Choose what appears in Wrapped and the exported poster.",
        )
        for key, label in wrapped_config.COMPONENTS:
            ttk.Checkbutton(
                components, text=label, variable=self._component_vars[key],
                style="Settings.TCheckbutton",
                command=self._wrapped_options_changed,
            ).pack(anchor="w", pady=(0, 1))

        stats = self._card(body, "Statistics")
        ttk.Checkbutton(
            stats, text="Exclude tracks whose files are no longer on disk",
            variable=self.ignore_missing, style="Settings.TCheckbutton",
            command=self._wrapped_options_changed,
        ).pack(anchor="w")
        ttk.Checkbutton(
            stats, text="Show \u201cTracking began\u201d notes",
            variable=self.show_tracking_note, style="Settings.TCheckbutton",
            command=self._wrapped_options_changed,
        ).pack(anchor="w", pady=(6, 0))
        ttk.Checkbutton(
            stats, text="Count Repeat One loops as extra plays",
            variable=self.wrapped_loop_counts_as_play,
            style="Settings.TCheckbutton",
            command=self._wrapped_options_changed,
        ).pack(anchor="w", pady=(6, 0))

        notice = self._card(body, "Ready notification")
        self._toggle_row(
            notice, "Show a popup when Wrapped is ready",
            self.popup_enabled, self.popup_date, self.popup_time,
        )
        self.popup_preview = ttk.Label(
            notice, text="", style="CardMuted.TLabel",
            wraplength=560, justify="left",
        )
        self.popup_preview.pack(anchor="w", pady=(10, 0))

        manage = self._card(
            body, "Wrapped data",
            "Delete listening history used by Wrapped. The library itself is "
            "not changed.",
        )
        years = self._wrapped_data_years()
        self.wrapped_data_year = tk.StringVar(
            value=str(years[0])
        )
        year_row = ttk.Frame(manage, style="Card.TFrame")
        year_row.pack(anchor="w", pady=(0, 10))
        ttk.Label(year_row, text="Year", style="CardMuted.TLabel").pack(
            side="left", padx=(0, 8)
        )
        self.wrapped_year_box = ttk.Combobox(
            year_row, textvariable=self.wrapped_data_year, state="readonly",
            width=8, values=[str(year) for year in years],
        )
        self.wrapped_year_box.pack(side="left")
        data_buttons = ttk.Frame(manage, style="Card.TFrame")
        data_buttons.pack(anchor="w")
        RoundButton(
            data_buttons, text="Clear this year\u2026",
            icon=icons.photo(data_buttons, "trash", 14, theme.RED),
            command=self._clear_wrapped_year, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(0, 6))
        RoundButton(
            data_buttons, text="Clear all Wrapped data\u2026",
            icon=icons.photo(data_buttons, "trash", 14, theme.RED),
            command=self._clear_all_wrapped_data, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left")
        RoundButton(
            data_buttons, text="Edit recorded plays\u2026",
            icon=icons.photo(data_buttons, "edit", 14, theme.ICON),
            command=self._manage_wrapped_plays, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="left", padx=(8, 0))
        backup = self._card(
            body, "Backup",
            "Create or restore a file containing selected app data.",
        )
        RoundButton(
            backup, text="Backup & Restore\u2026",
            icon=icons.photo(backup, "folder", 14, theme.ICON),
            command=self._open_backup_restore, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(anchor="w")

        self.wrapped_error = ttk.Label(
            body, text="", style="Muted.TLabel",
            foreground=theme.RED, wraplength=560, justify="left",
        )
        self.wrapped_error.pack(anchor="w", pady=(0, 10))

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
                self.notebook.select(
                    tabs[max(0, min(int(index), len(tabs) - 1))]
                )
        except (tk.TclError, ValueError):
            pass
        self._sync_tab_buttons()

    def refresh(self) -> None:
        """Reload the Wrapped schedule from storage without rebuilding widgets."""
        settings = wrapped_config.load(self.app.db)
        self._suppress_save = True
        try:
            self.wrapped_tracking_enabled.set(settings.tracking_enabled)
            self.start_enabled.set(settings.start_enabled)
            self.start_date.set(wrapped_config.format_md(settings.start, False))
            self.start_time.set(wrapped_config.format_time(settings.start))
            self.stop_enabled.set(settings.stop_enabled)
            self.stop_date.set(wrapped_config.format_md(settings.stop, False))
            self.stop_time.set(wrapped_config.format_time(settings.stop))
            self.popup_enabled.set(settings.popup_enabled)
            self.popup_date.set(wrapped_config.format_md(settings.popup, False))
            self.popup_time.set(wrapped_config.format_time(settings.popup))
            self.pause_enabled.set(settings.pause_enabled)
            self.pause_start.set(
                wrapped_config.format_md(settings.pause_start, False)
            )
            self.pause_stop.set(
                wrapped_config.format_md(settings.pause_stop, False)
            )
            self.ignore_missing.set(settings.ignore_missing)
            self.show_tracking_note.set(settings.show_tracking_note)
            self.play_threshold_mode.set(settings.play_threshold_mode)
            self.play_threshold_seconds.set(
                wrapped_config.format_amount(settings.play_threshold_seconds)
            )
            self.play_threshold_percent.set(
                wrapped_config.format_amount(settings.play_threshold_percent)
            )
            self.wrapped_loop_counts_as_play.set(
                (self.app.db.get_setting("wrapped_loop_counts_as_play", "1") or "1")
                == "1"
            )
            for key, var in self._component_vars.items():
                var.set(settings.components.get(key, True))
        finally:
            self._suppress_save = False
        self._sync_wrapped_state()
        self._update_previews()
        self._refresh_wrapped_years()
        self._refresh_wav_size()
        self._refresh_removed_count()
        self._refresh_missing_count()

    def _refresh_wrapped_years(self) -> None:
        years = self._wrapped_data_years()
        try:
            self.wrapped_year_box.configure(values=[str(year) for year in years])
        except (AttributeError, tk.TclError):
            return
        if self.wrapped_data_year.get() not in {str(year) for year in years}:
            self.wrapped_data_year.set(str(years[0]))

    # ------------------------------------------------------------------ actions
    def _on_tab_changed(self, _event=None) -> None:
        self._sync_tab_buttons()
        if hasattr(self, "wrapped_error"):
            self._save_wrapped()

    def _toggle_dark(self) -> None:
        self.app.set_theme_mode("dark" if self.dark_var.get() else "light")

    def _font_selected(self, _event=None) -> None:
        choice = theme.font_choice_for_label(self.font_var.get())
        if choice is not None:
            self.app.set_font_choice(choice)

    def _extra_font_selected(self, _event=None) -> None:
        choice = theme.extra_font_for_label(self.extra_font_var.get())
        if choice is not None:
            self.app.set_extra_font(*choice)

    def _refresh_fonts(self) -> None:
        options = self.app.refresh_font_catalog()
        self.extra_font_box.configure(values=[label for label, _family, _source in options])
        self.extra_font_var.set(theme.extra_font_label())

    def _font_scale_changed(self, _event=None) -> None:
        try:
            value = int(round(float(self.font_scale_var.get().strip().rstrip("%"))))
        except (TypeError, ValueError):
            self.font_scale_var.set(str(theme.FONT_SCALE))
            return
        value = max(70, min(160, int(round(value / 5) * 5)))
        self.font_scale_var.set(str(value))
        if value == theme.FONT_SCALE:
            return
        self.app.set_font_scale(value)

    def _reset_font_settings(self) -> None:
        self.font_var.set(theme.font_choice_label("original"))
        self.extra_font_var.set("")
        self.font_scale_var.set("100")
        self.app.reset_font_settings()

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

    def _single_instance_enabled(self) -> bool:
        try:
            return (
                self.app.db.get_setting("single_instance", "1") or "1"
            ) == "1"
        except Exception:
            return True

    def _toggle_single_instance(self) -> None:
        self.app.set_single_instance(bool(self.single_instance.get()))

    def _media_keys_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("media_keys", "1") or "1") == "1"
        except Exception:
            return True

    def _toggle_media_keys(self) -> None:
        self.app.set_media_keys(bool(self.media_keys.get()))
        self._sync_media_keys_controls()

    def _sync_media_keys_controls(self) -> None:
        button = self.retake_media_keys_button
        if button is None:
            return
        if self._media_keys_available and self.media_keys.get():
            button.state(["!disabled"])
        else:
            button.state(["disabled"])

    def _retake_media_keys(self) -> None:
        self.app.retake_media_keys()

    def _close_to_tray_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("close_to_tray", "0") or "0") == "1"
        except Exception:
            return False

    def _toggle_close_to_tray(self) -> None:
        self.app.set_close_to_tray(bool(self.close_to_tray.get()))

    def _tray_always_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("tray_always", "1") or "1") == "1"
        except Exception:
            return True

    def _toggle_tray_always(self) -> None:
        self.app.set_tray_always(bool(self.tray_always.get()))

    def _minimize_to_tray_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("minimize_to_tray", "0") or "0") == "1"
        except Exception:
            return False

    def _toggle_minimize_to_tray(self) -> None:
        self.app.set_minimize_to_tray(bool(self.minimize_to_tray.get()))

    def _toggle_square_artwork(self) -> None:
        self.app.set_square_artwork(bool(self.square_artwork.get()))

    def _toggle_square_buttons(self) -> None:
        self.app.set_square_buttons(bool(self.square_buttons.get()))

    def _visualizer_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("visualizer_enabled", "0") or "0") == "1"
        except Exception:
            return False

    def _lyrics_enabled(self) -> bool:
        try:
            return (self.app.db.get_setting("lyrics_enabled", "0") or "0") == "1"
        except Exception:
            return False

    def _toggle_lyrics(self) -> None:
        self.app.set_lyrics_enabled(bool(self.lyrics_enabled.get()))

    def _lyrics_hide_info(self) -> bool:
        try:
            return (
                self.app.db.get_setting("lyrics_hide_info", "0") or "0"
            ) == "1"
        except Exception:
            return False

    def _toggle_lyrics_hide_info(self) -> None:
        self.app.set_lyrics_hide_info(bool(self.lyrics_hide_info.get()))

    def _lyrics_refresh_button(self) -> bool:
        try:
            return (self.app.db.get_setting("lyrics_refresh_button", "0")
                    or "0") == "1"
        except Exception:
            return False

    def _toggle_lyrics_refresh_button(self) -> None:
        self.app.set_lyrics_refresh_button(
            bool(self.lyrics_refresh_button.get())
        )

    def _lyrics_click_seek(self) -> bool:
        try:
            return (self.app.db.get_setting("lyrics_click_seek", "0")
                    or "0") == "1"
        except Exception:
            return False

    def _toggle_lyrics_click_seek(self) -> None:
        self.app.set_lyrics_click_seek(bool(self.lyrics_click_seek.get()))

    def _lyrics_disable_animations(self) -> bool:
        try:
            return (
                self.app.db.get_setting("lyrics_disable_animations", "0")
                or "0"
            ) == "1"
        except Exception:
            return False

    def _toggle_lyrics_disable_animations(self) -> None:
        self.app.set_lyrics_disable_animations(
            bool(self.lyrics_disable_animations.get())
        )

    def _speed_controls_enabled(self) -> bool:
        try:
            return (
                self.app.db.get_setting("speed_controls_enabled", "1")
                or "1"
            ) == "1"
        except Exception:
            return True

    def _toggle_speed_controls(self) -> None:
        self.app.set_speed_controls_enabled(
            bool(self.speed_controls_enabled.get())
        )

    def _toggle_visualizer(self) -> None:
        self.app.set_visualizer_enabled(bool(self.visualizer_enabled.get()))
        self._sync_visualizer_state()

    @staticmethod
    def _format_hz(value: int) -> str:
        return f"{int(value):,} Hz"

    @staticmethod
    def _format_pct(value: int) -> str:
        return f"{int(value)}%"

    def _sync_visualizer_state(self) -> None:
        state = ["!disabled"] if self.visualizer_enabled.get() else ["disabled"]
        for control in self._viz_controls:
            try:
                control.state(state)
            except tk.TclError:
                pass
        # Let users configure the visualizer before enabling it. These options
        # persist independently from whether the visualizer is currently shown.
        for control in self._viz_option_controls:
            try:
                control.state(["!disabled"])
            except tk.TclError:
                pass

    def _current_visualizer_config(self) -> visualizer_config.VisualizerConfig:
        return visualizer_config.VisualizerConfig(
            min_freq=self.viz_min_freq.get(),
            max_freq=self.viz_max_freq.get(),
            max_height=self.viz_max_height.get(),
            fade_speed=self.viz_fade_speed.get(),
            sensitivity=self.viz_sensitivity.get(),
            bar_density=self.viz_bar_density.get(),
            show_bars=bool(self.viz_show_bars.get()),
            show_peaks=bool(self.viz_show_peaks.get()),
            show_baseline=bool(self.viz_show_baseline.get()),
            two_tone=bool(self.viz_two_tone.get()),
            high_level_highlight=bool(self.viz_high_level_highlight.get()),
            rounded_bars=bool(self.viz_rounded_bars.get()),
        ).normalized()

    def _update_viz_labels(self, cfg: visualizer_config.VisualizerConfig) -> None:
        values = {
            "min_freq": self._format_hz(cfg.min_freq),
            "max_freq": self._format_hz(cfg.max_freq),
            "max_height": self._format_pct(cfg.max_height),
            "fade_speed": self._format_pct(cfg.fade_speed),
            "sensitivity": self._format_pct(cfg.sensitivity),
            "bar_density": self._format_pct(cfg.bar_density),
        }
        for key, text in values.items():
            label = self._viz_value_labels.get(key)
            if label is not None:
                label.configure(text=text)

    def _on_viz_slider(self, key: str, raw_value: str) -> None:
        if self._suppress_viz_save:
            return
        try:
            value = int(round(float(raw_value)))
        except (TypeError, ValueError):
            return
        self._suppress_viz_save = True
        try:
            if key == "min_freq":
                lo, hi = visualizer_config.MIN_FREQ_BOUNDS
                value = max(lo, min(hi, value))
                self.viz_min_freq.set(value)
                max_f = self.viz_max_freq.get()
                if max_f < value + visualizer_config.MIN_FREQ_GAP:
                    self.viz_max_freq.set(
                        min(
                            visualizer_config.MAX_FREQ_BOUNDS[1],
                            value + visualizer_config.MIN_FREQ_GAP,
                        )
                    )
            elif key == "max_freq":
                lo, hi = visualizer_config.MAX_FREQ_BOUNDS
                value = max(lo, min(hi, value))
                self.viz_max_freq.set(value)
                min_f = self.viz_min_freq.get()
                if min_f > value - visualizer_config.MIN_FREQ_GAP:
                    self.viz_min_freq.set(
                        max(
                            visualizer_config.MIN_FREQ_BOUNDS[0],
                            value - visualizer_config.MIN_FREQ_GAP,
                        )
                    )
            elif key == "max_height":
                self.viz_max_height.set(value)
            elif key == "fade_speed":
                self.viz_fade_speed.set(value)
            elif key == "sensitivity":
                self.viz_sensitivity.set(value)
            elif key == "bar_density":
                self.viz_bar_density.set(value)
        finally:
            self._suppress_viz_save = False

        cfg = self._current_visualizer_config()
        self._update_viz_labels(cfg)
        self.app.visualizer_settings_changed(cfg)
        self._schedule_visualizer_save()

    def _on_viz_option_changed(self) -> None:
        if self._suppress_viz_save:
            return
        self._flush_visualizer_save()

    def _schedule_visualizer_save(self) -> None:
        if self._viz_save_after is not None:
            try:
                self.after_cancel(self._viz_save_after)
            except tk.TclError:
                pass
        try:
            self._viz_save_after = self.after(120, self._flush_visualizer_save)
        except tk.TclError:
            self._viz_save_after = None

    def _flush_visualizer_save(self) -> None:
        if self._viz_save_after is not None:
            try:
                self.after_cancel(self._viz_save_after)
            except tk.TclError:
                pass
            self._viz_save_after = None
        try:
            if not self.winfo_exists():
                return
        except tk.TclError:
            return
        cfg = visualizer_config.save(self.app.db, self._current_visualizer_config())
        self._update_viz_labels(cfg)
        self.app.visualizer_settings_changed(cfg)

    def _reset_viz_slider(self, key: str) -> str:
        """Right-click gesture: reset one visualizer slider to its default."""
        if not self.visualizer_enabled.get():
            return "break"
        defaults = visualizer_config.VisualizerConfig()
        mapping = {
            "min_freq": (self.viz_min_freq, defaults.min_freq),
            "max_freq": (self.viz_max_freq, defaults.max_freq),
            "max_height": (self.viz_max_height, defaults.max_height),
            "fade_speed": (self.viz_fade_speed, defaults.fade_speed),
            "sensitivity": (self.viz_sensitivity, defaults.sensitivity),
            "bar_density": (self.viz_bar_density, defaults.bar_density),
        }
        entry = mapping.get(key)
        if entry is None:
            return "break"
        var, default_val = entry
        self._suppress_viz_save = True
        try:
            var.set(default_val)
            if key == "min_freq" and self.viz_max_freq.get() < default_val + visualizer_config.MIN_FREQ_GAP:
                self.viz_max_freq.set(
                    min(visualizer_config.MAX_FREQ_BOUNDS[1],
                        default_val + visualizer_config.MIN_FREQ_GAP)
                )
            elif key == "max_freq" and self.viz_min_freq.get() > default_val - visualizer_config.MIN_FREQ_GAP:
                self.viz_min_freq.set(
                    max(visualizer_config.MIN_FREQ_BOUNDS[0],
                        default_val - visualizer_config.MIN_FREQ_GAP)
                )
        finally:
            self._suppress_viz_save = False
        self._flush_visualizer_save()
        return "break"

    def _reset_visualizer_defaults(self) -> None:
        defaults = visualizer_config.VisualizerConfig()
        self._suppress_viz_save = True
        try:
            self.viz_min_freq.set(defaults.min_freq)
            self.viz_max_freq.set(defaults.max_freq)
            self.viz_max_height.set(defaults.max_height)
            self.viz_fade_speed.set(defaults.fade_speed)
            self.viz_sensitivity.set(defaults.sensitivity)
            self.viz_bar_density.set(defaults.bar_density)
            self.viz_show_bars.set(defaults.show_bars)
            self.viz_show_peaks.set(defaults.show_peaks)
            self.viz_show_baseline.set(defaults.show_baseline)
            self.viz_two_tone.set(defaults.two_tone)
            self.viz_high_level_highlight.set(defaults.high_level_highlight)
            self.viz_rounded_bars.set(defaults.rounded_bars)
        finally:
            self._suppress_viz_save = False
        self._flush_visualizer_save()

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self and self._viz_save_after is not None:
            try:
                self.after_cancel(self._viz_save_after)
            except tk.TclError:
                pass
            self._viz_save_after = None
            try:
                visualizer_config.save(self.app.db, self._current_visualizer_config())
            except Exception:
                pass

    # ------------------------------------------------------------------ data management
    def _wrapped_data_years(self) -> list[int]:
        try:
            years = [int(year) for year in self.app.db.play_years()]
        except Exception:
            years = []
        if not years:
            try:
                current = int(self.app.now_year())
            except Exception:
                current = datetime.now().year
            years = [current]
        return years

    def _open_backup_restore(self) -> None:
        _BackupRestoreDialog(self, self.app)

    def _manage_wrapped_plays(self) -> None:
        try:
            year = int(self.wrapped_data_year.get())
        except (TypeError, ValueError):
            return
        try:
            plays = self.app.db.wrapped_plays(year)
        except Exception as exc:
            self.app.toast(f"Could not load recorded plays: {exc}")
            return
        overrides = self.app.wav_meta.wrapped_overrides()
        rows = []
        for play in plays:
            override = overrides.get(int(play["track_id"]), {})
            title = override.get("title") or play.get("title") or "(unknown track)"
            artist = override.get("artist") or play.get("artist") or ""
            try:
                when = datetime.fromtimestamp(float(play["started_at"]))
                started = when.strftime("%Y-%m-%d %I:%M %p")
            except (TypeError, ValueError, OSError, OverflowError):
                started = "Unknown date"
            listened = float(play.get("listened_seconds") or 0)
            rows.append((
                str(play["id"]),
                (title, artist, started, f"{int(round(listened))} sec"),
            ))

        dialog_holder: list[ListDialog] = []

        def remove_selected(selected: list[str]) -> bool:
            ids: list[int] = []
            for raw_id in selected:
                try:
                    ids.append(int(raw_id))
                except (TypeError, ValueError):
                    continue
            if not ids:
                return False
            parent = dialog_holder[0] if dialog_holder else self
            if not ask_confirm(
                parent, "Remove recorded plays",
                f"Remove {len(ids):,} selected play"
                f"{'' if len(ids) == 1 else 's'} from listening history?\n\n"
                "This updates Wrapped immediately and cannot be undone.",
                confirm_text="Remove plays",
            ):
                return False
            removed = 0
            for play_id in ids:
                self.app.db.delete_play(play_id)
                removed += 1
            self.app.wrapped_settings_changed()
            self._refresh_wrapped_years()
            self.app.toast(
                f"Removed {removed:,} recorded play"
                f"{'' if removed == 1 else 's'}."
            )
            return removed > 0

        dialog = ListDialog(
            self, f"Recorded plays - {year}", f"Recorded plays - {year}",
            "Select accidental or incorrect plays to remove them from "
            "Wrapped and all listening statistics.",
            [
                ("title", "Title", 230),
                ("artist", "Artist", 170),
                ("started", "Played at", 170),
                ("listened", "Listened", 90),
            ],
            rows, "Remove selected\u2026", remove_selected,
            empty_text="No recorded plays in this Wrapped year.",
        )
        dialog_holder.append(dialog)

    def _clear_wrapped_year(self) -> None:
        try:
            year = int(self.wrapped_data_year.get())
        except (TypeError, ValueError):
            return
        if not ask_confirm(
            self, "Clear Wrapped data",
            f"Delete all listening history counted in Wrapped {year}?\n\n"
            "This cannot be undone. Your music files and library are not "
            "affected.",
            confirm_text="Clear year",
        ):
            return
        try:
            removed = self.app.db.clear_wrapped_year(year)
        except Exception as exc:
            self.app.toast(f"Could not clear Wrapped {year}: {exc}")
            return
        self.app.wrapped_settings_changed()
        self._refresh_wrapped_years()
        self.app.toast(
            f"Cleared {removed:,} play{'' if removed == 1 else 's'} "
            f"from Wrapped {year}."
        )

    def _clear_all_wrapped_data(self) -> None:
        if not ask_confirm(
            self, "Clear all Wrapped data",
            "Delete every play recorded for Wrapped, across all years?\n\n"
            "This cannot be undone. Your music files and library are not "
            "affected.",
            confirm_text="Clear everything",
        ):
            return
        try:
            removed = self.app.db.clear_all_wrapped()
        except Exception as exc:
            self.app.toast(f"Could not clear Wrapped data: {exc}")
            return
        self.app.wrapped_settings_changed()
        self._refresh_wrapped_years()
        self.app.toast(
            f"Cleared all Wrapped data ({removed:,} play"
            f"{'' if removed == 1 else 's'})."
        )

    @staticmethod
    def _format_bytes(n: int) -> str:
        value = float(max(0, int(n)))
        for unit in ("B", "KB", "MB", "GB"):
            if value < 1024 or unit == "GB":
                if unit == "B":
                    return f"{value:,.0f} B"
                return f"{value:,.1f} {unit}"
            value /= 1024
        return f"{value:,.1f} GB"

    def _refresh_wav_size(self) -> None:
        try:
            size = int(self.app.wav_meta.size_bytes())
        except Exception:
            size = 0
        label = getattr(self, "_wav_size_label", None)
        if label is not None:
            try:
                label.configure(
                    text=f"Database size: {self._format_bytes(size)}"
                )
            except tk.TclError:
                pass

    def _refresh_removed_count(self) -> None:
        try:
            count = self.app.db.hidden_track_count()
        except Exception:
            try:
                count = len(self.app.hidden_tracks())
            except Exception:
                count = 0
        label = getattr(self, "_removed_count_label", None)
        if label is not None:
            text = (
                "No removed tracks" if count == 0
                else f"{count:,} removed track{'' if count == 1 else 's'}"
            )
            try:
                label.configure(text=text)
            except tk.TclError:
                pass

    def _refresh_missing_count(self) -> None:
        try:
            count = self.app.db.missing_track_count()
        except Exception:
            try:
                count = len(self.app.missing_tracks())
            except Exception:
                count = 0
        label = getattr(self, "_missing_count_label", None)
        if label is not None:
            text = (
                "No missing tracks" if count == 0
                else f"{count:,} missing track{'' if count == 1 else 's'}"
            )
            try:
                label.configure(text=text)
            except tk.TclError:
                pass

    def _manage_wav_metadata(self) -> None:
        entries = self.app.wav_metadata_entries()
        rows = [
            (
                str(entry["track_id"]),
                (
                    entry["title"], entry["artist"], entry["album"],
                    entry["path"] or "(file no longer in the library)",
                ),
            )
            for entry in entries
        ]
        dialog_holder: list[ListDialog] = []

        def remove_selected(selected: list[str]) -> bool:
            ids: list[int] = []
            for iid in selected:
                try:
                    ids.append(int(iid))
                except ValueError:
                    continue
            if not ids:
                return False
            parent = dialog_holder[0] if dialog_holder else self
            if not ask_confirm(
                parent, "Remove metadata overrides",
                f"Delete {len(ids):,} selected metadata "
                f"override{'' if len(ids) == 1 else 's'}?\n\n"
                "Those files will fall back to their embedded tags.",
                confirm_text="Remove",
            ):
                return False
            removed = self.app.remove_wav_metadata_entries(ids)
            self._refresh_wav_size()
            if removed:
                self.app.toast(
                    f"Removed {removed:,} metadata "
                    f"override{'' if removed == 1 else 's'}."
                )
            return removed > 0

        dialog = ListDialog(
            self, "Metadata overrides", "Metadata overrides",
            "Edits stored in MusicWrapper for files that do not support "
            "writable tags. Select one or more entries to remove them.",
            [
                ("title", "Title", 190),
                ("artist", "Artist", 150),
                ("album", "Album", 160),
                ("path", "File", 280),
            ],
            rows, "Remove selected\u2026", remove_selected,
            empty_text="No metadata overrides stored.",
        )
        dialog_holder.append(dialog)

    def _manage_removed_tracks(self) -> None:
        entries = self.app.hidden_tracks()
        rows = []
        for entry in entries:
            path = str(entry.get("path") or "")
            title = str(entry.get("title") or "")
            if not title:
                title = os.path.basename(path) or "(unknown file)"
            rows.append((path, (title, entry.get("artist") or "", path)))

        def restore_selected(selected: list[str]) -> bool:
            restored, missing = self.app.restore_hidden_tracks(selected)
            self._refresh_removed_count()
            if restored and missing:
                self.app.toast(
                    f"Restored {restored:,} track{'' if restored == 1 else 's'}; "
                    f"{missing:,} file{'' if missing == 1 else 's'} could not be found."
                )
            elif restored:
                self.app.toast(
                    f"Restored {restored:,} track{'' if restored == 1 else 's'}."
                )
            elif missing:
                self.app.toast(
                    f"{missing:,} selected file{'' if missing == 1 else 's'} "
                    "could not be found."
                )
            return True

        ListDialog(
            self, "Removed tracks", "Removed tracks",
            "These songs are hidden from folder scans. Restoring a track "
            "adds it back if its audio file still exists.",
            [
                ("title", "Title", 210),
                ("artist", "Artist", 170),
                ("path", "File", 340),
            ],
            rows, "Restore selected", restore_selected,
            empty_text="No removed tracks.",
        )

    def _manage_missing_tracks(self) -> None:
        entries = self.app.missing_tracks()
        rows = []
        for entry in entries:
            path = str(entry.get("path") or "")
            title = str(entry.get("title") or "")
            if not title:
                title = os.path.basename(path) or "(unknown file)"
            rows.append((
                str(entry["id"]),
                (title, entry.get("artist") or "", path),
            ))
        dialog_holder: list[ListDialog] = []

        def remove_selected(selected: list[str]) -> bool:
            ids: list[int] = []
            for iid in selected:
                try:
                    ids.append(int(iid))
                except ValueError:
                    continue
            if not ids:
                return False
            parent = dialog_holder[0] if dialog_holder else self
            if not ask_confirm(
                parent, "Remove missing tracks",
                f"Permanently delete {len(ids):,} selected missing "
                f"track{'' if len(ids) == 1 else 's'} and their listening "
                "history?\n\nThis cannot be undone.",
                confirm_text="Remove",
            ):
                return False
            removed = self.app.remove_missing_tracks(ids)
            self._refresh_missing_count()
            if removed:
                self.app.toast(
                    f"Removed {removed:,} missing "
                    f"track{'' if removed == 1 else 's'}."
                )
            return removed > 0

        dialog = ListDialog(
            self, "Missing tracks", "Missing tracks",
            "These songs are hidden from the library because their files are "
            "no longer on disk. Removing an entry permanently deletes the "
            "track and its listening history.",
            [
                ("title", "Title", 210),
                ("artist", "Artist", 170),
                ("path", "File", 340),
            ],
            rows, "Remove selected\u2026", remove_selected,
            empty_text="No missing tracks.",
        )
        dialog_holder.append(dialog)

    def _clear_missing_tracks(self) -> None:
        try:
            count = self.app.db.missing_track_count()
        except Exception:
            try:
                count = len(self.app.missing_tracks())
            except Exception:
                count = 0
        if count == 0:
            self.app.toast("There are no missing tracks to clear.")
            return
        if not ask_confirm(
            self, "Clear missing tracks",
            f"Permanently delete all {count:,} missing "
            f"track{'' if count == 1 else 's'} and their listening history?\n\n"
            "This cannot be undone.",
            confirm_text="Clear all",
        ):
            return
        removed = self.app.remove_missing_tracks()
        self._refresh_missing_count()
        if removed:
            self.app.toast(
                f"Cleared {removed:,} missing "
                f"track{'' if removed == 1 else 's'}."
            )
        else:
            self.app.toast("There are no missing tracks to clear.")

    def _clear_wav_metadata(self) -> None:
        if not ask_confirm(
            self, "Clear all metadata overrides",
            "Delete every metadata override stored in MusicWrapper? Files "
            "will fall back to their embedded tags where available. "
            "This cannot be undone.",
            confirm_text="Clear all",
        ):
            return
        self.app.clear_wav_metadata()
        self._refresh_wav_size()

    def _purge_orphan_wav_metadata(self) -> None:
        if not ask_confirm(
            self, "Remove orphaned metadata overrides",
            "Delete metadata overrides for files that are no longer in your "
            "library?\n\nThis is safe to do at any time.",
            confirm_text="Remove orphans",
        ):
            return
        self.app.purge_orphan_wav_metadata()
        self._refresh_wav_size()

    def _reset_settings(self) -> None:
        if not ask_confirm(
            self, "Reset settings to defaults",
            "Restore all appearance, visualizer and application preferences to "
            "their defaults?\n\nYour music library, playlists and listening "
            "history are not affected.",
            confirm_text="Reset settings",
        ):
            return
        self.app.reset_settings()

    def _factory_reset(self) -> None:
        if not ask_confirm(
            self, "Reset all MusicWrapper data",
            "Remove every song, folder, playlist, listening history and saved "
            "setting?\n\nMusicWrapper will return to its first-run state. This "
            "cannot be undone, but your music files themselves are not touched.",
            confirm_text="Reset everything",
        ):
            return
        self.app.factory_reset()

    def _remember_current_track_changed(self) -> None:
        enabled = bool(self.remember_current_track.get())
        self.app.set_remember_current_track(enabled)
        if not enabled:
            self.remember_queue.set(False)
        self._sync_remember_track_controls()

    def _sync_remember_track_controls(self) -> None:
        try:
            if self.remember_current_track.get():
                self.remember_queue_check.state(["!disabled"])
            else:
                self.remember_queue_check.state(["disabled"])
        except (AttributeError, tk.TclError):
            pass

    def _toggle_wrapped_tracking(self) -> None:
        enabled = bool(self.wrapped_tracking_enabled.get())
        self.app.set_wrapped_tracking_enabled(enabled)
        self._sync_wrapped_state()
        self._update_previews()

    def _wrapped_toggled(self) -> None:
        self._sync_wrapped_state()
        self._save_wrapped()

    def _wrapped_options_changed(self) -> None:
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

        pause_dates = (
            ("start", self.pause_start),
            ("stop", self.pause_stop),
        )
        for name, date_var in pause_dates:
            parsed = wrapped_config.parse_md(
                f"{date_var.get().strip()} 00:00", (0, 0, 0, 0)
            )
            if parsed == (0, 0, 0, 0):
                if self.pause_enabled.get():
                    self.wrapped_error.configure(
                        text="Use MM-DD for the no-tracking dates."
                    )
                    return False
                parsed = (1, 1, 0, 0)
            values[f"wrapped_pause_{name}"] = (
                f"{parsed[0]:02d}-{parsed[1]:02d} 00:00"
            )
        values["wrapped_pause_enabled"] = (
            "1" if self.pause_enabled.get() else "0"
        )

        mode = self.play_threshold_mode.get().strip().lower()
        if mode not in wrapped_config.PLAY_THRESHOLD_MODES:
            mode = wrapped_config.DEFAULT_PLAY_THRESHOLD_MODE
        try:
            threshold_seconds = float(
                self.play_threshold_seconds.get().strip()
            )
            if (not math.isfinite(threshold_seconds)
                    or threshold_seconds < 0):
                raise ValueError
        except (TypeError, ValueError):
            self.wrapped_error.configure(
                text="Use a non-negative number of seconds for play counting."
            )
            return False
        try:
            threshold_percent = float(
                self.play_threshold_percent.get().strip()
            )
            if (not math.isfinite(threshold_percent)
                    or not 0 <= threshold_percent <= 100):
                raise ValueError
        except (TypeError, ValueError):
            self.wrapped_error.configure(
                text="Use a percentage from 0 to 100 for play counting."
            )
            return False
        values["wrapped_play_threshold_mode"] = mode
        values["wrapped_play_threshold_seconds"] = (
            wrapped_config.format_amount(threshold_seconds)
        )
        values["wrapped_play_threshold_percent"] = (
            wrapped_config.format_amount(threshold_percent)
        )

        for key, var in self._component_vars.items():
            values[f"wrapped_show_{key}"] = "1" if var.get() else "0"
        values["wrapped_ignore_missing"] = (
            "1" if self.ignore_missing.get() else "0"
        )
        values["wrapped_show_tracking_note"] = (
            "1" if self.show_tracking_note.get() else "0"
        )
        values["wrapped_loop_counts_as_play"] = (
            "1" if self.wrapped_loop_counts_as_play.get() else "0"
        )

        for key, value in values.items():
            self.app.db.set_setting(key, value)
        self.wrapped_error.configure(text="")
        self._update_previews()
        self._refresh_wrapped_years()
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

    def _open_accent_picker(self) -> None:
        self._close_picker()

        def picked(color: str) -> None:
            self._picker = None
            self.app.set_accent_color(color)

        self._picker = ColorPickerPopup(
            self.accent_box, theme.ACCENT_COLOR, picked
        )

    def _open_button_picker(self) -> None:
        self._close_picker()

        def picked(color: str) -> None:
            self._picker = None
            self.app.set_button_color(color)

        self._picker = ColorPickerPopup(
            self.button_box,
            theme.BUTTON_COLOR_OVERRIDE or theme.ACCENT_BUTTON,
            picked,
            title="Button colour",
        )

    def _reset_accent_color(self) -> None:
        self.app.set_accent_color(theme.DEFAULT_ACCENT)

    def _reset_button_color(self) -> None:
        self.app.set_button_color(theme.DEFAULT_BUTTON_COLOR)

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
                text = ""
            elif upcoming is None:
                text = "No upcoming notification."
            else:
                target, when = upcoming
                text = (f"Next popup: {when.strftime('%b')} {when.day}, "
                        f"{when.year} at {when:%H:%M} for Wrapped {target}.")
                if not settings.tracking_enabled:
                    text += " (Paused while Wrapped is disabled.)"
            self._set_dynamic_preview(self.popup_preview, text, 10)
        if hasattr(self, "pause_preview"):
            if not settings.pause_enabled:
                text = ""
            else:
                text = (
                    f"Not counting: {wrapped_config.describe_pause(settings)} "
                    "(repeats every year)."
                )
            self._set_dynamic_preview(self.pause_preview, text, 8)

    @staticmethod
    def _set_dynamic_preview(label: ttk.Label, text: str, top_padding: int) -> None:
        label.configure(text=text)
        if text:
            label.pack(anchor="w", pady=(top_padding, 0))
        else:
            label.pack_forget()
