"""Standalone Lyric Editor application for MusicWrapper."""
from __future__ import annotations

import logging
import os
import sys
import time
import tkinter as tk
import webbrowser
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any

from PIL import ImageTk

from . import artwork, config, formatting, icons, lyrics, theme, win_theme
from .db import Database
from .player import PlaybackUnavailable, load_vlc
from .ui_controls import PercentEditor, RoundButton, Toast
from .ui_dialogs import ask_confirm
from .ui_menu import MenuBar
from .views.lyrics_display import LyricsDisplay
from .wav_meta import WavMetaStore

log = logging.getLogger("musicwrapper.lyric_editor")

LYRICS_WEBSITE_URL = "https://nickisonyt.github.io/MusicWrapper-Lyrics/"


def _destroy_tree(widget: tk.Misc) -> None:
    """Destroy a widget tree, tolerating ``can't delete Tcl command``.

    ``Misc.destroy`` deletes each child's Tcl commands before destroying
    the window; if one was already deleted the call raises *after* the
    children are gone but *before* the window itself is destroyed - which
    leaves a half-dismantled window that can never be closed. Isolate each
    widget and force-destroy the window when command cleanup fails.
    """
    try:
        children = list(widget.winfo_children())
    except tk.TclError:
        children = []
    for child in children:
        _destroy_tree(child)
    try:
        widget.destroy()
    except tk.TclError:
        try:
            widget.tk.call("destroy", widget._w)
        except tk.TclError:
            pass


class _EditorAudio:
    """Lightweight VLC audio controller for the Lyric Editor (no play-history tracking)."""

    def __init__(self, db: Database) -> None:
        self.db = db
        self.vlc = load_vlc()
        self.instance = self.vlc.Instance(
            "--no-video", "--no-osd", "--quiet", "--no-video-title-show"
        )
        if self.instance is None:
            raise PlaybackUnavailable("VLC could not create a playback instance.")
        self.media_player = self.instance.media_player_new()
        self.playing = False
        self.current_path: str | None = None
        self.duration_ms = 0
        self._pending_seek_ms: int | None = None
        try:
            self.volume = max(0, min(100, int(db.get_setting("volume", "80") or 80)))
        except ValueError:
            self.volume = 80
        self._last_volume = self.volume or 80
        self.speed_percent = 100.0
        self._apply_volume()

    def load(self, path: str, duration_seconds: float = 0.0) -> None:
        self.stop()
        self.current_path = path
        self.duration_ms = max(0, int(round(float(duration_seconds or 0.0) * 1000)))
        self._pending_seek_ms = None
        media = self.instance.media_new(os.path.normpath(path))
        self.media_player.set_media(media)
        self._apply_volume()

    def play(self) -> bool:
        if not self.current_path:
            return False
        try:
            state = self.media_player.get_state()
            if state == self.vlc.State.Paused:
                self.media_player.set_pause(0)
            elif state in (self.vlc.State.Ended, self.vlc.State.Error):
                media = self.instance.media_new(os.path.normpath(self.current_path))
                self.media_player.set_media(media)
                self.media_player.play()
            else:
                self.media_player.play()
            self.playing = True
            self._apply_volume()
            self._apply_speed()
            if self._pending_seek_ms is not None:
                try:
                    self.media_player.set_time(self._pending_seek_ms)
                except Exception:
                    pass
            return True
        except Exception:
            return False

    def pause(self) -> None:
        try:
            self.media_player.set_pause(1)
        except Exception:
            try:
                self.media_player.pause()
            except Exception:
                pass
        self.playing = False

    def toggle(self) -> bool:
        if self.playing:
            self.pause()
            return False
        return self.play()

    def stop(self) -> None:
        try:
            self.media_player.stop()
        except Exception:
            pass
        self.playing = False

    def get_position_ms(self) -> tuple[int, int]:
        try:
            raw_pos = int(self.media_player.get_time())
            length = int(self.media_player.get_length())
        except Exception:
            raw_pos, length = -1, -1
        if length <= 0:
            length = self.duration_ms
        else:
            self.duration_ms = length
        if raw_pos > 0:
            self._pending_seek_ms = None
            pos = raw_pos
        elif self._pending_seek_ms is not None:
            pos = self._pending_seek_ms
        else:
            pos = 0
        try:
            state = self.media_player.get_state()
            if state == self.vlc.State.Ended and self.playing:
                self.playing = False
        except Exception:
            pass
        return max(0, pos), max(0, length)

    def seek_ms(self, ms: int) -> int:
        _pos, length = self.get_position_ms()
        upper = max(0, length - 50) if length > 0 else max(0, ms)
        target = max(0, min(int(ms), upper)) if upper > 0 else max(0, int(ms))
        self._pending_seek_ms = target
        try:
            self.media_player.set_time(target)
        except Exception:
            pass
        return target

    def set_volume(self, volume: int) -> int:
        self.volume = max(0, min(100, int(volume)))
        if self.volume > 0:
            self._last_volume = self.volume
        self._apply_volume()
        return self.volume

    def toggle_mute(self) -> int:
        if self.volume > 0:
            self._last_volume = self.volume
            return self.set_volume(0)
        return self.set_volume(self._last_volume or 60)

    def set_speed(self, speed_percent: float) -> float:
        self.speed_percent = max(30.0, min(200.0, float(speed_percent)))
        self._apply_speed()
        return self.speed_percent

    def _apply_volume(self) -> None:
        try:
            self.media_player.audio_set_volume(self.volume)
        except Exception:
            pass

    def _apply_speed(self) -> None:
        try:
            self.media_player.set_rate(self.speed_percent / 100.0)
        except Exception:
            pass

    def shutdown(self) -> None:
        self.stop()
        try:
            self.media_player.release()
        except Exception:
            pass
        try:
            self.instance.release()
        except Exception:
            pass


class LyricsPreviewWindow(tk.Toplevel):
    """Separate window that previews timed lyrics in real time."""

    def __init__(self, editor: LyricEditorApp) -> None:
        super().__init__(editor.root)
        self.editor = editor
        self.title("Lyrics Preview - Lyric editor")
        self.geometry("680x460")
        self.minsize(380, 260)
        self.configure(bg=theme.PANEL)
        try:
            if config.LYRICS_LOGO_ICO.exists() and os.name == "nt":
                self.iconbitmap(str(config.LYRICS_LOGO_ICO))
            elif config.LYRICS_LOGO_PNG.exists():
                photo = ImageTk.PhotoImage(file=str(config.LYRICS_LOGO_PNG), master=self)
                self._icon_photo = photo
                self.iconphoto(False, photo)
        except Exception:
            pass
        win_theme.apply_window(self)

        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=1)

        header = ttk.Frame(self, style="Card.TFrame", padding=(18, 14, 18, 8))
        header.grid(row=0, column=0, sticky="ew")
        header.grid_columnconfigure(0, weight=1)
        self.track_label = ttk.Label(
            header, text="", style="CardTitle.TLabel",
            font=theme.font(12, "bold", display=True),
        )
        self.track_label.grid(row=0, column=0, sticky="w")
        self.time_label = ttk.Label(
            header, text="0:00.000", style="Card.TLabel",
            font=theme.mono(10, "bold"),
        )
        self.time_label.grid(row=0, column=1, sticky="e", padx=(12, 0))

        btns = ttk.Frame(header, style="Card.TFrame")
        btns.grid(row=0, column=2, sticky="e", padx=(12, 0))
        self._pinned = bool(editor._preview_pinned)
        self._no_interact = bool(editor._preview_no_interact)
        self.pin_btn = RoundButton(
            btns, text="Pin", command=self._toggle_pin,
            kind="icon", surface=theme.PANEL, radius=6,
            pad_x=8, pad_y=3, font=theme.font(8),
        )
        self.pin_btn.pack(side="left", padx=(0, 4))
        self.no_interact_btn = RoundButton(
            btns, text="No interact", command=self._toggle_no_interact,
            kind="icon", surface=theme.PANEL, radius=6,
            pad_x=8, pad_y=3, font=theme.font(8),
        )
        self.no_interact_btn.pack(side="left")

        animations_enabled = (
            editor.db.get_setting("lyrics_disable_animations", "0") or "0"
        ) != "1"
        self.display = LyricsDisplay(
            self,
            surface=theme.PANEL,
            on_seek_ms=self.editor.seek_to_ms,
            empty_text="Add lyric lines in the editor to preview them here",
            animations_enabled=animations_enabled,
        )
        self.display.grid(row=1, column=0, sticky="nsew", padx=12, pady=(0, 12))
        self._apply_pin_state()
        self._apply_no_interact_state()
        self.protocol("WM_DELETE_WINDOW", self._on_close)

    def update_state(self, title_text: str, lines: list[lyrics.LyricLine],
                     pos_ms: int) -> None:
        try:
            self.track_label.configure(text=title_text)
            self.time_label.configure(text=lyrics.format_timestamp_ms(pos_ms))
            self.display.set_lyrics(lines)
            self.display.update_position(pos_ms)
        except tk.TclError:
            pass

    def _apply_pin_state(self) -> None:
        try:
            self.attributes("-topmost", self._pinned)
        except tk.TclError:
            pass
        self.pin_btn.set_kind("icon_active" if self._pinned else "icon")

    def _apply_no_interact_state(self) -> None:
        self.display._on_seek_ms = (
            None if self._no_interact else self.editor.seek_to_ms
        )
        self.no_interact_btn.set_kind(
            "icon_active" if self._no_interact else "icon"
        )

    def _toggle_pin(self) -> None:
        self._pinned = not self._pinned
        self.editor.set_preview_pinned(self._pinned)
        self._apply_pin_state()

    def _toggle_no_interact(self) -> None:
        self._no_interact = not self._no_interact
        self.editor.set_preview_no_interact(self._no_interact)
        self._apply_no_interact_state()

    def refresh_controls(self) -> None:
        """Re-apply theme colours to the header toggle buttons."""
        try:
            for btn in (self.pin_btn, self.no_interact_btn):
                btn._surface = theme.PANEL
                btn._draw()
        except (tk.TclError, AttributeError):
            pass

    def _on_close(self) -> None:
        self.editor._preview_closed()
        self.destroy()


