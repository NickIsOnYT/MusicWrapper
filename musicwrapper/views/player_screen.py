"""Full-size now-playing screen with transport controls and playlists."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import ImageTk

from .. import artwork, formatting, icons, theme
from ..ui_controls import RoundButton
from ..ui_dialogs import ask_confirm, ask_string

PLAYLIST_COLUMNS = ("num", "title", "artist", "time")
PLAYLIST_HEADINGS = {"num": "#", "title": "Title", "artist": "Artist", "time": "Time"}
PLAYLIST_WIDTHS = {"num": 38, "title": 240, "artist": 170, "time": 56}


class PlayerScreen(ttk.Frame):
    """The in-window expanded player, shown when the bar arrow is clicked."""

    ART_SIZE = 240

    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._track_id: int | None = None
        self._empty_shown = False
        self._length = 0
        self._dragging = False
        self._updating_seek = False
        self._updating_volume = False
        self._updating_shuffle = False
        self._icons: dict[tuple[str, int, str | None], ImageTk.PhotoImage] = {}
        self._art_photo: ImageTk.PhotoImage | None = None
        self._playlist_id: int | None = None
        self._playlists: list[dict[str, Any]] = []
        self._playlist_tracks: list[dict[str, Any]] = []
        self._build()
        self.refresh_playlists()
        self.set_track(None)
        self.set_volume(80)
        self.set_shuffle(False)
        self.set_repeat("off")

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        self.grid_rowconfigure(1, weight=1)
        self.grid_columnconfigure(0, weight=5)
        self.grid_columnconfigure(1, weight=4)

        header = ttk.Frame(self, style="TFrame")
        header.grid(row=0, column=0, columnspan=2, sticky="ew",
                    padx=24, pady=(16, 12))
        header.grid_columnconfigure(0, weight=1)
        ttk.Label(header, text="Now playing", style="Heading.TLabel").grid(
            row=0, column=0, sticky="w"
        )
        self.back_button = RoundButton(
            header, text="Back to library",
            icon=self._icon("collapse", 16),
            command=self.app.hide_player_screen, kind="normal",
            surface=theme.BG, radius=8,
        )
        self.back_button.grid(row=0, column=1, sticky="e")

        self._build_details()
        self._build_playlists()

    def _build_details(self) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=22)
        card.grid(row=1, column=0, sticky="nsew", padx=(24, 12), pady=(0, 20))
        card.grid_columnconfigure(0, weight=1)

        self.art_label = tk.Label(card, bg=theme.PANEL, bd=0)
        self.art_label.grid(row=0, column=0, pady=(0, 16))

        self.title_label = ttk.Label(
            card, text="Nothing playing", style="Card.TLabel",
            font=theme.font(17, "bold", display=True), anchor="center",
            justify="center", wraplength=440,
        )
        self.title_label.grid(row=1, column=0, sticky="ew")
        self.artist_label = ttk.Label(
            card, text="", style="CardMuted.TLabel",
            font=theme.font(11), anchor="center", justify="center",
            wraplength=440,
        )
        self.artist_label.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        self.album_label = ttk.Label(
            card, text="", style="CardMuted.TLabel",
            font=theme.font(9), anchor="center", justify="center",
            wraplength=440,
        )
        self.album_label.grid(row=3, column=0, sticky="ew", pady=(2, 12))

        seek_row = ttk.Frame(card, style="Card.TFrame")
        seek_row.grid(row=4, column=0, sticky="ew")
        seek_row.grid_columnconfigure(1, weight=1)
        self.elapsed_label = ttk.Label(
            seek_row, text="0:00", style="CardMuted.TLabel",
            font=theme.mono(9), width=6, anchor="e",
        )
        self.elapsed_label.grid(row=0, column=0, padx=(0, 8))
        self.seek_var = tk.DoubleVar(value=0.0)
        self.seek = ttk.Scale(
            seek_row, from_=0.0, to=1.0, orient="horizontal",
            variable=self.seek_var, command=self._seek_changed,
        )
        self.seek.grid(row=0, column=1, sticky="ew")
        self.seek.bind("<ButtonPress-1>", self._seek_press)
        self.seek.bind("<ButtonRelease-1>", self._seek_release)
        self.total_label = ttk.Label(
            seek_row, text="0:00", style="CardMuted.TLabel",
            font=theme.mono(9), width=6, anchor="w",
        )
        self.total_label.grid(row=0, column=2, padx=(8, 0))

        buttons = ttk.Frame(card, style="Card.TFrame")
        buttons.grid(row=5, column=0, pady=(14, 12))
        self.shuffle_button = RoundButton(
            buttons, icon=self._icon("shuffle", 22), command=self._shuffle,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.shuffle_button.pack(side="left", padx=5)
        previous = RoundButton(
            buttons, icon=self._icon("previous", 24), command=self._previous,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        previous.pack(side="left", padx=5)
        self.play_button = RoundButton(
            buttons, icon=self._icon("play", 32), command=self._toggle,
            kind="icon", surface=theme.PANEL, radius=10,
        )
        self.play_button.pack(side="left", padx=7)
        nxt = RoundButton(
            buttons, icon=self._icon("next", 24), command=self._next,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        nxt.pack(side="left", padx=5)
        self.repeat_button = RoundButton(
            buttons, icon=self._icon("repeat", 22), command=self._repeat,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.repeat_button.pack(side="left", padx=5)

        volume_row = ttk.Frame(card, style="Card.TFrame")
        volume_row.grid(row=6, column=0)
        self.volume_var = tk.DoubleVar(value=80.0)
        self.mute_button = RoundButton(
            volume_row, icon=self._icon("volume", 20), command=self._mute,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.mute_button.pack(side="left", padx=(0, 6))
        self.volume = ttk.Scale(
            volume_row, from_=0.0, to=100.0, orient="horizontal", length=170,
            variable=self.volume_var, command=self._volume_changed,
        )
        self.volume.pack(side="left")
        self.volume_label = ttk.Label(
            volume_row, text="80%", style="CardMuted.TLabel",
            font=theme.mono(9), width=4, anchor="e",
        )
        self.volume_label.pack(side="left", padx=(6, 0))
        for widget in (self.volume, self.volume_label, self.mute_button):
            widget.bind("<Button-3>", self._reset_volume)
            widget.bind("<Button-2>", self._reset_volume)

    def _build_playlists(self) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=18)
        card.grid(row=1, column=1, sticky="nsew", padx=(12, 24), pady=(0, 20))
        card.grid_columnconfigure(0, weight=1)
        card.grid_rowconfigure(3, weight=1)

        top = ttk.Frame(card, style="Card.TFrame")
        top.grid(row=0, column=0, sticky="ew")
        top.grid_columnconfigure(0, weight=1)
        ttk.Label(
            top, text="Playlists", style="CardTitle.TLabel",
            font=theme.font(13, "bold", display=True),
        ).grid(row=0, column=0, sticky="w")
        self.new_button = RoundButton(
            top, text="New", icon=self._icon("plus", 14, theme.WHITE),
            command=self._new_playlist, kind="accent",
            surface=theme.PANEL, radius=8,
        )
        self.new_button.grid(row=0, column=1, sticky="e")

        selector = ttk.Frame(card, style="Card.TFrame")
        selector.grid(row=1, column=0, sticky="ew", pady=(10, 4))
        selector.grid_columnconfigure(0, weight=1)
        self.playlist_var = tk.StringVar()
        self.playlist_box = ttk.Combobox(
            selector, textvariable=self.playlist_var, state="readonly",
        )
        self.playlist_box.grid(row=0, column=0, sticky="ew")
        self.playlist_box.bind("<<ComboboxSelected>>", self._playlist_selected)
        self.rename_button = RoundButton(
            selector, icon=self._icon("edit", 16), command=self._rename_playlist,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.rename_button.grid(row=0, column=1, padx=(6, 2))
        self.delete_button = RoundButton(
            selector, icon=self._icon("trash", 16), command=self._delete_playlist,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.delete_button.grid(row=0, column=2)

        self.playlist_meta = ttk.Label(
            card, text="", style="CardMuted.TLabel", font=theme.font(8),
        )
        self.playlist_meta.grid(row=2, column=0, sticky="w", pady=(2, 8))

        tree_frame = ttk.Frame(card, style="Card.TFrame")
        tree_frame.grid(row=3, column=0, sticky="nsew")
        tree_frame.grid_rowconfigure(0, weight=1)
        tree_frame.grid_columnconfigure(0, weight=1)
        self.playlist_tree = ttk.Treeview(
            tree_frame, columns=PLAYLIST_COLUMNS, show="headings",
            selectmode="browse",
        )
        self.playlist_tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(
            tree_frame, orient="vertical", command=self.playlist_tree.yview
        )
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.playlist_tree.configure(yscrollcommand=scrollbar.set)
        for column in PLAYLIST_COLUMNS:
            anchor = "e" if column == "time" else ("center" if column == "num" else "w")
            self.playlist_tree.heading(column, text=PLAYLIST_HEADINGS[column],
                                       anchor=anchor)
            self.playlist_tree.column(
                column, width=PLAYLIST_WIDTHS[column], minwidth=32,
                stretch=column in {"title", "artist"}, anchor=anchor,
            )
        self.playlist_tree.tag_configure(
            "odd", background=theme.PANEL, foreground=theme.TEXT
        )
        self.playlist_tree.tag_configure(
            "even", background=theme.ROW_ALT, foreground=theme.TEXT
        )
        self.playlist_tree.tag_configure("playing", foreground=theme.ACCENT_HOVER)
        self.playlist_tree.bind("<Double-1>", self._double_click)
        self.playlist_tree.bind("<Return>", lambda _e: self._play_selected())
        self.playlist_tree.bind("<Delete>", lambda _e: self._remove_selected())
        self.playlist_tree.bind("<<TreeviewSelect>>",
                                lambda _e: self._update_playlist_controls())
        self.playlist_tree.bind("<Button-3>", self._context_menu)

        footer = ttk.Frame(card, style="Card.TFrame")
        footer.grid(row=4, column=0, sticky="ew", pady=(10, 0))
        self.play_selected_button = RoundButton(
            footer, text="Play", icon=self._icon("play", 14),
            command=self._play_selected, kind="accent",
            surface=theme.PANEL, radius=8,
        )
        self.play_selected_button.pack(side="left")
        self.add_current_button = RoundButton(
            footer, text="Add current", icon=self._icon("plus", 14),
            command=self._add_current, kind="normal",
            surface=theme.PANEL, radius=8,
        )
        self.add_current_button.pack(side="left", padx=(8, 0))

        self.down_button = RoundButton(
            footer, icon=self._icon("arrow_down", 16),
            command=lambda: self._move_selected(1), kind="icon",
            surface=theme.PANEL, radius=8,
        )
        self.down_button.pack(side="right", padx=(4, 0))
        self.up_button = RoundButton(
            footer, icon=self._icon("arrow_up", 16),
            command=lambda: self._move_selected(-1), kind="icon",
            surface=theme.PANEL, radius=8,
        )
        self.up_button.pack(side="right", padx=(4, 0))
        self.remove_button = RoundButton(
            footer, icon=self._icon("trash", 16), command=self._remove_selected,
            kind="icon", surface=theme.PANEL, radius=8,
        )
        self.remove_button.pack(side="right", padx=(8, 0))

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
        if new_id == self._track_id and (track is not None or self._empty_shown):
            return
        self._track_id = new_id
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
        if hasattr(self, "playlist_tree"):
            self._render_playlist()

    def set_playing(self, playing: bool) -> None:
        self.play_button.set_icon(
            self._icon("pause" if playing else "play", 32)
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
        self.mute_button.set_icon(self._icon(name, 20))

    def _update_volume_label(self, volume: int) -> None:
        if not hasattr(self, "volume_label"):
            return
        self.volume_label.configure(text=f"{max(0, min(100, int(volume)))}%")

    def _reset_volume(self, _event=None) -> str:
        player = self._player()
        if player is not None:
            player.set_volume(100)
            self.set_volume(player.volume)
            self.app.player_bar.set_volume(player.volume)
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
        self._update_volume_icon(volume)
        self._update_volume_label(volume)
        player = self._player()
        if player is not None:
            player.set_volume(volume)
            self.app.player_bar.set_volume(player.volume)

    def _mute(self) -> None:
        player = self._player()
        if player is not None:
            player.toggle_mute()
            self.set_volume(player.volume)
            self.app.player_bar.set_volume(player.volume)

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

    # ------------------------------------------------------------------ playlists
    def refresh_playlists(self, select_id: int | None = None) -> None:
        self._playlists = self.app.db.playlists()
        names = [str(item.get("name") or "Playlist") for item in self._playlists]
        self.playlist_box.configure(values=names)
        ids = {int(item["id"]) for item in self._playlists}

        target: int | None
        if select_id is not None and int(select_id) in ids:
            target = int(select_id)
        elif self._playlist_id in ids:
            target = self._playlist_id
        elif self._playlists:
            target = int(self._playlists[0]["id"])
        else:
            target = None

        self._playlist_id = target
        if target is None:
            self.playlist_var.set("")
            self._playlist_tracks = []
            self._render_playlist()
            self._update_playlist_meta()
        else:
            item = next(p for p in self._playlists if int(p["id"]) == target)
            self.playlist_var.set(str(item.get("name") or "Playlist"))
            self._load_playlist(target)
        self._update_playlist_controls()

    def select_playlist(self, playlist_id: int | None) -> None:
        self.refresh_playlists(select_id=playlist_id)

    def selected_playlist_id(self) -> int | None:
        return self._playlist_id

    def _playlist_selected(self, _event=None) -> None:
        index = self.playlist_box.current()
        if index < 0 or index >= len(self._playlists):
            return
        self._playlist_id = int(self._playlists[index]["id"])
        self._load_playlist(self._playlist_id)
        self._update_playlist_controls()

    def _load_playlist(self, playlist_id: int | None) -> None:
        if playlist_id is None:
            self._playlist_tracks = []
        else:
            self._playlist_tracks = self.app.db.playlist_tracks(int(playlist_id))
        self._render_playlist()
        self._update_playlist_meta()
        self._update_playlist_controls()

    def _render_playlist(self) -> None:
        if not hasattr(self, "playlist_tree"):
            return
        self.playlist_tree.delete(*self.playlist_tree.get_children())
        playing_id = None
        player = self.app.player
        if player is not None and player.current:
            playing_id = player.current.get("id")
        for index, track in enumerate(self._playlist_tracks):
            is_playing = track.get("id") == playing_id
            tags = ["even" if index % 2 else "odd"]
            if is_playing:
                tags.append("playing")
            self.playlist_tree.insert(
                "", "end", iid=str(track["id"]),
                values=(
                    "\u25b6" if is_playing else str(index + 1),
                    track.get("title", ""), track.get("artist", ""),
                    formatting.duration(track.get("duration", 0)),
                ),
                tags=tuple(tags),
            )

    def _update_playlist_meta(self) -> None:
        if not hasattr(self, "playlist_meta"):
            return
        if self._playlist_id is None:
            self.playlist_meta.configure(
                text="Create a playlist to collect songs from your library."
            )
            return
        item = next(
            (p for p in self._playlists if int(p["id"]) == self._playlist_id),
            None,
        )
        count = len(self._playlist_tracks)
        if count == 0:
            self.playlist_meta.configure(
                text="Empty \u00b7 add songs from your library or the button below."
            )
            return
        seconds = sum(float(t.get("duration") or 0) for t in self._playlist_tracks)
        name = item.get("name") if item else "Playlist"
        self.playlist_meta.configure(
            text=f"{name} \u00b7 {count:,} songs \u00b7 "
                 f"{formatting.duration_long(seconds)}"
        )

    def _update_playlist_controls(self) -> None:
        if not hasattr(self, "play_selected_button"):
            return
        has_playlist = self._playlist_id is not None
        has_tracks = bool(self._playlist_tracks)
        try:
            has_selection = bool(self.playlist_tree.selection())
        except tk.TclError:
            has_selection = False

        for button, enabled in (
            (self.rename_button, has_playlist),
            (self.delete_button, has_playlist),
            (self.add_current_button, has_playlist),
            (self.play_selected_button, has_tracks),
            (self.remove_button, has_selection),
            (self.up_button, has_selection),
            (self.down_button, has_selection),
        ):
            button.state(["!disabled"] if enabled else ["disabled"])

    def _selected_index(self) -> int | None:
        selection = self.playlist_tree.selection()
        if not selection:
            return None
        try:
            track_id = int(selection[0])
        except (TypeError, ValueError):
            return None
        return next(
            (i for i, track in enumerate(self._playlist_tracks)
             if track.get("id") == track_id),
            None,
        )

    def _select_playlist_track(self, track_id: Any) -> None:
        iid = str(track_id)
        try:
            if self.playlist_tree.exists(iid):
                self.playlist_tree.selection_set(iid)
                self.playlist_tree.focus(iid)
                self.playlist_tree.see(iid)
        except tk.TclError:
            pass

    def _playlist_name(self) -> str:
        item = next(
            (p for p in self._playlists if int(p["id"]) == self._playlist_id),
            None,
        )
        return str(item.get("name")) if item else "the playlist"

    def _play_selected(self) -> None:
        if not self._playlist_tracks:
            return
        index = self._selected_index()
        if index is None:
            index = 0
        self.app.play_tracks(list(self._playlist_tracks), index)

    def _double_click(self, event) -> None:
        iid = self.playlist_tree.identify_row(event.y)
        if not iid:
            return
        index = next(
            (i for i, track in enumerate(self._playlist_tracks)
             if str(track.get("id")) == iid),
            None,
        )
        if index is not None:
            self.app.play_tracks(list(self._playlist_tracks), index)

    def _new_playlist(self) -> None:
        name = ask_string(
            self.app.root, "New playlist", "Name for the new playlist:",
            "New playlist", "Create",
        )
        if not name:
            return
        playlist_id = self.app.db.create_playlist(name)
        self.refresh_playlists(select_id=playlist_id)
        self.app.toast(f"Created playlist \u201c{name}\u201d.")

    def _rename_playlist(self) -> None:
        if self._playlist_id is None:
            return
        current = self._playlist_name()
        name = ask_string(
            self.app.root, "Rename playlist", "New name for this playlist:",
            current, "Rename",
        )
        if not name or name == current:
            return
        if self.app.db.rename_playlist(self._playlist_id, name):
            self.refresh_playlists(select_id=self._playlist_id)
            self.app.toast(f"Renamed playlist to \u201c{name}\u201d.")

    def _delete_playlist(self) -> None:
        if self._playlist_id is None:
            return
        name = self._playlist_name()
        confirmed = ask_confirm(
            self.app.root, "Delete playlist",
            f"Delete the playlist \u201c{name}\u201d?\n\n"
            "The songs stay in your library.",
            confirm_text="Delete playlist",
        )
        if not confirmed:
            return
        self.app.db.delete_playlist(self._playlist_id)
        self.refresh_playlists()
        self.app.toast(f"Deleted playlist \u201c{name}\u201d.")

    def _add_current(self) -> None:
        if self._playlist_id is None:
            self.app.toast("Create or select a playlist first.")
            return
        player = self._player()
        if player is None or not player.current:
            self.app.toast("Nothing is playing right now.")
            return
        track = player.current
        track_id = track.get("id")
        if track_id is None:
            self.app.toast("That song is not in your library.")
            return
        if self.app.db.add_to_playlist(self._playlist_id, int(track_id)):
            playlist_id = self._playlist_id
            self.refresh_playlists(select_id=playlist_id)
            self._select_playlist_track(track_id)
            self.app.refresh_playlist_views()
            self.app.toast(f"Added \u201c{track.get('title', 'song')}\u201d to "
                           f"{self._playlist_name()}.")
        else:
            self.app.toast("That song is already in this playlist.")

    def _remove_selected(self) -> None:
        index = self._selected_index()
        if index is None or self._playlist_id is None:
            return
        track = self._playlist_tracks[index]
        if self.app.db.remove_from_playlist(self._playlist_id, int(track["id"])):
            playlist_id = self._playlist_id
            self.refresh_playlists(select_id=playlist_id)
            self.app.refresh_playlist_views()
            self.app.toast(f"Removed \u201c{track.get('title', 'song')}\u201d "
                           "from the playlist.")

    def _move_selected(self, direction: int) -> None:
        index = self._selected_index()
        if index is None or self._playlist_id is None:
            return
        track = self._playlist_tracks[index]
        if self.app.db.move_playlist_track(
            self._playlist_id, int(track["id"]), direction
        ):
            playlist_id = self._playlist_id
            self.refresh_playlists(select_id=playlist_id)
            self._select_playlist_track(track["id"])

    def _show_in_library(self) -> None:
        index = self._selected_index()
        if index is None:
            return
        track = self._playlist_tracks[index]
        self.app.reveal_in_library(int(track["id"]))

    def _context_menu(self, event) -> None:
        iid = self.playlist_tree.identify_row(event.y)
        if not iid:
            return
        self.playlist_tree.selection_set(iid)
        self._update_playlist_controls()
        menu = tk.Menu(
            self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
            activebackground=theme.SELECT, activeforeground=theme.TEXT,
            bd=1, relief="solid", font=theme.font(9),
        )
        menu.add_command(label="Play", command=self._play_selected)
        menu.add_command(
            label="Play next", command=self._play_next_selected
        )
        menu.add_separator()
        menu.add_command(label="Move up", command=lambda: self._move_selected(-1))
        menu.add_command(label="Move down", command=lambda: self._move_selected(1))
        menu.add_separator()
        menu.add_command(label="Show in library", command=self._show_in_library)
        menu.add_command(label="Remove from playlist",
                         command=self._remove_selected)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def _play_next_selected(self) -> None:
        index = self._selected_index()
        if index is None:
            return
        self.app.play_next(self._playlist_tracks[index])
