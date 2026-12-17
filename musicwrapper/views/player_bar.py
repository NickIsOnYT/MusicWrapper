"""Plain now-playing bar fixed along the bottom of the window."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import ImageTk

from .. import artwork, formatting, icons, theme
from ..ui_controls import PercentEditor, RoundButton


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
        self._track_signature: Any = None
        self._empty_shown = False
        self._length = 0
        self._art_photo: ImageTk.PhotoImage | None = None
        self._dragging = False
        self._updating_seek = False
        self._updating_volume = False
        self._updating_shuffle = False
        self._expanded = False
        self._icons: dict[tuple[str, int, str | None], ImageTk.PhotoImage] = {}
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
        left.grid(row=1, column=0, sticky="nsew", padx=(18, 8), pady=6)
        left.columnconfigure(1, weight=1)
        left.rowconfigure(0, weight=1)
        self.art_label = tk.Label(left, bg=theme.PANEL, bd=0)
        self.art_label.grid(row=0, column=0, sticky="ns")
        meta = ttk.Frame(left, style="Panel.TFrame")
        meta.grid(row=0, column=1, sticky="ew", padx=(12, 0))
        self.title_label = ttk.Label(
            meta, text="Nothing playing", style="Panel.TLabel",
            font=theme.font(10, "bold"), wraplength=180, justify="left",
            anchor="w",
        )
        self.title_label.pack(anchor="w", fill="x")
        self.artist_label = ttk.Label(
            meta, text="", style="PanelMuted.TLabel", wraplength=180,
            justify="left", anchor="w",
        )
        self.artist_label.pack(anchor="w", fill="x", pady=(2, 0))
        self.album_label = ttk.Label(
            meta, text="", style="PanelMuted.TLabel", wraplength=180,
            justify="left", anchor="w",
        )
        self.album_label.pack(anchor="w", fill="x")

        center = ttk.Frame(self, style="Panel.TFrame")
        center.grid(row=1, column=1, sticky="nsew", padx=(8, 2), pady=(7, 9))
        center.columnconfigure(0, weight=1)

        buttons = ttk.Frame(center, style="Panel.TFrame")
        buttons.grid(row=0, column=0)
        previous = RoundButton(
            buttons, icon=self._icon("previous", 20), command=self._previous,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        previous.pack(side="left", padx=2)
        self.play_button = RoundButton(
            buttons, icon=self._icon("play", 24), command=self._toggle,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.play_button.pack(side="left", padx=2)
        nxt = RoundButton(
            buttons, icon=self._icon("next", 20), command=self._next,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        nxt.pack(side="left", padx=2)

        seek_row = ttk.Frame(center, style="Panel.TFrame")
        seek_row.grid(row=1, column=0, sticky="ew", pady=(6, 0))
        seek_row.columnconfigure(1, weight=1)
        self.elapsed_label = ttk.Label(seek_row, text="0:00", style="PanelMuted.TLabel",
                                       font=theme.mono(8), width=6, anchor="center")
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
        self.total_label = ttk.Label(seek_row, text="0:00", style="PanelMuted.TLabel",
                                     font=theme.mono(8), width=6, anchor="center")
        self.total_label.grid(row=0, column=2, padx=(8, 0), sticky="ns")

        tools = ttk.Frame(self, style="Panel.TFrame")
        tools.grid(row=1, column=2, sticky="e", padx=(2, 18))
        self.shuffle_button = RoundButton(
            tools, icon=self._icon("shuffle", 20), command=self._shuffle,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.shuffle_button.pack(side="left", padx=(0, 4))
        self.repeat_button = RoundButton(
            tools, icon=self._icon("repeat", 20), command=self._repeat,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.repeat_button.pack(side="left", padx=(0, 10))

        self.volume_var = tk.DoubleVar(value=80.0)
        volume_panel = ttk.Frame(tools, style="Panel.TFrame")
        volume_panel.pack(side="left")
        volume_panel.grid_columnconfigure(0, weight=1)
        volume_header = ttk.Frame(volume_panel, style="Panel.TFrame")
        volume_header.grid(row=0, column=0, sticky="ew", pady=(0, 2))
        volume_header.grid_columnconfigure(0, weight=1)
        self.mute_button = RoundButton(
            volume_header, icon=self._icon("volume", 20), command=self._mute,
            kind="icon", surface=theme.PANEL, radius=7, pad_x=2, pad_y=2,
        )
        self.mute_button.grid(row=0, column=0, sticky="w")
        self.volume_label = ttk.Label(
            volume_header, text="80%", style="PanelMuted.TLabel",
            font=theme.mono(8), width=4, anchor="e",
        )
        self.volume_label.grid(row=0, column=1, sticky="e")
        self.volume = ttk.Scale(
            volume_panel, from_=0.0, to=100.0, orient="horizontal", length=150,
            variable=self.volume_var, command=self._volume_changed,
        )
        self.volume.grid(row=1, column=0, sticky="ew", padx=(4, 0))
        self._volume_editor = PercentEditor(
            self.volume_label, lambda: self.volume_var.get(),
            self._set_volume_value, font=theme.mono(8), host=volume_panel,
        )

        self.expand_button = RoundButton(
            tools, icon=self._icon("expand", 26), command=self._expand,
            kind="icon", surface=theme.PANEL, radius=10,
        )
        self.expand_button.pack(side="left", padx=(10, 0))

        # Right-click the slider, percentage or speaker to restore full volume.
        for widget in (self.volume, self.volume_label, self.mute_button):
            widget.bind("<Button-3>", self._reset_volume)
            widget.bind("<Button-2>", self._reset_volume)

    # ------------------------------------------------------------------ icons
    def _icon(self, name: str, size: int = 18,
              color: str | None = None) -> ImageTk.PhotoImage:
        colour = color or theme.ICON
        key = (name, int(size), colour)
        photo = icons.photo(self, name, size, colour)
        self._icons[key] = photo
        return photo

    # ------------------------------------------------------------------ public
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
        self._empty_shown = track is None
        if track is None:
            self.title_label.configure(text="Nothing playing")
            self.artist_label.configure(text="")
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
        self.play_button.set_icon(
            self._icon("pause" if playing else "play", 24)
        )

    def set_volume(self, volume: int, update_player: bool = True) -> None:
        self._updating_volume = True
        try:
            self.volume_var.set(float(volume))
        finally:
            self._updating_volume = False
        self._update_volume_icon(int(volume))
        self._update_volume_label(int(volume))

    def set_shuffle(self, shuffle: bool) -> None:
        self._updating_shuffle = True
        try:
            enabled = bool(shuffle)
            self.shuffle_button.set_icon(
                self._icon("shuffle_active" if enabled else "shuffle", 20)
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
        self.repeat_button.set_icon(self._icon(name, 20))
        self.repeat_button.set_kind("icon_active" if mode != "off" else "icon")

    def set_expanded(self, expanded: bool) -> None:
        self._expanded = bool(expanded)
        self.expand_button.set_icon(
            self._icon("collapse" if self._expanded else "expand", 26)
        )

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

    def _update_volume_icon(self, volume: int) -> None:
        if not hasattr(self, "mute_button"):
            return
        if volume <= 0:
            name = "volume_mute"
        elif volume < 45:
            name = "volume_low"
        else:
            name = "volume"
        self.mute_button.set_icon(self._icon(name, 20))

    def _update_volume_label(self, volume: int) -> None:
        if not hasattr(self, "volume_label"):
            return
        value = max(0, min(100, int(volume)))
        self.volume_label.configure(text=f"{value}%")

    def _set_volume_value(self, volume: int) -> None:
        value = max(0, min(100, int(volume)))
        player = self._player()
        if player is not None:
            player.set_volume(value)
            value = int(player.volume)
        self.set_volume(value)
        screen = getattr(self.app, "player_screen", None)
        if screen is not None:
            try:
                screen.set_volume(value)
            except tk.TclError:
                pass

    def _reset_volume(self, _event=None) -> str:
        """Right-click gesture: return the volume to 100%."""
        player = self._player()
        if player is not None:
            self._set_volume_value(100)
        else:
            self.set_volume(100)
        return "break"

    def _toggle(self) -> None:
        player = self._player()
        if player is not None:
            player.toggle()

    def _expand(self) -> None:
        self.app.toggle_player_screen()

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
            self.set_shuffle(player.toggle_shuffle())

    def _repeat(self) -> None:
        player = self._player()
        if player is not None:
            self.set_repeat(player.cycle_repeat())
