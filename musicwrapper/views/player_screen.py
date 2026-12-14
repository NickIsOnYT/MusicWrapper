"""Full-size now-playing screen with transport controls and the play queue."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk
from typing import Any

from PIL import ImageTk

from .. import artwork, formatting, icons, theme
from ..ui_controls import RoundButton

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
        self._updating_shuffle = False
        self._queue_signature: Any = None
        self._icons: dict[tuple[str, int, str | None], ImageTk.PhotoImage] = {}
        self._art_photo: ImageTk.PhotoImage | None = None
        self._position = 0
        self._playing = False
        self._viz_enabled = self._setting_flag("visualizer_enabled", "0")
        self._viz_visible = self._setting_flag("visualizer_visible", "0")
        self._viz_after: str | None = None
        self._viz_phase = 0.0
        self._build()
        self.refresh_queue(force=True)
        self.set_track(None)
        self.set_volume(80)
        self.set_shuffle(False)
        self.set_repeat("off")
        self.refresh_visualizer_controls()

    def _setting_flag(self, key: str, default: str) -> bool:
        try:
            return (self.app.db.get_setting(key, default) or default) == "1"
        except Exception:
            return default == "1"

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
        self.back_button = RoundButton(
            header, text="Back to library",
            icon=self._icon("collapse", 16),
            command=self.app.hide_player_screen, kind="normal",
            surface=theme.BG, radius=8,
        )
        self.back_button.grid(row=0, column=1, sticky="e")

        self._build_details()
        self._build_queue()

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
            font=theme.mono(9), width=8, anchor="center",
        )
        self.elapsed_label.grid(row=0, column=0, padx=(0, 8))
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

        card.grid_rowconfigure(7, weight=1)
        self.viz_frame = ttk.Frame(card, style="Card.TFrame")
        self.viz_frame.grid(row=7, column=0, sticky="sew", pady=(14, 0))
        self.viz_frame.grid_columnconfigure(0, weight=1)
        self.viz_frame.grid_rowconfigure(0, weight=1)
        self.viz_canvas = tk.Canvas(
            self.viz_frame, height=84, bg=theme.PANEL_ALT, bd=0,
            highlightthickness=1, highlightbackground=theme.BORDER_SOFT,
        )
        self.viz_canvas.grid(row=0, column=0, sticky="nsew")
        self.viz_canvas.bind("<Configure>", lambda _e: self._draw_visualizer())
        self.viz_toggle_button = RoundButton(
            self.viz_frame, text="Visualizer",
            icon=self._icon("music", 14), command=self._toggle_visualizer,
            kind="normal", surface=theme.PANEL, radius=8,
        )
        self.viz_toggle_button.grid(row=1, column=0, pady=(8, 0))

    def _build_queue(self) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=18)
        card.grid(row=1, column=1, sticky="nsew", padx=(12, 24), pady=(0, 20))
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
        self.refresh_queue(force=True)

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        self.play_button.set_icon(
            self._icon("pause" if playing else "play", 32)
        )
        if self._viz_visible:
            self._schedule_visualizer()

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

    # ------------------------------------------------------------------ visualizer
    def refresh_visualizer_controls(self) -> None:
        self._viz_enabled = self._setting_flag("visualizer_enabled", "0")
        self._viz_visible = self._setting_flag("visualizer_visible", "0")
        if not hasattr(self, "viz_frame"):
            return
        if not self._viz_enabled:
            self._viz_visible = False
            self.viz_frame.grid_remove()
            self._stop_visualizer()
            return
        self.viz_frame.grid()
        self._sync_visualizer_widgets()

    def set_visualizer_visible(self, visible: bool) -> None:
        self._viz_visible = bool(visible) and self._viz_enabled
        if hasattr(self, "viz_frame"):
            self._sync_visualizer_widgets()

    def _sync_visualizer_widgets(self) -> None:
        if not hasattr(self, "viz_toggle_button"):
            return
        self.viz_toggle_button.configure(
            text="Hide visualizer" if self._viz_visible else "Show visualizer"
        )
        if self._viz_visible:
            self.viz_canvas.grid()
            self._schedule_visualizer()
        else:
            self.viz_canvas.grid_remove()
            self._stop_visualizer()

    def _toggle_visualizer(self) -> None:
        self.app.set_visualizer_visible(not self._viz_visible)

    def pause_visualizer(self) -> None:
        self._stop_visualizer()

    def resume_visualizer(self) -> None:
        if self._viz_visible:
            self._schedule_visualizer()

    def _stop_visualizer(self) -> None:
        if self._viz_after is not None:
            try:
                self.after_cancel(self._viz_after)
            except tk.TclError:
                pass
            self._viz_after = None

    def _schedule_visualizer(self) -> None:
        if not self._viz_visible or self._viz_after is not None:
            return
        try:
            self._viz_after = self.after(60, self._animate_visualizer)
        except tk.TclError:
            self._viz_after = None

    def _animate_visualizer(self) -> None:
        self._viz_after = None
        if not self._viz_visible:
            return
        if self._playing:
            self._viz_phase += 0.24
        self._draw_visualizer()
        self._schedule_visualizer()

    def _draw_visualizer(self) -> None:
        if not hasattr(self, "viz_canvas"):
            return
        canvas = self.viz_canvas
        width = max(1, canvas.winfo_width())
        height = max(1, canvas.winfo_height())
        canvas.delete("all")
        if width <= 2 or height <= 2:
            return
        count = max(12, min(64, width // 13))
        gap = 3
        bar_width = max(2, (width - gap * (count + 1)) / count)
        centre = height / 2
        base = theme.mix(theme.ACCENT, theme.PANEL_ALT, 0.15)
        accent = theme.ACCENT
        energy = 1.0 if self._playing else 0.22
        for index in range(count):
            phase = self._viz_phase + index * 0.55
            wave = (
                math.sin(phase) * 0.45
                + math.sin(phase * 1.7 + 0.9) * 0.30
                + math.sin(phase * 0.43 + 2.1) * 0.25
            )
            level = 0.12 + abs(wave) * 0.82 * energy
            span = max(4.0, (height - 12) * min(1.0, level))
            left = gap + index * (bar_width + gap)
            right = left + bar_width
            canvas.create_rectangle(
                left, centre - span / 2, right, centre + span / 2,
                fill=accent if index % 5 == 0 else base, outline="",
            )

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
        else:
            self.set_volume(100)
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

    # ------------------------------------------------------------------ queue
    def refresh_queue(self, force: bool = False,
                      preserve_scroll: bool = False) -> None:
        player = self._player()
        queue = list(player.queue) if player is not None else []
        index = player.index if player is not None else None
        signature = (
            tuple((t.get("id"), t.get("title"), t.get("artist"),
                   t.get("duration")) for t in queue),
            index,
        )
        if not force and signature == self._queue_signature:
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
        self.queue_tree.delete(*self.queue_tree.get_children())
        for position, track in enumerate(queue):
            is_playing = position == index
            tags = ["playing"] if is_playing else [
                "even" if position % 2 else "odd"
            ]
            self.queue_tree.insert(
                "", "end", iid=str(position),
                values=(
                    "\u25b6" if is_playing else str(position + 1),
                    track.get("title", ""), track.get("artist", ""),
                    formatting.duration(track.get("duration", 0)),
                ),
                tags=tuple(tags),
            )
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
        self._update_queue_meta(queue)
        self._update_queue_controls()

    def _update_queue_meta(self, queue: list[dict[str, Any]]) -> None:
        if not queue:
            self.queue_meta.configure(
                text="The queue is empty. Play a song or add one from the library."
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
        menu.add_command(label="Remove from queue",
                         command=self._remove_selected)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
