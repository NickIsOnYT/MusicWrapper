"""Main window: wiring between the library, player, Wrapped and storage."""
from __future__ import annotations

import logging
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from . import (artwork, config, m3u, media_keys, metadata, single_instance,
               theme, thumbar, visualizer_config, win_theme, wrapped_config)
from .db import Database
from .log_window import LogWindow, log_bus
from .player import PlaybackUnavailable, Player
from .tray import TrayIcon
from .ui_controls import Toast, install_entry_arrow_navigation
from .ui_dialogs import ask_choice, ask_confirm, ask_string, edit_text
from .ui_menu import MenuBar
from .ui_metadata import MetadataDialog
from .views.library import LibraryView
from .views.player_bar import PlayerBar
from .views.player_screen import PlayerScreen
from .views.sidebar import (Sidebar, album_artist_display,
                            album_default_artist)
from .wav_meta import WavMetaStore
from .windows import SettingsWindow, WrappedWindow, center_geometry, fit_geometry

log = logging.getLogger("musicwrapper")

LIGHT_THEME = "light"


def _path_under(path: str, root: str) -> bool:
    """Return True when *path* equals or lives below *root* (case-insensitive)."""
    norm_path = os.path.normcase(os.path.normpath(str(path)))
    norm_root = os.path.normcase(os.path.normpath(str(root)))
    prefix = norm_root if norm_root.endswith(os.sep) else norm_root + os.sep
    return norm_path == norm_root or norm_path.startswith(prefix)


def _album_metadata_key(value: Any) -> str:
    """Normalise an album name for comparison before/after metadata edits."""
    text = str(value or "").strip()
    if not text or text.casefold() == "unknown album":
        return "unknown album"
    return text.casefold()


