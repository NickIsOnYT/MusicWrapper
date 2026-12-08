"""Plain now-playing bar fixed along the bottom of the window."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import ImageTk

from .. import artwork, formatting, theme


class PlayerBar(ttk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="Panel.TFrame", height=96)
        self.app = app
        self.grid_propagate(False)
        self.columnconfigure(0, minsize=280, weight=0)
        self.columnconfigure(1, weight=1)
        self.columnconfigure(2, minsize=280, weight=0)
        self.rowconfigure(1, weight=1)
        self._track_id: int | None = None
        self._empty_shown = False
        self._length = 0
        self._art_photo: ImageTk.PhotoImage | None = None
        self._dragging = False
        self._updating_seek = False
        self._updating_volume = False
        self._updating_shuffle = False
        self._build()
        self.set_track(None)
        self.set_volume(80)
        self.set_shuffle(False)
        self.set_repeat("off")

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        ttk.Separator(self, orient="horizontal").grid(
            row=0, column=0, columnspan=3, sticky="ew"
        )

        left = ttk.Frame(self, style="Panel.TFrame")
        left.grid(row=1, column=0, sticky="nsew", padx=(18, 8), pady=10)
        left.columnconfigure(1, weight=1)
        self.art_label = tk.Label(left, bg=theme.PANEL, bd=0)
        self.art_label.grid(row=0, column=0, rowspan=3, sticky="w")
        meta = ttk.Frame(left, style="Panel.TFrame")
        meta.grid(row=0, column=1, rowspan=3, sticky="ew", padx=(12, 0))
        self.title_label = ttk.Label(
            meta, text="Nothing playing", style="Panel.TLabel",
            font=theme.font(10, "bold"), width=30, anchor="w",
        )
        self.title_label.pack(anchor="w", fill="x")
        self.artist_label = ttk.Label(
            meta, text="Pick something from your library", style="PanelMuted.TLabel",
            width=34, anchor="w",
        )
        self.artist_label.pack(anchor="w", fill="x", pady=(2, 0))
        self.album_label = ttk.Label(
            meta, text="", style="PanelMuted.TLabel", width=34, anchor="w",
        )
        self.album_label.pack(anchor="w", fill="x")

        center = ttk.Frame(self, style="Panel.TFrame")
        center.grid(row=1, column=1, sticky="nsew", padx=8, pady=(7, 9))
        center.columnconfigure(0, weight=1)

        buttons = ttk.Frame(center, style="Panel.TFrame")
        buttons.grid(row=0, column=0)
        ttk.Button(buttons, text="\u23ee", width=4, style="Player.TButton",
                   command=self._previous).pack(side="left", padx=2)
        self.play_button = ttk.Button(buttons, text="\u25b6", width=5,
                                      style="Player.TButton", command=self._toggle)
        self.play_button.pack(side="left", padx=2)
        ttk.Button(buttons, text="\u23ed", width=4, style="Player.TButton",
                   command=self._next).pack(side="left", padx=2)

        seek_row = ttk.Frame(center, style="Panel.TFrame")
        seek_row.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        seek_row.columnconfigure(1, weight=1)
        self.elapsed_label = ttk.Label(seek_row, text="0:00", style="PanelMuted.TLabel",
                                       font=theme.mono(8), width=6, anchor="e")
        self.elapsed_label.grid(row=0, column=0, padx=(0, 8))
        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek = ttk.Scale(
            seek_row, from_=0.0, to=1.0, orient="horizontal",
            variable=self.seek_var, command=self._seek_changed,
        )
        self.seek.grid(row=0, column=1, sticky="ew")
        self.seek.bind("<ButtonPress-1>", self._seek_press)
        self.seek.bind("<ButtonRelease-1>", self._seek_release)
        self.total_label = ttk.Label(seek_row, text="0:00", style="PanelMuted.TLabel",
                                     font=theme.mono(8), width=6, anchor="w")
        self.total_label.grid(row=0, column=2, padx=(8, 0))

        tools = ttk.Frame(self, style="Panel.TFrame")
        tools.grid(row=1, column=2, sticky="e", padx=(8, 18))
        self.shuffle_var = tk.BooleanVar(value=False)
        self.shuffle_button = ttk.Checkbutton(
            tools, text="Shuffle", variable=self.shuffle_var,
            style="Player.TCheckbutton", command=self._shuffle,
        )
        self.shuffle_button.pack(side="left", padx=(0, 6))
        self.repeat_button = ttk.Button(tools, text="Repeat: off", style="Player.TButton",
                                        command=self._repeat)
        self.repeat_button.pack(side="left", padx=(0, 10))

        ttk.Label(tools, text="Volume", style="PanelMuted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        self.volume_var = tk.DoubleVar(value=80.0)
        self.volume = ttk.Scale(
            tools, from_=0.0, to=100.0, orient="horizontal", length=90,
            variable=self.volume_var, command=self._volume_changed,
        )
        self.volume.pack(side="left")
        self.mute_button = ttk.Button(tools, text="Mute", style="Player.TButton",
                                      command=self._mute)
        self.mute_button.pack(side="left", padx=(6, 0))

    # ------------------------------------------------------------------ public
    def set_track(self, track: dict[str, Any] | None) -> None:
        new_id = track.get("id") if track else None
        if new_id == self._track_id and (track is not None or self._empty_shown):
            return
        self._track_id = new_id
        self._empty_shown = track is None
        if track is None:
            self.title_label.configure(text="Nothing playing")
            self.artist_label.configure(text="Pick something from your library")
            self.album_label.configure(text="")
        else:
            self.title_label.configure(text=str(track.get("title", "Unknown")))
            self.artist_label.configure(text=str(track.get("artist", "")))
            album = str(track.get("album", ""))
            self.album_label.configure(text="" if album == "Unknown Album" else album)
        photo = artwork.cover_photo(
            track.get("art_key") if track else None, 56, self.art_label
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

    def set_playing(self, playing: bool) -> None:
        self.play_button.configure(text="\u23f8" if playing else "\u25b6")

    def set_volume(self, volume: int, update_player: bool = True) -> None:
        self._updating_volume = True
        try:
            self.volume_var.set(float(volume))
        finally:
            self._updating_volume = False
        self._update_mute_label(int(volume))

    def set_shuffle(self, shuffle: bool) -> None:
        self._updating_shuffle = True
        try:
            self.shuffle_var.set(bool(shuffle))
        finally:
            self._updating_shuffle = False

    def set_repeat(self, mode: str) -> None:
        self.repeat_button.configure(text=f"Repeat: {mode}")

    def update_progress(self, position: int, length: int) -> None:
        self._length = length
        if self._dragging:
            return
        self._updating_seek = True
        try:
            self.seek_var.set(position / length if length > 0 else 0.0)
        finally:
            self._updating_seek = False
        self.elapsed_label.configure(text=formatting.duration(position / 1000))
        self.total_label.configure(text=formatting.duration(length / 1000))

    def set_error(self, message: str) -> None:
        self.title_label.configure(text="Playback unavailable")
        self.artist_label.configure(text=message)
        self.album_label.configure(text="")

    # ------------------------------------------------------------------ actions
    def _player(self):
        return self.app.player

    def _update_mute_label(self, volume: int) -> None:
        if hasattr(self, "mute_button"):
            self.mute_button.configure(text="Unmute" if volume <= 0 else "Mute")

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

    def _seek_press(self, _event=None) -> None:
        self._dragging = True

    def _seek_changed(self, value) -> None:
        if self._updating_seek or self._length <= 0:
            return
        try:
            preview = float(value) * self._length
        except (TypeError, ValueError):
            return
        self.elapsed_label.configure(text=formatting.duration(preview / 1000))

    def _seek_release(self, _event=None) -> None:
        self._dragging = False
        player = self._player()
        if player is None or self._length <= 0:
            return
        try:
            fraction = float(self.seek_var.get())
        except (TypeError, ValueError):
            return
        player.seek(fraction * self._length / 1000)

    def _volume_changed(self, value) -> None:
        if self._updating_volume:
            return
        try:
            volume = int(round(float(value)))
        except (TypeError, ValueError):
            return
        self._update_mute_label(volume)
        player = self._player()
        if player is not None:
            player.set_volume(volume)

    def _mute(self) -> None:
        player = self._player()
        if player is not None:
            player.toggle_mute()
            self.set_volume(player.volume)

    def _shuffle(self) -> None:
        if self._updating_shuffle:
            return
        player = self._player()
        if player is None:
            return
        desired = bool(self.shuffle_var.get())
        if player.shuffle != desired:
            player.toggle_shuffle()

    def _repeat(self) -> None:
        player = self._player()
        if player is not None:
            self.set_repeat(player.cycle_repeat())