class _LyricRow:
    """One editable timestamp + lyric text row inside the editor."""

    def __init__(
        self,
        parent: tk.Misc,
        editor: LyricEditorApp,
        line: lyrics.LyricLine,
        index: int,
    ) -> None:
        self.editor = editor
        self.index = index
        self.active = False

        self.frame = tk.Frame(
            parent, bg=theme.PANEL, bd=0, highlightthickness=1,
            highlightbackground=theme.BORDER,
        )
        self.frame.grid_columnconfigure(1, weight=1)

        self.time_var = tk.StringVar(
            value=lyrics.format_timestamp_ms(line.time_ms, dot_minutes=True)
        )
        self.time_entry = ttk.Entry(
            self.frame, textvariable=self.time_var, width=11,
            font=theme.mono(10), justify="center",
        )
        self.time_entry.grid(row=0, column=0, padx=(8, 8), pady=6, sticky="w")
        self.time_entry.bind("<FocusOut>", lambda _e: self.editor._on_row_edited(self, resort=False))
        self.time_entry.bind("<Return>", lambda _e: self.editor._on_row_edited(self, resort=True))
        self.time_entry.bind("<FocusIn>", lambda _e: self.editor._begin_edit_session())
        self.time_entry.bind("<FocusOut>", lambda _e: self.editor._end_edit_session(), add="+")

        self.text_var = tk.StringVar(value=line.text)
        self.text_entry = ttk.Entry(
            self.frame, textvariable=self.text_var, width=88,
            font=theme.font(11),
        )
        self.text_entry.grid(row=0, column=1, padx=(0, 8), pady=6, sticky="ew")
        self.text_var.trace_add("write", lambda *_a: self.editor._on_text_changed())
        self.text_entry.bind(
            "<FocusIn>", lambda _e, r=self: editor._set_tag_row(r)
        )
        self.text_entry.bind(
            "<FocusIn>", lambda _e: self.editor._begin_edit_session(), add="+"
        )
        self.text_entry.bind(
            "<FocusOut>", lambda _e: self.editor._end_edit_session()
        )

        actions = tk.Frame(self.frame, bg=theme.PANEL, bd=0)
        actions.grid(row=0, column=2, padx=(0, 8), pady=4, sticky="e")
        self.actions_frame = actions

        self.stamp_btn = RoundButton(
            actions, text="Now", command=lambda: self.editor._stamp_row_time(self),
            kind="normal", surface=theme.PANEL, radius=6, pad_x=8, pad_y=3,
        )
        self.stamp_btn.pack(side="left", padx=(0, 4))

        self.jump_btn = RoundButton(
            actions, icon=editor._icon("play", 12),
            command=lambda: self.editor._jump_to_row(self),
            kind="icon", surface=theme.PANEL, radius=6, pad_x=4, pad_y=3,
        )
        self.jump_btn.pack(side="left", padx=(0, 4))

        self.del_btn = RoundButton(
            actions, icon=editor._icon("trash", 12, theme.RED),
            command=lambda: self.editor._delete_row(self),
            kind="icon", surface=theme.PANEL, radius=6, pad_x=4, pad_y=3,
        )
        self.del_btn.pack(side="left")

        # Mouse-wheel events don't propagate to parent widgets, so each row
        # control needs its own binding for the rows canvas to keep scrolling.
        for widget in (self.frame, self.time_entry, self.text_entry, actions,
                       self.stamp_btn, self.jump_btn, self.del_btn):
            widget.bind(
                "<MouseWheel>",
                lambda e: editor._on_rows_wheel(e),
            )
            widget.bind(
                "<Button-3>",
                lambda e, r=self: editor._row_menu(e, r),
            )

    def set_active(self, active: bool) -> None:
        if active == self.active:
            return
        self.active = active
        bg = theme.ACCENT_SOFT if active else theme.PANEL
        self.frame.configure(bg=bg, highlightbackground=theme.BORDER)
        self.actions_frame.configure(bg=bg)
        for btn in (self.stamp_btn, self.jump_btn, self.del_btn):
            btn._surface = bg
            btn.configure(bg=bg)
            btn._draw()


