"""Full-size now-playing screen with transport controls and the play queue."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import ImageTk

from .. import artwork, formatting, icons, lyrics, theme, visualizer_config
from ..audio_spectrum import AudioSpectrumAnalyzer
from ..ui_controls import PercentEditor, RoundButton
from .lyrics_display import LyricsDisplay

QUEUE_COLUMNS = ("num", "title", "artist", "time")
QUEUE_HEADINGS = {"num": "#", "title": "Title", "artist": "Artist", "time": "Time"}
QUEUE_WIDTHS = {"num": 34, "title": 190, "artist": 135, "time": 48}


class PlayerScreen(ttk.Frame):
    """The in-window expanded player, shown when the bar arrow is clicked."""

    ART_SIZE = 240

    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._track_id: int | None = None
        self._track_signature: Any = None
        self._empty_shown = False
        self._length = 0
        self._dragging = False
        self._updating_seek = False
        self._updating_volume = False
        self._updating_speed = False
        self._updating_shuffle = False
        self._queue_signature: Any = None
        self._queue_dirty = False
        self._queue_visible = self._setting_flag("queue_visible", "1")
        self._queue_row_ids: list[Any] = []
        self._queue_row_keys: list[Any] = []
        self._icons: dict[tuple[str, int, str | None], ImageTk.PhotoImage] = {}
        self._art_photo: ImageTk.PhotoImage | None = None
        self._position = 0
        self._playing = False
        self._viz_enabled = self._setting_flag("visualizer_enabled", "0")
        self._viz_visible = self._setting_flag("visualizer_visible", "0")
        self._lyrics_enabled = self._setting_flag("lyrics_enabled", "0")
        self._lyrics_visible = self._setting_flag("lyrics_visible", "0")
        self._lyrics_hide_info = self._setting_flag("lyrics_hide_info", "0")
        self._lyrics_click_seek = self._setting_flag("lyrics_click_seek", "0")
        self._lyrics_after: str | None = None
        self._lyrics_revision: Any = None
        self._current_track: dict[str, Any] | None = None
        self._speed_controls_enabled = self._setting_flag(
            "speed_controls_enabled", "1"
        )
        self._viz_after: str | None = None
        self._viz_levels: list[float] = []
        self._viz_peaks: list[float] = []
        self._viz_slot_height = 0
        self._spectrum = AudioSpectrumAnalyzer()
        self._viz_config = visualizer_config.VisualizerConfig()
        self._build()
        self.bind("<Destroy>", self._on_destroy, add="+")
        self.refresh_queue(force=True)
        self.set_track(None)
        self.set_volume(80)
        self.set_shuffle(False)
        self.set_repeat("off")
        self.set_speed(self._saved_float("playback_speed", 100.0))
        self.refresh_speed_controls()
        self.refresh_visualizer_controls()
        self.refresh_lyrics_controls()

    def _setting_flag(self, key: str, default: str) -> bool:
        try:
            return (self.app.db.get_setting(key, default) or default) == "1"
        except Exception:
            return default == "1"

    def _saved_float(self, key: str, default: float) -> float:
        try:
            return float(self.app.db.get_setting(key, str(default)) or default)
        except (TypeError, ValueError):
            return default

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        # Keep the details/queue split at a strict 5:4 ratio. Without a uniform
        # group, Tk sizes the columns from the title text's requested width, so
        # the seek bar grew and shrank from song to song.
        self.grid_columnconfigure(0, weight=5, uniform="player")
        self.grid_columnconfigure(1, weight=4, uniform="player")

        header = ttk.Frame(self, style="TFrame")
        header.grid(row=0, column=0, columnspan=2, sticky="ew",
                    padx=24, pady=(16, 12))
        header.grid_columnconfigure(0, weight=1)
        ttk.Label(header, text="Now playing", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.lyrics_toggle_button = RoundButton(
            header, text="Show lyrics",
            icon=self._icon("lyrics", 14), command=self._toggle_lyrics,
            kind="normal", surface=theme.BG, radius=8,
        )
        self.lyrics_toggle_button.grid(row=0, column=1, sticky="e", padx=(0, 8))
        self.lyrics_refresh_button = RoundButton(
            header, text="Refresh lyrics",
            icon=self._icon("repeat", 14), command=self._refresh_lyrics,
            kind="normal", surface=theme.BG, radius=8,
        )
        self.lyrics_refresh_button.grid(row=0, column=2, sticky="e", padx=(0, 8))
        self.viz_toggle_button = RoundButton(
            header, text="Show visualizer",
            icon=self._icon("music", 14), command=self._toggle_visualizer,
            kind="normal", surface=theme.BG, radius=8,
        )
        self.viz_toggle_button.grid(row=0, column=3, sticky="e", padx=(0, 8))
        self.queue_toggle_button = RoundButton(
            header, text="Hide queue",
            icon=self._icon("playlist", 14), command=self._toggle_queue,
            kind="normal", surface=theme.BG, radius=8,
        )
        self.queue_toggle_button.grid(row=0, column=4, sticky="e", padx=(0, 8))
        self.back_button = RoundButton(
            header, text="Back to library",
            icon=self._icon("collapse", 16),
            command=self.app.hide_player_screen, kind="normal",
            surface=theme.BG, radius=8,
        )
        self.back_button.grid(row=0, column=5, sticky="e")

        self._build_details()
        self._build_queue()
        self._sync_queue_widgets()

    def _build_details(self) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=(22, 22, 22, 0))
        card.grid(row=1, column=0, sticky="nsew", padx=(24, 12), pady=(0, 20))
        card.grid_columnconfigure(0, weight=1)
        self._details_card = card

        self._top_row = ttk.Frame(card, style="Card.TFrame")
        self._top_row.grid(row=0, column=0, sticky="nsew")
        self._top_row.grid_rowconfigure(0, weight=1)
        self._top_row.grid_columnconfigure(0, weight=1)

        self._track_info_frame = ttk.Frame(self._top_row, style="Card.TFrame")
        self._track_info_frame.grid(row=0, column=0, sticky="n")
        self._track_info_frame.grid_columnconfigure(0, weight=1)

        self.art_label = tk.Label(self._track_info_frame, bg=theme.PANEL, bd=0)
        self.art_label.grid(row=0, column=0, pady=(0, 16))

        self.title_label = ttk.Label(
            self._track_info_frame, text="Nothing playing", style="Card.TLabel",
            font=theme.font(17, "bold", display=True), anchor="center",
            justify="center", wraplength=440,
        )
        self.title_label.grid(row=1, column=0, sticky="ew")
        self.artist_label = ttk.Label(
            self._track_info_frame, text="", style="CardMuted.TLabel",
            font=theme.font(11), anchor="center", justify="center",
            wraplength=440,
        )
        self.artist_label.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self.album_label = ttk.Label(
            self._track_info_frame, text="", style="CardMuted.TLabel",
            font=theme.font(9), anchor="center", justify="center",
            wraplength=440,
        )
        self.album_label.grid(row=3, column=0, sticky="ew", pady=(2, 12))

        self.lyrics_display = LyricsDisplay(
            self._top_row,
            surface=theme.PANEL,
            on_seek_ms=self._seek_from_lyrics,
        )

        seek_row = ttk.Frame(card, style="Card.TFrame")
        seek_row.grid(row=4, column=0, sticky="ew")
        seek_row.grid_columnconfigure(1, weight=1)
        self.elapsed_label = ttk.Label(
            seek_row, text="0:00", style="CardMuted.TLabel",
            font=theme.mono(9), width=8, anchor="center",
        )
        self.elapsed_label.grid(row=0, column=0, padx=(0, 8), sticky="ns")
        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek = ttk.Scale(
            seek_row, from_=0.0, to=1.0, orient="horizontal",
            variable=self.seek_var, command=self._seek_changed,
        )
        self.seek.grid(row=0, column=1, sticky="ew")
        self.seek.bind("<Button-1>", self._seek_press)
        self.seek.bind("<B1-Motion>", self._seek_motion)
        self.seek.bind("<ButtonRelease-1>", self._seek_release)
        self.total_label = ttk.Label(
            seek_row, text="0:00", style="CardMuted.TLabel",
            font=theme.mono(9), width=8, anchor="center",
        )
        self.total_label.grid(row=0, column=2, padx=(8, 0), sticky="ns")

        controls_row = ttk.Frame(card, style="Card.TFrame")
        controls_row.grid(row=5, column=0, sticky="ew", pady=(14, 8))
        # Equal outer columns keep the transport cluster centered in the card,
        # with adjustments on its left and volume on its right.
        controls_row.grid_columnconfigure(0, weight=1, uniform="transport")
        controls_row.grid_columnconfigure(1, weight=1, uniform="transport")
        controls_row.grid_columnconfigure(2, weight=1, uniform="transport")
        slider_panel = ttk.Frame(controls_row, style="Card.TFrame")
        slider_panel.grid(row=0, column=0, sticky="ew", padx=(0, 5))
        slider_panel.grid_columnconfigure(0, weight=1)
        self.speed_var = tk.DoubleVar(
            value=self._saved_float("playback_speed", 100.0)
        )
        self.speed_row, self.speed_scale, self.speed_label = self._build_adjustment_row(
            slider_panel, 0, 0, "Speed", self.speed_var, 30.0, 200.0,
            self._speed_changed, "100%",
        )
        for widget in self.speed_row.winfo_children():
            widget.bind("<Button-3>", self._reset_speed)
            widget.bind("<Button-2>", self._reset_speed)
        self.speed_scale.bind("<Button-3>", self._reset_speed)
        self.speed_scale.bind("<Button-2>", self._reset_speed)

        center = ttk.Frame(controls_row, style="Card.TFrame")
        center.grid(row=0, column=1, sticky="ew")
        center.grid_columnconfigure(0, weight=1)
        buttons = ttk.Frame(center, style="Card.TFrame")
        buttons.grid(row=0, column=0)
        self.shuffle_button = RoundButton(
            buttons, icon=self._icon("shuffle", 18), command=self._shuffle,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.shuffle_button.pack(side="left", padx=2)
        previous = RoundButton(
            buttons, icon=self._icon("previous", 20), command=self._previous,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        previous.pack(side="left", padx=2)
        self.play_button = RoundButton(
            buttons, icon=self._icon("play", 26), command=self._toggle,
            kind="icon", surface=theme.PANEL, radius=10,
        )
        self.play_button.pack(side="left", padx=3)
        nxt = RoundButton(
            buttons, icon=self._icon("next", 20), command=self._next,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        nxt.pack(side="left", padx=2)
        self.repeat_button = RoundButton(
            buttons, icon=self._icon("repeat", 18), command=self._repeat,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.repeat_button.pack(side="left", padx=2)

        volume_row = ttk.Frame(controls_row, style="Card.TFrame")
        volume_row.grid(row=0, column=2, sticky="ew", padx=(5, 0))
        volume_row.grid_columnconfigure(0, weight=1)
        volume_header = ttk.Frame(volume_row, style="Card.TFrame")
        volume_header.grid(row=0, column=0, sticky="ew", pady=(0, 2))
        volume_header.grid_columnconfigure(0, weight=1)
        self.volume_var = tk.DoubleVar(value=80.0)
        self.mute_button = RoundButton(
            volume_header, icon=self._icon("volume", 16), command=self._mute,
            kind="icon", surface=theme.PANEL, radius=6, pad_x=2, pad_y=0,
        )
        self.mute_button.grid(row=0, column=0, sticky="w")
        self.volume_label = ttk.Label(
            volume_header, text="80%", style="CardMuted.TLabel",
            font=theme.mono(9), width=4, anchor="e",
        )
        self.volume_label.grid(row=0, column=1, sticky="e")
        self.volume = ttk.Scale(
            volume_row, from_=0.0, to=100.0, orient="horizontal", length=150,
            variable=self.volume_var, command=self._volume_changed,
        )
        self.volume.grid(row=1, column=0, sticky="ew", padx=(4, 0))
        self._volume_editor = PercentEditor(
            self.volume_label, lambda: self.volume_var.get(),
            self._set_volume_value, font=theme.mono(9), host=volume_row,
        )
        for widget in (self.volume, self.volume_label, self.mute_button):
            widget.bind("<Button-3>", self._reset_volume)
            widget.bind("<Button-2>", self._reset_volume)

        card.grid_rowconfigure(6, weight=1)
        self.viz_frame = ttk.Frame(card, style="Card.TFrame")
        self.viz_frame.grid(row=6, column=0, sticky="nsew", pady=(8, 0))
        self.viz_frame.grid_propagate(False)
        self.viz_canvas = tk.Canvas(
            self.viz_frame, bg=theme.PANEL, bd=0, highlightthickness=0,
            height=1,
        )
        self.viz_canvas.place(relx=0, rely=1, relwidth=1, anchor="sw")
        self.viz_frame.bind("<Configure>", self._on_viz_slot_configure)
        self.viz_canvas.bind("<Configure>", lambda _e: self._draw_visualizer(False))

    def _build_adjustment_row(
        self, parent: tk.Misc, row: int, column: int, label: str,
        variable: tk.DoubleVar,
        minimum: float, maximum: float, command, value_text: str,
    ) -> tuple[ttk.Frame, ttk.Scale, ttk.Label]:
        frame = ttk.Frame(parent, style="Card.TFrame")
        frame.grid(row=row, column=column, sticky="ew", padx=(0, 14))
        frame.grid_columnconfigure(0, weight=1)
        header = ttk.Frame(frame, style="Card.TFrame")
        header.grid(row=0, column=0, sticky="ew", pady=(0, 2))
        header.grid_columnconfigure(0, weight=1)
        ttk.Label(
            header, text=label, style="CardMuted.TLabel",
        ).grid(row=0, column=0, sticky="w")
        value = ttk.Label(
            header, text=value_text, style="CardMuted.TLabel",
            font=theme.mono(9), width=8, anchor="e",
        )
        value.grid(row=0, column=1, sticky="e")
        scale = ttk.Scale(
            frame, from_=minimum, to=maximum, orient="horizontal",
            variable=variable, command=command, length=150,
        )
        scale.grid(row=1, column=0, sticky="ew")
        return frame, scale, value

    def _build_queue(self) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=18)
        card.grid(row=1, column=1, sticky="nsew", padx=(12, 24), pady=(0, 20))
        self._queue_card = card
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(2, weight=1)

        top = ttk.Frame(card, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        ttk.Label(
            top, text="Queue", style="CardTitle.TLabel",
            font=theme.font(13, "bold", display=True),
            image=self._icon("playlist", 18), compound="left",
        ).grid(row=0, column=0, sticky="w")
        self.save_playlist_button = RoundButton(
            top, text="Save as playlist",
            icon=self._icon("playlist", 14),
            command=self._save_queue_playlist, kind="normal",
            surface=theme.PANEL, radius=8,
        )
        self.save_playlist_button.grid(row=0, column=1, sticky="e")

        self.queue_meta = ttk.Label(
            card, text="", style="CardMuted.TLabel", font=theme.font(8),
        )
        self.queue_meta.grid(row=1, column=0, sticky="w", pady=(6, 8))

        tree_frame = ttk.Frame(card, style="Card.TFrame")
        tree_frame.grid(row=2, column=0, sticky="nsew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        self.queue_tree = ttk.Treeview(
            tree_frame, columns=QUEUE_COLUMNS, show="headings",
            selectmode="browse",
        )
        self.queue_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            tree_frame, orient="vertical", command=self.queue_tree.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.queue_tree.configure(yscrollcommand=scrollbar.set)
        for column in QUEUE_COLUMNS:
            anchor = "e" if column == "time" else ("center" if column == "num" else "w")
            self.queue_tree.heading(column, text=QUEUE_HEADINGS[column],
                                    anchor=anchor)
            self.queue_tree.column(
                column, width=QUEUE_WIDTHS[column], minwidth=32,
                stretch=column in {"title", "artist"}, anchor=anchor,
            )
        self.queue_tree.tag_configure(
            "odd", background=theme.PANEL, foreground=theme.TEXT
        )
        self.queue_tree.tag_configure(
            "even", background=theme.ROW_ALT, foreground=theme.TEXT
        )
        self.queue_tree.tag_configure(
            "playing", background=theme.ACCENT_SOFT, foreground=theme.ACCENT_HOVER,
            font=theme.font(9, "bold"),
        )
        self.queue_tree.bind("<Double-1>", self._double_click)
        self.queue_tree.bind("<Return>", lambda _e: self._play_selected())
        self.queue_tree.bind("<Delete>", lambda _e: self._remove_selected())
        self.queue_tree.bind("<<TreeviewSelect>>",
                             lambda _e: self._update_queue_controls())
        self.queue_tree.bind("<Button-3>", self._context_menu)

        footer = ttk.Frame(card, style="Card.TFrame")
        footer.grid(row=3, column=0, sticky="ew", pady=(10, 0))
        self.remove_button = RoundButton(
            footer, icon=self._icon("trash", 16), command=self._remove_selected,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.remove_button.pack(side="left")
        self.clear_button = RoundButton(
            footer, text="Clear upcoming", command=self._clear_upcoming,
            kind="normal", surface=theme.PANEL, radius=8,
        )
        self.clear_button.pack(side="right")
        self.clear_queue_button = RoundButton(
            footer, text="Clear queue", command=self._clear_queue,
            kind="normal", surface=theme.PANEL, radius=8,
        )
        self.clear_queue_button.pack(side="right", padx=(0, 8))
        self.clear_previous_button = RoundButton(
            footer, text="Clear previous", command=self._clear_previous,
            kind="normal", surface=theme.PANEL, radius=8,
        )
        self.clear_previous_button.pack(side="right", padx=(0, 8))

    # ------------------------------------------------------------------ icons
    def _icon(self, name: str, size: int = 18,
              color: str | None = None) -> ImageTk.PhotoImage:
        colour = color or theme.ICON
        photo = icons.photo(self, name, size, colour)
        self._icons[(name, int(size), colour)] = photo
        return photo

    # ------------------------------------------------------------------ player state
    def set_track(self, track: dict[str, Any] | None) -> None:
        new_id = track.get("id") if track else None
        signature = (
            (new_id, track.get("title"), track.get("artist"),
             track.get("album"), track.get("duration"), track.get("art_key"))
            if track is not None else None
        )
        if signature == self._track_signature and (
                track is not None or self._empty_shown):
            return
        self._track_id = new_id
        self._track_signature = signature
        self._current_track = dict(track) if track is not None else None
        self._empty_shown = track is None
        if track is None:
            self.title_label.configure(text="Nothing playing")
            self.artist_label.configure(text="")
            self.album_label.configure(text="")
        else:
            self.title_label.configure(text=str(track.get("title") or "Unknown"))
            self.artist_label.configure(text=str(track.get("artist") or ""))
            album = str(track.get("album") or "")
            self.album_label.configure(
                text="" if album == "Unknown Album" else album
            )
        photo = artwork.cover_photo(
            track.get("art_key") if track else None, self.ART_SIZE, self.art_label
        )
        self._art_photo = photo
        self.art_label.configure(image=photo)
        self._updating_seek = True
        try:
            self.seek_var.set(0.0)
        finally:
            self._updating_seek = False
        self.elapsed_label.configure(text="0:00")
        self.total_label.configure(
            text=formatting.duration(track.get("duration", 0)) if track else "0:00"
        )
        self._length = int(float(track.get("duration") or 0) * 1000) if track else 0
        self._spectrum.reset_gain()
        self._reload_current_lyrics(force=True)
        if self.winfo_manager():
            self.refresh_queue()
        else:
            self.mark_queue_dirty()

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        self.play_button.set_icon(
            self._icon("pause" if playing else "play", 32)
        )
        if self._viz_visible and (
            self._playing or any(self._viz_levels) or any(self._viz_peaks)
        ):
            self._schedule_visualizer()
        if self._lyrics_visible and self._playing:
            self._schedule_lyrics_poll()
        elif not self._playing:
            self._stop_lyrics_poll()

    def set_volume(self, volume: int, update_player: bool = True) -> None:
        self._updating_volume = True
        try:
            self.volume_var.set(float(volume))
        finally:
            self._updating_volume = False
        self._update_volume_icon(int(volume))
        self._update_volume_label(int(volume))

    def set_speed(self, speed_percent: float) -> None:
        self._updating_speed = True
        try:
            value = max(30.0, min(200.0, float(speed_percent)))
            self.speed_var.set(value)
            self.speed_label.configure(text=f"{value:.0f}%")
        finally:
            self._updating_speed = False

    def refresh_speed_controls(self) -> None:
        self._speed_controls_enabled = self._setting_flag(
            "speed_controls_enabled", "1"
        )
        if self._speed_controls_enabled:
            self.speed_row.grid()
        else:
            self.speed_row.grid_remove()

    def set_shuffle(self, shuffle: bool) -> None:
        self._updating_shuffle = True
        try:
            enabled = bool(shuffle)
            self.shuffle_button.set_icon(
                self._icon("shuffle_active" if enabled else "shuffle", 22)
            )
            self.shuffle_button.set_kind(
                "icon_active" if enabled else "icon"
            )
        finally:
            self._updating_shuffle = False

    def set_repeat(self, mode: str) -> None:
        icons_for = {
            "off": "repeat",
            "all": "repeat_active",
            "one": "repeat_one_active",
        }
        name = icons_for.get(mode, "repeat")
        self.repeat_button.set_icon(self._icon(name, 22))
        self.repeat_button.set_kind("icon_active" if mode != "off" else "icon")

    def update_progress(self, position: int, length: int) -> None:
        self._length = length
        self._position = max(0, int(position))
        if self._dragging:
            return
        self._updating_seek = True
        try:
            self.seek_var.set(position / length if length > 0 else 0.0)
        finally:
            self._updating_seek = False
        self.elapsed_label.configure(text=formatting.duration(position / 1000))
        self.total_label.configure(text=formatting.duration(length / 1000))
        if self._lyrics_visible and hasattr(self, "lyrics_display"):
            self._check_lyrics_revision()
            self.lyrics_display.update_position(self._position)

    # ------------------------------------------------------------------ visualizer
    def reload_visualizer_config(
        self, config: visualizer_config.VisualizerConfig | None = None
    ) -> None:
        if config is None:
            try:
                config = visualizer_config.load(self.app.db)
            except Exception:
                config = visualizer_config.VisualizerConfig()
        else:
            config = config.normalized()
        self._viz_config = config
        self._spectrum.configure(
            min_freq=config.min_freq,
            max_freq=config.max_freq,
            sensitivity=config.sensitivity / 100.0,
        )
        if self._viz_visible:
            self._draw_visualizer(False)

    def refresh_visualizer_controls(self) -> None:
        self._viz_enabled = self._setting_flag("visualizer_enabled", "0")
        self._viz_visible = self._setting_flag("visualizer_visible", "0")
        self.reload_visualizer_config()
        if not hasattr(self, "viz_frame"):
            return
        if not self._viz_enabled:
            self._viz_visible = False
            self.viz_toggle_button.grid_remove()
            self.viz_frame.grid_remove()
            if hasattr(self, "_details_card"):
                self._details_card.configure(padding=22)
            self._stop_visualizer()
            return
        self.viz_toggle_button.grid()
        if hasattr(self, "_details_card"):
            self._details_card.configure(padding=(22, 22, 22, 0))
        self.viz_frame.grid()
        self._sync_visualizer_widgets()

    def set_visualizer_visible(self, visible: bool) -> None:
        self._viz_visible = bool(visible) and self._viz_enabled
        if hasattr(self, "viz_frame"):
            self._sync_visualizer_widgets()

    def _sync_visualizer_widgets(self) -> None:
        if not hasattr(self, "viz_toggle_button"):
            return
        self.viz_toggle_button.set_text(
            "Hide visualizer" if self._viz_visible else "Show visualizer"
        )
        if self._viz_visible:
            self.viz_canvas.place(relx=0, rely=1, relwidth=1, anchor="sw")
            self._fit_visualizer_canvas()
            self._spectrum.start()
            self._schedule_visualizer()
        else:
            self.viz_canvas.place_forget()
            self._stop_visualizer()

    def _toggle_visualizer(self) -> None:
        self.app.set_visualizer_visible(not self._viz_visible)

    def pause_visualizer(self) -> None:
        self._stop_visualizer()

    def resume_visualizer(self) -> None:
        if self._viz_visible:
            self._spectrum.start()
            self._schedule_visualizer()

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is self:
            self._stop_visualizer()
            self._stop_lyrics_poll()

    # ------------------------------------------------------------------ lyrics
    def refresh_lyrics_controls(self) -> None:
        self._lyrics_enabled = self._setting_flag("lyrics_enabled", "0")
        self._lyrics_visible = self._setting_flag("lyrics_visible", "0")
        self._lyrics_hide_info = self._setting_flag("lyrics_hide_info", "0")
        self._lyrics_refresh_enabled = self._setting_flag(
            "lyrics_refresh_button", "0"
        )
        self._lyrics_click_seek = self._setting_flag("lyrics_click_seek", "0")
        self._lyrics_disable_animations = self._setting_flag(
            "lyrics_disable_animations", "0"
        )
        if hasattr(self, "lyrics_display"):
            self.lyrics_display.set_animations_enabled(
                not self._lyrics_disable_animations
            )
        if not hasattr(self, "lyrics_toggle_button"):
            return
        if not self._lyrics_enabled:
            self._lyrics_visible = False
            self.lyrics_toggle_button.grid_remove()
            if hasattr(self, "lyrics_refresh_button"):
                self.lyrics_refresh_button.grid_remove()
            self._sync_lyrics_widgets()
            return
        self.lyrics_toggle_button.grid()
        if self._lyrics_refresh_enabled:
            self.lyrics_refresh_button.grid()
        else:
            self.lyrics_refresh_button.grid_remove()
        self._sync_lyrics_widgets()

    def _refresh_lyrics(self) -> None:
        """Force a lyrics reload for the current track."""
        self._reload_current_lyrics(force=True)
        if hasattr(self, "lyrics_display"):
            self.lyrics_display.update_position(self._position)
            self.lyrics_display.recenter()

    def set_lyrics_visible(self, visible: bool) -> None:
        self._lyrics_visible = bool(visible) and self._lyrics_enabled
        if hasattr(self, "lyrics_display"):
            self._sync_lyrics_widgets()

    def _toggle_lyrics(self) -> None:
        self.app.set_lyrics_visible(not self._lyrics_visible)

    def _sync_lyrics_widgets(self) -> None:
        if not hasattr(self, "lyrics_toggle_button"):
            return
        self.lyrics_display._on_seek_ms = (
            self._seek_from_lyrics if self._lyrics_click_seek else None
        )
        self.lyrics_toggle_button.set_text(
            "Hide lyrics" if self._lyrics_visible else "Show lyrics"
        )
        if self._lyrics_visible:
            was_hidden = not getattr(self, "_lyrics_displayed", False)
            self._lyrics_displayed = True
            if self._lyrics_hide_info:
                # Minimal mode: lyrics take over the whole details panel.
                self._track_info_frame.grid_remove()
                self._top_row.grid_columnconfigure(0, weight=1)
                self._top_row.grid_columnconfigure(1, weight=0)
                self.lyrics_display.grid(
                    row=0, column=0, columnspan=2, sticky="nsew"
                )
            else:
                self._track_info_frame.grid(row=0, column=0, sticky="nw")
                self._top_row.grid_columnconfigure(0, weight=0)
                self._top_row.grid_columnconfigure(1, weight=1)
                self.title_label.configure(wraplength=250)
                self.artist_label.configure(wraplength=250)
                self.album_label.configure(wraplength=250)
                self.lyrics_display.grid(
                    row=0, column=1, sticky="nsew", padx=(20, 0)
                )
            self._reload_current_lyrics(force=True)
            self.lyrics_display.update_position(self._position)
            if was_hidden:
                self.lyrics_display.recenter()
            if self._playing:
                self._schedule_lyrics_poll()
        else:
            self._lyrics_displayed = False
            self.lyrics_display.grid_remove()
            self._track_info_frame.grid(row=0, column=0, sticky="n")
            self.title_label.configure(wraplength=440)
            self.artist_label.configure(wraplength=440)
            self.album_label.configure(wraplength=440)
            self._top_row.grid_columnconfigure(0, weight=1)
            self._top_row.grid_columnconfigure(1, weight=0)
            self._stop_lyrics_poll()

    def _check_lyrics_revision(self) -> None:
        try:
            rev = self.app.db.revision("lyrics")
        except Exception:
            return
        if rev != self._lyrics_revision:
            self._reload_current_lyrics(force=True)

    def _reload_current_lyrics(self, *, force: bool = False) -> None:
        if not hasattr(self, "lyrics_display"):
            return
        try:
            self._lyrics_revision = self.app.db.revision("lyrics")
        except Exception:
            self._lyrics_revision = None
        if not self._lyrics_visible and not force:
            return
        lines = lyrics.load_track_lyrics(self.app.db, self._current_track)
        self.lyrics_display.set_lyrics(lines)
        self.lyrics_display.update_position(self._position)

    def _seek_from_lyrics(self, time_ms: int) -> None:
        player = self._player()
        if player is not None and self._length > 0:
            player.seek(max(0, time_ms) / 1000.0)
            self._position = max(0, int(time_ms))
            self.lyrics_display.update_position(self._position)

    def _schedule_lyrics_poll(self) -> None:
        if self._lyrics_after is not None:
            return
        try:
            self._lyrics_after = self.after(65, self._poll_lyrics)
        except tk.TclError:
            self._lyrics_after = None

    def _stop_lyrics_poll(self) -> None:
        if self._lyrics_after is not None:
            try:
                self.after_cancel(self._lyrics_after)
            except tk.TclError:
                pass
            self._lyrics_after = None

    def _poll_lyrics(self) -> None:
        self._lyrics_after = None
        if not (self._lyrics_visible and self._playing):
            return
        player = self._player()
        if player is not None:
            try:
                pos, _length = player.get_position()
                self._position = max(0, int(pos))
                self._check_lyrics_revision()
                self.lyrics_display.update_position(self._position)
            except Exception:
                pass
        self._schedule_lyrics_poll()

    def _stop_visualizer(self) -> None:
        if self._viz_after is not None:
            try:
                self.after_cancel(self._viz_after)
            except tk.TclError:
                pass
            self._viz_after = None
        self._spectrum.stop()

    def _on_viz_slot_configure(self, event) -> None:
        height = max(0, int(event.height))
        if height == self._viz_slot_height:
            return
        self._viz_slot_height = height
        self._fit_visualizer_canvas()

    def _fit_visualizer_canvas(self) -> None:
        if not self._viz_visible or not hasattr(self, "viz_canvas"):
            return
        try:
            slot = max(0, int(self.viz_frame.winfo_height()))
        except tk.TclError:
            return
        # The slot is the leftover area below the player controls. Never let
        # the bars grow outside it, even if the window is resized.
        height = max(1, slot)
        self.viz_canvas.configure(height=height)
        self.viz_canvas.place(relx=0, rely=1, relwidth=1, height=height,
                              anchor="sw")

    def _schedule_visualizer(self) -> None:
        if not self._viz_visible or self._viz_after is not None:
            return
        try:
            self._viz_after = self.after(33, self._animate_visualizer)
        except tk.TclError:
            self._viz_after = None

    def _animate_visualizer(self) -> None:
        self._viz_after = None
        if not self._viz_visible:
            return
        self._draw_visualizer(True)
        if self._playing or any(self._viz_levels) or any(self._viz_peaks):
            self._schedule_visualizer()

    def _bar_count(self, width: int) -> int:
        density = self._viz_config.bar_density / 100.0
        target = round((width / 14.0) * density)
        max_fit = max(8, (width - 3) // 5)
        return max(8, min(max_fit, target))

    def _update_viz_levels(self, count: int) -> None:
        if len(self._viz_levels) != count:
            self._viz_levels = [0.0] * count
            self._viz_peaks = [0.0] * count
        fade = max(0.10, min(1.0, self._viz_config.fade_speed / 100.0))
        release_alpha = 0.06 + 0.44 * fade
        pause_decay = 1.0 - (0.06 + 0.40 * fade)
        peak_drop = 0.003 + 0.025 * fade
        if not self._playing:
            for index in range(count):
                decayed = self._viz_levels[index] * pause_decay
                self._viz_levels[index] = 0.0 if decayed < 0.004 else decayed
                peak = max(
                    self._viz_levels[index],
                    self._viz_peaks[index] - peak_drop,
                )
                self._viz_peaks[index] = 0.0 if peak < 0.004 else peak
            return
        targets = self._spectrum.sample(count)
        for index in range(count):
            target = targets[index] if index < len(targets) else 0.0
            current = self._viz_levels[index]
            if target > current:
                current += (target - current) * 0.72
            else:
                current += (target - current) * release_alpha
            self._viz_levels[index] = 0.0 if current < 0.003 else current
            if self._viz_levels[index] > self._viz_peaks[index]:
                self._viz_peaks[index] = self._viz_levels[index]
            else:
                peak = max(
                    self._viz_levels[index],
                    self._viz_peaks[index] - peak_drop,
                )
                self._viz_peaks[index] = 0.0 if peak < 0.003 else peak

    def _draw_visualizer(self, update: bool = True) -> None:
        if not hasattr(self, "viz_canvas") or not self._viz_visible:
            return
        canvas = self.viz_canvas
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        canvas.delete("all")
        if width <= 2 or height <= 2:
            return
        count = self._bar_count(width)
        if update:
            self._update_viz_levels(count)
        elif len(self._viz_levels) != count:
            self._update_viz_levels(count)
        cfg = self._viz_config
        gap = 3
        bar_width = max(2, (width - gap * (count + 1)) / count)
        floor = height - 3
        max_usable = max(8.0, height - 6)
        usable = max(4.0, min(max_usable, max_usable * (cfg.max_height / 100.0)))
        low = theme.mix(theme.ACCENT, theme.PANEL, 0.42)
        mid = theme.ACCENT
        high = theme.ACCENT_HOVER
        peak_fill = theme.mix(theme.ACCENT_HOVER, theme.TEXT, 0.25)

        def draw_baseline() -> None:
            canvas.create_line(
                1, floor, width - 1, floor,
                fill=theme.MUTED, width=1,
            )

        def draw_highlight_gradient(
            left: float, right: float, top: float, bottom: float,
        ) -> None:
            """Draw a light-to-accent vertical gradient using narrow bands."""
            band_count = max(2, min(16, int((bottom - top) / 2)))
            band_height = (bottom - top) / band_count
            for band in range(band_count):
                blend = band / max(1, band_count - 1)
                fill = theme.mix(high, mid, blend)
                band_top = top + band * band_height
                band_bottom = top + (band + 1) * band_height
                canvas.create_rectangle(
                    left, band_top, right, band_bottom + 0.5,
                    fill=fill, outline="",
                )

        if not cfg.show_bars and not cfg.show_peaks:
            if cfg.show_baseline:
                draw_baseline()
            return
        for index in range(count):
            level = max(0.0, min(1.0, self._viz_levels[index]))
            peak = max(level, min(1.0, self._viz_peaks[index]))
            left = gap + index * (bar_width + gap)
            right = left + bar_width
            if cfg.show_bars:
                bar_h = max(2.0, usable * level)
                top = floor - bar_h
                r = min(bar_width / 2.0, bar_h / 2.0) if cfg.rounded_bars else 0.0
                use_gradient = cfg.high_level_highlight and level >= 0.82
                if cfg.two_tone:
                    split = top + bar_h * 0.45
                    canvas.create_rectangle(
                        left, split, right, floor, fill=low, outline="",
                    )
                    if use_gradient:
                        draw_highlight_gradient(left, right, top + r, split)
                    else:
                        canvas.create_rectangle(
                            left, top + r, right, split, fill=mid, outline="",
                        )
                    if r > 0:
                        canvas.create_oval(
                            left, top, right, top + r * 2,
                            fill=high if use_gradient else mid, outline="",
                        )
                else:
                    if use_gradient:
                        draw_highlight_gradient(left, right, top + r, floor)
                    else:
                        canvas.create_rectangle(
                            left, top + r, right, floor, fill=mid, outline="",
                        )
                    if r > 0:
                        canvas.create_oval(
                            left, top, right, top + r * 2,
                            fill=high if use_gradient else mid, outline="",
                        )
            if cfg.show_peaks:
                peak_y = floor - usable * peak
                canvas.create_rectangle(
                    left, peak_y - 2, right, peak_y,
                    fill=peak_fill, outline="",
                )
        if cfg.show_baseline:
            draw_baseline()

    def set_error(self, message: str) -> None:
        self.title_label.configure(text="Playback unavailable")
        self.artist_label.configure(text=message)
        self.album_label.configure(text="")

    # ------------------------------------------------------------------ transport actions
    def _player(self):
        return self.app.player

    def _update_volume_icon(self, volume: int) -> None:
        if not hasattr(self, "mute_button"):
            return
        if volume <= 0:
            name = "volume_mute"
        elif volume < 45:
            name = "volume_low"
        else:
            name = "volume"
        self.mute_button.set_icon(self._icon(name, 16))

    def _update_volume_label(self, volume: int) -> None:
        if not hasattr(self, "volume_label"):
            return
        self.volume_label.configure(text=f"{max(0, min(100, int(volume)))}%")

    def _set_volume_value(self, volume: int) -> None:
        value = max(0, min(100, int(volume)))
        player = self._player()
        if player is not None:
            player.set_volume(value)
            value = int(player.volume)
        self.set_volume(value)
        bar = getattr(self.app, "player_bar", None)
        if bar is not None:
            try:
                bar.set_volume(value)
            except tk.TclError:
                pass

    def _reset_volume(self, _event=None) -> str:
        player = self._player()
        if player is not None:
            self._set_volume_value(100)
        else:
            self.set_volume(100)
        return "break"

    def _speed_changed(self, raw_value) -> None:
        if self._updating_speed:
            return
        try:
            value = max(30.0, min(200.0, float(raw_value)))
        except (TypeError, ValueError):
            return
        self.speed_label.configure(text=f"{value:.0f}%")
        player = self._player()
        if player is None:
            self.app.db.set_setting("playback_speed", str(value))
        else:
            player.set_speed(value)

    def _reset_speed(self, _event=None) -> str:
        self.set_speed(100.0)
        self._speed_changed(100.0)
        return "break"

    def _toggle(self) -> None:
        player = self._player()
        if player is not None:
            player.toggle()

    def _next(self) -> None:
        player = self._player()
        if player is not None:
            player.next()

    def _previous(self) -> None:
        player = self._player()
        if player is not None:
            player.previous()

    def _seek_fraction(self, x: int) -> float:
        width = max(1, self.seek.winfo_width())
        pad = 9
        return max(0.0, min(1.0, (x - pad) / max(1, width - pad * 2)))

    def _apply_seek_fraction(self, fraction: float) -> None:
        self._updating_seek = True
        try:
            self.seek_var.set(fraction)
        finally:
            self._updating_seek = False
        self.elapsed_label.configure(
            text=formatting.duration(fraction * self._length / 1000)
        )

    def _seek_press(self, event=None) -> str:
        self._dragging = True
        if event is not None:
            self._apply_seek_fraction(self._seek_fraction(event.x))
        return "break"

    def _seek_motion(self, event=None) -> str:
        if not self._dragging or event is None:
            return "break"
        self._apply_seek_fraction(self._seek_fraction(event.x))
        return "break"

    def _seek_changed(self, value) -> None:
        if self._updating_seek:
            return
        try:
            fraction = float(value)
        except (TypeError, ValueError):
            return
        if self._length <= 0:
            return
        self.elapsed_label.configure(
            text=formatting.duration(fraction * self._length / 1000)
        )
        # Keyboard changes on the focused slider arrive here without a release
        # event, so apply them immediately. Pointer drags are handled on release.
        if not self._dragging:
            player = self._player()
            if player is not None:
                player.seek(fraction * self._length / 1000)

    def _seek_release(self, event=None) -> str:
        if not self._dragging:
            return "break"
        self._dragging = False
        player = self._player()
        if player is None or self._length <= 0:
            return "break"
        if event is not None:
            self._apply_seek_fraction(self._seek_fraction(event.x))
        try:
            fraction = float(self.seek_var.get())
        except (TypeError, ValueError):
            return "break"
        player.seek(fraction * self._length / 1000)
        return "break"

    def _volume_changed(self, value) -> None:
        if self._updating_volume:
            return
        try:
            volume = int(round(float(value)))
        except (TypeError, ValueError):
            return
        self._set_volume_value(volume)

    def _mute(self) -> None:
        player = self._player()
        if player is not None:
            player.toggle_mute()
            self._set_volume_value(player.volume)

    def _shuffle(self) -> None:
        if self._updating_shuffle:
            return
        player = self._player()
        if player is not None:
            enabled = player.toggle_shuffle()
            self.set_shuffle(enabled)
            self.app.player_bar.set_shuffle(enabled)

    def _repeat(self) -> None:
        player = self._player()
        if player is not None:
            mode = player.cycle_repeat()
            self.set_repeat(mode)
            self.app.player_bar.set_repeat(mode)

    # ------------------------------------------------------------------ queue
    def _toggle_queue(self) -> None:
        self.set_queue_visible(not self._queue_visible)

    def set_queue_visible(self, visible: bool) -> None:
        """Show or hide the queue panel, expanding the details when hidden."""
        self._queue_visible = bool(visible)
        self.app.db.set_setting("queue_visible", "1" if visible else "0")
        self._sync_queue_widgets()
        if self._queue_visible:
            self.refresh_queue()

    def _sync_queue_widgets(self) -> None:
        if not hasattr(self, "queue_toggle_button"):
            return
        self.queue_toggle_button.set_text(
            "Hide queue" if self._queue_visible else "Show queue"
        )
        if self._queue_visible:
            self._queue_card.grid()
            self._details_card.grid_configure(columnspan=1, padx=(24, 12))
        else:
            self._queue_card.grid_remove()
            self._details_card.grid_configure(columnspan=2, padx=(24, 24))

    def mark_queue_dirty(self) -> None:
        """Defer queue refresh while the player screen is hidden."""
        self._queue_dirty = True

    def _queue_row_spec(self, position: int, track: dict[str, Any],
                        index: int | None) -> tuple[tuple[str, ...], tuple[str, ...]]:
        is_playing = position == index
        tags = ("playing",) if is_playing else (
            "even" if position % 2 else "odd",
        )
        values = (
            "\u25b6" if is_playing else str(position + 1),
            str(track.get("title", "") or ""),
            str(track.get("artist", "") or ""),
            formatting.duration(track.get("duration", 0)),
        )
        return values, tags

    def _rebuild_queue_rows(self, queue: list[dict[str, Any]],
                            index: int | None) -> None:
        tree = self.queue_tree
        children = tree.get_children()
        if children:
            tree.delete(*children)
        row_ids: list[Any] = []
        row_keys: list[Any] = []
        for position, track in enumerate(queue):
            values, tags = self._queue_row_spec(position, track, index)
            tree.insert(
                "", "end", iid=str(position), values=values, tags=tags,
            )
            row_ids.append(track.get("id"))
            row_keys.append((values, tags))
        self._queue_row_ids = row_ids
        self._queue_row_keys = row_keys

    def refresh_queue(self, force: bool = False,
                      preserve_scroll: bool = False) -> None:
        if not force and not self.winfo_manager():
            self._queue_dirty = True
            return
        player = self._player()
        queue = list(player.queue) if player is not None else []
        index = player.index if player is not None else None
        signature = (
            tuple((t.get("id"), t.get("title"), t.get("artist"),
                   t.get("duration")) for t in queue),
            index,
        )
        if not force and signature == self._queue_signature:
            self._queue_dirty = False
            return
        previous = None
        previous_selection = None
        if preserve_scroll:
            try:
                previous = float(self.queue_tree.yview()[0])
            except (tk.TclError, IndexError):
                previous = None
            previous_selection = self._selected_index()
        self._queue_signature = signature
        self._queue_dirty = False

        new_ids = [track.get("id") for track in queue]
        new_specs = [
            self._queue_row_spec(position, track, index)
            for position, track in enumerate(queue)
        ]
        old_ids = self._queue_row_ids
        old_keys = self._queue_row_keys
        children = self.queue_tree.get_children()
        synced = len(children) == len(old_ids)
        appended = (
            synced and len(new_ids) > len(old_ids)
            and new_ids[:len(old_ids)] == old_ids
        )
        truncated = (
            synced and len(new_ids) <= len(old_ids)
            and old_ids[:len(new_ids)] == new_ids
        )
        full_rebuild = not (appended or truncated)
        if full_rebuild:
            self._rebuild_queue_rows(queue, index)
        else:
            keep = len(old_ids) if appended else len(new_ids)
            for position in range(keep):
                values, tags = new_specs[position]
                key = (values, tags)
                if position < len(old_keys) and old_keys[position] == key:
                    continue
                try:
                    self.queue_tree.item(
                        str(position), values=values, tags=tags,
                    )
                except tk.TclError:
                    full_rebuild = True
                    break
                if position < len(old_keys):
                    old_keys[position] = key
            if full_rebuild:
                self._rebuild_queue_rows(queue, index)
            elif appended:
                for position in range(len(old_ids), len(new_ids)):
                    values, tags = new_specs[position]
                    try:
                        self.queue_tree.insert(
                            "", "end", iid=str(position),
                            values=values, tags=tags,
                        )
                    except tk.TclError:
                        full_rebuild = True
                        break
                    old_keys.append((values, tags))
                self._queue_row_ids = new_ids
                if full_rebuild:
                    self._rebuild_queue_rows(queue, index)
            else:
                if len(new_ids) < len(old_ids):
                    try:
                        self.queue_tree.delete(*[
                            str(position)
                            for position in range(len(new_ids), len(old_ids))
                        ])
                    except tk.TclError:
                        self._rebuild_queue_rows(queue, index)
                del old_keys[len(new_ids):]
                self._queue_row_ids = new_ids

        if full_rebuild or preserve_scroll:
            if preserve_scroll:
                if previous is not None:
                    try:
                        self.queue_tree.update_idletasks()
                        self.queue_tree.yview_moveto(previous)
                    except tk.TclError:
                        pass
                if previous_selection is not None and queue:
                    target = min(previous_selection, len(queue) - 1)
                    try:
                        self.queue_tree.selection_set(str(target))
                    except tk.TclError:
                        pass
            elif index is not None and 0 <= index < len(queue):
                try:
                    self.queue_tree.see(str(index))
                except tk.TclError:
                    pass
        elif index is not None and 0 <= index < len(queue):
            try:
                self.queue_tree.see(str(index))
            except tk.TclError:
                pass
        self._update_queue_meta(queue)
        self._update_queue_controls()

    def _update_queue_meta(self, queue: list[dict[str, Any]]) -> None:
        if not queue:
            self.queue_meta.configure(
                text="Queue empty.",
            )
            return
        seconds = sum(float(t.get("duration") or 0) for t in queue)
        self.queue_meta.configure(
            text=f"{len(queue):,} songs \u00b7 {formatting.duration_long(seconds)}"
        )

    def _selected_index(self) -> int | None:
        selection = self.queue_tree.selection()
        if not selection:
            return None
        try:
            return int(selection[0])
        except (TypeError, ValueError):
            return None

    def _update_queue_controls(self) -> None:
        if not hasattr(self, "remove_button"):
            return
        player = self._player()
        queue = player.queue if player is not None else []
        index = player.index if player is not None else None
        selected = self._selected_index()
        can_remove = selected is not None and selected != index
        can_clear = bool(index is not None and index < len(queue) - 1)
        can_clear_previous = bool(index is not None and index > 0)
        for button, enabled in (
            (self.remove_button, can_remove),
            (self.clear_button, can_clear),
            (self.clear_queue_button, bool(queue or (player and player.current))),
            (self.clear_previous_button, can_clear_previous),
            (self.save_playlist_button, bool(queue)),
        ):
            button.state(["!disabled"] if enabled else ["disabled"])

    def _play_selected(self) -> None:
        player = self._player()
        if player is None:
            return
        index = self._selected_index()
        if index is None:
            queue = player.queue or []
            if not queue:
                return
            index = player.index if player.index is not None else 0
            index = max(0, min(int(index), len(queue) - 1))
        if player.play_index(index):
            self.refresh_queue(force=True)

    def _double_click(self, event) -> None:
        iid = self.queue_tree.identify_row(event.y)
        if not iid:
            return
        player = self._player()
        if player is not None and player.play_index(int(iid)):
            self.refresh_queue(force=True)

    def _remove_selected(self) -> None:
        index = self._selected_index()
        player = self._player()
        if player is None or index is None:
            return
        if player.index is not None and index == player.index:
            self.app.toast("The song that is playing can't be removed from the queue.")
            return
        track = player.queue[index]
        if player.remove_from_queue(index):
            self.refresh_queue(force=True, preserve_scroll=True)
            self.app.toast(f"Removed \u201c{track.get('title', 'song')}\u201d "
                           "from the queue.")

    def _clear_previous(self) -> None:
        player = self._player()
        if player is None:
            return
        removed = player.clear_previous()
        self.refresh_queue(force=True)
        if removed:
            self.app.toast(f"Removed {removed:,} earlier song"
                           f"{'' if removed == 1 else 's'} from the queue.")
        else:
            self.app.toast("There are no earlier songs to clear.")

    def _save_queue_playlist(self) -> None:
        self.app.save_queue_as_playlist()

    def _clear_upcoming(self) -> None:
        player = self._player()
        if player is None:
            return
        removed = player.clear_upcoming()
        self.refresh_queue(force=True)
        if removed:
            self.app.toast(f"Removed {removed:,} upcoming song"
                           f"{'' if removed == 1 else 's'} from the queue.")
        else:
            self.app.toast("There are no upcoming songs to clear.")

    def _clear_queue(self) -> None:
        player = self._player()
        if player is None:
            return
        removed = player.clear_queue()
        self.refresh_queue(force=True)
        if removed:
            self.app.toast(f"Cleared all {removed:,} song"
                           f"{'' if removed == 1 else 's'} from the queue.")
        else:
            self.app.toast("The queue is already empty.")

    def _show_in_library(self) -> None:
        index = self._selected_index()
        player = self._player()
        if player is None or index is None:
            return
        track = player.queue[index]
        if track.get("id") is not None:
            self.app.reveal_in_library(int(track["id"]))

    def _context_menu(self, event) -> None:
        iid = self.queue_tree.identify_row(event.y)
        if not iid:
            return
        self.queue_tree.selection_set(iid)
        self._update_queue_controls()
        menu = tk.Menu(
            self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
            activebackground=theme.SELECT, activeforeground=theme.TEXT,
            bd=1, relief="solid", font=theme.font(9),
        )
        menu.add_command(label="Play now", command=self._play_selected)
        menu.add_separator()
        menu.add_command(label="Show in library", command=self._show_in_library)
        index = self._selected_index()
        player = self._player()
        if index is not None and player is not None and index < len(player.queue):
            queued = player.queue[index]
            menu.add_command(
                label="Notes\u2026",
                command=lambda: self.app.edit_track_notes(queued),
            )
        menu.add_command(label="Remove from queue",
                         command=self._remove_selected)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
