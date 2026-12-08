"""Main window: wiring between the library, player, wrapped view and storage."""
from __future__ import annotations

import logging
import os
import queue
import subprocess
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox
from typing import Any

from . import artwork, config, metadata, theme
from .db import Database
from .player import PlaybackUnavailable, Player
from .ui_controls import Toast
from .ui_dialogs import ask_confirm
from .views.library import LibraryView
from .views.player_bar import PlayerBar
from .views.sidebar import Sidebar
from .views.wrapped import WrappedView

log = logging.getLogger("musicwrapper")


class MusicWrapperApp:
    def __init__(self) -> None:
        self.root = tk.Tk()
        self.root.title(config.APP_NAME)
        self.root.configure(bg=theme.BG)
        self.root.minsize(980, 620)
        theme.init(self.root)
        theme.apply_ttk(self.root)

        self.db = Database()
        self.folder_filter: str | None = None
        self.scanning = False
        self._scan_thread: threading.Thread | None = None
        self._scan_cancel: threading.Event | None = None
        self._scan_queue: queue.Queue | None = None
        self._scan_after: str | None = None
        self._closing = False
        self._tick_after: str | None = None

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
        self._build_menu()
        self._build()
        self._bind_keys()

        if self.player is not None:
            self.player_bar.set_volume(self.player.volume)
            self.player_bar.set_shuffle(self.player.shuffle)
            self.player_bar.set_repeat(self.player.repeat)
        else:
            self.player_bar.set_error("Install VLC to enable playback")

        self.refresh_sidebar()
        self.library_view.refresh(preserve_scroll=False)
        self._update_title()
        self._tick()

    # ------------------------------------------------------------------ window
    def _setup_window(self) -> None:
        saved = self.db.get_setting("geometry")
        screen_w = self.root.winfo_screenwidth()
        screen_h = self.root.winfo_screenheight()
        default_w = min(1260, max(980, screen_w - 140))
        default_h = min(820, max(650, screen_h - 140))
        x = max(0, (screen_w - default_w) // 2)
        y = max(0, (screen_h - default_h) // 2)
        geometry = f"{default_w}x{default_h}+{x}+{y}"
        if saved and "x" in saved:
            try:
                self.root.geometry(saved)
                geometry = saved
            except tk.TclError:
                self.root.geometry(geometry)
        else:
            self.root.geometry(geometry)
        self._apply_window_icon()
        try:
            self.root.protocol("WM_DELETE_WINDOW", self.close)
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

    def _build_menu(self) -> None:
        menubar = tk.Menu(self.root)

        file_menu = tk.Menu(menubar, tearoff=0)
        file_menu.add_command(label="Add folder\u2026", accelerator="Ctrl+O",
                              command=self.add_folder_dialog)
        file_menu.add_command(label="Rescan all folders", command=self.rescan_all)
        file_menu.add_separator()
        file_menu.add_command(label="Exit", command=self.close)
        menubar.add_cascade(label="File", menu=file_menu)

        playback = tk.Menu(menubar, tearoff=0)
        playback.add_command(label="Play / Pause", accelerator="Space",
                             command=self._toggle_playback)
        playback.add_command(label="Previous", accelerator="Ctrl+Left",
                             command=lambda: self._skip(-1))
        playback.add_command(label="Next", accelerator="Ctrl+Right",
                             command=lambda: self._skip(1))
        playback.add_separator()
        playback.add_command(label="Shuffle", command=self._toggle_shuffle)
        playback.add_command(label="Repeat", command=self._cycle_repeat)
        menubar.add_cascade(label="Playback", menu=playback)

        view = tk.Menu(menubar, tearoff=0)
        view.add_command(label="Library", accelerator="Ctrl+1",
                         command=lambda: self.show_view("library"))
        view.add_command(label="Wrapped", accelerator="Ctrl+2",
                         command=lambda: self.show_view("wrapped"))
        view.add_separator()
        view.add_command(label="Find in library\u2026", accelerator="Ctrl+F",
                         command=self.focus_search)
        menubar.add_cascade(label="View", menu=view)

        help_menu = tk.Menu(menubar, tearoff=0)
        help_menu.add_command(label="About MusicWrapper", command=self._about)
        menubar.add_cascade(label="Help", menu=help_menu)

        self.root.configure(menu=menubar)

    def _build(self) -> None:
        self.root.grid_rowconfigure(0, weight=1)
        self.root.grid_columnconfigure(0, weight=1)
        outer = tk.Frame(self.root, bg=theme.BG)
        outer.grid(row=0, column=0, sticky="nsew")
        outer.grid_rowconfigure(0, weight=1)
        outer.grid_columnconfigure(1, weight=1)

        self.sidebar = Sidebar(outer, self)
        self.sidebar.grid(row=0, column=0, sticky="ns")

        main = tk.Frame(outer, bg=theme.BG)
        main.grid(row=0, column=1, sticky="nsew")
        main.grid_rowconfigure(0, weight=1)
        main.grid_columnconfigure(0, weight=1)
        self.library_view = LibraryView(main, self)
        self.wrapped_view = WrappedView(main, self)
        for view_frame in (self.library_view, self.wrapped_view):
            view_frame.grid(row=0, column=0, sticky="nsew")
        self.library_view.tkraise()

        self.player_bar = PlayerBar(self.root, self)
        self.player_bar.grid(row=1, column=0, sticky="ew")

        self.toast_widget = Toast(self.root, bottom_offset=116)
        self.sidebar.set_active_view("library")
        self.sidebar.refresh_folders(self.db.folders())

    def _bind_keys(self) -> None:
        self.root.bind("<space>", self._key_space)
        self.root.bind("<Control-o>", lambda _e: self.add_folder_dialog())
        self.root.bind("<Control-f>", lambda _e: self.focus_search())
        self.root.bind("<Control-Right>", lambda _e: self._skip(1))
        self.root.bind("<Control-Left>", lambda _e: self._skip(-1))
        self.root.bind("<Control-Key-1>", lambda _e: self.show_view("library"))
        self.root.bind("<Control-Key-2>", lambda _e: self.show_view("wrapped"))

    def _text_focus(self) -> bool:
        widget = self.root.focus_get()
        if widget is None:
            return False
        return widget.winfo_class() in {"Entry", "TEntry", "Text", "TCombobox", "Spinbox"}

    def _key_space(self, _event=None):
        if self._text_focus():
            return None
        self._toggle_playback()
        return "break"

    def _toggle_playback(self) -> None:
        if self.player is not None:
            self.player.toggle()

    def _toggle_shuffle(self) -> None:
        if self.player is not None:
            self.player_bar.set_shuffle(self.player.toggle_shuffle())

    def _cycle_repeat(self) -> None:
        if self.player is not None:
            self.player_bar.set_repeat(self.player.cycle_repeat())

    def _skip(self, direction: int) -> None:
        if self._text_focus():
            return
        if self.player is None:
            return
        if direction > 0:
            self.player.next()
        else:
            self.player.previous()

    def focus_search(self) -> None:
        self.show_view("library")
        self.library_view.set_search_focus()

    def _about(self) -> None:
        messagebox.showinfo(
            f"About {config.APP_NAME}",
            f"{config.APP_NAME} {config.VERSION}\n"
            f"{config.APP_TAGLINE}\n\n"
            f"Data folder:\n{config.DATA_DIR}",
            parent=self.root,
        )

    # ------------------------------------------------------------------ views
    def show_view(self, name: str) -> None:
        if name == "wrapped":
            self.wrapped_view.refresh()
            self.wrapped_view.tkraise()
        else:
            self.library_view.tkraise()
        self.sidebar.set_active_view(name)

    def toast_message(self, message: str, ms: int = 3200) -> None:
        self.toast_widget.show(message, ms)

    def toast(self, message: str, ms: int = 3200) -> None:
        self.toast_widget.show(message, ms)

    def now_year(self) -> int:
        return datetime.now().year

    # ------------------------------------------------------------------ library actions
    def refresh_sidebar(self) -> None:
        self.sidebar.refresh_folders(self.db.folders())
        self.sidebar.refresh_stats(self.db.library_stats())

    def set_folder_filter(self, path: str | None) -> None:
        if path is not None and self.folder_filter == path:
            path = None
        self.folder_filter = path
        self.sidebar.set_filter(path)
        self.library_view.refresh(preserve_scroll=False)

    def filter_library_by(self, text: str) -> None:
        self.folder_filter = None
        self.sidebar.set_filter(None)
        self.show_view("library")
        self.library_view.set_search_text(text)

    def play_tracks(self, tracks: list[dict[str, Any]], index: int = 0) -> None:
        if not tracks:
            return
        if self.player is None:
            self.toast(self.player_error or "Playback is unavailable.")
            return
        self.player.play_queue(tracks, index)

    def play_track_id(self, track_id: int) -> None:
        track = self.db.get_track(track_id)
        if not track:
            self.toast("That song is no longer in your library.")
            return
        self.play_tracks([track], 0)

    def play_next(self, track: dict[str, Any]) -> None:
        if self.player is None:
            self.toast(self.player_error or "Playback is unavailable.")
            return
        if self.player.current is None:
            self.play_tracks([track], 0)
        else:
            self.player.play_next(track)
            self.toast(f"Playing next: {track.get('title', 'song')}", 2200)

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
        if (self.player is not None and self.player.current
                and self.player.current.get("id") == track.get("id")):
            self.player.stop()
        self.db.remove_track(int(track["id"]))
        self.library_view.refresh(preserve_scroll=False)
        self.refresh_sidebar()
        self.wrapped_view.mark_dirty()
        self.toast(f"Removed \u201c{title}\u201d from your library.")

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

    # ------------------------------------------------------------------ folders
    def add_folder_dialog(self) -> None:
        if self.scanning:
            self.toast("A scan is already running \u2014 give it a moment.")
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
            self.toast("A scan is already running \u2014 give it a moment.")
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
        if self.player is not None and self.player.current:
            prefix = os.path.normcase(os.path.normpath(path)) + os.sep
            if os.path.normcase(self.player.current.get("path", "")).startswith(prefix):
                self.player.stop()
        removed = self.db.remove_tracks_under(path)
        self.db.remove_folder(path)
        if self.folder_filter:
            prefix = os.path.normcase(os.path.normpath(path)) + os.sep
            if (os.path.normcase(os.path.normpath(self.folder_filter)).startswith(prefix)
                    or os.path.normcase(self.folder_filter) == os.path.normcase(path)):
                self.folder_filter = None
        self.sidebar.set_filter(self.folder_filter)
        self.library_view.refresh(preserve_scroll=False)
        self.refresh_sidebar()
        self.wrapped_view.mark_dirty()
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
                    aggregate.tracks += result.tracks
                    aggregate.errors += result.errors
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
        self.library_view.refresh(preserve_scroll=True)
        self.refresh_sidebar()
        self.wrapped_view.mark_dirty()
        if result.cancelled:
            self.toast("Scan stopped.")
            return
        if result.tracks:
            suffix = f" ({result.errors:,} unreadable)" if result.errors else ""
            self.toast(f"Added {result.tracks:,} songs from \u201c{label}\u201d{suffix}")
        else:
            self.toast(f"No playable audio files found in \u201c{label}\u201d.", 4200)

    # ------------------------------------------------------------------ player callbacks
    def _on_track_changed(self, track: dict[str, Any] | None) -> None:
        if self.player_bar is None:
            return
        self.player_bar.set_track(track)
        self.library_view.set_now_playing(track.get("id") if track else None)
        self.wrapped_view.mark_dirty()
        self._update_title()

    def _on_state_changed(self, playing: bool) -> None:
        if self.player_bar is not None:
            self.player_bar.set_playing(playing)

    def _on_player_error(self, message: str) -> None:
        self.toast(message, 4200)

    def _update_title(self) -> None:
        current = self.player.current if self.player is not None else None
        if current:
            self.root.title(
                f"{current.get('title', '')} \u00b7 {current.get('artist', '')} "
                f"\u2014 {config.APP_NAME}"
            )
        else:
            self.root.title(config.APP_NAME)

    def _tick(self) -> None:
        if self._closing:
            return
        if self.player is not None:
            self.player.tick()
            self.player_bar.set_track(self.player.current)
            self.player_bar.set_playing(self.player.playing)
            position, length = self.player.get_position()
            self.player_bar.update_progress(position, length)
        self._tick_after = self.root.after(400, self._tick)

    # ------------------------------------------------------------------ shutdown
    def close(self) -> None:
        if self._closing:
            return
        self._closing = True
        try:
            self.db.set_setting("geometry", self.root.geometry())
        except Exception:
            pass
        if self._scan_cancel is not None:
            self._scan_cancel.set()
        if self._scan_thread is not None and self._scan_thread.is_alive():
            self._scan_thread.join(timeout=1.2)
        if self.player is not None:
            try:
                self.player.shutdown()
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