class MusicWrapperApp:
    def __init__(self) -> None:
        log_bus()
        self.db = Database()
        self.wav_meta = WavMetaStore()
        saved_theme = self.db.get_setting("theme", LIGHT_THEME) or LIGHT_THEME
        theme.set_mode(saved_theme)
        theme.set_accent(
            self.db.get_setting("accent_color", theme.DEFAULT_ACCENT)
        )
        theme.set_button_color(self.db.get_setting("button_color", theme.DEFAULT_BUTTON_COLOR) or theme.DEFAULT_BUTTON_COLOR)
        theme.set_square_artwork(
            (self.db.get_setting("square_artwork", "0") or "0") == "1"
        )
        theme.set_square_buttons(
            (self.db.get_setting("square_buttons", "0") or "0") == "1"
        )
        win_theme.prepare_app_mode(theme.MODE)

        self._instance_events: queue.Queue[str] = queue.Queue()
        self._instance_guard: single_instance.InstanceGuard | None = None
        if self._single_instance_enabled():
            guard = single_instance.InstanceGuard(config.DATA_DIR)
            if not guard.claim(self._request_instance_activation):
                try:
                    self.db.close()
                except Exception:
                    pass
                try:
                    self.wav_meta.close()
                except Exception:
                    pass
                raise single_instance.AlreadyRunning
            self._instance_guard = guard

        self.root = tk.Tk()
        self.root.withdraw()
        try:
            self.root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.root.title(config.APP_NAME)
        screen_w = int(self.root.winfo_screenwidth())
        screen_h = int(self.root.winfo_screenheight())
        self.root.minsize(min(980, max(600, screen_w - 32)),
                          min(620, max(420, screen_h - 80)))
        # Leave maximization to the window manager's work-area calculation.
        # Applying our normal-window margins here leaves visible gaps when
        # Tk requests the maximized state.
        self.root.maxsize(screen_w, screen_h)
        saved_font_choice = self.db.get_setting("font_choice", "atkinson") or "atkinson"
        theme.init(
            self.root,
            saved_font_choice,
            self.db.get_setting("font_family", "") or "",
            self.db.get_setting("font_scale", "100") or "100",
        )
        if theme.FONT_CHOICE != saved_font_choice:
            self.db.set_setting("font_choice", theme.FONT_CHOICE)
            self.db.set_setting("font_family", theme.EXTRA_FONT_FAMILY)
        self.root.configure(bg=theme.BG)
        theme.apply_ttk(self.root)

        self.folder_filter: str | None = None
        self.playlist_filter: int | None = None
        self.album_filter: str | None = None
        self.album_filter_key: str | None = None
        self.album_splits: dict[str, str] = {}
        self.album_groups: dict[str, Any] = {"tracks": {}, "groups": {}}
        self.album_artists: dict[str, dict[str, Any]] = {}
        self.artist_filter: str | None = None
        self.genre_filter: str | None = None
        self.year_filter: int | None = None
        self.sidebar_mode = "folders"
        self.favorites_enabled = (self.db.get_setting("favorites_enabled", "1") or "1") == "1"
        saved_sidebar_mode = (
            self.db.get_setting("sidebar_mode", "folders") or "folders"
        )
        if saved_sidebar_mode in {
            "folders", "artists", "genres", "years", "playlists", "albums",
            "favorites",
        } and (saved_sidebar_mode != "favorites" or self.favorites_enabled):
            self.sidebar_mode = saved_sidebar_mode
        self.scanning = False
        self._scan_thread: threading.Thread | None = None
        self._scan_cancel: threading.Event | None = None
        self._scan_queue: queue.Queue | None = None
        self._scan_after: str | None = None
        self._closing = False
        self._restoring_remembered_track = False
        self._tick_after: str | None = None
        self._theme_after: str | None = None
        self._native_theme_after: str | None = None
        self._sidebar_restore_after: str | None = None
        self._sidebar_width_pending: int | None = None
        self._sidebar_restore_attempts = 0
        self._sidebar_saved_width: int | None = None
        self._misc_afters: set[str] = set()
        self._db_maintenance_at = 0.0
        self._pending_toast: tuple[str, int] | None = None
        self._sidebar_cache: dict[str, tuple[Any, Any]] = {}
        self._sidebar_refreshed_obj: Any = None
        self._wrapped_popup_after: str | None = None
        self.settings_window: SettingsWindow | None = None
        self.wrapped_window: WrappedWindow | None = None
        self.log_window: LogWindow | None = None
        self.metadata_dialog: MetadataDialog | None = None
        self.player_screen: PlayerScreen | None = None
        self._player_expanded = False
        self._tray: TrayIcon | None = None
        self._thumbar: thumbar.ThumbarButtons | None = None
        self._tray_events: queue.Queue[str] = queue.Queue()
        self._media_events: queue.Queue[tuple[str, float] | str] = queue.Queue()
        self._media_listener: media_keys.MediaKeyListener | None = None
        self._media_poll_after: str | None = None
        self._media_last: dict[str, float] = {}
        self._media_duplicate_window = 0.04
        self._hidden_to_tray = False
        self._tray_hidden_windows: list[tk.Misc] = []
        self._normal_geometry: str | None = None
        self._root_last_state = "normal"
        self._root_theme_state = "normal"
        self._root_was_iconic = False
        self._hidden_window_state = "normal"
        self._hidden_window_geometry: str | None = None

        self.player: Player | None = None
        self.player_error = ""
        try:
            self.player = Player(
                self.db,
                on_track_changed=self._on_track_changed,
                on_state_changed=self._on_state_changed,
                on_error=self._on_player_error,
            )
        except PlaybackUnavailable as exc:
            self.player_error = str(exc)
            log.warning("Playback unavailable: %s", exc)

        self._setup_window()
        self._build()
        self._bind_keys()
        if self._media_keys_enabled():
            self._start_media_keys()

        self._apply_player_state()
        self.refresh_sidebar()
        self.library_view.refresh(preserve_scroll=False)
        self._update_title()
        self.root.update_idletasks()
        win_theme.apply_window(self.root)
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self.root.update_idletasks()
        win_theme.apply_window(self.root)
        self.root.after_idle(self._show_prepared_root)
        self._tick()
        self._wrapped_popup_after = self.root.after(4000, self._check_wrapped_popup)
        # Re-apply once the window is actually mapped; some Windows versions
        # ignore DWM attributes set before the first show.
        self._schedule_misc_after(120, self._apply_native_window_theme)
        self._schedule_misc_after(250, self._restore_log_window)
        self._schedule_misc_after(200, self._init_thumbar)
        self._schedule_misc_after(200, self._start_tray_if_enabled)
        self._schedule_misc_after(500, self._scan_on_startup)
        self._schedule_misc_after(600, self._restore_remembered_track)

    def _show_prepared_root(self) -> None:
        if self._closing:
            return
        try:
            self.root.update_idletasks()
            win_theme.apply_window(self.root)
            self.root.attributes("-alpha", 1.0)
        except tk.TclError:
            pass

    def _schedule_misc_after(self, delay: int, callback,
                             *, idle: bool = False) -> str | None:
        """Schedule a one-shot UI callback that is cancelled on shutdown."""
        if self._closing:
            return None
        holder: dict[str, str] = {}

        def run() -> None:
            after_id = holder.get("id")
            if after_id is not None:
                self._misc_afters.discard(after_id)
            if not self._closing:
                callback()

        try:
            if idle:
                after_id = self.root.after_idle(run)
            else:
                after_id = self.root.after(max(0, int(delay)), run)
        except tk.TclError:
            return None
        holder["id"] = after_id
        self._misc_afters.add(after_id)
        return after_id

    def _scan_on_startup(self) -> None:
        if self._closing:
            return
        enabled = self.db.get_setting("scan_on_startup", "1") or "1"
        if enabled == "1":
            folders = [
                folder["path"] for folder in self.db.folders()
                if os.path.isdir(folder["path"])
            ]
            if folders:
                self.start_scan(folders)

    # ------------------------------------------------------------------ window
    def _setup_window(self) -> None:
        saved = self.db.get_setting("geometry")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        available_w = max(320, screen_w - 32)
        available_h = max(240, screen_h - 80)
        default_w = min(1260, available_w, max(600, screen_w - 140))
        default_h = min(820, available_h, max(420, screen_h - 140))
        x = max(0, (screen_w - default_w) // 2)
        y = max(0, (screen_h - default_h) // 2)
        geometry = fit_geometry(
            self.root, f"{default_w}x{default_h}+{x}+{y}"
        )
        if saved and "x" in saved:
            try:
                geometry = center_geometry(self.root, saved)
                self.root.geometry(geometry)
            except tk.TclError:
                self.root.geometry(geometry)
        else:
            self.root.geometry(geometry)
        # Remember the restored (non-maximized) geometry so the window can be
        # reopened at its previous size and position.
        self._normal_geometry = geometry
        self.root.bind("<Configure>", self._on_root_configure, add="+")
        # These fire for descendants too, so the handler debounces the work.
        # Unmap is deliberately not included: while the main window is being
        # minimized, re-applying the native frame can interrupt the animation
        # and leave Windows unable to restore the maximized state.
        for sequence in ("<Map>", "<FocusIn>", "<Visibility>"):
            self.root.bind(sequence, self._on_native_theme_event, add="+")
        self.root.bind("<Unmap>", self._on_root_unmap, add="+")
        self.root.bind("<Map>", self._on_root_map, add="+")
        self._apply_window_icon()
        try:
            self.root.protocol("WM_DELETE_WINDOW", self._on_close_requested)
        except tk.TclError:
            pass
        if self._open_maximized_enabled():
            try:
                self.root.state("zoomed")
            except tk.TclError:
                pass

    def _on_root_configure(self, event) -> None:
        if event.widget is not self.root:
            return
        try:
            state = self.root.state()
        except tk.TclError:
            return
        if state in {"normal", "zoomed"}:
            if not self._root_was_iconic:
                # While a minimized window is being restored, Windows reports a
                # transient normal state before the final state is applied.
                # Don't let that overwrite the state the user actually chose.
                self._root_last_state = state
            if state != self._root_theme_state:
                self._root_theme_state = state
                # Windows can drop the dark caption when a window is maximized
                # or restored. Re-apply once the state change has settled.
                self._on_native_theme_event()
        if state != "normal":
            return
        try:
            geometry = self.root.geometry()
        except tk.TclError:
            return
        if geometry and not geometry.startswith("1x1"):
            self._normal_geometry = geometry

    def _on_root_unmap(self, event) -> None:
        if event.widget is not self.root:
            return
        if self._closing or self._hidden_to_tray:
            return
        try:
            state = self.root.state()
            if state in {"iconic", "withdrawn"}:
                # Windows may restore an owned window (Settings, metadata, the
                # debug log) in a normal state instead of the maximized state
                # the owner had before minimizing. Remember what to reinstate.
                self._root_was_iconic = True
                # An active modal grab blocks the taskbar restore path. Let the
                # dialog reacquire it when it is mapped again.
                dialog = self.metadata_dialog
                if dialog is not None and dialog.winfo_exists():
                    dialog.release_grab()
        except tk.TclError:
            pass
        if not self._minimize_to_tray_enabled():
            return
        # The window state settles a moment after the Unmap event.
        self._schedule_misc_after(60, self._maybe_hide_minimized)

    def _on_root_map(self, event) -> None:
        if event.widget is not self.root:
            return
        if self._closing or self._hidden_to_tray or not self._root_was_iconic:
            return
        self._root_was_iconic = False
        if self._root_last_state == "zoomed":
            # Let Tk finish restoring first, then make sure the maximized state
            # actually took effect.
            self._schedule_misc_after(0, self._restore_maximized_state, idle=True)

    def _restore_maximized_state(self) -> None:
        if self._closing or self._hidden_to_tray:
            return
        try:
            if self.root.state() != "zoomed":
                self.root.state("zoomed")
                # Re-maximizing resets the native caption on some Windows
                # versions, so put the dark colours back once it settles.
                self._on_native_theme_event()
        except tk.TclError:
            pass

    def _watch_child_window(self, window: tk.Misc) -> None:
        """Restore the main window when one of its child windows reappears.

        Windows can restore only the child window after "Show desktop" (or a
        taskbar minimize-all), leaving the main window minimized behind it.
        """
        try:
            window.bind("<Map>", self._on_child_window_mapped, add="+")
            window.bind("<FocusIn>", self._on_child_window_mapped, add="+")
        except tk.TclError:
            pass

    def _on_child_window_mapped(self, event) -> None:
        if self._closing or self._hidden_to_tray:
            return
        widget = getattr(event, "widget", None)
        if not isinstance(widget, tk.Misc):
            return
        try:
            window = widget.winfo_toplevel()
            if window is self.root:
                return
            if window not in (self.settings_window, self.wrapped_window,
                              self.log_window, self.metadata_dialog):
                return
            if self.root.state() in {"iconic", "withdrawn"}:
                self.root.deiconify()
                window.lift()
        except tk.TclError:
            pass

    def _maybe_hide_minimized(self) -> None:
        if self._closing or self._hidden_to_tray:
            return
        try:
            minimized = self.root.state() == "iconic"
        except tk.TclError:
            return
        if minimized and self._minimize_to_tray_enabled():
            self._hide_to_tray()

    def _open_maximized_enabled(self) -> bool:
        try:
            return (self.db.get_setting("open_maximized", "0") or "0") == "1"
        except Exception:
            return False

    def set_open_maximized(self, enabled: bool) -> None:
        try:
            self.db.set_setting("open_maximized", "1" if enabled else "0")
        except Exception:
            pass
        try:
            zoomed = self.root.state() == "zoomed"
            if enabled:
                self.root.state("zoomed")
            elif zoomed:
                self.root.state("normal")
                if self._normal_geometry:
                    self.root.geometry(self._normal_geometry)
        except tk.TclError:
            pass

    def _apply_window_icon(self) -> None:
        if config.LOGO_ICO.exists():
            try:
                self.root.iconbitmap(default=str(config.LOGO_ICO))
                return
            except tk.TclError:
                pass
        try:
            photo = artwork.logo_photo(64, theme.BG)
            if photo is not None:
                self._icon_photo = photo
                self.root.iconphoto(True, photo)
        except Exception:
            pass

    def _wrapped_tracking_enabled(self) -> bool:
        try:
            value = self.db.get_setting("wrapped_tracking_enabled", "1")
            return str(value or "1").strip().lower() in {"1", "true", "yes", "on"}
        except Exception:
            return True

    def _view_menu_entries(self) -> list[tuple[str, Any, str] | None]:
        entries: list[tuple[str, Any, str] | None] = [
            ("Library", lambda: self.show_view("library"), "Ctrl+1"),
        ]
        if self._wrapped_tracking_enabled():
            entries.append(
                ("Wrapped\u2026", lambda: self.show_view("wrapped"), "Ctrl+2")
            )
        entries.extend([
            ("Settings\u2026", lambda: self.show_view("settings"), "Ctrl+3"),
            None,
            ("Debug log", self.toggle_log_window, "Ctrl+Shift+L"),
        ])
        return entries

    def _build_menu(self, master: tk.Misc) -> MenuBar:
        menus = [
            ("File", [
                ("Add folder\u2026", self.add_folder_dialog, "Ctrl+O"),
                ("Import M3U playlist\u2026", self.import_m3u_dialog, ""),
                ("Export queue as M3U\u2026", self.export_queue_m3u_dialog, ""),
                ("Rescan all folders", self.rescan_all, ""),
                ("Edit metadata\u2026", self.edit_selected_metadata, "F2"),
                ("Lyric editor\u2026", self.launch_lyric_editor, ""),
                None,
                ("Exit", self.close, ""),
            ]),
            ("View", self._view_menu_entries),
        ]
        return MenuBar(master, menus)

    def _build(self) -> None:
        self.root.grid_rowconfigure(0, weight=0)
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        self.menu_bar = self._build_menu(self.root)
        self.menu_bar.grid(row=0, column=0, sticky="ew")

        self.stage = tk.Frame(self.root, bg=theme.BG)
        self.stage.grid(row=1, column=0, sticky="nsew")
        self.stage.grid_rowconfigure(0, weight=1)
        self.stage.grid_columnconfigure(0, weight=1)

        outer = ttk.Panedwindow(self.stage, orient="horizontal")
        outer.grid(row=0, column=0, sticky="nsew")

        self.sidebar = Sidebar(outer, self)

        main = tk.Frame(outer, bg=theme.BG)
        main.grid_rowconfigure(0, weight=1)
        main.grid_columnconfigure(0, weight=1)
        self.library_view = LibraryView(main, self)
        self.library_view.grid(row=0, column=0, sticky="nsew")
        outer.add(self.sidebar, weight=0)
        outer.add(main, weight=1)
        self._main_panes = outer
        try:
            initial_width = int(self.db.get_setting("sidebar_width", "220") or "220")
        except (TypeError, ValueError):
            initial_width = 220
        self._sidebar_saved_width = initial_width
        self._sidebar_width_pending = initial_width
        self._sidebar_restore_attempts = 0
        if self._sidebar_restore_after is not None:
            try:
                self.root.after_cancel(self._sidebar_restore_after)
            except tk.TclError:
                pass
            self._sidebar_restore_after = None
        outer.bind("<Configure>", self._on_main_panes_configure, add="+")
        self.root.bind("<ButtonRelease-1>", self._save_sidebar_width, add="+")
        self._schedule_sidebar_restore(0)
        self.sidebar.set_favorites_enabled(self.favorites_enabled)

        self.player_bar = PlayerBar(self.stage, self)
        self.player_bar.grid(row=1, column=0, sticky="ew")

        self.player_screen = None
        self.toast_widget = Toast(self.root, bottom_offset=116)

    def _bind_keys(self) -> None:
        install_entry_arrow_navigation(self.root)
        self.root.bind("<space>", self._key_space)
        self.root.bind("<Control-o>", lambda _e: self.add_folder_dialog())
        self.root.bind("<Control-f>", lambda _e: self.focus_search())
        self.root.bind("<Control-Right>", lambda _e: self._skip(1))
        self.root.bind("<Control-Left>", lambda _e: self._skip(-1))
        self.root.bind("<Control-Key-1>", lambda _e: self.show_view("library"))
        self.root.bind("<Control-Key-2>", lambda _e: self.show_view("wrapped"))
        self.root.bind("<Control-Key-3>", lambda _e: self.show_view("settings"))
        self.root.bind("<Control-Key-4>", lambda _e: self.toggle_player_screen())
        self.root.bind("<Escape>", self._key_escape)
        self.root.bind("<F2>", lambda _e: self.edit_selected_metadata())
        self.root.bind("<Control-Shift-Key-L>", lambda _e: self.toggle_log_window())

    def _text_focus(self) -> bool:
        widget = self.root.focus_get()
        if widget is None:
            return False
        return widget.winfo_class() in {
            "Entry", "TEntry", "Text", "TCombobox", "Spinbox", "TSpinbox"
        }

    def _key_space(self, _event=None):
        if self._text_focus():
            return None
        self._toggle_playback()
        return "break"

    def _key_escape(self, _event=None):
        if self._player_expanded:
            self.hide_player_screen()
            return "break"
        return None

    def _toggle_playback(self) -> None:
        if self.player is not None:
            self.player.toggle()

    def _play_media(self) -> None:
        if self.player is not None:
            self.player.play()

    def _pause_media(self) -> None:
        if self.player is not None:
            self.player.pause()

    def _toggle_shuffle(self) -> None:
        if self.player is not None:
            self.player_bar.set_shuffle(self.player.toggle_shuffle())

    def _cycle_repeat(self) -> None:
        if self.player is not None:
            self.player_bar.set_repeat(self.player.cycle_repeat())

    def _skip(self, direction: int) -> None:
        if self._text_focus():
            return
        if direction > 0:
            self._transport_next()
        else:
            self._transport_previous()

    def _transport_previous(self) -> None:
        if self.player is not None:
            self.player.previous()

    def _transport_next(self) -> None:
        if self.player is not None:
            self.player.next()

    def _taskbar_controls_enabled(self) -> bool:
        try:
            return (
                self.db.get_setting("taskbar_controls", "1") or "1"
            ) == "1"
        except Exception:
            return True

    def set_taskbar_controls(self, enabled: bool) -> None:
        try:
            self.db.set_setting("taskbar_controls", "1" if enabled else "0")
        except Exception:
            pass
        if enabled:
            if self._thumbar is not None:
                self._thumbar.set_visible(True)
            else:
                self._init_thumbar()
        elif self._thumbar is not None:
            self._thumbar.set_visible(False)

    def _single_instance_enabled(self) -> bool:
        try:
            return (
                self.db.get_setting("single_instance", "1") or "1"
            ) == "1"
        except Exception:
            return True

    def set_single_instance(self, enabled: bool) -> None:
        try:
            self.db.set_setting("single_instance", "1" if enabled else "0")
        except Exception:
            pass
        if enabled:
            if self._instance_guard is None:
                guard = single_instance.InstanceGuard(config.DATA_DIR)
                if guard.claim(self._request_instance_activation):
                    self._instance_guard = guard
                else:
                    guard.release()
                    self.toast("Another MusicWrapper window is already running.")
        elif self._instance_guard is not None:
            self._instance_guard.release()
            self._instance_guard = None

    def _request_instance_activation(self) -> None:
        # Called from the guard's worker thread; the main loop polls this queue.
        self._instance_events.put("activate")

    def _media_keys_enabled(self) -> bool:
        try:
            return (self.db.get_setting("media_keys", "1") or "1") == "1"
        except Exception:
            return True

    def set_media_keys(self, enabled: bool) -> None:
        """Persist the setting and start or stop global media-key handling."""
        try:
            self.db.set_setting("media_keys", "1" if enabled else "0")
        except Exception:
            log.exception("Could not save the media-key setting")
        if not enabled:
            self._stop_media_keys()
            return
        if not media_keys.available():
            self.toast("Media-key control requires Windows.")
            return
        self._start_media_keys()
        if self._media_listener is None:
            self.toast(
                "Media keys are already in use by another program."
            )

    def retake_media_keys(self) -> bool:
        """Re-register hotkeys and recreate the Windows media session."""
        if not media_keys.available():
            self.toast("Media-key control requires Windows.")
            return False
        if not self._media_keys_enabled():
            self.toast("Enable media-key control first.")
            return False
        log.info("Retaking media keys")
        self._stop_media_keys()
        self._start_media_keys()
        if self._media_listener is None:
            self.toast("Could not take over the media keys.", 4200)
            return False
        self.toast("Media keys taken over.")
        return True

    def _enqueue_media_event(self, event: str) -> None:
        """Timestamp media-key commands on the listener thread."""
        self._media_events.put((event, time.monotonic()))

    def _start_media_keys(self) -> None:
        if self._media_listener is not None or not media_keys.available():
            return
        listener = media_keys.MediaKeyListener(self._enqueue_media_event)
        try:
            hwnd = int(self.root.winfo_id())
        except tk.TclError:
            hwnd = 0
        if listener.start(hwnd or None):
            self._media_listener = listener
            self._sync_media_session()
            self._schedule_media_poll()
            ready = list(listener.registered)
            if listener.session_active:
                ready.append("Windows media session")
            log.info("Media keys ready: %s", ", ".join(ready))
        else:
            log.warning("No global media keys could be registered")

    def _sync_media_session(self) -> None:
        listener = self._media_listener
        if listener is None:
            return
        player = self.player
        track = player.current if player is not None else None
        listener.set_track(track)
        listener.update_playback_state(
            bool(player is not None and player.playing), bool(track)
        )

    def _stop_media_keys(self) -> None:
        if self._media_poll_after is not None:
            try:
                self.root.after_cancel(self._media_poll_after)
            except tk.TclError:
                pass
            self._media_poll_after = None
        listener, self._media_listener = self._media_listener, None
        if listener is not None:
            listener.stop()

    def _schedule_media_poll(self, delay: int = 25) -> None:
        if (self._closing or self._media_listener is None
                or self._media_poll_after is not None):
            return
        try:
            self._media_poll_after = self.root.after(
                max(1, int(delay)), self._poll_media_keys
            )
        except tk.TclError:
            self._media_poll_after = None

    def _poll_media_keys(self) -> None:
        self._media_poll_after = None
        if self._closing or self._media_listener is None:
            return
        try:
            self._poll_media_events()
        finally:
            self._schedule_media_poll()

    def _init_thumbar(self) -> None:
        if self._closing:
            return
        if self._thumbar is not None:
            self._thumbar.set_visible(self._taskbar_controls_enabled())
            return
        if not self._taskbar_controls_enabled():
            return
        if not thumbar.ThumbarButtons.available():
            return
        controller = thumbar.ThumbarButtons(
            self.root, self._transport_previous, self._toggle_playback,
            self._transport_next,
        )
        if controller.start():
            self._thumbar = controller
            if self.player is not None:
                controller.set_playing(self.player.playing)

    def focus_search(self) -> None:
        self.show_view("library")
        self.library_view.set_search_focus()

    # ------------------------------------------------------------------ views
    def show_view(self, name: str) -> None:
        if name == "wrapped":
            self.show_wrapped()
        elif name == "settings":
            self.show_settings()
        else:
            self.show_library()

    def show_library(self) -> None:
        self.hide_player_screen()
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ player screen
    def _screen(self) -> PlayerScreen | None:
        screen = self.player_screen
        if screen is None:
            return None
        try:
            return screen if screen.winfo_exists() else None
        except tk.TclError:
            return None

    def show_player_screen(self) -> None:
        screen = self._screen()
        if screen is None:
            screen = PlayerScreen(self.stage, self)
            self.player_screen = screen
        screen.place(relx=0, rely=0, relwidth=1, relheight=1)
        screen.tkraise()
        screen.refresh_queue()
        screen.resume_visualizer()
        self.player_bar.set_expanded(True)
        self._player_expanded = True
        self._apply_player_state()
        try:
            self.root.deiconify()
            self.root.lift()
        except tk.TclError:
            pass
        screen.focus_set()

    def hide_player_screen(self) -> None:
        screen = self._screen()
        if screen is not None:
            try:
                screen.pause_visualizer()
                screen.place_forget()
            except tk.TclError:
                pass
        try:
            self.player_bar.set_expanded(False)
        except tk.TclError:
            pass
        self._player_expanded = False

    def toggle_player_screen(self) -> None:
        if self._player_expanded:
            self.hide_player_screen()
        else:
            self.show_player_screen()

    def show_settings(self, tab: int | None = None, geometry: str | None = None,
                      focus: bool = True) -> None:
        window = self.settings_window
        if window is not None and window.winfo_exists():
            if tab is not None:
                window.view.select_tab(tab)
            try:
                window.view.refresh()
            except Exception:
                log.exception("Could not refresh the settings window")
            window.deiconify()
            window.lift()
            if focus:
                window.focus_force()
            return
        self.settings_window = SettingsWindow(
            self, tab=tab or 0, geometry=geometry, focus=focus
        )
        self._watch_child_window(self.settings_window)

    def show_wrapped(self, year: int | str | None = None,
                     geometry: str | None = None,
                     focus: bool = True) -> None:
        if not self._wrapped_tracking_enabled():
            return
        window = self.wrapped_window
        if window is not None and window.winfo_exists():
            if year is not None:
                if year == "all":
                    window.view._year = "all"
                else:
                    try:
                        window.view._year = int(year)
                    except (TypeError, ValueError):
                        pass
            window.view.mark_dirty()
            window.view.refresh(force=True)
            window.deiconify()
            window.lift()
            if focus:
                window.focus_force()
            return
        self.wrapped_window = WrappedWindow(
            self, year=year, geometry=geometry, focus=focus
        )
        self._watch_child_window(self.wrapped_window)

    def _window_closed(self, window: tk.Misc) -> None:
        if window is self.settings_window:
            self.settings_window = None
        elif window is self.wrapped_window:
            self.wrapped_window = None
        elif window is self.log_window:
            self.log_window = None
            try:
                self.db.set_setting("show_log", "0")
            except Exception:
                pass

    def set_wrapped_tracking_enabled(self, enabled: bool) -> None:
        """Persist Wrapped tracking state and sync open UI and playback."""
        self.db.set_setting("wrapped_tracking_enabled", "1" if enabled else "0")
        if not enabled:
            if self.player is not None:
                self.player.sync_tracking()
            window = self.wrapped_window
            if window is not None and window.winfo_exists():
                window.close()
            self.wrapped_window = None
        if getattr(self, "menu_bar", None) is not None:
            self.menu_bar.close_popup()
        self.wrapped_settings_changed()

    def set_remember_current_track(self, enabled: bool) -> None:
        """Enable or disable restoring the current song after a restart."""
        enabled = bool(enabled)
        self.db.set_setting("remember_current_track", "1" if enabled else "0")
        if enabled:
            self._persist_remembered_track()
        else:
            self.db.set_setting("remember_queue", "0")
            self.db.set_setting("remembered_track_id", "")
            self.db.set_setting("remembered_track_position", "0")
            self.db.set_setting("remembered_queue", "[]")
            self.db.set_setting("remembered_queue_index", "0")
            window = getattr(self, "settings_window", None)
            if window is not None and window.winfo_exists():
                try:
                    window.view.remember_queue.set(False)
                    window.view._sync_remember_track_controls()
                except Exception:
                    pass

    def set_remember_queue(self, enabled: bool) -> None:
        """Persist the queue only while last-song restoration is enabled."""
        enabled = bool(enabled) and (
            (self.db.get_setting("remember_current_track", "0") or "0") == "1"
        )
        self.db.set_setting("remember_queue", "1" if enabled else "0")
        if enabled:
            self._persist_remembered_track()
        else:
            self.db.set_setting("remembered_queue", "[]")
            self.db.set_setting("remembered_queue_index", "0")

    def _persist_remembered_track(self) -> None:
        if getattr(self, "_restoring_remembered_track", False):
            return
        if (self.db.get_setting("remember_current_track", "0") or "0") != "1":
            return
        player = self.player
        if player is None or player.current is None:
            self.db.set_setting("remembered_track_id", "")
            self.db.set_setting("remembered_track_position", "0")
            return
        track_id = player.current.get("id")
        if track_id is None:
            return
        try:
            position, _length = player.get_position()
        except Exception:
            position = 0
        self.db.set_setting("remembered_track_id", str(int(track_id)))
        self.db.set_setting("remembered_track_position", str(max(0, position / 1000.0)))
        if (self.db.get_setting("remember_queue", "0") or "0") == "1":
            queue_ids: list[int] = []
            for track in player.queue:
                queued_id = track.get("id")
                if queued_id is not None:
                    try:
                        queue_ids.append(int(queued_id))
                    except (TypeError, ValueError):
                        pass
            self.db.set_setting("remembered_queue", json.dumps(queue_ids))
            self.db.set_setting(
                "remembered_queue_index",
                str(max(0, int(player.index)) if player.index is not None else 0),
            )

    def _restore_remembered_track(self) -> None:
        if (self.db.get_setting("remember_current_track", "0") or "0") != "1":
            return
        raw_id = self.db.get_setting("remembered_track_id", "") or ""
        if not raw_id:
            return
        try:
            track_id = int(raw_id)
            position = float(
                self.db.get_setting("remembered_track_position", "0") or 0
            )
        except (TypeError, ValueError):
            return
        track = self.db.get_track(track_id)
        if track is None or self.player is None:
            return
        track = self.wav_meta.apply_to_track(track)
        self._restoring_remembered_track = True
        try:
            self.player.restore_track(track, max(0.0, position))
            if (self.db.get_setting("remember_queue", "0") or "0") == "1":
                try:
                    raw_queue = json.loads(
                        self.db.get_setting("remembered_queue", "[]") or "[]"
                    )
                    queue_ids = [int(value) for value in raw_queue]
                except (json.JSONDecodeError, TypeError, ValueError):
                    queue_ids = []
                if queue_ids:
                    tracks_by_id = {
                        int(track_row["id"]): track_row
                        for track_row in self.db.all_tracks(include_missing=True)
                    }
                    restored_queue: list[dict[str, Any]] = []
                    for queued_id in queue_ids:
                        queued_track = tracks_by_id.get(queued_id)
                        if queued_track is None:
                            continue
                        restored_queue.append(
                            self.wav_meta.apply_to_track(dict(queued_track))
                        )
                    if restored_queue:
                        try:
                            saved_index = int(
                                self.db.get_setting("remembered_queue_index", "0") or 0
                            )
                        except (TypeError, ValueError):
                            saved_index = 0
                        self.player.queue = restored_queue
                        self.player.index = max(
                            0, min(saved_index, len(restored_queue) - 1)
                        )
                        self.player.current = restored_queue[self.player.index]
                        self.player._seed_shuffle_bag()
                        self.player_bar.set_track(self.player.current)
                        screen = self._screen()
                        if screen is not None:
                            screen.set_track(self.player.current)
        except Exception as exc:
            log.exception("Could not restore the remembered playback track")
            self.toast(f"Could not restore the remembered song: {exc}")
        finally:
            self._restoring_remembered_track = False

    def wrapped_settings_changed(self) -> None:
        self.mark_wrapped_dirty()
        window = self.wrapped_window
        if window is not None and window.winfo_exists():
            window.view.mark_dirty()
            window.view.refresh(force=True)

    def mark_wrapped_dirty(self) -> None:
        window = self.wrapped_window
        if window is not None and window.winfo_exists():
            window.view.mark_dirty()

    def wrapped_stats(self, year: int | str) -> dict[str, Any]:
        """Build Wrapped stats using WAV sidecar metadata where present."""
        return self.db.wrapped_stats(year, self.wav_meta.wrapped_overrides())

    # ------------------------------------------------------------------ debug log
    def show_log_window(self, geometry: str | None = None, focus: bool = True,
                        level: int | None = None) -> None:
        window = self.log_window
        if window is not None and window.winfo_exists():
            window.deiconify()
            window.lift()
            if focus:
                window.focus_force()
        else:
            self.log_window = LogWindow(
                self, geometry=geometry, focus=focus, level=level
            )
            self._watch_child_window(self.log_window)
        try:
            self.db.set_setting("show_log", "1")
        except Exception:
            pass

    def toggle_log_window(self) -> None:
        window = self.log_window
        if window is not None and window.winfo_exists():
            self.close_log_window(window)
        else:
            self.show_log_window()

    def close_log_window(self, window: tk.Misc | None = None) -> None:
        window = window or self.log_window
        if window is not None and window.winfo_exists():
            try:
                self.db.set_setting("log_geometry", window.geometry())
            except Exception:
                pass
        self.log_window = None
        try:
            self.db.set_setting("show_log", "0")
        except Exception:
            pass
        if window is not None:
            try:
                if window.winfo_exists():
                    window.destroy()
            except tk.TclError:
                pass

    def _restore_log_window(self) -> None:
        if self._closing:
            return
        try:
            if (self.db.get_setting("show_log", "0") or "0") == "1":
                self.show_log_window(
                    geometry=self.db.get_setting("log_geometry"), focus=False
                )
        except Exception:
            log.exception("Could not restore the debug log window")

    # ------------------------------------------------------------------ metadata
    def launch_lyric_editor(self) -> None:
        """Launch the standalone Lyric Editor as a separate process."""
        try:
            if getattr(sys, "frozen", False):
                exe_dir = Path(sys.executable).resolve().parent
                candidate = exe_dir / "LyricEditor.exe"
                if not candidate.exists():
                    candidate = exe_dir / "lyric_editor.exe"
                if candidate.exists():
                    subprocess.Popen([str(candidate)], cwd=str(exe_dir))
                    return
            root_dir = config.PROJECT_ROOT
            pyw_path = root_dir / "lyric_editor.pyw"
            py_path = root_dir / "lyric_editor.py"
            exe = sys.executable
            if pyw_path.exists() and os.name == "nt":
                exe_dir = Path(exe).parent
                pythonw = exe_dir / "pythonw.exe"
                launcher = str(pythonw) if pythonw.exists() else exe
                subprocess.Popen([launcher, str(pyw_path)], cwd=str(root_dir))
                return
            if py_path.exists():
                subprocess.Popen([exe, str(py_path)], cwd=str(root_dir))
                return
            self.toast("Could not find the Lyric Editor launcher.", 4000)
        except Exception as exc:
            log.exception("Could not launch Lyric Editor")
            self.toast(f"Could not open Lyric Editor: {exc}", 4000)

    def edit_selected_metadata(self) -> None:
        track = self.library_view.selected_track()
        if track is None:
            self.toast("Select a song to edit its metadata.")
            return
        self.edit_metadata(track)

    def edit_track_notes(self, track: dict[str, Any]) -> None:
        """Open the per-track notes window, loading any saved note."""
        track_id = track.get("id")
        title = str(track.get("title") or "Unknown")
        artist = str(track.get("artist") or "Unknown Artist")
        label = f"{title} - {artist}" if artist else title
        try:
            initial = self.db.get_track_note(
                int(track_id) if track_id is not None else None,
                str(track.get("path") or "") or None,
            )
        except Exception:
            log.exception("Could not load notes for %s", track.get("path"))
            initial = ""
        result = edit_text(
            self.root,
            "Notes",
            f"Notes for {label}",
            initial=initial,
            confirm_text="Save",
        )
        if result is None:
            return
        try:
            if track_id is None:
                raise ValueError("Track has no library ID")
            self.db.set_track_note(
                int(track_id), str(track.get("path") or ""), result
            )
        except Exception as exc:
            log.exception("Could not save notes for %s", track.get("path"))
            self.toast(f"Could not save notes: {exc}")

    def edit_metadata(self, track: dict[str, Any]) -> None:
        dialog = self.metadata_dialog
        if dialog is not None and dialog.winfo_exists():
            dialog.deiconify()
            dialog.lift()
            dialog.focus_force()
            return
        path = str(track.get("path") or "")
        try:
            if self._uses_metadata_sidecar(path):
                ext = Path(path).suffix.lower()
                if ext in {".wav", ".wave", ".aiff", ".aif", ".aifc"}:
                    # These formats can hold embedded ID3 tags that mutagen can
                    # read but not write through the easy interface; re-read
                    # from disk so the editor shows what's actually in the file.
                    editable_track = metadata.read_track(
                        path, use_filename_fallback=False
                    )
                    editable_track["id"] = track.get("id")
                else:
                    editable_track = dict(track)
                editable_track = self.wav_meta.apply_to_track(editable_track)
            else:
                editable_track = metadata.read_track(
                    path, use_filename_fallback=False
                )
                editable_track["id"] = track.get("id")
        except Exception:
            log.exception("Could not read editable metadata for %s", path)
            editable_track = dict(track)
        self.metadata_dialog = MetadataDialog(
            self.root, editable_track,
            lambda values, art, remove: self._save_metadata(
                editable_track, values, art, remove
            ),
        )
        self._watch_child_window(self.metadata_dialog)

    def _save_metadata(self, track: dict[str, Any], values: dict[str, Any],
                       art_data: bytes | None, remove_art: bool) -> str | None:
        path = str(track.get("path") or "")
        use_sidecar = self._uses_metadata_sidecar(path)
        previous_album = _album_metadata_key(track.get("album"))
        try:
            if use_sidecar:
                track_id = track.get("id")
                if track_id is None:
                    return "Cannot save metadata: track has no library ID."
                art_key = self.wav_meta.save(
                    int(track_id), values,
                    art_data=art_data, remove_art=remove_art,
                )
                updated = dict(track)
                updated.update(values)
                if remove_art:
                    updated["art_key"] = None
                elif art_key:
                    updated["art_key"] = art_key
                new_id = int(track_id)
            else:
                updated = metadata.write_track(
                    path, values,
                    art_data=art_data, remove_art=remove_art,
                )
                track_id = track.get("id")
                if track_id is None:
                    return "Cannot save metadata: track has no library ID."
                new_id = self.db.update_track_metadata(int(track_id), updated)
        except Exception as exc:
            log.exception("Could not save metadata for %s", path)
            return f"Could not save metadata:\n{exc}"

        updated["id"] = new_id
        if _album_metadata_key(updated.get("album")) != previous_album:
            try:
                self.db.clear_album_group_assignments([new_id])
            except Exception:
                log.exception("Could not clear split album for %s", path)
        self._replace_track_metadata(track.get("id"), updated, new_id)
        self.refresh_sidebar()
        library_track = dict(updated)
        for field, unknown in (
            ("artist", "Unknown Artist"),
            ("album", "Unknown Album"),
            ("genre", "Unknown Genre"),
        ):
            if not str(library_track.get(field) or "").strip():
                library_track[field] = unknown
        self.library_view.update_track(
            track.get("id"), library_track, preserve_scroll=True
        )
        self.library_view.select_track(new_id)
        self.mark_wrapped_dirty()
        title = updated.get("title") or "song"
        self.toast(f"Updated metadata for \u201c{title}\u201d.")
        return None

    @staticmethod
    def _uses_metadata_sidecar(path: str) -> bool:
        return (
            path.lower().endswith(".wav")
            or not metadata.supports_tag_writing(path)
        )

    def _replace_track_metadata(self, old_id: Any, updated: dict[str, Any],
                                new_id: int) -> None:
        player = self.player
        if player is None:
            return
        if player.current and player.current.get("id") == old_id:
            player.current = dict(updated)
            self.player_bar.set_track(player.current)
            screen = self._screen()
            if screen is not None:
                screen.set_track(player.current)
            self._update_title()
        for index, item in enumerate(player.queue):
            if item.get("id") == old_id:
                player.queue[index] = dict(updated)

    # ------------------------------------------------------------------ theme
    def set_theme_mode(self, mode: str) -> None:
        mode = theme.set_mode(mode)
        self.db.set_setting("theme", mode)
        win_theme.prepare_app_mode(mode)
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)

    def set_font_choice(self, choice: str) -> None:
        choice = theme.set_font_choice(choice)
        self.db.set_setting("font_choice", choice)
        self.db.set_setting("font_family", "")
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)

    def set_extra_font(self, family: str, source: str) -> None:
        choice = theme.set_extra_font(family, source)
        self.db.set_setting("font_choice", choice)
        self.db.set_setting("font_family", theme.EXTRA_FONT_FAMILY)
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)

    def set_font_scale(self, scale: int | float) -> None:
        previous = theme.FONT_SCALE
        value = theme.set_font_scale(scale)
        if value == previous:
            return
        self.db.set_setting("font_scale", str(value))
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)

    def reset_font_settings(self) -> None:
        """Restore the original interface font at its default size."""
        theme.set_font_choice("original")
        theme.set_font_scale(100)
        self.db.set_setting("font_choice", "original")
        self.db.set_setting("font_family", "")
        self.db.set_setting("font_scale", "100")
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)

    def refresh_font_catalog(self):
        options = theme.refresh_font_catalog(self.root)
        if (theme.FONT_CHOICE == "custom"
                and theme.EXTRA_FONT_FAMILY not in theme.CUSTOM_FONT_FAMILIES):
            self.set_font_choice("original")
        return options

    def open_custom_font_folder(self) -> None:
        config.CUSTOM_FONT_DIR.mkdir(parents=True, exist_ok=True)
        self.reveal_path(str(config.CUSTOM_FONT_DIR))

    def set_accent_color(self, color: str) -> None:
        """Persist and apply a new accent colour, rebuilding resolved widgets."""
        accent = theme.set_accent(color)
        try:
            self.db.set_setting("accent_color", accent)
        except Exception:
            log.exception("Could not save the accent colour")
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)
        self._pending_toast = (f"Accent colour set to {accent}.", 3200)

    def set_button_color(self, color: str | None) -> None:
        """Persist and apply a separate fill colour for accent buttons."""
        button = theme.set_button_color(color)
        try:
            self.db.set_setting("button_color", button)
        except Exception:
            log.exception("Could not save the button colour")
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)
        if button:
            self._pending_toast = (f"Button colour set to {button}.", 3200)
        else:
            self._pending_toast = ("Button colour follows the accent.", 3200)

    def set_square_artwork(self, enabled: bool) -> None:
        """Persist and apply square vs rounded cover art."""
        self.db.set_setting("square_artwork", "1" if enabled else "0")
        theme.set_square_artwork(enabled)
        artwork.clear_caches()
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)

    def set_square_buttons(self, enabled: bool) -> None:
        """Persist and apply square vs rounded custom buttons."""
        self.db.set_setting("square_buttons", "1" if enabled else "0")
        theme.set_square_buttons(enabled)
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)

    def set_visualizer_enabled(self, enabled: bool) -> None:
        self.db.set_setting("visualizer_enabled", "1" if enabled else "0")
        screen = self._screen()
        if screen is not None:
            screen.refresh_visualizer_controls()

    def set_visualizer_visible(self, visible: bool) -> None:
        self.db.set_setting("visualizer_visible", "1" if visible else "0")
        screen = self._screen()
        if screen is not None:
            screen.set_visualizer_visible(visible)

    def set_lyrics_enabled(self, enabled: bool) -> None:
        self.db.set_setting("lyrics_enabled", "1" if enabled else "0")
        screen = self._screen()
        if screen is not None:
            screen.refresh_lyrics_controls()

    def set_lyrics_visible(self, visible: bool) -> None:
        self.db.set_setting("lyrics_visible", "1" if visible else "0")
        screen = self._screen()
        if screen is not None:
            screen.set_lyrics_visible(visible)

    def set_lyrics_hide_info(self, enabled: bool) -> None:
        self.db.set_setting("lyrics_hide_info", "1" if enabled else "0")
        screen = self._screen()
        if screen is not None:
            screen.refresh_lyrics_controls()

    def set_lyrics_refresh_button(self, enabled: bool) -> None:
        self.db.set_setting(
            "lyrics_refresh_button", "1" if enabled else "0"
        )
        screen = self._screen()
        if screen is not None:
            screen.refresh_lyrics_controls()

    def set_lyrics_click_seek(self, enabled: bool) -> None:
        self.db.set_setting(
            "lyrics_click_seek", "1" if enabled else "0"
        )
        screen = self._screen()
        if screen is not None:
            screen.refresh_lyrics_controls()

    def set_lyrics_disable_animations(self, disabled: bool) -> None:
        self.db.set_setting(
            "lyrics_disable_animations", "1" if disabled else "0"
        )
        screen = self._screen()
        if screen is not None:
            screen.refresh_lyrics_controls()

    def visualizer_settings_changed(
        self, cfg: visualizer_config.VisualizerConfig | None = None
    ) -> None:
        screen = self._screen()
        if screen is not None:
            screen.reload_visualizer_config(cfg)

    def set_speed_controls_enabled(self, enabled: bool) -> None:
        self.db.set_setting(
            "speed_controls_enabled", "1" if enabled else "0"
        )
        screen = self._screen()
        if screen is not None:
            screen.refresh_speed_controls()

    def _rebuild_ui(self) -> None:
        self._theme_after = None
        if self._closing:
            return
        search = self.library_view.search_var.get()
        sort_key = self.library_view._sort_key
        ascending = self.library_view._ascending
        selected_id = self.library_view._selected_id
        selected_ids = set(self.library_view._selected_ids)
        selection_anchor = self.library_view._selection_anchor_id
        scan_text = None
        if self.scanning:
            try:
                scan_text = self.library_view.scan_label.cget("text")
            except tk.TclError:
                scan_text = "Scanning\u2026"

        settings_open = bool(
            self.settings_window is not None
            and self.settings_window.winfo_exists()
        )
        settings_geometry = self.settings_window.geometry() if settings_open else None
        settings_tab = self.settings_window.view.selected_tab() if settings_open else 0
        wrapped_open = bool(
            self.wrapped_window is not None
            and self.wrapped_window.winfo_exists()
        )
        wrapped_geometry = self.wrapped_window.geometry() if wrapped_open else None
        wrapped_year = self.wrapped_window.view._year if wrapped_open else None
        log_open = bool(
            self.log_window is not None and self.log_window.winfo_exists()
        )
        log_geometry = self.log_window.geometry() if log_open else None
        log_level = self.log_window._threshold() if log_open else None
        screen = self._screen()
        player_expanded = bool(self._player_expanded and screen is not None)

        for child in list(self.root.winfo_children()):
            child.destroy()
        self.settings_window = None
        self.wrapped_window = None
        self.log_window = None
        self.metadata_dialog = None
        self.player_screen = None
        self.root.configure(bg=theme.BG)
        theme.apply_ttk(self.root)
        self._build()
        self._apply_player_state()
        self.refresh_sidebar()

        self.library_view._sort_key = sort_key
        self.library_view._ascending = ascending
        if selected_id is not None and not selected_ids:
            selected_ids.add(selected_id)
        self.library_view._selected_ids = selected_ids
        self.library_view._selected_id = selected_id
        self.library_view._selection_anchor_id = selection_anchor
        self.library_view._sync_sort_controls()
        if search:
            self.library_view.set_search_text(search)
        else:
            self.library_view._apply(preserve_scroll=False)
        if scan_text is not None:
            self.library_view.set_scan_status(scan_text, True)
        self.root.update_idletasks()
        win_theme.apply_window(self.root)
        if settings_open:
            self.show_settings(tab=settings_tab, geometry=settings_geometry,
                               focus=False)
        if wrapped_open:
            self.show_wrapped(year=wrapped_year, geometry=wrapped_geometry,
                              focus=False)
        if log_open:
            self.show_log_window(geometry=log_geometry, focus=False,
                                 level=log_level)
        if player_expanded:
            self.show_player_screen()
        pending = self._pending_toast
        self._pending_toast = None
        if pending is not None:
            self.toast(*pending)

    def _apply_native_window_theme(self) -> None:
        if self._closing:
            return
        win_theme.apply_window(self.root)
        for window in (self.settings_window, self.wrapped_window,
                       self.log_window, self.metadata_dialog):
            try:
                if window is not None and window.winfo_exists():
                    win_theme.apply_window(window)
            except tk.TclError:
                continue

    def _on_native_theme_event(self, _event=None) -> None:
        # Windows can drop the dark caption when a window is minimized,
        # restored or reactivated. Reapply once events settle, then once more
        # after DWM has finished the restore animation.
        if self._closing:
            return
        if self._native_theme_after is not None:
            try:
                self.root.after_cancel(self._native_theme_after)
            except tk.TclError:
                pass
        self._native_theme_after = self.root.after(
            90, self._finish_native_theme_event
        )

    def _finish_native_theme_event(self) -> None:
        self._native_theme_after = None
        self._apply_native_window_theme()
        if not self._closing:
            self._schedule_misc_after(220, self._apply_native_window_theme)

    def _apply_player_state(self) -> None:
        screen = self._screen()
        if self.player is None:
            self.player_bar.set_error("Install VLC to enable playback")
            if screen is not None:
                screen.set_error("Install VLC to enable playback")
            return
        self.player_bar.set_volume(self.player.volume)
        self.player_bar.set_shuffle(self.player.shuffle)
        self.player_bar.set_repeat(self.player.repeat)
        self.player_bar.set_track(self.player.current)
        self.player_bar.set_playing(self.player.playing)
        self.library_view.set_now_playing(
            self.player.current.get("id") if self.player.current else None
        )
        if screen is not None:
            screen.set_volume(self.player.volume)
            screen.set_shuffle(self.player.shuffle)
            screen.set_repeat(self.player.repeat)
            screen.set_speed(self.player.speed_percent)
            screen.set_track(self.player.current)
            screen.set_playing(self.player.playing)
        position, length = self.player.get_position()
        self.player_bar.update_progress(position, length)
        if screen is not None:
            screen.update_progress(position, length)

    def toast_message(self, message: str, ms: int = 3200) -> None:
        self.toast_widget.show(message, ms)

    def toast(self, message: str, ms: int = 3200) -> None:
        self.toast_widget.show(message, ms)

    def now_year(self) -> int:
        settings = wrapped_config.load(self.db)
        return wrapped_config.current_year(datetime.now(), settings)

    # ------------------------------------------------------------------ library actions
    def refresh_sidebar(self) -> None:
        sidebar = getattr(self, "sidebar", None)
        if sidebar is None:
            return
        cache = getattr(self, "_sidebar_cache", None)
        if cache is None:
            cache = self._sidebar_cache = {}
        new_sidebar = getattr(self, "_sidebar_refreshed_obj", None) is not sidebar
        self._sidebar_refreshed_obj = sidebar

        def resolve(key: str, revision: Any, loader):
            entry = cache.get(key)
            if entry is not None and entry[0] == revision:
                return entry[1], new_sidebar
            data = loader()
            cache[key] = (revision, data)
            return data, True

        folders, folders_changed = resolve(
            "folders", self.db.revision("folders"), self.db.folders
        )
        playlists, playlists_changed = resolve(
            "playlists", self.db.revision("playlists"), self.db.playlists
        )
        favorites, favorites_changed = resolve(
            "favorites", self.db.revision("favorites"), self.db.favorites
        )

        album_splits, splits_changed = resolve(
            "album_splits", self.db.revision("album_splits"),
            self.db.album_splits,
        )
        self.album_splits = album_splits
        album_groups, groups_changed = resolve(
            "album_groups", self.db.revision("album_groups"),
            self.db.album_groups,
        )
        self.album_groups = album_groups
        album_covers, covers_changed = resolve(
            "album_covers", self.db.revision("albums"), self.db.album_covers
        )
        album_artists, artists_changed = resolve(
            "album_artists", self.db.revision("albums"),
            self.db.album_artists,
        )
        self.album_artists = album_artists
        aggregate_revision = (
            self.db.revision("tracks"), self.wav_meta.revision(),
            self.db.revision("album_splits"),
            self.db.revision("album_groups"),
        )

        def load_aggregates():
            overrides = None
            if self.wav_meta.has_overrides():
                overrides = self.wav_meta.sidebar_overrides()
            return self.db.sidebar_aggregates(overrides)

        aggregates, aggregates_changed = resolve(
            "aggregates", aggregate_revision, load_aggregates
        )
        albums = aggregates["albums"]
        artists = aggregates["artists"]
        genres = aggregates["genres"]
        years = aggregates["years"]
        stats = aggregates["stats"]
        for item in albums:
            if "base_art_key" not in item:
                item["base_art_key"] = item.get("art_key")
            album_name = str(item.get("album") or "")
            item["split_mode"] = album_splits.get(
                album_name.casefold(), ""
            )
            album_identity = str(item.get("album_key") or "")
            artist_entry = album_artists.get(album_identity)
            custom_artist = str(
                (artist_entry or {}).get("artist") or ""
            ).strip()
            item["album_artist_override"] = custom_artist
            item["album_artist_custom"] = artist_entry is not None
            item["album_artist_default"] = album_default_artist(item)
            item["album_artist"] = album_artist_display(item)
            cover = album_covers.get(album_identity)
            item["art_key"] = item["base_art_key"]
            item["cover"] = None
            item["cover_updated"] = 0
            item["has_cover"] = False
            if cover:
                item["cover"] = cover.get("cover")
                item["cover_updated"] = cover.get("updated_at") or 0
                if cover.get("art_key"):
                    item["art_key"] = cover["art_key"]
                item["has_cover"] = bool(
                    cover.get("cover") or cover.get("art_key")
                )

        if playlists_changed:
            playlist_ids = {int(item["id"]) for item in playlists}
            if (self.playlist_filter is not None
                    and int(self.playlist_filter) not in playlist_ids):
                self.playlist_filter = None
        albums_changed = (
            aggregates_changed or splits_changed or covers_changed
            or groups_changed or artists_changed
        )
        if (aggregates_changed or splits_changed or covers_changed
                or groups_changed or artists_changed):
            album_names = {
                str(item.get("album") or "").casefold() for item in albums
            }
            album_keys = {
                str(item.get("album_key") or "").casefold()
                for item in albums
            }
            album_key_filter = getattr(self, "album_filter_key", None)
            if self.album_filter is not None or album_key_filter is not None:
                if album_key_filter is not None:
                    if str(album_key_filter).casefold() not in album_keys:
                        self.album_filter = None
                        self.album_filter_key = None
                elif (self.album_filter is not None
                        and str(self.album_filter).casefold()
                        not in album_names):
                    self.album_filter = None
            artist_names = {
                str(item.get("name") or "").casefold() for item in artists
            }
            if (self.artist_filter is not None
                    and str(self.artist_filter).casefold() not in artist_names):
                self.artist_filter = None
            genre_names = {
                str(item.get("name") or "").casefold() for item in genres
            }
            if (self.genre_filter is not None
                    and str(self.genre_filter).casefold() not in genre_names):
                self.genre_filter = None
            year_values = {int(item["year"]) for item in years}
            if (self.year_filter is not None
                    and int(self.year_filter) not in year_values):
                self.year_filter = None

        if folders_changed:
            sidebar.refresh_folders(folders)
        if playlists_changed:
            sidebar.refresh_playlists(playlists)
        if aggregates_changed:
            sidebar.refresh_albums(albums)
            sidebar.refresh_artists(artists)
            sidebar.refresh_genres(genres)
            sidebar.refresh_years(years)
            sidebar.refresh_stats(stats)
        elif albums_changed:
            sidebar.refresh_albums(albums)
        if favorites_changed:
            sidebar.refresh_favorites(favorites)

    def _clear_library_filters(self) -> None:
        self.folder_filter = None
        self.playlist_filter = None
        self.album_filter = None
        self.album_filter_key = None
        self.artist_filter = None
        self.genre_filter = None
        self.year_filter = None

    def clear_filters(self) -> None:
        self._clear_library_filters()
        self.sidebar.sync_selection()
        self.library_view.refresh_view(preserve_scroll=False)

    def set_sidebar_mode(self, mode: str) -> None:
        if mode not in {"folders", "artists", "genres", "years",
                        "playlists", "albums", "favorites"}:
            mode = "folders"
        if mode == "favorites" and not self.favorites_enabled:
            mode = "folders"
        self.sidebar_mode = mode
        try:
            self.db.set_setting("sidebar_mode", mode)
        except Exception:
            log.exception("Could not save the sidebar category")
        had_filter = any(value is not None for value in (
            self.folder_filter, self.playlist_filter, self.album_filter,
            self.artist_filter, self.genre_filter, self.year_filter,
        ))
        self._clear_library_filters()
        self.sidebar.set_mode(mode)
        # Switching sidebar categories only changes the library when a filter
        # was active.  Avoid rebuilding every track row (and its artwork) just
        # because the sidebar mode changed.
        if had_filter:
            self.library_view.refresh_view(preserve_scroll=False)

    def _schedule_sidebar_restore(self, delay: int = 0) -> None:
        if self._closing or self._sidebar_width_pending is None:
            return
        if self._sidebar_restore_after is not None:
            return
        try:
            self._sidebar_restore_after = self.root.after(
                max(0, int(delay)), self._apply_sidebar_restore
            )
        except tk.TclError:
            self._sidebar_restore_after = None

    def _on_main_panes_configure(self, event) -> None:
        panes = getattr(self, "_main_panes", None)
        if panes is not None and event.widget is not panes:
            return
        if self._sidebar_width_pending is not None:
            self._apply_sidebar_restore()

    def _apply_sidebar_restore(self) -> None:
        self._sidebar_restore_after = None
        width = self._sidebar_width_pending
        if self._closing or width is None:
            return
        panes = getattr(self, "_main_panes", None)
        if panes is None:
            return
        try:
            if not panes.winfo_exists():
                return
            pane_width = panes.winfo_width()
            if pane_width > 500:
                panes.sashpos(
                    0, max(150, min(int(width), pane_width - 420))
                )
                self._sidebar_width_pending = None
                self._sidebar_restore_attempts = 0
                return
        except (tk.TclError, ValueError):
            pass
        self._sidebar_restore_attempts += 1
        if self._sidebar_restore_attempts < 80:
            self._schedule_sidebar_restore(75)

    def _restore_sidebar_width(self, width: int) -> None:
        """Restore the saved sidebar width once the paned window is laid out."""
        self._sidebar_width_pending = int(width)
        self._sidebar_restore_attempts = 0
        self._apply_sidebar_restore()

    def _save_sidebar_width(self, _event=None) -> None:
        panes = getattr(self, "_main_panes", None)
        if panes is None:
            return
        try:
            if not panes.winfo_exists():
                return
            width = int(panes.sashpos(0))
        except (tk.TclError, ValueError):
            return
        if width < 150 or width == self._sidebar_saved_width:
            return
        self._sidebar_saved_width = width
        try:
            self.db.set_setting("sidebar_width", str(width))
        except Exception:
            log.exception("Could not save the sidebar width")

    def toggle_favorite(self, kind: str, value: Any) -> None:
        if not self.favorites_enabled:
            return
        if kind == "song":
            value = int(value)
        if self.db.is_favorite(kind, value):
            self.db.remove_favorite(kind, value)
        else:
            self.db.add_favorite(kind, value)
        self.refresh_sidebar()

    def set_tracks_favorite(self, track_ids: list[int], favorite: bool) -> None:
        """Add or remove several library songs from favourites in one go."""
        if not self.favorites_enabled:
            return
        changed = self.db.set_tracks_favorite(track_ids, favorite)
        if changed:
            self.refresh_sidebar()

    def set_favorites_enabled(self, enabled: bool) -> None:
        self.favorites_enabled = bool(enabled)
        self.db.set_setting("favorites_enabled", "1" if enabled else "0")
        self.sidebar.set_favorites_enabled(enabled)
        if not enabled and self.sidebar_mode == "favorites":
            self.set_sidebar_mode("folders")
        else:
            self.refresh_sidebar()

    def set_folder_filter(self, path: str | None, *, toggle: bool = True) -> None:
        if toggle and path is not None and self.folder_filter == path:
            path = None
        self._clear_library_filters()
        self.folder_filter = path
        self.library_view.refresh_view(preserve_scroll=False)
        if toggle:
            self.sidebar.sync_selection()

    def set_playlist_filter(self, playlist_id: int | None) -> None:
        if playlist_id is not None and self.playlist_filter == playlist_id:
            playlist_id = None
        self._clear_library_filters()
        self.playlist_filter = playlist_id
        self.sidebar.sync_selection()
        self.library_view.refresh_view(preserve_scroll=False)

    def set_album_filter(self, album: str | None, *,
                         album_key: str | None = None,
                         toggle: bool = True) -> None:
        if (toggle and album is not None
                and self.album_filter == album
                and getattr(self, "album_filter_key", None) == album_key):
            album = None
            album_key = None
        self._clear_library_filters()
        self.album_filter = album
        self.album_filter_key = album_key
        self.library_view.refresh_view(preserve_scroll=False)
        if toggle:
            self.sidebar.sync_selection()

    def set_artist_filter(self, artist: str | None) -> None:
        if artist is not None and self.artist_filter == artist:
            artist = None
        self._clear_library_filters()
        self.artist_filter = artist
        self.sidebar.sync_selection()
        self.library_view.refresh_view(preserve_scroll=False)

    def set_genre_filter(self, genre: str | None) -> None:
        if genre is not None and self.genre_filter == genre:
            genre = None
        self._clear_library_filters()
        self.genre_filter = genre
        self.sidebar.sync_selection()
        self.library_view.refresh_view(preserve_scroll=False)

    def set_year_filter(self, year: int | None) -> None:
        if year is not None:
            try:
                year = int(year)
            except (TypeError, ValueError):
                year = None
            if year is not None and self.year_filter == year:
                year = None
        self._clear_library_filters()
        self.year_filter = year
        self.sidebar.sync_selection()
        self.library_view.refresh_view(preserve_scroll=False)

    def filter_library_by(self, text: str) -> None:
        self._clear_library_filters()
        self.sidebar.sync_selection()
        self.show_view("library")
        self.library_view.set_search_text(text)

    def play_tracks(self, tracks: list[dict[str, Any]], index: int = 0) -> None:
        if not tracks:
            return
        if self.player is None:
            self.toast(self.player_error or "Playback is unavailable.")
            return
        self.player.play_queue(tracks, index)
        self._refresh_queue_views()

    def play_track_id(self, track_id: int) -> None:
        track = self.db.get_track(track_id)
        if not track:
            self.toast("That song is no longer in your library.")
            return
        track = self.wav_meta.apply_to_track(track)
        self.play_tracks([track], 0)

    def play_next(self, track: dict[str, Any]) -> None:
        if self.player is None:
            self.toast(self.player_error or "Playback is unavailable.")
            return
        if self.player.current is None:
            self.play_tracks([track], 0)
        else:
            self.player.play_next(track)
            self._refresh_queue_views()
            self.toast(f"Playing next: {track.get('title', 'song')}", 2200)

    def enqueue_tracks(self, tracks: list[dict[str, Any]]) -> None:
        """Append songs to the play queue, starting playback when idle."""
        tracks = [track for track in tracks if track]
        if not tracks:
            return
        if self.player is None:
            self.toast(self.player_error or "Playback is unavailable.")
            return
        started = self.player.current is None
        added = self.player.enqueue_many(tracks)
        if added <= 0:
            return
        self._refresh_queue_views()
        if started:
            if added == 1:
                self.toast(f"Playing \u201c{tracks[0].get('title', 'song')}\u201d.")
            else:
                self.toast(f"Playing {added:,} songs from the queue.")
        else:
            suffix = "" if added == 1 else "s"
            self.toast(f"Added {added:,} song{suffix} to the queue.")

    def _refresh_queue_views(self) -> None:
        self._persist_remembered_track()
        screen = self._screen()
        if screen is None:
            return
        if not self._player_expanded:
            try:
                screen.mark_queue_dirty()
            except tk.TclError:
                pass
            return
        try:
            screen.refresh_queue()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ playlists
    def refresh_playlist_views(self, select_id: int | None = None) -> None:
        """Refresh the playlist list shown in the sidebar."""
        self.refresh_sidebar()

    def play_playlist(self, playlist_id: int) -> None:
        tracks = self.db.playlist_tracks(int(playlist_id))
        if not tracks:
            self.toast("That playlist is empty.")
            return
        self.play_tracks(tracks, 0)

    def add_current_to_playlist(self, playlist_id: int) -> None:
        current = self.player.current if self.player is not None else None
        if not current:
            self.toast("Play a song first.")
            return
        self.add_to_playlist(playlist_id, [current])

    def rename_playlist_dialog(self, playlist_id: int) -> None:
        item = self.db.get_playlist(int(playlist_id))
        if not item:
            self.refresh_sidebar()
            self.toast("That playlist no longer exists.")
            return
        current = str(item.get("name") or "Playlist")
        name = ask_string(
            self.root, "Rename playlist", "New name for the playlist:",
            current, "Rename",
        )
        if not name or name == current:
            return
        if self.db.rename_playlist(int(playlist_id), name):
            self.refresh_sidebar()
            self.toast(f"Renamed playlist to \u201c{name}\u201d.")
        else:
            self.toast("Could not rename that playlist.")

    def delete_playlist_dialog(self, playlist_id: int) -> None:
        item = self.db.get_playlist(int(playlist_id))
        if not item:
            self.refresh_sidebar()
            self.toast("That playlist no longer exists.")
            return
        name = str(item.get("name") or "this playlist")
        confirmed = ask_confirm(
            self.root, "Delete playlist",
            f"Delete \u201c{name}\u201d?\n\nThe songs stay in your library.",
            confirm_text="Delete",
        )
        if not confirmed:
            return
        if self.playlist_filter == int(playlist_id):
            self.playlist_filter = None
        self.db.delete_playlist(int(playlist_id))
        try:
            self.library_view.invalidate_playlist_cache()
        except Exception:
            pass
        self.refresh_sidebar()
        self.library_view.refresh_view(preserve_scroll=False)
        self.toast(f"Deleted playlist \u201c{name}\u201d.")

    def choose_playlist_cover(self, playlist_id: int) -> None:
        path = filedialog.askopenfilename(
            parent=self.root, title="Choose a playlist image",
            filetypes=[
                ("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        data = artwork.read_cover_file(path)
        if data is None:
            self.toast("Could not read that image.")
            return
        if not self.db.set_playlist_cover(int(playlist_id), data):
            self.refresh_sidebar()
            self.toast("That playlist no longer exists.")
            return
        self.refresh_sidebar()
        self.toast("Updated the playlist image.")

    def reset_playlist_cover(self, playlist_id: int) -> None:
        if self.db.set_playlist_cover(int(playlist_id), None):
            self.refresh_sidebar()
            self.toast("Removed the playlist image.")
        else:
            self.refresh_sidebar()
            self.toast("That playlist no longer exists.")

    # ------------------------------------------------------------------ album covers
    @staticmethod
    def _album_identity(album: dict[str, Any]) -> tuple[str, str]:
        name = str(album.get("album") or "").strip()
        key = str(
            album.get("album_key") or name.casefold()
        ).strip()
        return name, key

    def set_album_artist(self, album: dict[str, Any]) -> None:
        name, key = self._album_identity(album)
        if not key:
            return
        initial = (
            str(album.get("album_artist") or "").strip()
            or album_artist_display(album)
        )
        value = ask_string(
            self.root, "Set album artist",
            f"Album artist shown under \u201c{name}\u201d (leave blank to hide):",
            initial, "Save", allow_empty=True,
        )
        if value is None:
            return
        self.db.set_album_artist(key, name, value)
        self.refresh_sidebar()
        if value:
            self.toast(f"Updated the album artist for \u201c{name}\u201d.")
        else:
            self.toast(f"Cleared the album artist for \u201c{name}\u201d.")

    def reset_album_artist(self, album: dict[str, Any]) -> None:
        name, key = self._album_identity(album)
        if not key:
            return
        self.db.set_album_artist(key, name, None)
        self.refresh_sidebar()
        self.toast(f"Reset the album artist for \u201c{name}\u201d.")

    def choose_album_cover(self, album: dict[str, Any]) -> None:
        name, key = self._album_identity(album)
        if not key:
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="Choose an album image",
            filetypes=[
                ("Images", "*.png *.jpg *.jpeg *.bmp *.gif *.webp *.tif *.tiff"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        data = artwork.read_cover_file(path)
        if data is None:
            self.toast("Could not read that image.")
            return
        self.db.set_album_cover(key, name, data=data)
        self.refresh_sidebar()
        self.toast(f"Updated the cover for \u201c{name}\u201d.")

    def choose_album_song_cover(self, album: dict[str, Any]) -> None:
        name, key = self._album_identity(album)
        if not key:
            return
        try:
            overrides = self.wav_meta.sidebar_overrides()
            groups = getattr(self, "album_groups", None) or {}
            tracks = self.db.album_tracks_for_cover(
                name, key, getattr(self, "album_splits", None),
                overrides or None, groups.get("tracks") if isinstance(groups, dict) else None,
            )
        except Exception:
            log.exception("Could not load songs for album cover picker")
            tracks = []
        try:
            tracks = self.wav_meta.apply_to_tracks(tracks)
        except Exception:
            pass
        choices: list[tuple[str, str]] = []
        seen_keys: set[str] = set()
        for track in tracks:
            art_key = track.get("art_key")
            if not art_key or str(art_key) in seen_keys:
                continue
            seen_keys.add(str(art_key))
            title = str(track.get("title") or "Unknown title")
            artist = str(track.get("artist") or "")
            label = f"{title}  -  {artist}" if artist else title
            choices.append((label, str(art_key)))
        if not choices:
            self.toast("None of the songs in this album have cover art.")
            return
        picked = ask_choice(
            self.root, "Use song cover",
            f"Choose artwork for \u201c{name}\u201d:",
            choices,
        )
        if picked is None:
            return
        self.db.set_album_cover(key, name, art_key=str(picked))
        self.refresh_sidebar()
        self.toast(f"Updated the cover for \u201c{name}\u201d.")

    def reset_album_cover(self, album: dict[str, Any]) -> None:
        name, key = self._album_identity(album)
        if not key:
            return
        self.db.set_album_cover(key, name)
        self.refresh_sidebar()
        self.toast(f"Reset the cover for \u201c{name}\u201d.")

    def separate_album(self, album: dict[str, Any], mode: str) -> None:
        name = str(album.get("album") or "").strip()
        if not name:
            return
        self.db.set_album_split(name, mode)
        if self.album_filter and (
            str(self.album_filter).casefold() == name.casefold()
        ):
            self._clear_library_filters()
            self.library_view.refresh_view(preserve_scroll=False)
        self.refresh_sidebar()
        how = "artist" if mode == "artist" else "folder"
        self.toast(f"Separated same-name albums by {how}.")

    def merge_album(self, album: dict[str, Any]) -> None:
        name = str(album.get("album") or "").strip()
        if not name:
            return
        self.db.set_album_split(name, "")
        if self.album_filter and (
            str(self.album_filter).casefold() == name.casefold()
        ):
            self._clear_library_filters()
            self.library_view.refresh_view(preserve_scroll=False)
        self.refresh_sidebar()
        self.toast("Merged the same-name albums.")

    def separate_selected_album(self, tracks: list[dict[str, Any]]) -> None:
        """Give the selected songs their own album row within one album name."""
        items = [track for track in tracks if track.get("id") is not None]
        if not items:
            return

        def album_display(track: dict[str, Any]) -> str:
            value = str(track.get("album") or "").strip()
            if not value or value.casefold() == "unknown album":
                return "Unknown Album"
            return value

        names = {album_display(track).casefold() for track in items}
        if len(names) != 1:
            self.toast("Select songs from one album to separate them.")
            return
        album_name = album_display(items[0])
        label = ask_string(
            self.root, "Separate songs into an album",
            "Name for the new album row:", album_name, "Separate",
        )
        if label is None:
            return
        ids = [int(track["id"]) for track in items]
        group_id = self.db.set_album_group(album_name, label, ids)
        if not group_id:
            self.toast("Those songs could not be separated.")
            return
        if self.album_filter and (
            str(self.album_filter).casefold() == album_name.casefold()
        ):
            self._clear_library_filters()
            self.library_view.refresh_view(preserve_scroll=False)
        self.refresh_sidebar()
        self.toast("Separated the selected songs into their own album.")

    def add_tracks_to_album_group(
        self, group_id: str, tracks: list[dict[str, Any]]
    ) -> None:
        """Add selected songs to an existing explicit split album."""
        items = [track for track in tracks if track.get("id") is not None]
        if not items:
            return

        def album_display(track: dict[str, Any]) -> str:
            value = str(track.get("album") or "").strip()
            if not value or value.casefold() == "unknown album":
                return "Unknown Album"
            return value

        names = {album_display(track).casefold() for track in items}
        if len(names) != 1:
            self.toast("Select songs from one album to add them to a split album.")
            return
        album_name = album_display(items[0])
        gid = str(group_id or "")
        groups = getattr(self, "album_groups", None) or {}
        group_info = groups.get("groups", {}) if isinstance(groups, dict) else {}
        group = group_info.get(gid) if isinstance(group_info, dict) else None
        if not isinstance(group, dict):
            try:
                fresh = self.db.album_groups()
            except Exception:
                fresh = {}
            fresh_info = fresh.get("groups", {}) if isinstance(fresh, dict) else {}
            group = fresh_info.get(gid) if isinstance(fresh_info, dict) else None
            if isinstance(group, dict):
                self.album_groups = fresh
        if not isinstance(group, dict):
            self.toast("That split album no longer exists.")
            return
        group_key = str(
            group.get("album_key") or album_display(group)
        ).strip().casefold()
        if group_key != album_name.casefold():
            self.toast("Select songs from the same album as that split album.")
            return
        ids = [int(track["id"]) for track in items]
        assigned = self.db.add_tracks_to_album_group(gid, ids)
        if not assigned:
            self.toast("Those songs could not be added to that split album.")
            return
        if self.album_filter and (
            str(self.album_filter).casefold() == album_name.casefold()
        ):
            self._clear_library_filters()
            self.library_view.refresh_view(preserve_scroll=False)
        self.refresh_sidebar()
        label = str(group.get("label") or album_name)
        self.toast(
            f"Added {assigned:,} song{'' if assigned == 1 else 's'} "
            f"to \u201c{label}\u201d."
        )

    def add_to_playlist(self, playlist_id: int, tracks: list[dict[str, Any]]) -> None:
        if not tracks:
            return
        track_ids = [
            track.get("id") for track in tracks if track.get("id") is not None
        ]
        try:
            added = self.db.add_tracks_to_playlist(int(playlist_id), track_ids)
        except Exception:
            log.exception("Could not add tracks to playlist %s", playlist_id)
            added = 0
        try:
            self.library_view.invalidate_playlist_cache(int(playlist_id))
        except Exception:
            pass
        item = self.db.get_playlist(int(playlist_id))
        name = item.get("name") if item else "playlist"
        self.refresh_playlist_views(select_id=int(playlist_id))
        if added and self.playlist_filter == int(playlist_id):
            self.library_view.refresh_view(preserve_scroll=False)
        if added:
            suffix = "" if added == 1 else "s"
            self.toast(f"Added {added:,} song{suffix} to \u201c{name}\u201d.")
        elif len(tracks) == 1:
            self.toast("That song is already in this playlist.")
        else:
            self.toast("Those songs are already in this playlist.")

    def create_playlist_with(self, tracks: list[dict[str, Any]]) -> None:
        name = ask_string(
            self.root, "New playlist", "Name for the new playlist:",
            "New playlist", "Create",
        )
        if not name:
            return
        try:
            playlist_id = self.db.create_playlist(name)
        except Exception as exc:
            log.exception("Could not create playlist")
            self.toast(f"Could not create the playlist: {exc}")
            return
        self.refresh_sidebar()
        self.set_sidebar_mode("playlists")
        self.set_playlist_filter(playlist_id)
        if tracks:
            self.add_to_playlist(playlist_id, tracks)
        else:
            self.toast(f"Created playlist \u201c{name}\u201d.")

    def save_queue_as_playlist(self) -> None:
        player = self.player
        tracks = list(player.queue) if player is not None else []
        unique: list[dict[str, Any]] = []
        seen: set[int] = set()
        for track in tracks:
            try:
                track_id = int(track["id"])
            except (KeyError, TypeError, ValueError):
                continue
            if track_id in seen:
                continue
            seen.add(track_id)
            unique.append(track)
        if not unique:
            self.toast("Play a song first so the queue has something to save.")
            return
        self.create_playlist_with(unique)

    def import_m3u_dialog(self) -> None:
        path = filedialog.askopenfilename(
            parent=self.root, title="Import M3U playlist",
            filetypes=[
                ("M3U playlists", "*.m3u *.m3u8"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            entries = m3u.parse_m3u(path)
        except Exception as exc:
            log.exception("Could not read M3U playlist %s", path)
            self.toast(f"Could not read that playlist: {exc}")
            return
        if not entries:
            self.toast("That playlist does not reference any files.")
            return

        suggested = Path(path).stem or "Imported playlist"
        name = ask_string(
            self.root, "Import M3U playlist", "Name for the imported playlist:",
            suggested, "Import",
        )
        if not name:
            return

        existing = self.db.track_ids_by_path()
        track_ids: list[int] = []
        seen: set[int] = set()
        missing = unreadable = 0
        added_to_library = 0
        for entry in entries:
            key = os.path.normcase(os.path.normpath(entry))
            track_id = existing.get(key)
            if track_id is None:
                if (not os.path.isfile(entry)
                        or Path(entry).suffix.lower() not in config.AUDIO_EXTENSIONS):
                    missing += 1
                    continue
                try:
                    track = metadata.read_track(entry)
                    track_id = int(self.db.upsert_track(track))
                    existing[key] = track_id
                    added_to_library += 1
                except Exception:
                    unreadable += 1
                    continue
            if track_id in seen:
                continue
            seen.add(track_id)
            track_ids.append(track_id)

        if not track_ids:
            self.toast("No playable songs from that playlist were found.")
            return

        try:
            playlist_id = self.db.create_playlist(name)
        except Exception as exc:
            log.exception("Could not create imported playlist")
            self.toast(f"Could not create the playlist: {exc}")
            return
        try:
            self.db.add_tracks_to_playlist(playlist_id, track_ids)
        except Exception:
            log.exception("Could not add imported tracks to playlist %s", playlist_id)
        if added_to_library:
            self.library_view.refresh(preserve_scroll=True)
        self.refresh_sidebar()
        self.set_sidebar_mode("playlists")
        self.set_playlist_filter(playlist_id)
        skipped = missing + unreadable
        suffix = f" ({skipped:,} skipped)" if skipped else ""
        self.toast(
            f"Imported {len(track_ids):,} song{'' if len(track_ids) == 1 else 's'} "
            f"into \u201c{name}\u201d{suffix}."
        )

    def _export_m3u(self, tracks: list[dict[str, Any]], suggested: str) -> None:
        if not tracks:
            self.toast("There are no songs to export.")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="Export M3U playlist",
            defaultextension=".m3u",
            initialfile=f"{suggested}.m3u",
            filetypes=[
                ("M3U playlists", "*.m3u"),
                ("M3U8 playlists", "*.m3u8"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            written = m3u.write_m3u(path, tracks)
        except Exception as exc:
            log.exception("Could not write M3U playlist %s", path)
            self.toast(f"Could not export the playlist: {exc}")
            return
        self.toast(
            f"Exported {written:,} song{'' if written == 1 else 's'} to "
            f"\u201c{Path(path).name}\u201d."
        )

    def export_queue_m3u_dialog(self) -> None:
        player = self.player
        tracks = list(player.queue) if player is not None else []
        self._export_m3u(tracks, "MusicWrapper queue")

    def export_playlist_m3u_dialog(self, playlist_id: int) -> None:
        item = self.db.get_playlist(int(playlist_id))
        name = str(item.get("name") if item else "Playlist")
        tracks = self.db.playlist_tracks(int(playlist_id))
        safe = "".join(
            character if character not in '\\/:*?"<>|' else "-"
            for character in name
        ).strip() or "Playlist"
        self._export_m3u(tracks, safe)

    def reveal_in_library(self, track_id: int) -> None:
        self.hide_player_screen()
        self.show_view("library")
        self._clear_library_filters()
        try:
            self.sidebar.sync_selection()
        except Exception:
            pass
        if self.library_view.search_var.get():
            try:
                self.library_view.set_search_text("")
            except Exception:
                self.library_view.refresh_view(preserve_scroll=False)
        else:
            self.library_view.refresh_view(preserve_scroll=False)
        self.library_view.select_track(int(track_id))

    def remove_track(self, track: dict[str, Any]) -> None:
        title = track.get("title", "this song")
        confirmed = ask_confirm(
            self.root, "Remove from library",
            f"Remove \u201c{title}\u201d from your library?\n\n"
            "Its listening history will be removed too. The audio file on disk is not deleted.",
            confirm_text="Remove",
        )
        if not confirmed:
            return
        track_id = int(track["id"])
        path = str(track.get("path") or "")
        if path:
            # A later folder scan must not silently re-add a song the user
            # deliberately removed. Remember the file so it can be restored
            # from Settings later.
            self.db.hide_tracks([(
                path, track.get("title") or "", track.get("artist") or "",
                track.get("size"), track.get("mtime"), track_id,
            )])
        self.db.remove_tracks_bulk([track_id])
        if self.player is not None:
            try:
                self.player.prune_missing(self.db)
            except Exception:
                log.exception("Could not prune the play queue after removal")
        self._refresh_queue_views()
        try:
            self.library_view.invalidate_playlist_cache()
        except Exception:
            pass
        self.library_view.remove_tracks([track_id], preserve_scroll=True)
        self.refresh_sidebar()
        self.mark_wrapped_dirty()
        self.toast(f"Removed \u201c{title}\u201d from your library.")

    def remove_tracks(self, tracks: list[dict[str, Any]]) -> None:
        """Remove several selected songs from the library after confirmation."""
        unique: list[dict[str, Any]] = []
        seen: set[int] = set()
        for track in tracks:
            if not track or track.get("id") is None:
                continue
            try:
                track_id = int(track["id"])
            except (TypeError, ValueError):
                continue
            if track_id not in seen:
                seen.add(track_id)
                unique.append(track)
        if not unique:
            return
        if len(unique) == 1:
            self.remove_track(unique[0])
            return
        confirmed = ask_confirm(
            self.root, "Remove from library",
            f"Remove {len(unique):,} songs from your library?\n\n"
            "Their listening history will be removed too. "
            "The audio files on disk are not deleted.",
            confirm_text="Remove",
        )
        if not confirmed:
            return
        ids = [int(track["id"]) for track in unique]
        hidden_entries = []
        for track in unique:
            path = str(track.get("path") or "")
            if path:
                hidden_entries.append((
                    path, track.get("title") or "", track.get("artist") or "",
                    track.get("size"), track.get("mtime"),
                    int(track["id"]),
                ))
        if hidden_entries:
            self.db.hide_tracks(hidden_entries)
        self.db.remove_tracks_bulk(ids)
        if self.player is not None:
            try:
                self.player.prune_missing(self.db)
            except Exception:
                log.exception("Could not prune the play queue after removal")
        self._refresh_queue_views()
        try:
            self.library_view.invalidate_playlist_cache()
        except Exception:
            pass
        self.library_view.remove_tracks(ids, preserve_scroll=True)
        self.refresh_sidebar()
        self.mark_wrapped_dirty()
        self.toast(f"Removed {len(unique):,} songs from your library.")

    def reveal_path(self, path: str) -> None:
        norm = os.path.normpath(path)
        if not os.path.exists(norm):
            self.toast("That file or folder no longer exists.")
            return
        try:
            if os.name == "nt":
                if os.path.isdir(norm):
                    os.startfile(norm)  # type: ignore[attr-defined]
                else:
                    subprocess.Popen(f'explorer /select,"{norm}"')
            elif sys.platform == "darwin":
                subprocess.Popen(["open", "-R" if os.path.isfile(norm) else norm])
            else:
                subprocess.Popen(["xdg-open", os.path.dirname(norm) if os.path.isfile(norm) else norm])
        except Exception as exc:
            self.toast(f"Could not open location: {exc}")

    def open_data_folder(self) -> None:
        try:
            config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        except Exception:
            pass
        self.reveal_path(str(config.DATA_DIR))

    def _metadata_track_ids(self) -> set[int]:
        """Track IDs whose saved metadata must survive orphan cleanup.

        Sidecar overrides belonging to hidden removed tracks are kept until
        the track is restored (and moved onto its new ID) or those files are
        replaced and scans drop the hidden record.
        """
        ids = self.db.track_ids(include_missing=True)
        try:
            ids.update(self.db.hidden_track_ids())
        except Exception:
            log.exception("Could not include hidden tracks in metadata cleanup")
        return ids

    def apply_wav_overrides(self, tracks: list[dict]) -> list[dict]:
        """Stamp WAV sidecar metadata onto a list of tracks in-place."""
        result = self.wav_meta.apply_to_tracks(tracks)
        for track in result:
            if not str(track.get("artist") or "").strip():
                track["artist"] = "Unknown Artist"
            if not str(track.get("album") or "").strip():
                track["album"] = "Unknown Album"
            if not str(track.get("genre") or "").strip():
                track["genre"] = "Unknown Genre"
        return result

    def clear_wav_metadata(self) -> None:
        """Delete every sidecar metadata entry."""
        count = self.wav_meta.purge_all()
        self.library_view.refresh(preserve_scroll=True)
        self.refresh_sidebar()
        self.toast(f"Cleared {count} metadata override{'s' if count != 1 else ''}.")

    def purge_orphan_wav_metadata(self) -> None:
        """Delete sidecar entries whose track is no longer in the library."""
        count = self.wav_meta.purge_orphans(self._metadata_track_ids())
        if count:
            self.toast(f"Removed {count} orphaned metadata override{'s' if count != 1 else ''}.")
        else:
            self.toast("No orphaned metadata overrides found.")

    def wav_metadata_entries(self) -> list[dict[str, Any]]:
        """Return sidecar rows enriched with whatever library data remains."""
        entries = self.wav_meta.entries()
        tracks = self.db.tracks_by_ids(
            int(entry["track_id"]) for entry in entries
        )
        hidden_paths: dict[int, str] = {}
        try:
            for item in self.db.hidden_tracks():
                raw_id = item.get("track_id")
                if raw_id is None:
                    continue
                try:
                    hidden_paths[int(raw_id)] = str(item.get("path") or "")
                except (TypeError, ValueError):
                    continue
        except Exception:
            log.exception("Could not load hidden tracks for metadata list")
        result: list[dict[str, Any]] = []
        for entry in entries:
            track_id = int(entry["track_id"])
            track = tracks.get(track_id, {})
            result.append({
                "track_id": track_id,
                "title": (entry.get("title") or track.get("title")
                          or "(untitled)"),
                "artist": (entry.get("artist") or track.get("artist")
                           or "Unknown Artist"),
                "album": (entry.get("album") or track.get("album")
                          or "Unknown Album"),
                "path": track.get("path") or hidden_paths.get(track_id, ""),
            })
        return result

    def remove_wav_metadata_entries(self, track_ids: list[int]) -> int:
        """Delete specific sidecar entries and refresh anything showing them."""
        try:
            removed = self.wav_meta.remove_many(track_ids)
        except Exception:
            log.exception("Could not remove metadata overrides")
            removed = 0
        if removed:
            self.library_view.refresh(preserve_scroll=True)
            self.refresh_sidebar()
            self.mark_wrapped_dirty()
        return removed

    def missing_tracks(self) -> list[dict[str, Any]]:
        """Return tracks hidden because their audio files are missing."""
        return self.db.missing_tracks()

    def remove_missing_tracks(self, track_ids: list[int] | None = None) -> int:
        """Permanently delete missing tracks (all when *track_ids* is None).

        Associated listening history, playlist entries and metadata overrides
        are removed as well.
        """
        if track_ids is None:
            removed = self.db.clear_missing_tracks()
        else:
            removed = self.db.remove_missing_tracks(track_ids)
        if not removed:
            return 0
        if self.player is not None:
            try:
                self.player.prune_missing(self.db)
            except Exception:
                log.exception("Could not prune the queue for missing tracks")
        self._refresh_queue_views()
        try:
            self.wav_meta.purge_orphans(self._metadata_track_ids())
        except Exception:
            log.exception("Could not clean up orphaned metadata for missing tracks")
        self.library_view.refresh(preserve_scroll=True)
        self.refresh_sidebar()
        self.mark_wrapped_dirty()
        return removed

    def hidden_tracks(self) -> list[dict[str, Any]]:
        """Return files the user removed from the library."""
        return self.db.hidden_tracks()

    def restore_hidden_tracks(self, paths: list[str]) -> tuple[int, int]:
        """Un-hide *paths* and immediately re-add files that still exist.

        Any saved metadata override from the removed library row is moved
        onto the newly added track. Returns (restored, missing) counts.
        """
        normalized = [
            os.path.normpath(os.path.abspath(str(path)))
            for path in paths if path
        ]
        if not normalized:
            return 0, 0
        hidden_ids = self.db.hidden_track_ids_by_path()
        self.db.unhide_tracks(normalized)
        missing = 0
        metas: list[tuple[dict[str, Any], int | None]] = []
        for path in normalized:
            if not os.path.isfile(path):
                missing += 1
                continue
            try:
                meta = metadata.read_track(path)
            except Exception:
                log.exception("Could not restore hidden track %s", path)
                missing += 1
                continue
            old_id = hidden_ids.get(os.path.normcase(path))
            metas.append((meta, old_id))
        restored = 0
        created: list[tuple[dict[str, Any], int | None, int]] = []
        if metas:
            plain_metas = [meta for meta, _old_id in metas]
            try:
                ids, _added, _updated = self.db.upsert_tracks(plain_metas)
                restored = len(ids)
                for (meta, old_id), new_id in zip(metas, ids):
                    created.append((meta, old_id, int(new_id)))
            except Exception:
                log.exception("Could not restore hidden tracks in bulk")
                for meta, old_id in metas:
                    try:
                        new_id = self.db.upsert_track(meta)
                    except Exception:
                        log.exception(
                            "Could not restore hidden track %s",
                            meta.get("path"),
                        )
                        missing += 1
                        continue
                    restored += 1
                    created.append((meta, old_id, int(new_id)))
        reassign: dict[int, int] = {}
        for _meta, old_id, new_id in created:
            if old_id is None:
                continue
            try:
                old_value = int(old_id)
            except (TypeError, ValueError):
                continue
            if old_value != new_id:
                reassign[old_value] = new_id
        metadata_ok = True
        if reassign:
            try:
                self.wav_meta.reassign_tracks(reassign)
            except Exception:
                metadata_ok = False
                log.exception("Could not restore saved metadata overrides")
        if restored:
            if metadata_ok:
                try:
                    self.wav_meta.purge_orphans(self._metadata_track_ids())
                except Exception:
                    log.exception("Could not clean up orphaned metadata while restoring")
            self.library_view.refresh(preserve_scroll=True)
            self.refresh_sidebar()
            self.mark_wrapped_dirty()
        return restored, missing

    def reset_settings(self) -> None:
        """Reset all user preferences to defaults, leaving library data untouched."""
        _SETTINGS_KEYS = [
            "theme", "font_choice", "font_family", "font_scale",
            "accent_color", "button_color",
            "square_artwork", "square_buttons",
            "open_maximized", "taskbar_controls", "single_instance",
            "media_keys", "minimize_to_tray", "close_to_tray", "tray_always",
            "remember_current_track", "remembered_track_id", "remembered_track_position",
            "remember_queue", "remembered_queue", "remembered_queue_index",
            "visualizer_enabled", "visualizer_visible",
            "lyrics_enabled", "lyrics_visible", "lyrics_hide_info",
            "lyrics_refresh_button", "lyrics_click_seek",
            "lyrics_disable_animations",
            "queue_visible",
            "speed_controls_enabled", "playback_speed", "playback_pitch",
            "speed_pitch_controls_enabled",
            "wrapped_tracking_enabled",
            "wrapped_start_enabled", "wrapped_start",
            "wrapped_stop_enabled", "wrapped_stop",
            "wrapped_popup_enabled", "wrapped_popup", "wrapped_popup_last",
            "wrapped_pause_enabled", "wrapped_pause_start", "wrapped_pause_stop",
            "wrapped_ignore_missing", "wrapped_show_tracking_note",
            "wrapped_loop_counts_as_play",
            "wrapped_play_threshold_mode",
            "wrapped_play_threshold_seconds",
            "wrapped_play_threshold_percent",
            *(f"wrapped_show_{key}" for key, _label in wrapped_config.COMPONENTS),
            "favorites_enabled", "sidebar_width", "sidebar_mode",
            "library_column_widths",
            "lyric_editor_view", "lyric_editor_sort", "lyric_editor_sort_dir",
            "lyric_editor_preview_pinned",
            "lyric_editor_preview_no_interact",
            "volume", "shuffle", "repeat",
            "viz_min_freq", "viz_max_freq", "viz_max_height",
            "viz_fade_speed", "viz_sensitivity", "viz_bar_density",
            "viz_show_bars", "viz_show_peaks", "viz_show_baseline",
            "viz_two_tone", "viz_high_level_highlight", "viz_rounded_bars",
        ]
        try:
            for key in _SETTINGS_KEYS:
                self.db.delete_setting(key)
        except Exception as exc:
            log.exception("Could not reset settings")
            self.toast(f"Could not reset settings: {exc}")
            return
        theme.set_mode(LIGHT_THEME)
        theme.set_font_choice("atkinson")
        theme.set_font_scale(100)
        theme.set_accent(theme.DEFAULT_ACCENT)
        theme.set_button_color(theme.DEFAULT_BUTTON_COLOR)
        theme.set_square_artwork(False)
        theme.set_square_buttons(False)
        self.favorites_enabled = True
        self.sidebar_mode = "folders"
        if self.player is not None:
            self.player.reset_preferences()
        win_theme.prepare_app_mode(theme.MODE)
        if self._theme_after is not None:
            try:
                self.root.after_cancel(self._theme_after)
            except tk.TclError:
                pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)
        self._pending_toast = ("Settings have been reset to defaults.", 3200)

    def factory_reset(self) -> None:
        """Erase library, playlists, history and settings, then start fresh."""
        # Stop any running scan first so its worker cannot repopulate the
        # freshly reset library after we clear it.
        if self._scan_cancel is not None:
            try:
                self._scan_cancel.set()
            except Exception:
                pass
        scan_thread = self._scan_thread
        if scan_thread is not None and scan_thread.is_alive():
            try:
                scan_thread.join(timeout=15.0)
            except Exception:
                log.exception("Could not wait for the running scan to stop")
        self.scanning = False
        self._scan_thread = None
        self._scan_cancel = None
        self._scan_queue = None
        if self._scan_after is not None:
            try:
                self.root.after_cancel(self._scan_after)
            except tk.TclError:
                pass
            self._scan_after = None
        try:
            self.library_view.set_scan_status(None, False)
        except Exception:
            pass

        self.hide_player_screen()
        player = self.player
        if player is not None:
            try:
                player.clear_queue()
            except Exception:
                log.exception("Could not clear playback during reset")
            try:
                player.reset_preferences()
            except Exception:
                log.exception("Could not reset player preferences")
        try:
            self.wav_meta.purge_all()
        except Exception:
            log.exception("Factory reset could not clear WAV sidecar data")
        try:
            self.db.reset_all()
        except Exception as exc:
            log.exception("Factory reset failed")
            self.toast(f"Could not reset MusicWrapper: {exc}")
            return
        try:
            if config.ART_CACHE_DIR.exists():
                for child in config.ART_CACHE_DIR.iterdir():
                    try:
                        if child.is_file():
                            child.unlink()
                    except OSError:
                        continue
        except Exception:
            pass
        try:
            metadata.clear_sibling_art_cache()
        except Exception:
            pass
        artwork.clear_caches()
        try:
            self.library_view.clear_caches()
        except Exception:
            pass
        try:
            self.sidebar.clear_caches()
        except Exception:
            pass
        theme.set_mode(LIGHT_THEME)
        theme.set_font_choice("atkinson")
        theme.set_font_scale(100)
        theme.set_accent(theme.DEFAULT_ACCENT)
        theme.set_button_color(theme.DEFAULT_BUTTON_COLOR)
        theme.set_square_artwork(False)
        theme.set_square_buttons(False)
        win_theme.prepare_app_mode(theme.MODE)
        self._clear_library_filters()
        self.sidebar_mode = "folders"
        self.favorites_enabled = True
        try:
            self.settings_window.destroy()
        except Exception:
            pass
        self.settings_window = None
        try:
            if self.wrapped_window is not None:
                self.wrapped_window.close()
        except Exception:
            pass
        self.wrapped_window = None
        try:
            self._refresh_queue_views()
        except Exception:
            pass
        self._theme_after = self.root.after_idle(self._rebuild_ui)
        self._pending_toast = ("MusicWrapper has been reset to its first-run state.", 4000)

    # ------------------------------------------------------------------ folders
    def add_folder_dialog(self) -> None:
        if self.scanning:
            self.toast("A scan is already running - give it a moment.")
            return
        path = filedialog.askdirectory(
            parent=self.root, title="Add a music folder", mustexist=True
        )
        if path:
            self.add_folder(path)

    def add_folder(self, path: str) -> None:
        path = os.path.normpath(os.path.abspath(os.path.expanduser(path)))
        if not os.path.isdir(path):
            self.toast("That folder doesn't exist.")
            return
        existing = {os.path.normcase(f["path"]) for f in self.db.folders()}
        if os.path.normcase(path) in existing:
            self.toast("That folder is already in your library.")
            return
        self.db.add_folder(path)
        self.refresh_sidebar()
        self.start_scan(path)

    def rescan_folder(self, path: str) -> None:
        if not os.path.isdir(path):
            self.toast("That folder is no longer available.")
            return
        self.start_scan(path)

    def rescan_all(self) -> None:
        if self.scanning:
            self.toast("A scan is already running - give it a moment.")
            return
        folders = [f["path"] for f in self.db.folders() if os.path.isdir(f["path"])]
        if not folders:
            self.toast("There are no folders to rescan.")
            return
        self.start_scan(folders)

    def remove_folder(self, path: str) -> None:
        name = Path(path).name or path
        confirmed = ask_confirm(
            self.root, "Remove folder",
            f"Remove \u201c{name}\u201d and every song scanned from it?\n\n"
            "Listening history for those songs will also be removed. "
            "The audio files on disk are not deleted.",
            confirm_text="Remove folder",
        )
        if not confirmed:
            return
        removed_ids = self.db.track_ids_under(path)
        removed = self.db.remove_tracks_under(path)
        self.db.remove_folder(path)
        if removed_ids:
            try:
                self.wav_meta.remove_many(removed_ids)
            except Exception:
                log.exception("Could not clean up metadata for the removed folder")
        if self.player is not None:
            try:
                self.player.prune_missing(self.db)
            except Exception:
                log.exception("Could not prune the queue for the removed folder")
        self._refresh_queue_views()
        if self.folder_filter and _path_under(self.folder_filter, path):
            self.folder_filter = None
        try:
            self.library_view.invalidate_playlist_cache()
        except Exception:
            pass
        self.library_view.refresh(preserve_scroll=False)
        self.refresh_sidebar()
        self.mark_wrapped_dirty()
        self.toast(f"Removed {removed:,} songs from \u201c{name}\u201d.")

    # ------------------------------------------------------------------ scanning
    def start_scan(self, paths: str | list[str]) -> None:
        if self._scan_thread is not None and self._scan_thread.is_alive():
            self.toast("A scan is already running.")
            return
        if isinstance(paths, str):
            paths = [paths]
        paths = [p for p in paths if p and os.path.isdir(p)]
        if not paths:
            self.toast("There are no folders to scan.")
            return
        if len(paths) == 1:
            label = Path(paths[0]).name or paths[0]
        else:
            label = f"{len(paths)} folders"

        self.scanning = True
        self._scan_cancel = threading.Event()
        self._scan_queue = queue.Queue()
        self.library_view.set_scan_status(f"Scanning {label} for audio files\u2026", True)
        q = self._scan_queue
        cancel = self._scan_cancel

        def progress(count: int, current: str, errors: int) -> None:
            q.put(("progress", count, current, errors))

        def worker() -> None:
            aggregate = metadata.ScanResult()
            try:
                for folder in paths:
                    if cancel.is_set():
                        aggregate.cancelled = True
                        break
                    result = metadata.scan_folder(
                        folder, self.db, progress=progress, cancel=cancel
                    )
                    aggregate.added += result.added
                    aggregate.updated += result.updated
                    aggregate.unchanged += result.unchanged
                    aggregate.errors += result.errors
                    aggregate.removed += result.removed
                    if result.cancelled:
                        aggregate.cancelled = True
                        break
                q.put(("done", aggregate, label))
            except Exception as exc:  # pragma: no cover - defensive
                log.exception("Scan failed")
                q.put(("error", str(exc), label))

        self._scan_thread = threading.Thread(
            target=worker, name="musicwrapper-scan", daemon=True
        )
        self._scan_thread.start()
        self._poll_scan()

    def _poll_scan(self) -> None:
        if self._closing:
            return
        self._scan_after = None
        q = self._scan_queue
        if q is None:
            return
        finished = False
        while True:
            try:
                event = q.get_nowait()
            except queue.Empty:
                break
            kind = event[0]
            if kind == "progress":
                count = event[1]
                self.library_view.set_scan_status(
                    f"Scanning \u00b7 {count:,} songs found so far", True
                )
            elif kind == "done":
                finished = True
                self._finish_scan(event[1], event[2])
            elif kind == "error":
                finished = True
                self.scanning = False
                self.library_view.set_scan_status(None, False)
                self.refresh_sidebar()
                self.toast(f"Scan failed: {event[1]}", 5000)
        if not finished and self.scanning:
            self._scan_after = self.root.after(120, self._poll_scan)

    def _finish_scan(self, result: metadata.ScanResult, label: str) -> None:
        self.scanning = False
        self._scan_thread = None
        self._scan_cancel = None
        self._scan_queue = None
        self.library_view.set_scan_status(None, False)
        try:
            self.wav_meta.purge_orphans(self._metadata_track_ids())
        except Exception:
            log.exception("Could not clean up orphaned metadata after scanning")
        try:
            self.db.checkpoint()
            self.wav_meta.checkpoint()
        except Exception:
            log.exception("Could not checkpoint the library database")
        try:
            self.library_view.invalidate_playlist_cache()
        except Exception:
            pass
        self.library_view.refresh(preserve_scroll=True)
        self.refresh_sidebar()
        self.mark_wrapped_dirty()
        if result.cancelled:
            self.toast("Scan stopped.")
            return
        suffix = f" ({result.errors:,} unreadable)" if result.errors else ""
        added = result.added
        updated = result.updated
        removed = result.removed
        if added and removed:
            self.toast(
                f"Added {added:,} songs and removed "
                f"{removed:,} missing from \u201c{label}\u201d{suffix}"
            )
        elif added:
            self.toast(f"Added {added:,} songs from \u201c{label}\u201d{suffix}")
        elif updated and removed:
            self.toast(
                f"Updated {updated:,} songs and removed "
                f"{removed:,} missing from \u201c{label}\u201d{suffix}"
            )
        elif updated:
            self.toast(f"Updated {updated:,} songs in \u201c{label}\u201d{suffix}")
        elif removed:
            self.toast(
                f"Removed {removed:,} missing song"
                f"{'' if removed == 1 else 's'} from \u201c{label}\u201d{suffix}"
            )
        elif result.unchanged:
            self.toast(
                f"Scanned \u201c{label}\u201d: {result.unchanged:,} songs "
                f"up to date{suffix}"
            )
        else:
            self.toast(f"No playable audio files found in \u201c{label}\u201d.", 4200)

    # ------------------------------------------------------------------ player callbacks
    def _on_track_changed(self, track: dict[str, Any] | None) -> None:
        self._persist_remembered_track()
        if self.player_bar is None:
            return
        self.player_bar.set_track(track)
        screen = self._screen()
        if screen is not None and self._player_expanded:
            screen.set_track(track)
        self.library_view.set_now_playing(track.get("id") if track else None)
        if self._media_listener is not None:
            self._media_listener.set_track(track)
            if track is None:
                self._media_listener.update_playback_state(False, False)
        self.mark_wrapped_dirty()
        self._update_title()

    def _on_state_changed(self, playing: bool) -> None:
        if self.player_bar is not None:
            self.player_bar.set_playing(playing)
        screen = self._screen()
        if screen is not None and self._player_expanded:
            screen.set_playing(playing)
        if self._thumbar is not None:
            self._thumbar.set_playing(playing)
        if self._media_listener is not None:
            has_track = self.player is not None and self.player.current is not None
            self._media_listener.update_playback_state(playing, has_track)

    def _on_player_error(self, message: str) -> None:
        self.toast(message, 4200)

    def _update_title(self) -> None:
        current = self.player.current if self.player is not None else None
        if current:
            self.root.title(
                f"{current.get('title', '')} \u00b7 {current.get('artist', '')} "
                f"- {config.APP_NAME}"
            )
        else:
            self.root.title(config.APP_NAME)

    def _maintain_databases(self) -> None:
        now = time.monotonic()
        if now - self._db_maintenance_at < 5.0:
            return
        self._db_maintenance_at = now
        for label, store in (
            ("library", self.db), ("sidecar", self.wav_meta),
        ):
            try:
                store.trim_wal()
            except Exception:
                log.exception("Could not trim the %s database WAL", label)

    def _tick(self) -> None:
        if self._closing:
            return
        try:
            self._maintain_databases()
            for poll in (
                self._poll_tray_events,
                self._poll_instance_events,
                self._poll_media_events,
            ):
                try:
                    poll()
                except Exception:
                    log.exception("Could not handle pending application events")
            if self._closing:
                return
            player = self.player
            if player is not None:
                try:
                    player.tick()
                except Exception:
                    log.exception("Could not tick playback state")
                try:
                    self.player_bar.set_track(player.current)
                    self.player_bar.set_playing(player.playing)
                    position, length = player.get_position()
                    self.player_bar.update_progress(position, length)
                    screen = self._screen()
                    if screen is not None and self._player_expanded:
                        screen.set_track(player.current)
                        screen.set_playing(player.playing)
                        screen.update_progress(position, length)
                except Exception:
                    log.exception("Could not update playback controls")
        finally:
            if not self._closing:
                try:
                    self._tick_after = self.root.after(400, self._tick)
                except tk.TclError:
                    self._tick_after = None

    # ------------------------------------------------------------------ notifications
    def _check_wrapped_popup(self) -> None:
        self._wrapped_popup_after = None
        if self._closing:
            return
        try:
            settings = wrapped_config.load(self.db)
            if settings.tracking_enabled and settings.popup_enabled:
                due = wrapped_config.popup_due(datetime.now(), settings)
                if due is not None:
                    year, _when = due
                    if year > settings.popup_last:
                        self.db.set_setting("wrapped_popup_last", str(year))
                        open_now = messagebox.askyesno(
                            f"{config.APP_NAME} Wrapped",
                            f"Your {year} Wrapped is ready.\n\nOpen it now?",
                            parent=self.root,
                        )
                        if open_now:
                            self.show_wrapped(year=year)
        except Exception:
            log.exception("Wrapped notification check failed")
        finally:
            if not self._closing:
                self._wrapped_popup_after = self.root.after(
                    60_000, self._check_wrapped_popup
                )

    # ------------------------------------------------------------------ tray
    def set_minimize_to_tray(self, enabled: bool) -> None:
        try:
            self.db.set_setting("minimize_to_tray", "1" if enabled else "0")
        except Exception:
            pass
        if not enabled and self._hidden_to_tray:
            self._restore_from_tray()

    def _minimize_to_tray_enabled(self) -> bool:
        try:
            return (self.db.get_setting("minimize_to_tray", "0") or "0") == "1"
        except Exception:
            return False

    def set_close_to_tray(self, enabled: bool) -> None:
        try:
            self.db.set_setting("close_to_tray", "1" if enabled else "0")
        except Exception:
            pass
        if not enabled and self._hidden_to_tray:
            self._restore_from_tray()

    def _close_to_tray_enabled(self) -> bool:
        try:
            return (self.db.get_setting("close_to_tray", "0") or "0") == "1"
        except Exception:
            return False

    def set_tray_always(self, enabled: bool) -> None:
        """Keep the tray icon visible even while the main window is open."""
        try:
            self.db.set_setting("tray_always", "1" if enabled else "0")
        except Exception:
            pass
        if enabled:
            if not self._hidden_to_tray:
                self._start_tray()
        elif not self._hidden_to_tray:
            self._stop_tray()

    def _tray_always_enabled(self) -> bool:
        try:
            return (self.db.get_setting("tray_always", "1") or "1") == "1"
        except Exception:
            return True

    def _start_tray(self) -> bool:
        """Create the tray icon if needed; return whether it is visible."""
        if self._tray is not None:
            return True
        if not TrayIcon.available():
            return False
        tray = TrayIcon(
            lambda: self._tray_events.put("show"),
            lambda: self._tray_events.put("quit"),
            on_action=lambda action: self._tray_events.put(action),
        )
        if not tray.show():
            return False
        self._tray = tray
        return True

    def _start_tray_if_enabled(self) -> None:
        if not self._closing and self._tray_always_enabled():
            self._start_tray()

    def _on_close_requested(self) -> None:
        if self._closing:
            return
        if self._close_to_tray_enabled() and self._hide_to_tray():
            return
        self.close()

    def _hide_to_tray(self) -> bool:
        if self._hidden_to_tray:
            return True
        if not self._start_tray():
            return False
        try:
            state = self.root.state()
            self._hidden_window_state = "normal" if state == "iconic" else state
            if self._hidden_window_state == "zoomed" or state == "iconic":
                self._hidden_window_geometry = self._normal_geometry
            else:
                self._hidden_window_geometry = self.root.geometry()
        except tk.TclError:
            self._hidden_window_state = "normal"
            self._hidden_window_geometry = self._normal_geometry
        hidden: list[tk.Misc] = []
        for window in (self.root, self.settings_window, self.wrapped_window,
                       self.log_window, self.metadata_dialog):
            if window is None:
                continue
            try:
                if window.winfo_exists() and window.winfo_viewable():
                    window.withdraw()
                    hidden.append(window)
            except tk.TclError:
                continue
        self._tray_hidden_windows = hidden
        self._hidden_to_tray = True
        return True

    def _restore_from_tray(self) -> None:
        if not self._hidden_to_tray:
            return
        self._hidden_to_tray = False
        windows, self._tray_hidden_windows = self._tray_hidden_windows, []
        for window in windows:
            try:
                if window.winfo_exists():
                    window.deiconify()
            except tk.TclError:
                continue
        try:
            self.root.deiconify()
            if self._hidden_window_state == "zoomed":
                self.root.state("zoomed")
            elif self._hidden_window_geometry:
                self.root.geometry(self._hidden_window_geometry)
        except tk.TclError:
            pass
        self._hidden_window_state = "normal"
        self._hidden_window_geometry = None
        if not self._tray_always_enabled():
            self._stop_tray()
        if self._thumbar is not None:
            self._thumbar.ensure()
        try:
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    def _stop_tray(self) -> None:
        tray, self._tray = self._tray, None
        if tray is not None:
            tray.stop()

    def _poll_tray_events(self) -> None:
        while True:
            try:
                event = self._tray_events.get_nowait()
            except queue.Empty:
                return
            try:
                if event == "show":
                    self._activate_window()
                elif event == "quit":
                    self.close()
                    return
                elif event == "previous":
                    self._transport_previous()
                elif event == "toggle":
                    self._toggle_playback()
                elif event == "next":
                    self._transport_next()
            except Exception:
                log.exception("Could not handle tray event %r", event)

    def _poll_instance_events(self) -> None:
        while True:
            try:
                event = self._instance_events.get_nowait()
            except queue.Empty:
                return
            if event == "activate":
                self._activate_window()

    def _poll_media_events(self) -> None:
        now = time.monotonic()
        events: list[tuple[str, float]] = []
        while True:
            try:
                item = self._media_events.get_nowait()
            except queue.Empty:
                break
            if isinstance(item, tuple) and len(item) == 2:
                event, received_at = str(item[0]), float(item[1])
            else:
                event, received_at = str(item), now
            events.append((event, received_at))
        for event, received_at in events:
            # Bluetooth headsets and some keyboards can deliver one press as
            # two near-simultaneous messages; collapse only those duplicates.
            # Genuine presses (including a quick pause followed by unpause)
            # must not be swallowed.
            last = self._media_last.get(event)
            if (last is not None
                    and 0.0 <= received_at - last < self._media_duplicate_window):
                continue
            self._media_last[event] = received_at
            try:
                if event == "toggle":
                    self._toggle_playback()
                elif event == "play":
                    self._play_media()
                elif event == "pause":
                    self._pause_media()
                elif event == "next":
                    self._transport_next()
                elif event == "previous":
                    self._transport_previous()
                elif event == "stop":
                    if self.player is not None:
                        self.player.stop()
            except Exception:
                log.exception("Could not handle media-key command %r", event)

    def _activate_window(self) -> None:
        """Bring the running app to the front after a second launch."""
        if self._closing:
            return
        self._restore_from_tray()
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
            # Briefly pin the window so Windows does not reject the foreground
            # request from a process that did not receive the last click.
            self.root.attributes("-topmost", True)
            self._schedule_misc_after(150, self._drop_topmost)
        except tk.TclError:
            pass

    def _drop_topmost(self) -> None:
        try:
            self.root.attributes("-topmost", False)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ shutdown
    def close(self) -> None:
        if self._closing:
            return
        window = self.settings_window
        if window is not None and window.winfo_exists():
            try:
                window.view._save_wrapped()
            except Exception:
                pass
        log_window = self.log_window
        if log_window is not None and log_window.winfo_exists():
            try:
                self.db.set_setting("log_geometry", log_window.geometry())
            except Exception:
                pass
        self._persist_remembered_track()
        self._closing = True
        if self._instance_guard is not None:
            self._instance_guard.release()
            self._instance_guard = None
        self._stop_tray()
        self._stop_media_keys()
        if self._thumbar is not None:
            self._thumbar.stop()
            self._thumbar = None
        self._tray_hidden_windows = []
        self._save_sidebar_width()
        for after_id in (
            self._wrapped_popup_after, self._tick_after,
            self._media_poll_after, self._sidebar_restore_after,
            self._scan_after, self._theme_after, self._native_theme_after,
            *tuple(self._misc_afters),
        ):
            if after_id is not None:
                try:
                    self.root.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._misc_afters.clear()
        self._sidebar_restore_after = None
        self._scan_after = None
        self._theme_after = None
        self._native_theme_after = None
        try:
            geometry = self._normal_geometry or self.root.geometry()
            self.db.set_setting("geometry", geometry)
        except Exception:
            pass
        if self._scan_cancel is not None:
            self._scan_cancel.set()
        if self._scan_thread is not None and self._scan_thread.is_alive():
            self._scan_thread.join(timeout=1.2)
        screen = self._screen()
        if screen is not None:
            try:
                screen.pause_visualizer()
            except Exception:
                pass
        if self.player is not None:
            try:
                self.player.shutdown()
            except Exception:
                pass
        try:
            self.wav_meta.close()
        except Exception:
            pass
        try:
            self.db.close()
        except Exception:
            pass
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def run(self) -> None:
        self.root.mainloop()