class LyricEditorApp:
    """Standalone Lyric Editor window for MusicWrapper."""

    # (button label, opening tag, closing tag or "", tooltip) for the tag
    # helper bar
    _TAG_INSERTS: tuple[tuple[str, str, str, str], ...] = (
        ("[L]", "[L]", "", "Line break: text after it moves down a row."),
        ("[B]", "[B]", "[/B]", "Bold text."),
        ("[I]", "[I]", "[/I]", "Italic text."),
        ("[M]", "[M]", "[/M]", "Accent-coloured text."),
        ("[S]", "[S]", "[/S]", "Smaller text."),
        ("[H]", "[H]", "[/H]", "Bigger text."),
        ("[D]", "[D]", "",
         "De-highlight: line is not highlighted while it plays."),
        ("Font size", "[FS=120]", "[/FS]",
         "Font size: text at 120% of the line size."),
        ("Left", "[AL]", "", "Align the whole line left."),
        ("Center", "[AC]", "", "Align the whole line center."),
        ("Right", "[AR]", "", "Align the whole line right."),
    )
    _FONT_TAG_TIP = "Font: pick a font family ([FF=Name]...[/FF])."

    def __init__(self) -> None:
        self.db = Database()
        self.wav_meta = WavMetaStore()

        saved_theme = self.db.get_setting("theme", "light") or "light"
        theme.set_mode(saved_theme)
        theme.set_accent(self.db.get_setting("accent_color", theme.DEFAULT_ACCENT))
        theme.set_button_color(
            self.db.get_setting("button_color", theme.DEFAULT_BUTTON_COLOR)
            or theme.DEFAULT_BUTTON_COLOR
        )
        theme.set_square_buttons(
            (self.db.get_setting("square_buttons", "0") or "0") == "1"
        )
        win_theme.prepare_app_mode(theme.MODE)
        self._theme_signature = self._read_theme_signature()
        self._theme_poll_counter = 0

        self.root = tk.Tk()
        self.root.withdraw()
        self.root.tk_setPalette(
            background=theme.BG,
            foreground=theme.TEXT,
            activeBackground=theme.BUTTON_HOVER,
            activeForeground=theme.TEXT,
            selectColor=theme.SELECT,
            selectBackground=theme.SELECT,
            selectForeground=theme.TEXT,
            highlightBackground=theme.BG,
            highlightColor=theme.ACCENT,
        )
        self.root.option_add("*Toplevel*background", theme.BG)
        self.root.option_add("*Frame.background", theme.BG)
        self.root.option_add("*Canvas.background", theme.PANEL)
        self.root.option_add("*Text.background", theme.PANEL)
        self.root.option_add("*Text.foreground", theme.TEXT)
        try:
            self.root.attributes("-alpha", 0.0)
        except tk.TclError:
            pass
        self.root.title("Lyric editor")
        self.root.geometry("1040x720")
        self.root.minsize(780, 520)
        theme.init(
            self.root,
            self.db.get_setting("font_choice", "atkinson") or "atkinson",
            self.db.get_setting("font_family", "") or "",
            self.db.get_setting("font_scale", "100") or "100",
        )
        self.root.configure(bg=theme.BG)
        theme.apply_ttk(self.root)
        self._configure_tree_style()
        try:
            if config.LYRICS_LOGO_ICO.exists() and os.name == "nt":
                self.root.iconbitmap(str(config.LYRICS_LOGO_ICO))
            elif config.LYRICS_LOGO_PNG.exists():
                photo = ImageTk.PhotoImage(file=str(config.LYRICS_LOGO_PNG), master=self.root)
                self._window_icon_photo = photo
                self.root.iconphoto(True, photo)
        except Exception:
            pass

        self.audio: _EditorAudio | None = None
        self.audio_error = ""
        try:
            self.audio = _EditorAudio(self.db)
        except PlaybackUnavailable as exc:
            self.audio_error = str(exc)
            log.warning("Playback unavailable in Lyric Editor: %s", exc)

        self._icons: dict[tuple[str, int, str], ImageTk.PhotoImage] = {}
        self._tracks: list[dict[str, Any]] = []
        self._filtered_tracks: list[dict[str, Any]] = []
        self._lyrics_track_ids: set[int] = set()
        self._selected_song_idx: int | None = None
        self._list_photos: list[ImageTk.PhotoImage] = []
        self._art_cache: dict[tuple[str | None, int], ImageTk.PhotoImage] = {}
        self._list_view_style = (
            self.db.get_setting("lyric_editor_view", "")
            or self.db.get_setting("library_view", "details")
            or "details"
        )
        if self._list_view_style not in {"details", "details_plus", "grid"}:
            self._list_view_style = "details"
        self._sort_key = (
            self.db.get_setting("lyric_editor_sort", "artist") or "artist"
        )
        if self._sort_key not in {"artist", "title", "album", "time"}:
            self._sort_key = "artist"
        self._sort_asc = (
            (self.db.get_setting("lyric_editor_sort_dir", "asc") or "asc")
            == "asc"
        )
        self._current_track: dict[str, Any] | None = None
        self._rows: list[_LyricRow] = []
        self._tag_row: _LyricRow | None = None
        self._dirty = False
        self._last_play_pos_ms = 0
        self._position_ms = 0
        self._duration_ms = 0
        self._timeline_dragging = False
        self._updating_speed = False
        self._updating_volume = False
        self._tick_after: str | None = None
        self._preview_win: LyricsPreviewWindow | None = None
        self._preview_pinned = (
            self.db.get_setting("lyric_editor_preview_pinned", "0") or "0"
        ) == "1"
        self._preview_no_interact = (
            self.db.get_setting(
                "lyric_editor_preview_no_interact", "0"
            ) or "0"
        ) == "1"
        self._active_row_idx: int | None = None
        self._view_mode = "list"  # "list" or "editor"
        self._tag_tip_win: tk.Toplevel | None = None
        self._tag_tip_after: str | None = None
        self._undo_stack: list[list[lyrics.LyricLine]] = []
        self._redo_stack: list[list[lyrics.LyricLine]] = []
        self._edit_snapshot: list[lyrics.LyricLine] | None = None
        self._undo_btn: RoundButton | None = None
        self._redo_btn: RoundButton | None = None

        self._build_shell()
        self._bind_keys()
        self.show_song_list()
        self.root.update_idletasks()
        win_theme.apply_window(self.root)
        self.root.after_idle(self._show_prepared_root)
        self.root.bind("<FocusIn>", lambda _e: self._sync_theme_from_db(), add="+")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self._tick()

    def _show_prepared_root(self) -> None:
        try:
            self.root.update_idletasks()
            win_theme.apply_window(self.root)
            self.root.deiconify()
            try:
                self.root.attributes("-alpha", 0.0)
            except tk.TclError:
                pass
            self.root.update_idletasks()
            win_theme.apply_window(self.root)
            self.root.lift()
            self.root.focus_force()
            self.root.after(120, self._reveal_prepared_root)
        except tk.TclError:
            pass

    def _reveal_prepared_root(self) -> None:
        try:
            self.root.update_idletasks()
            win_theme.apply_window(self.root)
            self.root.after(32, self._finish_prepared_root_reveal)
        except tk.TclError:
            pass

    def _finish_prepared_root_reveal(self) -> None:
        try:
            self.root.update_idletasks()
            win_theme.apply_window(self.root)
            self.root.attributes("-alpha", 1.0)
        except tk.TclError:
            pass

    def _icon(self, name: str, size: int = 16,
              color: str | None = None) -> ImageTk.PhotoImage:
        colour = color or theme.ICON
        key = (name, int(size), colour)
        cached = self._icons.get(key)
        if cached is not None:
            return cached
        photo = icons.photo(self.root, name, size, colour)
        self._icons[key] = photo
        return photo

    # ------------------------------------------------------------------ shell
    def _read_theme_signature(self) -> tuple[str, str, str, bool]:
        mode = self.db.get_setting("theme", "light") or "light"
        accent = self.db.get_setting("accent_color", theme.DEFAULT_ACCENT) or theme.DEFAULT_ACCENT
        btn = self.db.get_setting("button_color", theme.DEFAULT_BUTTON_COLOR) or theme.DEFAULT_BUTTON_COLOR
        sq = (self.db.get_setting("square_buttons", "0") or "0") == "1"
        return (mode, accent, btn, sq)

    def _sync_theme_from_db(self) -> None:
        sig = self._read_theme_signature()
        if sig == self._theme_signature:
            return
        self._theme_signature = sig
        mode, accent, btn, sq = sig
        theme.set_mode(mode)
        theme.set_accent(accent)
        theme.set_button_color(btn)
        theme.set_square_buttons(sq)
        win_theme.prepare_app_mode(theme.MODE)
        self._rebuild_ui()

    def _toggle_theme_mode(self) -> None:
        new_mode = "light" if theme.MODE == "dark" else "dark"
        self.db.set_setting("theme", new_mode)
        self._sync_theme_from_db()

    def _rebuild_ui(self) -> None:
        view_mode = self._view_mode
        current_track = self._current_track
        dirty = self._dirty
        search_text = self.search_var.get() if hasattr(self, "search_var") else ""
        lines = self._collect_lines() if view_mode == "editor" else []
        vol_val = self.audio.volume if self.audio is not None else 80
        speed_val = self.audio.speed_percent if self.audio is not None else 100.0

        self._icons.clear()
        self._art_cache.clear()
        self._list_photos.clear()
        for child in list(self.root.winfo_children()):
            if child is self._preview_win:
                continue
            _destroy_tree(child)

        self.root.configure(bg=theme.BG)
        theme.apply_ttk(self.root)
        self._configure_tree_style()
        self._build_shell()
        self.search_var.set(search_text)

        if view_mode == "editor" and current_track is not None:
            self._current_track = current_track
            title = str(current_track.get("title") or "Unknown")
            artist = str(current_track.get("artist") or "Unknown Artist")
            self.root.title(f"{title} \u00b7 {artist} - Lyric editor")
            self.editor_title.configure(text=f"{title} - {artist}")
            self._view_mode = "editor"
            self.list_frame.grid_forget()
            self.editor_frame.grid(row=0, column=0, sticky="nsew")
            self._rebuild_rows(lines)
            self._dirty = dirty
            self._updating_speed = True
            try:
                self.speed_var.set(speed_val)
                self.speed_label.configure(text=f"{speed_val:.0f}%")
            finally:
                self._updating_speed = False
            self._set_volume_value(vol_val)
            self._draw_timeline()
            self._update_time_readout()
            self._update_active_row()
        else:
            self.show_song_list()

        self.root.update_idletasks()
        win_theme.apply_window(self.root)
        if self._preview_win is not None and self._preview_win.winfo_exists():
            try:
                self._preview_win.configure(bg=theme.PANEL)
                self._preview_win.display.refresh_theme(theme.PANEL)
                self._preview_win.refresh_controls()
                win_theme.apply_window(self._preview_win)
            except tk.TclError:
                pass

    def _open_lyrics_website(self) -> None:
        try:
            webbrowser.open(LYRICS_WEBSITE_URL)
        except Exception as exc:
            log.exception("Could not open lyrics website")
            self.toast_widget.show(f"Could not open website: {exc}", 4000)

    def _view_menu_entries(self) -> list[tuple[str, Any, str] | None]:
        toggle_label = (
            "Switch to light mode" if theme.MODE == "dark" else "Switch to dark mode"
        )
        return [
            ("Preview lyrics window", self.open_preview, "Ctrl+P"),
            ("Tag reference", self._show_tag_help, ""),
            ("Lyrics website\u2026", self._open_lyrics_website, ""),
            None,
            (toggle_label, self._toggle_theme_mode, ""),
        ]

    def _build_shell(self) -> None:
        self.root.grid_rowconfigure(1, weight=1)
        self.root.grid_columnconfigure(0, weight=1)

        menus = [
            ("File", [
                ("Song list", self._back_to_list, "Ctrl+L"),
                ("Save lyrics", self.save_lyrics, "Ctrl+S"),
                None,
                ("Import subtitles\u2026", self._import_subtitles, ""),
                ("Export as SubRip (.srt)\u2026", lambda: self._export_subtitles("srt"), ""),
                ("Export as WebVTT (.vtt)\u2026", lambda: self._export_subtitles("vtt"), ""),
                ("Export as LRC (.lrc)\u2026", lambda: self._export_subtitles("lrc"), ""),
                None,
                ("Clear all lyrics", self._clear_all_lyrics, ""),
                None,
                ("Exit", self._on_close, ""),
            ]),
            ("View", self._view_menu_entries),
        ]
        self.menu_bar = MenuBar(self.root, menus)
        self.menu_bar.grid(row=0, column=0, sticky="ew")

        self.stage = ttk.Frame(self.root, style="TFrame")
        self.stage.grid(row=1, column=0, sticky="nsew")
        self.stage.grid_rowconfigure(0, weight=1)
        self.stage.grid_columnconfigure(0, weight=1)

        self.toast_widget = Toast(self.root)
        self._build_song_list_view()
        self._build_editor_view()

    def _bind_keys(self) -> None:
        self.root.bind("<Control-s>", lambda _e: self.save_lyrics())
        self.root.bind("<Control-l>", lambda _e: self._back_to_list())
        self.root.bind("<Control-p>", lambda _e: self.open_preview())
        self.root.bind("<Control-z>", lambda _e: self._undo())
        self.root.bind("<Control-y>", lambda _e: self._redo())
        self.root.bind("<Control-Shift-z>", lambda _e: self._redo())

    # ------------------------------------------------------------------ song list view
    def _build_song_list_view(self) -> None:
        frame = ttk.Frame(self.stage, style="TFrame", padding=24)
        self.list_frame = frame
        frame.grid_rowconfigure(2, weight=1)
        frame.grid_columnconfigure(0, weight=1)

        header = ttk.Frame(frame, style="TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 12))
        header.grid_columnconfigure(0, weight=1)
        ttk.Label(header, text="Lyric editor", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        ttk.Label(
            header,
            text="Select a song, then edit its timed lyrics.",
            style="Muted.TLabel",
        ).grid(row=1, column=0, sticky="w", pady=(2, 0))

        toolbar = ttk.Frame(frame, style="TFrame")
        toolbar.grid(row=1, column=0, sticky="ew", pady=(0, 12))
        toolbar.grid_columnconfigure(2, weight=1)

        search_icon = ttk.Label(
            toolbar, image=self._icon("search", 16, theme.MUTED),
            style="Muted.TLabel",
        )
        search_icon.grid(row=0, column=0, padx=(0, 4))
        ttk.Label(toolbar, text="Search", style="Muted.TLabel").grid(
            row=0, column=1, padx=(0, 6)
        )
        self.search_var = tk.StringVar()
        self.search_var.trace_add("write", lambda *_a: self._filter_song_list())
        search_entry = ttk.Entry(toolbar, textvariable=self.search_var, width=28)
        search_entry.grid(row=0, column=2, sticky="w")

        btn_box = ttk.Frame(toolbar, style="TFrame")
        btn_box.grid(row=0, column=3, sticky="e")

        view_labels = {"details": "Details", "details_plus": "Details+", "grid": "Grid"}
        self.list_view_var = tk.StringVar(value=view_labels[self._list_view_style])
        view_box = ttk.Combobox(
            btn_box, textvariable=self.list_view_var, state="readonly", width=9,
            values=["Details", "Details+", "Grid"],
        )
        view_box.pack(side="left", padx=(0, 6))
        view_box.bind("<<ComboboxSelected>>", self._on_list_view_changed)

        sort_labels = {"artist": "Artist", "title": "Title", "album": "Album", "time": "Length"}
        self.list_sort_var = tk.StringVar(value=sort_labels.get(self._sort_key, "Artist"))
        sort_box = ttk.Combobox(
            btn_box, textvariable=self.list_sort_var, state="readonly", width=10,
            values=["Artist", "Title", "Album", "Length"],
        )
        sort_box.pack(side="left", padx=(0, 6))
        sort_box.bind("<<ComboboxSelected>>", self._on_list_sort_changed)

        self.list_dir_btn = RoundButton(
            btn_box,
            icon=self._icon("arrow_up" if self._sort_asc else "arrow_down", 15),
            command=self._toggle_list_sort_dir,
            kind="icon", surface=theme.BG, radius=8,
        )
        self.list_dir_btn.pack(side="left", padx=(0, 8))

        RoundButton(
            btn_box, text="Refresh", icon=self._icon("repeat", 14),
            command=self._load_songs, kind="normal", surface=theme.BG, radius=8,
        ).pack(side="left", padx=(0, 8))
        self.edit_song_btn = RoundButton(
            btn_box, text="Edit lyrics", icon=self._icon("edit", 14, theme.ACCENT_BUTTON_TEXT),
            command=self._edit_selected_song, kind="accent", surface=theme.BG, radius=8,
        )
        self.edit_song_btn.pack(side="left")

        tree_card = ttk.Frame(frame, style="Outlined.TFrame", padding=6)
        tree_card.grid(row=2, column=0, sticky="nsew")
        tree_card.grid_rowconfigure(0, weight=1)
        tree_card.grid_columnconfigure(0, weight=1)
        self._song_list_card = tree_card

        # 1) Details+ (Treeview table with cover art)
        cols = ("title", "artist", "album", "duration", "lyrics")
        self.song_tree = ttk.Treeview(
            tree_card, columns=cols, show="tree headings", selectmode="browse",
            style="LyricTree.Treeview",
        )
        self.song_vscroll = ttk.Scrollbar(tree_card, orient="vertical", command=self.song_tree.yview)
        self.song_tree.configure(yscrollcommand=self.song_vscroll.set)
        self.song_tree.tag_configure("odd", background=theme.PANEL, foreground=theme.TEXT)
        self.song_tree.tag_configure("even", background=theme.ROW_ALT, foreground=theme.TEXT)
        self.song_tree.heading("#0", text="")
        self.song_tree.column("#0", width=48, minwidth=48, stretch=False, anchor="center")

        headings = {
            "title": ("Title", 260, "w"),
            "artist": ("Artist", 190, "w"),
            "album": ("Album", 190, "w"),
            "duration": ("Time", 70, "e"),
            "lyrics": ("Lyrics", 110, "center"),
        }
        for key, (label, width, anchor) in headings.items():
            self.song_tree.heading(key, text=label, anchor=anchor)
            self.song_tree.column(
                key, width=width, minwidth=60,
                stretch=key in {"title", "artist", "album"}, anchor=anchor,
            )
        self.song_tree.bind("<<TreeviewSelect>>", self._on_tree_select)
        self.song_tree.bind("<Double-1>", lambda _e: self._edit_selected_song())
        self.song_tree.bind("<Return>", lambda _e: self._edit_selected_song())

        # 2) Details (Rich rows with cover art)
        self.details_canvas = tk.Canvas(
            tree_card, bg=theme.PANEL, bd=0, highlightthickness=0,
        )
        self.details_vscroll = ttk.Scrollbar(
            tree_card, orient="vertical", command=self.details_canvas.yview
        )
        self.details_canvas.configure(yscrollcommand=self.details_vscroll.set)
        self.details_canvas.bind("<Configure>", lambda _e: self._render_song_canvas())
        self.details_canvas.bind("<Button-1>", self._on_details_click)
        self.details_canvas.bind("<Double-1>", lambda _e: self._edit_selected_song())
        self.details_canvas.bind("<MouseWheel>", lambda e: self._scroll_song_canvas(self.details_canvas, e))

        # 3) Grid (Album art tile grid)
        self.grid_canvas = tk.Canvas(
            tree_card, bg=theme.PANEL, bd=0, highlightthickness=0,
        )
        self.grid_vscroll = ttk.Scrollbar(
            tree_card, orient="vertical", command=self.grid_canvas.yview
        )
        self.grid_canvas.configure(yscrollcommand=self.grid_vscroll.set)
        self.grid_canvas.bind("<Configure>", lambda _e: self._render_song_canvas())
        self.grid_canvas.bind("<Button-1>", self._on_grid_click)
        self.grid_canvas.bind("<Double-1>", lambda _e: self._edit_selected_song())
        self.grid_canvas.bind("<MouseWheel>", lambda e: self._scroll_song_canvas(self.grid_canvas, e))

        self._apply_list_view_style()

    def _configure_tree_style(self) -> None:
        style = ttk.Style(self.root)
        style.configure(
            "LyricTree.Treeview",
            background=theme.PANEL,
            fieldbackground=theme.PANEL,
            foreground=theme.TEXT,
            rowheight=42,
            borderwidth=0,
            font=theme.font(9),
        )
        style.map(
            "LyricTree.Treeview",
            background=[("selected", theme.SELECT)],
            foreground=[("selected", theme.TEXT)],
        )

    def _on_list_view_changed(self, _event=None) -> None:
        mapping = {"Details": "details", "Details+": "details_plus", "Grid": "grid"}
        mode = mapping.get(self.list_view_var.get(), "details")
        if mode == self._list_view_style:
            return
        self._list_view_style = mode
        self.db.set_setting("lyric_editor_view", mode)
        self._apply_list_view_style()
        self._render_active_song_list()

    def _on_list_sort_changed(self, _event=None) -> None:
        mapping = {"Artist": "artist", "Title": "title", "Album": "album", "Length": "time"}
        key = mapping.get(self.list_sort_var.get(), "artist")
        if key != self._sort_key:
            self._sort_key = key
            self.db.set_setting("lyric_editor_sort", key)
            self._filter_song_list()

    def _toggle_list_sort_dir(self) -> None:
        self._sort_asc = not self._sort_asc
        self.db.set_setting(
            "lyric_editor_sort_dir", "asc" if self._sort_asc else "desc"
        )
        self.list_dir_btn.set_icon(
            self._icon("arrow_up" if self._sort_asc else "arrow_down", 15)
        )
        self._filter_song_list()

    def _apply_list_view_style(self) -> None:
        for widget in (
            self.song_tree, self.song_vscroll,
            self.details_canvas, self.details_vscroll,
            self.grid_canvas, self.grid_vscroll,
        ):
            widget.grid_forget()

        if self._list_view_style == "details_plus":
            self.song_tree.grid(row=0, column=0, sticky="nsew")
            self.song_vscroll.grid(row=0, column=1, sticky="ns")
        elif self._list_view_style == "grid":
            self.grid_canvas.grid(row=0, column=0, sticky="nsew")
            self.grid_vscroll.grid(row=0, column=1, sticky="ns")
        else:
            self.details_canvas.grid(row=0, column=0, sticky="nsew")
            self.details_vscroll.grid(row=0, column=1, sticky="ns")

    def _scroll_song_canvas(self, canvas: tk.Canvas, event: tk.Event) -> str:
        delta = -1 if event.delta > 0 else 1
        try:
            canvas.yview_scroll(delta * 3, "units")
        except tk.TclError:
            pass
        return "break"

    def _cover_thumb(self, art_key: str | None, size: int) -> ImageTk.PhotoImage:
        key = (art_key, size)
        cached = self._art_cache.get(key)
        if cached is not None:
            return cached
        photo = artwork.cover_photo(art_key, size, self.root)
        self._art_cache[key] = photo
        return photo

    def _on_tree_select(self, _event=None) -> None:
        sel = self.song_tree.selection()
        if sel:
            try:
                self._selected_song_idx = int(sel[0])
            except ValueError:
                self._selected_song_idx = None

    def _on_details_click(self, event: tk.Event) -> None:
        y = self.details_canvas.canvasy(event.y)
        idx = int(y // 58)
        if 0 <= idx < len(self._filtered_tracks):
            self._selected_song_idx = idx
            self._render_details_canvas()

    def _on_grid_click(self, event: tk.Event) -> None:
        canvas = self.grid_canvas
        w = max(200, int(canvas.winfo_width()))
        tile_w, tile_h, gap, pad = 158, 200, 14, 14
        cols = max(1, (w - pad * 2 + gap) // (tile_w + gap))
        x = canvas.canvasx(event.x) - pad
        y = canvas.canvasy(event.y) - pad
        if x < 0 or y < 0:
            return
        col = int(x // (tile_w + gap))
        row = int(y // (tile_h + gap))
        if col >= cols or (x % (tile_w + gap)) > tile_w or (y % (tile_h + gap)) > tile_h:
            return
        idx = row * cols + col
        if 0 <= idx < len(self._filtered_tracks):
            self._selected_song_idx = idx
            self._render_grid_canvas()

    def _render_song_canvas(self) -> None:
        if self._list_view_style == "details":
            self._render_details_canvas()
        elif self._list_view_style == "grid":
            self._render_grid_canvas()

    def _render_details_canvas(self) -> None:
        canvas = self.details_canvas
        canvas.delete("all")
        self._list_photos.clear()
        w = max(320, int(canvas.winfo_width()))
        row_h = 58
        total_h = max(1, len(self._filtered_tracks) * row_h)
        canvas.configure(scrollregion=(0, 0, w, total_h))

        for idx, track in enumerate(self._filtered_tracks):
            y0 = idx * row_h
            selected = idx == self._selected_song_idx
            bg = theme.SELECT if selected else (theme.PANEL if idx % 2 == 0 else theme.ROW_ALT)
            canvas.create_rectangle(0, y0, w, y0 + row_h, fill=bg, outline="")

            photo = self._cover_thumb(track.get("art_key"), 42)
            self._list_photos.append(photo)
            canvas.create_image(14, y0 + row_h // 2, image=photo, anchor="w")

            title = str(track.get("title") or "Unknown")
            artist = str(track.get("artist") or "Unknown Artist")
            album = str(track.get("album") or "")
            sub = artist if (not album or album == "Unknown Album") else f"{artist} \u00b7 {album}"

            canvas.create_text(
                68, y0 + 20, text=title, anchor="w",
                fill=theme.TEXT, font=theme.font(10, "bold"),
            )
            canvas.create_text(
                68, y0 + 40, text=sub, anchor="w",
                fill=theme.MUTED, font=theme.font(9),
            )

            dur_s = formatting.duration(track.get("duration", 0))
            canvas.create_text(
                w - 18, y0 + row_h // 2, text=dur_s, anchor="e",
                fill=theme.MUTED, font=theme.mono(9),
            )

            tid = int(track["id"])
            if tid in self._lyrics_track_ids:
                bx = w - 82
                canvas.create_rectangle(
                    bx - 44, y0 + 18, bx, y0 + 40,
                    fill=theme.ACCENT_SOFT, outline="",
                )
                canvas.create_text(
                    bx - 22, y0 + 29, text="Lyrics", anchor="center",
                    fill=theme.ACCENT_HOVER, font=theme.font(8, "bold"),
                )

    def _render_grid_canvas(self) -> None:
        canvas = self.grid_canvas
        canvas.delete("all")
        self._list_photos.clear()
        w = max(220, int(canvas.winfo_width()))
        tile_w, tile_h, gap, pad = 158, 200, 14, 14
        cols = max(1, (w - pad * 2 + gap) // (tile_w + gap))
        rows = (len(self._filtered_tracks) + cols - 1) // cols
        total_h = max(1, pad * 2 + rows * tile_h + max(0, rows - 1) * gap)
        canvas.configure(scrollregion=(0, 0, w, total_h))

        for idx, track in enumerate(self._filtered_tracks):
            r, c = divmod(idx, cols)
            x0 = pad + c * (tile_w + gap)
            y0 = pad + r * (tile_h + gap)
            selected = idx == self._selected_song_idx
            bg = theme.SELECT if selected else theme.PANEL_ALT
            border = theme.ACCENT if selected else theme.BORDER_SOFT
            canvas.create_rectangle(
                x0, y0, x0 + tile_w, y0 + tile_h,
                fill=bg, outline=border, width=2 if selected else 1,
            )

            photo = self._cover_thumb(track.get("art_key"), 128)
            self._list_photos.append(photo)
            canvas.create_image(x0 + tile_w // 2, y0 + 14, image=photo, anchor="n")

            title = str(track.get("title") or "Unknown")
            artist = str(track.get("artist") or "Unknown Artist")
            if len(title) > 19:
                title = title[:18] + "\u2026"
            if len(artist) > 22:
                artist = artist[:21] + "\u2026"
            canvas.create_text(
                x0 + 12, y0 + 154, text=title, anchor="w",
                fill=theme.TEXT, font=theme.font(9, "bold"),
            )
            canvas.create_text(
                x0 + 12, y0 + 174, text=artist, anchor="w",
                fill=theme.MUTED, font=theme.font(8),
            )

            tid = int(track["id"])
            if tid in self._lyrics_track_ids:
                canvas.create_rectangle(
                    x0 + tile_w - 52, y0 + 16, x0 + tile_w - 14, y0 + 34,
                    fill=theme.ACCENT_SOFT, outline="",
                )
                canvas.create_text(
                    x0 + tile_w - 33, y0 + 25, text="Lyrics", anchor="center",
                    fill=theme.ACCENT_HOVER, font=theme.font(7, "bold"),
                )

    def show_song_list(self) -> None:
        self._view_mode = "list"
        self.editor_frame.grid_forget()
        self.list_frame.grid(row=0, column=0, sticky="nsew")
        self.root.title("Lyric editor")
        self._load_songs()

    def _load_songs(self) -> None:
        tracks = self.db.all_tracks(include_missing=False)
        tracks = self.wav_meta.apply_to_tracks(tracks)
        self._tracks = tracks
        self._lyrics_track_ids = self.db.tracks_with_lyrics()
        self._filter_song_list()

    def _filter_song_list(self) -> None:
        query = self.search_var.get().strip().casefold()
        filtered: list[dict[str, Any]] = []
        for track in self._tracks:
            title = str(track.get("title") or "")
            artist = str(track.get("artist") or "")
            album = str(track.get("album") or "")
            if query and not (
                query in title.casefold()
                or query in artist.casefold()
                or query in album.casefold()
            ):
                continue
            filtered.append(track)

        def sort_val(t: dict[str, Any]):
            if self._sort_key == "title":
                return (str(t.get("title") or "").casefold(),)
            if self._sort_key == "album":
                return (str(t.get("album") or "").casefold(), str(t.get("title") or "").casefold())
            if self._sort_key == "time":
                return (float(t.get("duration") or 0),)
            return (str(t.get("artist") or "").casefold(), str(t.get("album") or "").casefold(), str(t.get("title") or "").casefold())

        filtered.sort(key=sort_val, reverse=not self._sort_asc)
        self._filtered_tracks = filtered
        self._selected_song_idx = 0 if filtered else None
        self._render_active_song_list()

    def _render_active_song_list(self) -> None:
        if self._list_view_style == "details_plus":
            for iid in self.song_tree.get_children():
                self.song_tree.delete(iid)
            self._list_photos.clear()
            for idx, track in enumerate(self._filtered_tracks):
                title = str(track.get("title") or "")
                artist = str(track.get("artist") or "")
                album = str(track.get("album") or "")
                tid = int(track["id"])
                has_lyrics = "Saved" if tid in self._lyrics_track_ids else "\u2014"
                tag = "odd" if idx % 2 == 0 else "even"
                photo = self._cover_thumb(track.get("art_key"), 32)
                self._list_photos.append(photo)
                self.song_tree.insert(
                    "", "end", iid=str(idx), text="", image=photo, tags=(tag,),
                    values=(
                        title or "Unknown",
                        artist or "Unknown Artist",
                        "" if album == "Unknown Album" else album,
                        formatting.duration(track.get("duration", 0)),
                        has_lyrics,
                    ),
                )
            if self._selected_song_idx is not None and self.song_tree.exists(str(self._selected_song_idx)):
                self.song_tree.selection_set(str(self._selected_song_idx))
        elif self._list_view_style == "grid":
            self._render_grid_canvas()
        else:
            self._render_details_canvas()

    def _edit_selected_song(self) -> None:
        idx = self._selected_song_idx
        if idx is None and self._list_view_style == "details_plus":
            sel = self.song_tree.selection()
            if sel:
                try:
                    idx = int(sel[0])
                except ValueError:
                    idx = None
        if idx is None or idx < 0 or idx >= len(self._filtered_tracks):
            self.toast_widget.show("Select a song first.")
            return
        self.open_track_editor(self._filtered_tracks[idx])

    # ------------------------------------------------------------------ editor view
    def _build_editor_view(self) -> None:
        frame = ttk.Frame(self.stage, style="TFrame", padding=(18, 12, 18, 14))
        self.editor_frame = frame
        frame.grid_rowconfigure(2, weight=1)
        frame.grid_columnconfigure(0, weight=1)

        # Top header: Song Title - Artist + action buttons
        top = ttk.Frame(frame, style="TFrame")
        top.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        top.grid_columnconfigure(0, weight=1)

        self.editor_title = ttk.Label(
            top, text="", style="Heading.TLabel",
        )
        self.editor_title.grid(row=0, column=0, sticky="w")

        top_btns = ttk.Frame(top, style="TFrame")
        top_btns.grid(row=0, column=1, sticky="e")
        self._undo_btn = RoundButton(
            top_btns, text="Undo", command=self._undo,
            kind="normal", surface=theme.BG, radius=8, pad_x=10, pad_y=4,
        )
        self._undo_btn.pack(side="left", padx=(0, 6))
        self._undo_btn.state("disabled")
        self._redo_btn = RoundButton(
            top_btns, text="Redo", command=self._redo,
            kind="normal", surface=theme.BG, radius=8, pad_x=10, pad_y=4,
        )
        self._redo_btn.pack(side="left", padx=(0, 6))
        self._redo_btn.state("disabled")
        self._sync_undo_buttons()
        RoundButton(
            top_btns, text="Add line", icon=self._icon("plus", 14),
            command=self.add_lyric_line, kind="normal", surface=theme.BG, radius=8,
        ).pack(side="left", padx=(0, 6))
        RoundButton(
            top_btns, text="Preview", icon=self._icon("lyrics", 14),
            command=self.open_preview, kind="normal", surface=theme.BG, radius=8,
        ).pack(side="left", padx=(0, 6))
        RoundButton(
            top_btns, text="Save",
            command=self.save_lyrics, kind="accent", surface=theme.BG, radius=8,
        ).pack(side="left", padx=(0, 6))
        RoundButton(
            top_btns, text="Songs",
            command=self._back_to_list, kind="normal", surface=theme.BG, radius=8,
        ).pack(side="left")

        # Tag helper buttons: insert a tag at the cursor of the focused row
        tag_bar = ttk.Frame(frame, style="TFrame")
        tag_bar.grid(row=1, column=0, sticky="ew", pady=(0, 8))
        ttk.Label(tag_bar, text="Tags:", style="Muted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        for label, open_tag, close_tag, tip in self._TAG_INSERTS:
            btn = RoundButton(
                tag_bar, text=label,
                command=lambda o=open_tag, c=close_tag: self._insert_tag(o, c),
                kind="normal", surface=theme.BG, radius=6,
                pad_x=6, pad_y=3, font=theme.font(8),
            )
            btn.pack(side="left", padx=(0, 4))
            self._bind_tag_tip(btn, tip)
        font_btn = RoundButton(
            tag_bar, text="Font",
            command=self._show_font_tag_menu,
            kind="normal", surface=theme.BG, radius=6,
            pad_x=6, pad_y=3, font=theme.font(8),
        )
        font_btn.pack(side="left", padx=(0, 4))
        self._bind_tag_tip(font_btn, self._FONT_TAG_TIP)

        # Main lyric rows area with both vertical and horizontal scrollbars
        rows_card = ttk.Frame(frame, style="Outlined.TFrame", padding=6)
        rows_card.grid(row=2, column=0, sticky="nsew", pady=(0, 12))
        rows_card.grid_rowconfigure(0, weight=1)
        rows_card.grid_columnconfigure(0, weight=1)

        self.rows_canvas = tk.Canvas(
            rows_card, bg=theme.PANEL, bd=0, highlightthickness=0,
        )
        self.rows_canvas.grid(row=0, column=0, sticky="nsew")
        vbar = ttk.Scrollbar(rows_card, orient="vertical", command=self.rows_canvas.yview)
        vbar.grid(row=0, column=1, sticky="ns")
        hbar = ttk.Scrollbar(rows_card, orient="horizontal", command=self.rows_canvas.xview)
        hbar.grid(row=1, column=0, sticky="ew")
        self.rows_canvas.configure(yscrollcommand=vbar.set, xscrollcommand=hbar.set)

        self.rows_inner = tk.Frame(self.rows_canvas, bg=theme.PANEL, bd=0)
        self._rows_window_id = self.rows_canvas.create_window(
            (0, 0), window=self.rows_inner, anchor="nw"
        )
        self.rows_inner.bind("<Configure>", self._sync_rows_scrollregion)
        self.rows_canvas.bind("<Configure>", self._on_rows_canvas_configure)
        self.rows_canvas.bind("<MouseWheel>", self._on_rows_wheel)
        self.rows_inner.bind("<MouseWheel>", self._on_rows_wheel)

        # Bottom transport & timeline card (matches c2.png)
        transport = ttk.Frame(frame, style="Outlined.TFrame", padding=(16, 12))
        transport.grid(row=3, column=0, sticky="ew")
        transport.grid_columnconfigure(0, weight=1, uniform="ed_tr")
        transport.grid_columnconfigure(1, weight=1, uniform="ed_tr")
        transport.grid_columnconfigure(2, weight=1, uniform="ed_tr")

        # Left: Speed slider
        speed_box = ttk.Frame(transport, style="Card.TFrame")
        speed_box.grid(row=0, column=0, sticky="ew", padx=(0, 14))
        speed_box.grid_columnconfigure(0, weight=1)
        speed_hdr = ttk.Frame(speed_box, style="Card.TFrame")
        speed_hdr.grid(row=0, column=0, sticky="ew")
        speed_hdr.grid_columnconfigure(0, weight=1)
        ttk.Label(speed_hdr, text="Speed", style="CardMuted.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.speed_label = ttk.Label(
            speed_hdr, text="100%", style="CardMuted.TLabel",
            font=theme.mono(9), anchor="e",
        )
        self.speed_label.grid(row=0, column=1, sticky="e")
        self.speed_var = tk.DoubleVar(value=100.0)
        self.speed_scale = ttk.Scale(
            speed_box, from_=30.0, to=200.0, orient="horizontal",
            variable=self.speed_var, command=self._speed_changed,
        )
        self.speed_scale.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        self.speed_scale.bind("<Button-3>", self._reset_speed)

        # Center: -1ms, -1s, Play, Rewind (return to previous play position), +1s, +1ms
        center_box = ttk.Frame(transport, style="Card.TFrame")
        center_box.grid(row=0, column=1)
        btn_row = ttk.Frame(center_box, style="Card.TFrame")
        btn_row.pack()
        RoundButton(
            btn_row, text="-1ms", command=lambda: self._nudge_ms(-1),
            kind="normal", surface=theme.PANEL, radius=6, pad_x=7, pad_y=4,
            repeat_delay=300, repeat_interval=35,
        ).pack(side="left", padx=2)
        RoundButton(
            btn_row, text="-1s", command=lambda: self._nudge_ms(-1000),
            kind="normal", surface=theme.PANEL, radius=6, pad_x=8, pad_y=4,
        ).pack(side="left", padx=2)
        self.rewind_btn = RoundButton(
            btn_row, icon=self._icon("rewind", 18),
            command=self._return_to_previous_play_pos,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.rewind_btn.pack(side="left", padx=(6, 2))
        self.play_btn = RoundButton(
            btn_row, icon=self._icon("play", 24),
            command=self._toggle_play,
            kind="icon", surface=theme.PANEL, radius=10,
        )
        self.play_btn.pack(side="left", padx=3)
        RoundButton(
            btn_row, text="+1s", command=lambda: self._nudge_ms(1000),
            kind="normal", surface=theme.PANEL, radius=6, pad_x=8, pad_y=4,
        ).pack(side="left", padx=2)
        RoundButton(
            btn_row, text="+1ms", command=lambda: self._nudge_ms(1),
            kind="normal", surface=theme.PANEL, radius=6, pad_x=7, pad_y=4,
            repeat_delay=300, repeat_interval=35,
        ).pack(side="left", padx=2)

        # Right: Volume slider
        vol_box = ttk.Frame(transport, style="Card.TFrame")
        vol_box.grid(row=0, column=2, sticky="ew", padx=(14, 0))
        vol_box.grid_columnconfigure(0, weight=1)
        vol_hdr = ttk.Frame(vol_box, style="Card.TFrame")
        vol_hdr.grid(row=0, column=0, sticky="ew")
        vol_hdr.grid_columnconfigure(0, weight=1)
        self.mute_btn = RoundButton(
            vol_hdr, icon=self._icon("volume", 15), command=self._toggle_mute,
            kind="icon", surface=theme.PANEL, radius=6, pad_x=2, pad_y=0,
        )
        self.mute_btn.grid(row=0, column=0, sticky="w")
        self.vol_label = ttk.Label(
            vol_hdr, text="80%", style="CardMuted.TLabel",
            font=theme.mono(9), anchor="e",
        )
        self.vol_label.grid(row=0, column=1, sticky="e")
        initial_vol = self.audio.volume if self.audio is not None else 80
        self.vol_var = tk.DoubleVar(value=float(initial_vol))
        self.vol_scale = ttk.Scale(
            vol_box, from_=0.0, to=100.0, orient="horizontal",
            variable=self.vol_var, command=self._volume_changed,
        )
        self.vol_scale.grid(row=1, column=0, sticky="ew", pady=(2, 0))
        self.vol_scale.bind("<Button-3>", self._reset_volume)
        PercentEditor(
            self.vol_label, lambda: self.vol_var.get(),
            self._set_volume_value, font=theme.mono(9), host=vol_box,
        )
        self._update_volume_ui(initial_vol)

        # Timeline bar + millisecond time readout
        timeline_row = ttk.Frame(transport, style="Card.TFrame")
        timeline_row.grid(row=1, column=0, columnspan=3, sticky="ew", pady=(10, 0))
        timeline_row.grid_columnconfigure(0, weight=1)

        self.timeline_canvas = tk.Canvas(
            timeline_row, height=26, bg=theme.PANEL, bd=0, highlightthickness=0,
            cursor="hand2",
        )
        self.timeline_canvas.grid(row=0, column=0, sticky="ew", padx=(0, 12))
        self.timeline_canvas.bind("<Configure>", lambda _e: self._draw_timeline())
        self.timeline_canvas.bind("<Button-1>", self._timeline_press)
        self.timeline_canvas.bind("<B1-Motion>", self._timeline_motion)
        self.timeline_canvas.bind("<ButtonRelease-1>", self._timeline_release)

        self.time_readout = ttk.Label(
            timeline_row, text="0:00.000 / 0:00", style="Card.TLabel",
            font=theme.mono(10, "bold"), width=18, anchor="e",
        )
        self.time_readout.grid(row=0, column=1, sticky="e")

    def open_track_editor(self, track: dict[str, Any]) -> None:
        self._current_track = dict(track)
        title = str(track.get("title") or "Unknown")
        artist = str(track.get("artist") or "Unknown Artist")
        self.root.title(f"{title} \u00b7 {artist} - Lyric editor")
        self.editor_title.configure(text=f"{title} - {artist}")
        self._last_play_pos_ms = 0
        self._position_ms = 0
        self._duration_ms = max(0, int(round(float(track.get("duration") or 0) * 1000)))

        if self.audio is not None:
            self.audio.load(str(track.get("path") or ""), float(track.get("duration") or 0))
            self.play_btn.set_icon(self._icon("play", 24))
        elif self.audio_error:
            self.toast_widget.show(self.audio_error, 4500)

        lines = lyrics.load_track_lyrics(self.db, track)
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._edit_snapshot = None
        self._rebuild_rows(lines)
        self._dirty = False
        self._sync_undo_buttons()

        self._view_mode = "editor"
        self.list_frame.grid_forget()
        self.editor_frame.grid(row=0, column=0, sticky="nsew")
        self._draw_timeline()
        self._update_time_readout()
        self._sync_preview()

    def _back_to_list(self) -> None:
        if self._view_mode == "list":
            return
        if self._dirty:
            if not ask_confirm(
                self.root, "Unsaved lyrics",
                "You have unsaved lyric changes. Discard them and return to the song list?",
                confirm_text="Discard",
            ):
                return
        if self.audio is not None:
            self.audio.stop()
        self._dirty = False
        self.show_song_list()

    # ------------------------------------------------------------------ rows management
    def _collect_lines(self) -> list[lyrics.LyricLine]:
        result: list[lyrics.LyricLine] = []
        for row in self._rows:
            try:
                ms = lyrics.parse_timestamp_ms(row.time_var.get())
            except ValueError:
                ms = 0
            result.append(lyrics.LyricLine(ms, row.text_var.get()))
        return lyrics.sort_lines(result)

    def _rebuild_rows(self, lines: list[lyrics.LyricLine]) -> None:
        for row in self._rows:
            _destroy_tree(row.frame)
        self._rows.clear()
        self._active_row_idx = None
        for idx, line in enumerate(lyrics.sort_lines(lines)):
            row = _LyricRow(self.rows_inner, self, line, idx)
            row.frame.grid(row=idx, column=0, sticky="ew", padx=4, pady=3)
            self._rows.append(row)
        self.rows_inner.grid_columnconfigure(0, weight=1)
        self._sync_rows_scrollregion()
        self._draw_timeline()

    # ------------------------------------------------------------------ undo / redo
    _UNDO_LIMIT = 100

    def _push_undo(self) -> None:
        """Snapshot the current lyric state before a structural change."""
        self._flush_edit_session()
        snap = self._collect_lines()
        if self._undo_stack and self._undo_stack[-1] == snap:
            return
        self._undo_stack.append(snap)
        if len(self._undo_stack) > self._UNDO_LIMIT:
            del self._undo_stack[: len(self._undo_stack) - self._UNDO_LIMIT]
        self._redo_stack.clear()
        self._sync_undo_buttons()

    def _begin_edit_session(self) -> None:
        """Start tracking edits made inside a row entry widget."""
        if self._view_mode != "editor":
            return
        self._flush_edit_session()
        self._edit_snapshot = self._collect_lines()

    def _end_edit_session(self) -> None:
        self._flush_edit_session()

    def _flush_edit_session(self) -> None:
        """Commit a pending entry-edit session to the undo stack if the
        lyric data actually changed while the entry had focus."""
        snap = self._edit_snapshot
        self._edit_snapshot = None
        if snap is None or self._view_mode != "editor":
            return
        if self._collect_lines() == snap:
            return
        if self._undo_stack and self._undo_stack[-1] == snap:
            self._redo_stack.clear()
            self._sync_undo_buttons()
            return
        self._undo_stack.append(snap)
        if len(self._undo_stack) > self._UNDO_LIMIT:
            del self._undo_stack[: len(self._undo_stack) - self._UNDO_LIMIT]
        self._redo_stack.clear()
        self._sync_undo_buttons()

    def _restore_lines(self, lines: list[lyrics.LyricLine]) -> None:
        self._dirty = True
        self._rebuild_rows(lines)
        self._update_active_row()
        self._sync_preview()

    def _undo(self) -> None:
        self._flush_edit_session()
        if not self._undo_stack:
            self.toast_widget.show("Nothing to undo.")
            return
        prev = self._undo_stack.pop()
        self._redo_stack.append(self._collect_lines())
        self._restore_lines(prev)
        self._sync_undo_buttons()

    def _redo(self) -> None:
        self._flush_edit_session()
        if not self._redo_stack:
            self.toast_widget.show("Nothing to redo.")
            return
        nxt = self._redo_stack.pop()
        self._undo_stack.append(self._collect_lines())
        self._restore_lines(nxt)
        self._sync_undo_buttons()

    def _sync_undo_buttons(self) -> None:
        if self._undo_btn is not None:
            self._undo_btn.state("!disabled" if self._undo_stack else "disabled")
        if self._redo_btn is not None:
            self._redo_btn.state("!disabled" if self._redo_stack else "disabled")

    def add_lyric_line(self) -> None:
        if self._view_mode != "editor":
            return
        self._push_undo()
        lines = self._collect_lines()
        new_ms = self._position_ms
        lines.append(lyrics.LyricLine(new_ms, ""))
        self._dirty = True
        self._rebuild_rows(lines)
        if self._rows:
            # The new line sorts by timestamp, so it is not necessarily last;
            # among equal times the stable sort keeps it last, so pick the
            # final empty row stamped at the playhead position.
            target = self._rows[-1]
            for row in self._rows:
                try:
                    if (lyrics.parse_timestamp_ms(row.time_var.get()) == new_ms
                            and not row.text_var.get()):
                        target = row
                except ValueError:
                    pass
            target.text_entry.focus_set()
        self._sync_preview()

    def _on_row_edited(self, row: _LyricRow, *, resort: bool = False) -> None:
        try:
            ms = lyrics.parse_timestamp_ms(row.time_var.get())
        except ValueError:
            self.toast_widget.show("Invalid timestamp. Use format like 0:01.200 or 0.01.200.")
            return
        formatted = lyrics.format_timestamp_ms(ms, dot_minutes=True)
        if row.time_var.get() != formatted:
            row.time_var.set(formatted)
            self._dirty = True

        if resort:
            current_times = []
            for item in self._rows:
                try:
                    current_times.append(lyrics.parse_timestamp_ms(item.time_var.get()))
                except ValueError:
                    current_times.append(0)
            if current_times != sorted(current_times):
                self._dirty = True
                self._rebuild_rows(self._collect_lines())
                self._sync_preview()
                return

        self._draw_timeline()
        self._update_active_row()
        self._sync_preview()

    def _on_text_changed(self) -> None:
        self._dirty = True
        self._sync_preview()

    def _stamp_row_time(self, row: _LyricRow) -> None:
        self._push_undo()
        row.time_var.set(lyrics.format_timestamp_ms(self._position_ms, dot_minutes=True))
        self._dirty = True
        self._rebuild_rows(self._collect_lines())
        self._sync_preview()

    def _jump_to_row(self, row: _LyricRow) -> None:
        try:
            ms = lyrics.parse_timestamp_ms(row.time_var.get())
        except ValueError:
            return
        self.seek_to_ms(ms)

    def _delete_row(self, row: _LyricRow) -> None:
        self._push_undo()
        self._rows.remove(row)
        _destroy_tree(row.frame)
        self._dirty = True
        self._rebuild_rows(self._collect_lines())
        self._sync_preview()

    def _clear_all_lyrics(self) -> None:
        if self._view_mode != "editor" or not self._rows:
            return
        if not ask_confirm(
            self.root, "Clear lyrics",
            "Remove all lyric lines for this song?",
            confirm_text="Clear",
        ):
            return
        self._push_undo()
        self._dirty = True
        self._rebuild_rows([])
        self._sync_preview()

    def _sync_rows_scrollregion(self, _event=None) -> None:
        try:
            self.rows_canvas.configure(scrollregion=self.rows_canvas.bbox("all"))
        except tk.TclError:
            pass

    def _on_rows_canvas_configure(self, event: tk.Event) -> None:
        try:
            req_w = self.rows_inner.winfo_reqwidth()
            self.rows_canvas.itemconfigure(
                self._rows_window_id, width=max(int(event.width), req_w)
            )
        except tk.TclError:
            pass

    def _on_rows_wheel(self, event: tk.Event) -> str:
        try:
            if event.state & 0x1:  # Shift: scroll horizontally
                delta = -1 if event.delta > 0 else 1
                self.rows_canvas.xview_scroll(delta * 3, "units")
            else:
                delta = -1 if event.delta > 0 else 1
                self.rows_canvas.yview_scroll(delta * 3, "units")
        except tk.TclError:
            pass
        return "break"

    # ------------------------------------------------------------------ persistence & export
    def save_lyrics(self) -> None:
        if self._view_mode != "editor" or self._current_track is None:
            return
        lines = self._collect_lines()
        try:
            lyrics.save_track_lyrics(self.db, self._current_track, lines)
        except Exception as exc:
            log.exception("Failed to save lyrics")
            self.toast_widget.show(f"Could not save lyrics: {exc}", 4000)
            return
        self._dirty = False
        self._rebuild_rows(lines)
        self._sync_preview()
        self.toast_widget.show("Lyrics saved.")

    def _export_subtitles(self, kind: str) -> None:
        if self._view_mode != "editor" or self._current_track is None:
            self.toast_widget.show("Open a song in the editor first.")
            return
        lines = self._collect_lines()
        if not lines:
            self.toast_widget.show("There are no lyrics to export.")
            return
        title = str(self._current_track.get("title") or "Lyrics")
        safe_title = "".join(
            ch if ch not in '\\/:*?"<>|' else "-" for ch in title
        ).strip() or "Lyrics"
        ext = f".{kind}"
        path = filedialog.asksaveasfilename(
            parent=self.root,
            title=f"Export subtitles ({ext})",
            defaultextension=ext,
            initialfile=f"{safe_title}{ext}",
            filetypes=[(f"{kind.upper()} subtitles", f"*{ext}"), ("All files", "*.*")],
        )
        if not path:
            return
        if kind == "srt":
            content = lyrics.export_srt(lines, self._duration_ms)
        elif kind == "vtt":
            content = lyrics.export_vtt(lines, self._duration_ms)
        else:
            content = lyrics.export_lrc(
                lines,
                title=title,
                artist=str(self._current_track.get("artist") or ""),
                album=str(self._current_track.get("album") or ""),
            )
        try:
            Path(path).write_text(content, encoding="utf-8")
        except Exception as exc:
            self.toast_widget.show(f"Could not export subtitles: {exc}", 4000)
            return
        self.toast_widget.show(f"Exported {Path(path).name}.")

    def _import_subtitles(self) -> None:
        if self._view_mode != "editor":
            self.toast_widget.show("Open a song in the editor first.")
            return
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Import subtitles",
            filetypes=[
                ("Subtitle files", "*.lrc *.srt *.vtt"),
                ("LRC files", "*.lrc"),
                ("SubRip files", "*.srt"),
                ("WebVTT files", "*.vtt"),
            ],
        )
        if not path:
            return
        try:
            content = Path(path).read_text(encoding="utf-8-sig")
            imported = lyrics.import_subtitles(content, Path(path).suffix)
        except Exception as exc:
            self.toast_widget.show(f"Could not import subtitles: {exc}", 4000)
            return
        self._push_undo()
        self._dirty = True
        self._rebuild_rows(imported)
        self._sync_preview()
        self.toast_widget.show(f"Imported {len(imported)} lyric lines.")

    # ------------------------------------------------------------------ transport & timeline
    def _toggle_play(self) -> None:
        if self.audio is None:
            self.toast_widget.show(self.audio_error or "Playback is unavailable.")
            return
        if not self.audio.playing:
            self._last_play_pos_ms = self._position_ms
        playing = self.audio.toggle()
        self.play_btn.set_icon(self._icon("pause" if playing else "play", 24))

    def _return_to_previous_play_pos(self) -> None:
        self.seek_to_ms(self._last_play_pos_ms)

    def _nudge_ms(self, delta_ms: int) -> None:
        self.seek_to_ms(self._position_ms + delta_ms)

    def seek_to_ms(self, target_ms: int) -> None:
        if self.audio is not None:
            self._position_ms = self.audio.seek_ms(target_ms)
        else:
            self._position_ms = max(0, int(target_ms))
        self._draw_timeline()
        self._update_time_readout()
        self._update_active_row()
        self._sync_preview()

    def _speed_changed(self, raw_value: str) -> None:
        if self._updating_speed:
            return
        try:
            val = max(30.0, min(200.0, float(raw_value)))
        except (TypeError, ValueError):
            return
        self.speed_label.configure(text=f"{val:.0f}%")
        if self.audio is not None:
            self.audio.set_speed(val)

    def _reset_speed(self, _event=None) -> str:
        self._updating_speed = True
        try:
            self.speed_var.set(100.0)
            self.speed_label.configure(text="100%")
        finally:
            self._updating_speed = False
        if self.audio is not None:
            self.audio.set_speed(100.0)
        return "break"

    def _volume_changed(self, raw_value: str) -> None:
        if self._updating_volume:
            return
        try:
            val = max(0, min(100, int(round(float(raw_value)))))
        except (TypeError, ValueError):
            return
        self._set_volume_value(val)

    def _set_volume_value(self, volume: int) -> None:
        val = max(0, min(100, int(volume)))
        if self.audio is not None:
            val = self.audio.set_volume(val)
        self._updating_volume = True
        try:
            self.vol_var.set(float(val))
        finally:
            self._updating_volume = False
        self._update_volume_ui(val)

    def _toggle_mute(self) -> None:
        if self.audio is None:
            return
        val = self.audio.toggle_mute()
        self._updating_volume = True
        try:
            self.vol_var.set(float(val))
        finally:
            self._updating_volume = False
        self._update_volume_ui(val)

    def _reset_volume(self, _event=None) -> str:
        self._set_volume_value(100)
        return "break"

    def _update_volume_ui(self, volume: int) -> None:
        if volume <= 0:
            name = "volume_mute"
        elif volume < 45:
            name = "volume_low"
        else:
            name = "volume"
        self.mute_btn.set_icon(self._icon(name, 15))
        self.vol_label.configure(text=f"{volume}%")

    def _draw_timeline(self) -> None:
        canvas = self.timeline_canvas
        try:
            w = max(10, int(canvas.winfo_width()))
            h = max(10, int(canvas.winfo_height()))
        except tk.TclError:
            return
        canvas.delete("all")
        pad = 8
        track_w = max(1, w - pad * 2)
        cy = h // 2
        # Track background
        canvas.create_line(pad, cy, pad + track_w, cy, fill=theme.BORDER, width=4, capstyle="round")

        dur = max(1, self._duration_ms)
        frac = max(0.0, min(1.0, self._position_ms / dur)) if self._duration_ms > 0 else 0.0
        fill_x = pad + track_w * frac
        if fill_x > pad:
            canvas.create_line(pad, cy, fill_x, cy, fill=theme.ACCENT, width=4, capstyle="round")

        # Lyric timestamp markers
        for row in self._rows:
            try:
                ms = lyrics.parse_timestamp_ms(row.time_var.get())
            except ValueError:
                continue
            if self._duration_ms > 0:
                mx = pad + track_w * max(0.0, min(1.0, ms / dur))
                canvas.create_line(mx, cy - 8, mx, cy + 8, fill=theme.MUTED, width=2)

        # Playhead knob
        canvas.create_oval(
            fill_x - 6, cy - 6, fill_x + 6, cy + 6,
            fill=theme.TEXT, outline=theme.ACCENT, width=2,
        )

    def _timeline_x_to_ms(self, x: int) -> int:
        w = max(10, int(self.timeline_canvas.winfo_width()))
        pad = 8
        track_w = max(1, w - pad * 2)
        frac = max(0.0, min(1.0, (x - pad) / track_w))
        return int(round(frac * self._duration_ms))

    def _timeline_press(self, event: tk.Event) -> None:
        self._timeline_dragging = True
        self._position_ms = self._timeline_x_to_ms(event.x)
        self._draw_timeline()
        self._update_time_readout()

    def _timeline_motion(self, event: tk.Event) -> None:
        if not self._timeline_dragging:
            return
        self._position_ms = self._timeline_x_to_ms(event.x)
        self._draw_timeline()
        self._update_time_readout()

    def _timeline_release(self, event: tk.Event) -> None:
        if not self._timeline_dragging:
            return
        self._timeline_dragging = False
        self.seek_to_ms(self._timeline_x_to_ms(event.x))

    def _update_time_readout(self) -> None:
        pos_s = lyrics.format_timestamp_ms(self._position_ms)
        dur_s = formatting.duration(self._duration_ms / 1000.0)
        self.time_readout.configure(text=f"{pos_s} / {dur_s}")

    def _update_active_row(self) -> None:
        playing = bool(self.audio and self.audio.playing)
        if not playing:
            active = None
        else:
            lines = self._collect_lines()
            active = lyrics.active_lyric_index(lines, self._position_ms)
        if active == self._active_row_idx:
            return
        self._active_row_idx = active
        for idx, row in enumerate(self._rows):
            row.set_active(idx == active)

    # ------------------------------------------------------------------ preview & tags
    def set_preview_pinned(self, pinned: bool) -> None:
        self._preview_pinned = bool(pinned)
        self.db.set_setting(
            "lyric_editor_preview_pinned", "1" if pinned else "0"
        )

    def set_preview_no_interact(self, no_interact: bool) -> None:
        self._preview_no_interact = bool(no_interact)
        self.db.set_setting(
            "lyric_editor_preview_no_interact",
            "1" if no_interact else "0",
        )

    def open_preview(self) -> None:
        if self._view_mode != "editor" or self._current_track is None:
            self.toast_widget.show("Open a song in the editor first.")
            return
        if self._preview_win is not None and self._preview_win.winfo_exists():
            self._preview_win.deiconify()
            self._preview_win.lift()
            self._preview_win.focus_force()
            return
        self._preview_win = LyricsPreviewWindow(self)
        self._sync_preview()

    def _preview_closed(self) -> None:
        self._preview_win = None

    def _sync_preview(self) -> None:
        if self._preview_win is None or not self._preview_win.winfo_exists():
            return
        title = ""
        if self._current_track is not None:
            title = f"{self._current_track.get('title') or ''} - {self._current_track.get('artist') or ''}"
        self._preview_win.update_state(title, self._collect_lines(), self._position_ms)

    def _row_menu(self, event: tk.Event, row: _LyricRow) -> None:
        """Right-click menu on a lyric row: copy or paste its text."""
        if self._view_mode != "editor":
            return
        entry = row.text_entry
        try:
            entry.focus_set()
            entry.icursor(f"@{event.x},{event.y}")
        except tk.TclError:
            pass
        menu = tk.Menu(self.root, tearoff=0)

        def do_copy() -> None:
            try:
                if entry.selection_present():
                    text = entry.get("sel.first", "sel.last")
                else:
                    text = entry.get()
                if text:
                    self.root.clipboard_clear()
                    self.root.clipboard_append(text)
            except tk.TclError:
                pass

        def do_paste() -> None:
            try:
                text = self.root.clipboard_get()
            except tk.TclError:
                return
            if not text:
                return
            self._push_undo()
            try:
                if entry.selection_present():
                    entry.delete("sel.first", "sel.last")
                entry.insert("insert", text)
            except tk.TclError:
                pass

        menu.add_command(label="Copy", command=do_copy)
        menu.add_command(label="Paste", command=do_paste)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        except tk.TclError:
            pass
        finally:
            # tk_popup can leave the menu posted (invisible) if its grab was
            # interrupted - that silently swallows every later click.
            try:
                menu.unpost()
            except tk.TclError:
                pass
            try:
                menu.destroy()
            except tk.TclError:
                pass

    def _bind_tag_tip(self, widget: tk.Misc, text: str) -> None:
        widget.bind(
            "<Enter>",
            lambda _e, w=widget, t=text: self._arm_tag_tip(w, t),
        )
        widget.bind("<Leave>", lambda _e: self._hide_tag_tip())

    def _arm_tag_tip(self, widget: tk.Misc, text: str) -> None:
        self._hide_tag_tip()
        self._tag_tip_after = widget.after(
            500, lambda: self._show_tag_tip(widget, text)
        )

    def _show_tag_tip(self, widget: tk.Misc, text: str) -> None:
        self._tag_tip_after = None
        if self._tag_tip_win is not None or not widget.winfo_exists():
            return
        win = tk.Toplevel(self.root)
        win.wm_overrideredirect(True)
        win.attributes("-topmost", True)
        # The tooltip floats above the tag bar, near the window's close
        # button - never let it swallow a click: dismiss on any press.
        win.bind("<ButtonPress>", lambda _e: self._hide_tag_tip())
        tk.Label(
            win, text=text, bg=theme.SURFACE_3, fg=theme.TEXT,
            padx=8, pady=4, font=theme.font(9), justify="left",
        ).pack()
        win.update_idletasks()
        x = widget.winfo_rootx() + widget.winfo_width() // 2 - win.winfo_width() // 2
        y = widget.winfo_rooty() - win.winfo_height() - 4
        if y < 0:
            y = widget.winfo_rooty() + widget.winfo_height() + 4
        win.geometry(f"+{max(0, x)}+{max(0, y)}")
        self._tag_tip_win = win
        if not getattr(self, "_tag_tip_global_binds", False):
            self._tag_tip_global_binds = True
            # Clicks anywhere in the editor (the event propagates up to the
            # root) or the window being unmapped/iconified dismiss the tip.
            self.root.bind("<ButtonPress>",
                           lambda _e: self._hide_tag_tip(), add="+")
            self.root.bind("<Unmap>",
                           lambda _e: self._hide_tag_tip(), add="+")

    def _hide_tag_tip(self) -> None:
        if self._tag_tip_after is not None:
            try:
                self.root.after_cancel(self._tag_tip_after)
            except tk.TclError:
                pass
            self._tag_tip_after = None
        if self._tag_tip_win is not None:
            try:
                self._tag_tip_win.destroy()
            except tk.TclError:
                pass
            self._tag_tip_win = None

    def _show_font_tag_menu(self) -> None:
        """Offer installed/imported font families for a [FF=...] tag."""
        families = theme.font_family_choices()
        if not families:
            self.toast_widget.show("No extra fonts available.")
            return
        menu = tk.Menu(self.root, tearoff=0)
        for family in families:
            menu.add_command(
                label=family,
                command=lambda f=family: self._insert_tag(f"[FF={f}]", "[/FF]"),
            )
        try:
            menu.tk_popup(self.root.winfo_pointerx(),
                          self.root.winfo_pointery())
        except tk.TclError:
            pass
        finally:
            try:
                menu.unpost()
            except tk.TclError:
                pass
            try:
                menu.destroy()
            except tk.TclError:
                pass

    def _set_tag_row(self, row: _LyricRow) -> None:
        self._tag_row = row

    def _insert_tag(self, open_tag: str, close_tag: str = "") -> None:
        """Insert a lyric tag at the cursor (or around the selection) of the
        lyric row that most recently had keyboard focus."""
        row = self._tag_row
        if row is not None:
            try:
                if not row.frame.winfo_exists():
                    row = None
            except tk.TclError:
                row = None
        if row is None and self._rows:
            row = self._rows[0]
        if row is None or self._view_mode != "editor":
            self.toast_widget.show("Click a lyric line first.")
            return
        entry = row.text_entry
        text = entry.get()
        try:
            if entry.selection_present():
                sel_first = int(entry.index("sel.first"))
                sel_last = int(entry.index("sel.last"))
            else:
                sel_first = sel_last = int(entry.index("insert"))
        except (tk.TclError, ValueError):
            sel_first = sel_last = len(text)
        sel_first = max(0, min(sel_first, len(text)))
        sel_last = max(sel_first, min(sel_last, len(text)))
        if close_tag and sel_first != sel_last:
            new_text = (
                text[:sel_first] + open_tag + text[sel_first:sel_last]
                + close_tag + text[sel_last:]
            )
            cursor = (sel_first + len(open_tag)
                      + (sel_last - sel_first) + len(close_tag))
        elif close_tag:
            new_text = text[:sel_first] + open_tag + close_tag + text[sel_first:]
            cursor = sel_first + len(open_tag)
        else:
            new_text = text[:sel_first] + open_tag + text[sel_first:]
            cursor = sel_first + len(open_tag)
        self._push_undo()
        row.text_var.set(new_text)
        try:
            entry.icursor(cursor)
            entry.select_clear()
            entry.focus_set()
        except tk.TclError:
            pass

    def _show_tag_help(self) -> None:
        lines = [f"{tag}  \u2014  {desc}" for tag, desc in lyrics.TAG_HELP]
        messagebox.showinfo(
            "Lyric tags",
            "Use these tags inside any lyric line:\n\n" + "\n\n".join(lines),
            parent=self.root,
        )

    # ------------------------------------------------------------------ loop & shutdown
    def _tick(self) -> None:
        self._theme_poll_counter += 1
        if self._theme_poll_counter >= 16:
            self._theme_poll_counter = 0
            self._sync_theme_from_db()
        if self._view_mode == "editor" and self.audio is not None:
            if not self._timeline_dragging:
                pos, length = self.audio.get_position_ms()
                if length > 0:
                    self._duration_ms = length
                self._position_ms = pos
                self._draw_timeline()
                self._update_time_readout()
                self._update_active_row()
                self._sync_preview()
            self.play_btn.set_icon(
                self._icon("pause" if self.audio.playing else "play", 24)
            )
        self._tick_after = self.root.after(60, self._tick)

    def _on_close(self) -> None:
        self._hide_tag_tip()
        # Dismiss any open menu-bar dropdown before showing the
        # confirmation dialog.
        try:
            if getattr(self, "menu_bar", None) is not None:
                self.menu_bar.close_popup()
        except tk.TclError:
            pass
        if self._dirty and self._view_mode == "editor":
            if not ask_confirm(
                self.root, "Unsaved lyrics",
                "You have unsaved lyric changes. Exit without saving?",
                confirm_text="Exit",
            ):
                return
        if self._tick_after is not None:
            try:
                self.root.after_cancel(self._tick_after)
            except tk.TclError:
                pass
            self._tick_after = None
        if self.audio is not None:
            self.audio.shutdown()
        try:
            self.wav_meta.close()
        except Exception:
            pass
        try:
            self.db.close()
        except Exception:
            pass
        _destroy_tree(self.root)

    def run(self) -> None:
        self.root.mainloop()


def main() -> None:
    app = LyricEditorApp()
    app.run()
