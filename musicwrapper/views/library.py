"""Library screen: a plain table of songs with search, sorting and folder tools."""
from __future__ import annotations

import os
import tkinter as tk
from tkinter import ttk
from typing import Any

from .. import formatting, theme

COLUMNS = ("num", "title", "artist", "album", "genre", "time")
HEADINGS = {
    "num": "#", "title": "Title", "artist": "Artist", "album": "Album",
    "genre": "Genre", "time": "Time",
}
WIDTHS = {"num": 46, "title": 300, "artist": 190, "album": 210, "genre": 130, "time": 64}


class LibraryView(ttk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._all_tracks: list[dict[str, Any]] = []
        self._visible: list[dict[str, Any]] = []
        self._sort_key = "artist"
        self._ascending = True
        self._search = ""
        self._search_after: str | None = None
        self._playing_id: int | None = None
        self._empty_mode = ""
        self._build()
        self.refresh()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=24, pady=(22, 12))

        left = ttk.Frame(header, style="TFrame")
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="Library", style="Heading.TLabel").pack(anchor="w")
        self.subtitle_label = ttk.Label(left, text="", style="Muted.TLabel")
        self.subtitle_label.pack(anchor="w", pady=(2, 0))

        ttk.Button(header, text="Add folder\u2026", style="Accent.TButton",
                   command=self.app.add_folder_dialog).pack(side="right", anchor="n")

        toolbar = ttk.Frame(self, style="TFrame")
        toolbar.pack(fill="x", padx=24, pady=(0, 10))

        ttk.Label(toolbar, text="Search", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(toolbar, textvariable=self.search_var, width=34)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<Escape>", lambda _e: self._clear_search())
        self.search_var.trace_add("write", self._on_search)

        self.filter_chip = tk.Label(
            toolbar, text="", bg=theme.ACCENT_SOFT, fg=theme.ACCENT_HOVER,
            font=theme.font(8, "bold"), padx=9, pady=3, cursor="hand2",
        )
        self.filter_chip.bind("<Button-1>", lambda _e: self.app.set_folder_filter(None))

        self.play_all_button = ttk.Button(toolbar, text="Play all", command=self._play_all)
        self.play_all_button.pack(side="right")

        self.scan_frame = ttk.Frame(self, style="TFrame")
        self.scan_progress = ttk.Progressbar(self.scan_frame, mode="indeterminate",
                                             length=140)
        self.scan_progress.pack(side="left", padx=(0, 10))
        self.scan_label = ttk.Label(self.scan_frame, text="", style="Muted.TLabel")
        self.scan_label.pack(side="left")

        self.card = ttk.Frame(self, style="Card.TFrame")
        self.card.pack(fill="both", expand=True, padx=24, pady=(0, 18))
        self.card.grid_rowconfigure(0, weight=1)
        self.card.grid_columnconfigure(0, weight=1)

        self.body = ttk.Frame(self.card, style="Card.TFrame")
        self.body.grid(row=0, column=0, sticky="nsew")

        self.tree_frame = ttk.Frame(self.body, style="Card.TFrame")
        self.tree = ttk.Treeview(self.tree_frame, columns=COLUMNS, show="headings",
                                 selectmode="browse")
        self.tree.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(self.tree_frame, orient="vertical", command=self.tree.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree_frame.grid_rowconfigure(0, weight=1)
        self.tree_frame.grid_columnconfigure(0, weight=1)

        for column in COLUMNS:
            anchor = "e" if column == "time" else ("center" if column == "num" else "w")
            self.tree.heading(
                column, text=HEADINGS[column], anchor=anchor,
                command=(lambda c=column: self._sort_by(c)) if column != "num" else "",
            )
            self.tree.column(column, width=WIDTHS[column], minwidth=44,
                             stretch=column in {"title", "artist", "album", "genre"},
                             anchor=anchor)
        self.tree.tag_configure("odd", background=theme.PANEL, foreground=theme.TEXT)
        self.tree.tag_configure("even", background=theme.ROW_ALT, foreground=theme.TEXT)
        self.tree.tag_configure("playing", foreground=theme.ACCENT_HOVER)
        self.tree.bind("<Double-1>", self._double_click)
        self.tree.bind("<Return>", lambda _e: self._play_selected())
        self.tree.bind("<Button-3>", self._context_menu)

        self.empty_frame = ttk.Frame(self.body, style="Card.TFrame")

        footer = ttk.Frame(self.card, style="Card.TFrame")
        footer.grid(row=1, column=0, sticky="ew")
        ttk.Separator(footer, orient="horizontal").pack(fill="x")
        footer_inner = ttk.Frame(footer, style="Card.TFrame")
        footer_inner.pack(fill="x", padx=12, pady=7)
        self.footer_label = ttk.Label(footer_inner, text="", style="CardMuted.TLabel")
        self.footer_label.pack(side="left")
        self.sort_label = ttk.Label(footer_inner, text="", style="CardMuted.TLabel")
        self.sort_label.pack(side="right")

        self.tree_frame.pack(fill="both", expand=True)

    # ------------------------------------------------------------------ data
    def refresh(self, preserve_scroll: bool = True) -> None:
        previous = self.tree.yview()[0] if preserve_scroll else 0.0
        self._all_tracks = self.app.db.all_tracks()
        self._apply(preserve_scroll, previous)

    def _on_search(self, *_args) -> None:
        self._search = self.search_var.get()
        if self._search_after:
            try:
                self.after_cancel(self._search_after)
            except tk.TclError:
                pass
        self._search_after = self.after(220, self._apply_delayed)

    def _apply_delayed(self) -> None:
        self._search_after = None
        self._apply(preserve_scroll=False)

    def _folder_filter(self) -> str | None:
        return getattr(self.app, "folder_filter", None)

    def _filtered(self) -> list[dict[str, Any]]:
        tracks = self._all_tracks
        folder = self._folder_filter()
        if folder:
            prefix = os.path.normcase(os.path.normpath(folder)) + os.sep
            tracks = [t for t in tracks if os.path.normcase(t["path"]).startswith(prefix)]
        query = self._search.casefold().strip()
        if query:
            tracks = [
                t for t in tracks
                if query in str(t.get("title", "")).casefold()
                or query in str(t.get("artist", "")).casefold()
                or query in str(t.get("album", "")).casefold()
                or query in str(t.get("genre", "")).casefold()
            ]
        return tracks

    def _sort_tracks(self, tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        def key(track: dict[str, Any]):
            title = str(track.get("title", "")).casefold()
            artist = str(track.get("artist", "")).casefold()
            album = str(track.get("album", "")).casefold()
            if self._sort_key == "title":
                return (title, artist)
            if self._sort_key == "artist":
                return (artist, album, track.get("track_number") or 0, title)
            if self._sort_key == "album":
                return (album, track.get("track_number") or 0, title)
            if self._sort_key == "genre":
                return (str(track.get("genre", "")).casefold(), artist, title)
            if self._sort_key == "time":
                return (float(track.get("duration") or 0),)
            return (title,)

        return sorted(tracks, key=key, reverse=not self._ascending)

    def _apply(self, preserve_scroll: bool = True, previous: float = 0.0) -> None:
        self._visible = self._sort_tracks(self._filtered())
        self._render_tree()
        self._update_labels()
        self._update_empty_state()
        self._update_headings()
        if preserve_scroll:
            self.after_idle(lambda: self.tree.yview_moveto(previous))

    # ------------------------------------------------------------------ render
    def _render_tree(self) -> None:
        self.tree.delete(*self.tree.get_children())
        for index, track in enumerate(self._visible):
            is_playing = track["id"] == self._playing_id
            number = "\u25b6" if is_playing else str(index + 1)
            tags = ["even" if index % 2 else "odd"]
            if is_playing:
                tags.append("playing")
            self.tree.insert(
                "", "end", iid=str(track["id"]),
                values=(number, track.get("title", ""), track.get("artist", ""),
                        track.get("album", ""), track.get("genre", ""),
                        formatting.duration(track.get("duration", 0))),
                tags=tuple(tags),
            )

    def _update_labels(self) -> None:
        stats = self.app.db.library_stats()
        total = int(stats.get("tracks", 0))
        visible = len(self._visible)
        folder = self._folder_filter()
        if folder:
            name = os.path.basename(os.path.normpath(folder)) or folder
            self.subtitle_label.configure(text=f"Showing music from {name}")
            self.filter_chip.configure(text=f"Folder: {name}  \u00d7")
            if not self.filter_chip.winfo_ismapped():
                self.filter_chip.pack(side="left", padx=(10, 0))
        else:
            self.filter_chip.pack_forget()
            if total:
                self.subtitle_label.configure(
                    text=f"{total:,} songs \u00b7 "
                         f"{formatting.duration_long(stats.get('seconds', 0))}"
                )
            else:
                self.subtitle_label.configure(text="Your music, all in one place")

        parts = [f"{visible:,} of {total:,} songs" if (self._search or folder)
                 else f"{total:,} songs"]
        if visible:
            shown_seconds = sum(float(t.get("duration") or 0) for t in self._visible)
            parts.append(formatting.duration_long(shown_seconds))
        self.footer_label.configure(text="  \u00b7  ".join(parts))

        if self._sort_key == "time":
            direction = "shortest" if self._ascending else "longest"
            self.sort_label.configure(text=f"Sorted by length ({direction} first)")
        else:
            direction = "A\u2013Z" if self._ascending else "Z\u2013A"
            self.sort_label.configure(
                text=f"Sorted by {HEADINGS[self._sort_key].lower()} ({direction})"
            )

    def _update_headings(self) -> None:
        for column in COLUMNS:
            if column == "num":
                self.tree.heading(column, text=HEADINGS[column])
                continue
            arrow = ""
            if column == self._sort_key:
                arrow = "  \u2191" if self._ascending else "  \u2193"
            self.tree.heading(column, text=HEADINGS[column] + arrow)

    def _build_empty(self, mode: str) -> None:
        for child in self.empty_frame.winfo_children():
            child.destroy()
        self._empty_mode = mode
        holder = ttk.Frame(self.empty_frame, style="Card.TFrame")
        holder.place(relx=0.5, rely=0.46, anchor="center")

        ttk.Label(holder, text="\u266b", style="Card.TLabel",
                  font=theme.font(40)).pack(pady=(0, 12))

        if mode == "search":
            title = "No songs found"
            message = "Try a different search, or clear the search box."
            button_text, command = "Clear search", self._clear_search
        elif mode == "folder":
            title = "Nothing here yet"
            message = "No audio files from this folder are in your library."
            button_text, command = "Show all songs", lambda: self.app.set_folder_filter(None)
        else:
            title = "Your library is empty"
            message = ("Add any folder and MusicWrapper will find every audio file\n"
                       "inside, including all subfolders.")
            button_text, command = "Add a music folder", self.app.add_folder_dialog

        ttk.Label(holder, text=title, style="CardTitle.TLabel").pack()
        ttk.Label(holder, text=message, style="CardMuted.TLabel",
                  justify="center").pack(pady=(7, 16))
        ttk.Button(holder, text=button_text, command=command,
                   style="Accent.TButton" if mode == "library" else "TButton").pack()

    def _update_empty_state(self) -> None:
        total = len(self._all_tracks)
        visible = len(self._visible)
        if total == 0:
            mode = "library"
        elif visible == 0:
            mode = "search" if self._search else "folder"
        else:
            mode = ""
        if mode:
            if mode != self._empty_mode or not self.empty_frame.winfo_ismapped():
                self._build_empty(mode)
            self.tree_frame.pack_forget()
            self.empty_frame.pack(fill="both", expand=True)
            self.play_all_button.state(["disabled"])
        else:
            self.empty_frame.pack_forget()
            self.tree_frame.pack(fill="both", expand=True)
            self.play_all_button.state(["!disabled"])

    # ------------------------------------------------------------------ actions
    def _sort_by(self, column: str) -> None:
        if column == "num":
            return
        if column == self._sort_key:
            self._ascending = not self._ascending
        else:
            self._sort_key = column
            self._ascending = True
        self._apply(preserve_scroll=False)

    def _double_click(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        if iid:
            self._play_id(int(iid))

    def _play_selected(self) -> None:
        selection = self.tree.selection()
        if selection:
            self._play_id(int(selection[0]))

    def _play_id(self, track_id: int) -> None:
        for index, track in enumerate(self._visible):
            if track["id"] == track_id:
                self.app.play_tracks(self._visible, index)
                return

    def _play_all(self) -> None:
        if self._visible:
            self.app.play_tracks(self._visible, 0)

    def _clear_search(self) -> None:
        self.search_var.set("")
        self.search_entry.focus_set()

    def set_search_text(self, text: str) -> None:
        self.search_var.set(text)
        self._search = text
        self._apply(preserve_scroll=False)
        self.search_entry.focus_set()

    def set_search_focus(self) -> None:
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")

    def _context_menu(self, event) -> None:
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        track_id = int(iid)
        track = next((t for t in self._visible if t["id"] == track_id), None)
        if not track:
            return
        menu = tk.Menu(self, tearoff=0)
        menu.add_command(label="Play", command=lambda: self._play_id(track_id))
        menu.add_command(label="Play next", command=lambda: self.app.play_next(track))
        menu.add_separator()
        menu.add_command(label="Show in File Explorer",
                         command=lambda: self.app.reveal_path(track["path"]))
        menu.add_separator()
        menu.add_command(label="Remove from library",
                         command=lambda: self.app.remove_track(track))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()

    def set_now_playing(self, track_id: int | None) -> None:
        old = self._playing_id
        self._playing_id = track_id
        for value_id in {old, track_id}:
            if value_id is None:
                continue
            iid = str(value_id)
            if not self.tree.exists(iid):
                continue
            values = list(self.tree.item(iid, "values"))
            index = next((i for i, t in enumerate(self._visible) if t["id"] == value_id), None)
            if not values or index is None:
                continue
            values[0] = "\u25b6" if value_id == track_id else str(index + 1)
            tags = [tag for tag in self.tree.item(iid, "tags") if tag != "playing"]
            if value_id == track_id:
                tags.append("playing")
            self.tree.item(iid, values=values, tags=tuple(tags))

    def set_scan_status(self, text: str | None, active: bool) -> None:
        if active:
            self.scan_label.configure(text=text or "Scanning\u2026")
            if not self.scan_frame.winfo_ismapped():
                self.scan_frame.pack(fill="x", padx=24, pady=(0, 8), before=self.card)
                self.scan_progress.start(12)
        else:
            self.scan_progress.stop()
            self.scan_frame.pack_forget()
