"""Left navigation rail with folders, playlists and albums."""
from __future__ import annotations

import os
from collections import OrderedDict
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any

from .. import artwork, formatting, icons, theme
from ..ui_controls import RoundButton

MODE_LABELS = ("Folders", "Artists", "Genres", "Years", "Playlists", "Albums", "Favourites")
MODE_KEYS = {
    "Folders": "folders",
    "Artists": "artists",
    "Genres": "genres",
    "Years": "years",
    "Playlists": "playlists",
    "Albums": "albums",
    "Favourites": "favorites",
}
MODE_NAMES = {value: label for label, value in MODE_KEYS.items()}


class Sidebar(tk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, bg=theme.SIDEBAR, width=220)
        self.app = app
        self.grid_propagate(False)
        self.pack_propagate(False)
        self._mode = getattr(app, "sidebar_mode", "folders")
        self._folders: list[dict[str, Any]] = []
        self._playlists: list[dict[str, Any]] = []
        self._albums: list[dict[str, Any]] = []
        self._artists: list[dict[str, Any]] = []
        self._genres: list[dict[str, Any]] = []
        self._years: list[dict[str, Any]] = []
        self._favorites: list[dict[str, Any]] = []
        self._values: list[Any] = []
        self._row_images: list[Any] = []
        self._cover_cache: dict[int, tuple[float, bytes | None]] = {}
        self._photo_cache: OrderedDict[Any, Any] = OrderedDict()
        self._photo_cache_weights: dict[Any, int] = {}
        self._photo_cache_bytes = 0
        self._updating = False
        self._skip_favorite_album_select = False
        self._logo_photo = None
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        logo_row = tk.Frame(self, bg=theme.SIDEBAR)
        logo_row.grid(row=0, column=0, sticky="ew", padx=16, pady=(18, 14))
        logo = artwork.logo_photo(42, theme.SIDEBAR)
        if logo is not None:
            self._logo_photo = logo
            tk.Label(logo_row, image=logo, bg=theme.SIDEBAR, bd=0).pack(side="left")
        text = tk.Frame(logo_row, bg=theme.SIDEBAR)
        text.pack(side="left", padx=(10, 0))
        tk.Label(text, text="MusicWrapper", bg=theme.SIDEBAR, fg=theme.TEXT,
                 font=theme.font(13, "bold", display=True), bd=0,
                 highlightthickness=0).pack(anchor="w")

        header = tk.Frame(self, bg=theme.SIDEBAR)
        header.grid(row=1, column=0, sticky="ew", padx=(16, 10), pady=(8, 6))
        self.mode_var = tk.StringVar(value=MODE_NAMES.get(self._mode, "Folders"))
        self.mode_box = ttk.Combobox(
            header, textvariable=self.mode_var, state="readonly", width=10,
            values=list(MODE_LABELS), style="Sidebar.TCombobox",
        )
        self.mode_box.pack(side="left")
        self.mode_box.bind("<<ComboboxSelected>>", self._on_mode_change)
        self.add_button = RoundButton(
            header, text="Add", icon=icons.photo(header, "plus", 16, theme.ICON),
            command=self.app.add_folder_dialog, kind="tool",
            surface=theme.SIDEBAR, radius=7,
        )
        self.new_button = RoundButton(
            header, text="New", icon=icons.photo(header, "plus", 16, theme.ICON),
            command=lambda: self.app.create_playlist_with([]), kind="tool",
            surface=theme.SIDEBAR, radius=7,
        )
        self._sync_mode_buttons()

        list_row = tk.Frame(self, bg=theme.SIDEBAR)
        list_row.grid(row=2, column=0, sticky="nsew", padx=(2, 6), pady=(0, 8))
        list_row.grid_rowconfigure(0, weight=1)
        list_row.grid_columnconfigure(0, weight=1)
        self.item_list = ttk.Treeview(
            list_row, show="tree", selectmode="browse",
            style="Sidebar.Treeview",
        )
        self.item_list.tag_configure(
            "favorite_heading", foreground=theme.TEXT,
            font=theme.font(9, "bold"),
        )
        self.item_list.grid(row=0, column=0, sticky="nsew")
        self.item_list.column("#0", width=176, stretch=True)
        scrollbar = ttk.Scrollbar(list_row, orient="vertical",
                                  command=self.item_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.item_list.configure(yscrollcommand=scrollbar.set)
        self.item_list.bind("<<TreeviewSelect>>", self._on_select)
        self.item_list.bind("<Button-1>", self._on_favorite_album_click, add="+")
        self.item_list.bind("<Button-3>", self._item_menu)
        self.item_list.bind("<Double-1>", self._on_double_click)

        footer = tk.Frame(self, bg=theme.SIDEBAR)
        footer.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 14))
        tk.Frame(footer, bg=theme.BORDER, height=1).pack(fill="x", pady=(0, 10))
        self.summary_title = tk.Label(footer, text="0 songs", bg=theme.SIDEBAR,
                                      fg=theme.TEXT, font=theme.font(9, "bold"),
                                      bd=0, highlightthickness=0)
        self.summary_title.pack(anchor="w")
        self.summary_sub = tk.Label(footer, text="Add a folder",
                                    bg=theme.SIDEBAR, fg=theme.MUTED, font=theme.font(8),
                                    bd=0, highlightthickness=0)
        self.summary_sub.pack(anchor="w", pady=(1, 0))

    def destroy(self) -> None:
        self._row_images.clear()
        self._values.clear()
        self._cover_cache.clear()
        self._photo_cache.clear()
        self._photo_cache_weights.clear()
        self._photo_cache_bytes = 0
        self._logo_photo = None
        super().destroy()

    def _sync_mode_buttons(self) -> None:
        self.add_button.pack_forget()
        self.new_button.pack_forget()
        if self._mode == "folders":
            self.add_button.pack(side="right")
        elif self._mode == "playlists":
            self.new_button.pack(side="right")

    # ------------------------------------------------------------------ public
    def set_mode(self, mode: str) -> None:
        if mode not in MODE_NAMES or (mode == "favorites" and not self.app.favorites_enabled):
            mode = "folders"
        self._mode = mode
        self._updating = True
        try:
            self.mode_var.set(MODE_NAMES[mode])
        finally:
            self._updating = False
        self._sync_mode_buttons()
        self._render_list()

    def refresh_folders(self, folders: list[dict[str, Any]]) -> None:
        self._folders = list(folders)
        if self._mode == "folders":
            self._render_list()

    def refresh_playlists(self, playlists: list[dict[str, Any]]) -> None:
        self._playlists = list(playlists)
        if self._mode == "playlists":
            self._render_list()

    def refresh_albums(self, albums: list[dict[str, Any]]) -> None:
        self._albums = list(albums)
        if self._mode == "albums":
            self._render_list()

    def refresh_artists(self, artists: list[dict[str, Any]]) -> None:
        self._artists = list(artists)
        if self._mode == "artists":
            self._render_list()

    def refresh_genres(self, genres: list[dict[str, Any]]) -> None:
        self._genres = list(genres)
        if self._mode == "genres":
            self._render_list()

    def refresh_years(self, years: list[dict[str, Any]]) -> None:
        self._years = list(years)
        if self._mode == "years":
            self._render_list()

    def refresh_favorites(self, favorites: list[dict[str, Any]]) -> None:
        self._favorites = list(favorites)
        if self._mode == "favorites":
            self._render_list()

    def set_favorites_enabled(self, enabled: bool) -> None:
        values = [label for label in MODE_LABELS if enabled or label != "Favourites"]
        self.mode_box.configure(values=values)
        if not enabled and self._mode == "favorites":
            self.set_mode("folders")

    def refresh_stats(self, stats: dict[str, Any]) -> None:
        tracks = int(stats.get("tracks", 0))
        if tracks <= 0:
            self.summary_title.configure(text="0 songs")
            self.summary_sub.configure(text="Add a folder")
            return
        artists = int(stats.get("artists", 0))
        self.summary_title.configure(text=f"{tracks:,} songs")
        self.summary_sub.configure(
            text=f"{formatting.duration_long(stats.get('seconds', 0))} \u00b7 {artists:,} artists"
        )

    def sync_selection(self) -> None:
        target = 0
        if self._mode == "folders":
            current = getattr(self.app, "folder_filter", None)
            if current:
                normal = os.path.normcase(os.path.normpath(current))
                for index, value in enumerate(self._values):
                    if value is None:
                        continue
                    if os.path.normcase(os.path.normpath(str(value))) == normal:
                        target = index
                        break
        elif self._mode == "playlists":
            current = getattr(self.app, "playlist_filter", None)
            for index, value in enumerate(self._values):
                if current is not None and value == current:
                    target = index
                    break
        elif self._mode == "artists":
            current = getattr(self.app, "artist_filter", None)
            if current:
                key = str(current).casefold()
                for index, value in enumerate(self._values):
                    if value is not None and str(value).casefold() == key:
                        target = index
                        break
        elif self._mode == "genres":
            current = getattr(self.app, "genre_filter", None)
            if current:
                key = str(current).casefold()
                for index, value in enumerate(self._values):
                    if value is not None and str(value).casefold() == key:
                        target = index
                        break
        elif self._mode == "years":
            current = getattr(self.app, "year_filter", None)
            for index, value in enumerate(self._values):
                if current is not None and value is not None:
                    try:
                        if int(value) == int(current):
                            target = index
                            break
                    except (TypeError, ValueError):
                        continue
        elif self._mode == "favorites":
            folder = getattr(self.app, "folder_filter", None)
            album = getattr(self.app, "album_filter", None)
            for index, value in enumerate(self._values):
                if not isinstance(value, tuple) or len(value) != 2:
                    continue
                kind, item_value = value
                if folder:
                    matches = (
                        kind == "folder"
                        and os.path.normcase(os.path.normpath(str(item_value)))
                        == os.path.normcase(os.path.normpath(str(folder)))
                    )
                elif album:
                    matches = kind == "album" and str(item_value).casefold() == str(album).casefold()
                else:
                    matches = False
                if matches:
                    target = index
                    break
        else:
            current = getattr(self.app, "album_filter", None)
            if current:
                key = str(current).casefold()
                for index, value in enumerate(self._values):
                    if value is not None and str(value).casefold() == key:
                        target = index
                        break
        if not self._values:
            return
        target = min(target, len(self._values) - 1)
        iid = str(target)
        if not self.item_list.exists(iid):
            return
        self._updating = True
        try:
            self.item_list.selection_set(iid)
            self.item_list.focus(iid)
            self.item_list.see(iid)
        finally:
            self._updating = False

    # Kept for callers that used the old folder-only API.
    def set_filter(self, _path: str | None) -> None:
        self.sync_selection()

    # ------------------------------------------------------------------ list data
    def _folder_items(self) -> list[tuple[Any, str, str]]:
        items: list[tuple[Any, str, str]] = [(None, "All songs", "library")]
        used = {"All songs"}
        for folder in self._folders:
            path = str(folder["path"])
            name = Path(path).name or path
            if name in used:
                parent = Path(path).parent.name
                name = f"{name} ({parent})" if parent else path
            base = name
            counter = 2
            while name in used:
                name = f"{base} {counter}"
                counter += 1
            used.add(name)
            items.append((path, name, "folder"))
        return items

    def _playlist_items(self) -> list[tuple[Any, str, Any]]:
        items: list[tuple[Any, str, Any]] = [(None, "All songs", None)]
        used: set[str] = set()
        for playlist in self._playlists:
            playlist_id = int(playlist["id"])
            name = str(playlist.get("name") or "Playlist")
            label = name
            counter = 2
            while label in used:
                label = f"{name} ({counter})"
                counter += 1
            used.add(label)
            items.append((playlist_id, label, playlist))
        return items

    def _album_items(self) -> list[tuple[Any, str, Any]]:
        items: list[tuple[Any, str, Any]] = [(None, "All albums", None)]
        seen: set[str] = set()
        for album in self._albums:
            name = str(album.get("album") or "").strip()
            if not name:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            items.append((name, name, album.get("art_key")))
        return items

    def _artist_items(self) -> list[tuple[Any, str, Any]]:
        items: list[tuple[Any, str, Any]] = [(None, "All artists", "artist")]
        seen: set[str] = set()
        for artist in self._artists:
            name = str(artist.get("name") or "").strip()
            if not name:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            items.append((name, name, "artist"))
        return items

    def _genre_items(self) -> list[tuple[Any, str, Any]]:
        items: list[tuple[Any, str, Any]] = [(None, "All genres", "genre")]
        seen: set[str] = set()
        for genre in self._genres:
            name = str(genre.get("name") or "").strip()
            if not name:
                continue
            key = name.casefold()
            if key in seen:
                continue
            seen.add(key)
            items.append((name, name, "genre"))
        return items

    def _year_items(self) -> list[tuple[Any, str, Any]]:
        items: list[tuple[Any, str, Any]] = [(None, "All years", "calendar")]
        for entry in self._years:
            try:
                value = int(entry.get("year"))
            except (TypeError, ValueError):
                continue
            if value <= 0:
                continue
            items.append((value, str(value), "calendar"))
        return items

    def _playlist_cover_bytes(self, playlist: dict[str, Any]) -> bytes | None:
        playlist_id = int(playlist["id"])
        updated = float(playlist.get("updated_at") or 0)
        cached = self._cover_cache.get(playlist_id)
        if cached is not None and cached[0] == updated:
            return cached[1]
        data = (
            self.app.db.playlist_cover(playlist_id)
            if playlist.get("has_cover") else None
        )
        self._cover_cache[playlist_id] = (updated, data)
        return data

    _PHOTO_CACHE_LIMIT_BYTES = 32 * 1024 * 1024
    _PHOTO_CACHE_LIMIT_ENTRIES = 4096

    def _cached_photo(self, key: Any, factory):
        cached = self._photo_cache.get(key)
        if cached is not None:
            self._photo_cache.move_to_end(key)
            return cached
        photo = factory()
        weight = max(1, photo.width()) * max(1, photo.height()) * 4 + 512
        if key in self._photo_cache:
            self._photo_cache_bytes -= self._photo_cache_weights.pop(key, 0)
        self._photo_cache[key] = photo
        self._photo_cache_weights[key] = weight
        self._photo_cache_bytes += weight
        self._photo_cache.move_to_end(key)
        while self._photo_cache and (
            len(self._photo_cache) > self._PHOTO_CACHE_LIMIT_ENTRIES
            or self._photo_cache_bytes > self._PHOTO_CACHE_LIMIT_BYTES
        ):
            old_key, _old_photo = self._photo_cache.popitem(last=False)
            self._photo_cache_bytes -= self._photo_cache_weights.pop(old_key, 0)
        if self._photo_cache_bytes < 0:
            self._photo_cache_bytes = 0
        return photo

    def _icon_photo(self, name: str, size: int):
        return self._cached_photo(
            ("icon", name, size, theme.ICON),
            lambda: icons.photo(self.item_list, name, size, theme.ICON),
        )

    def _row_photo(self, value: Any, payload: Any):
        # Every row uses a 34px square so icons and cover art share the same
        # left edge, text column and vertical centre.
        size = 34
        if self._mode == "folders":
            return self._icon_photo(payload or "folder", size)
        if self._mode in {"artists", "genres", "years"}:
            return self._icon_photo(payload or "music", size)
        if self._mode == "albums":
            if value is None:
                return self._icon_photo("library", size)
            return self._cached_photo(
                ("album", size, payload),
                lambda: artwork.cover_photo(payload, size, self.item_list),
            )
        if value is None:
            return self._icon_photo("library", size)
        playlist = payload or {}
        art_keys = tuple(self.app.db.playlist_cover_keys(int(value)))
        cover = self._playlist_cover_bytes(playlist)
        key = (
            "playlist", int(value), float(playlist.get("updated_at") or 0),
            art_keys, bool(cover), size,
        )
        return self._cached_photo(
            key,
            lambda: artwork.playlist_cover_photo(
                list(art_keys), cover, size, self.item_list, theme.SIDEBAR
            ),
        )

    def _render_list(self) -> None:
        if self._mode == "favorites":
            self._render_favorites()
            return
        if self._mode == "playlists":
            items = self._playlist_items()
        elif self._mode == "albums":
            items = self._album_items()
        elif self._mode == "artists":
            items = self._artist_items()
        elif self._mode == "genres":
            items = self._genre_items()
        elif self._mode == "years":
            items = self._year_items()
        else:
            items = self._folder_items()
        self._values = [value for value, _label, _payload in items]
        self._updating = True
        try:
            self.item_list.delete(*self.item_list.get_children())
            self._row_images = []
            for index, (value, label, payload) in enumerate(items):
                photo = self._row_photo(value, payload)
                self._row_images.append(photo)
                self.item_list.insert(
                    "", "end", iid=str(index), text="  " + label, image=photo,
                )
        finally:
            self._updating = False
        self.sync_selection()

    def _render_favorites(self) -> None:
        self._updating = True
        self._values = []
        self._row_images = []
        try:
            self.item_list.delete(*self.item_list.get_children())
            groups = (
                ("folder", "Folders", "folder"),
                ("album", "Albums", "library"),
                ("song", "Songs", "music"),
            )
            row = 0
            for kind, title, icon in groups:
                members = [item for item in self._favorites if item["kind"] == kind]
                parent = str(row)
                self._values.append(None)
                self._row_images.append(None)
                self.item_list.insert("", "end", iid=parent, text=title,
                                      open=True, tags=("favorite_heading",))
                row += 1
                for item in members:
                    value = str(item["value"])
                    if kind == "folder":
                        label = Path(value).name or value
                        payload = value
                        art_key = item.get("folder_art_key")
                    elif kind == "album":
                        label, payload = value, value
                        art_key = item.get("album_art_key")
                    else:
                        label = str(item.get("title") or Path(str(item.get("path") or "")).stem or "Unknown title")
                        artist = str(item.get("artist") or "")
                        if artist:
                            label += f"  -  {artist}"
                        payload = int(item["track_id"])
                        art_key = item.get("song_art_key")
                    if art_key:
                        photo = self._cached_photo(
                            ("cover", 30, art_key),
                            lambda key=art_key: artwork.cover_photo(
                                key, 30, self.item_list
                            ),
                        )
                    else:
                        photo = self._icon_photo(icon, 30)
                    self._values.append((kind, payload))
                    self._row_images.append(photo)
                    self.item_list.insert(parent, "end", iid=str(row),
                                          text="   " + label, image=photo)
                    row += 1
            if not self._favorites:
                self._values.append(None)
                self._row_images.append(None)
                self.item_list.insert("", "end", iid=str(row),
                                      text="No favourites yet")
        finally:
            self._updating = False

    # ------------------------------------------------------------------ events
    def _on_mode_change(self, _event=None) -> None:
        if self._updating:
            return
        mode = MODE_KEYS.get(self.mode_var.get(), "folders")
        if mode != self._mode:
            self.app.set_sidebar_mode(mode)

    def _on_select(self, _event=None) -> None:
        if self._updating:
            return
        if self._skip_favorite_album_select:
            self._skip_favorite_album_select = False
            return
        selection = self.item_list.selection()
        if not selection:
            return
        try:
            index = int(selection[0])
        except ValueError:
            return
        if index >= len(self._values):
            return
        value = self._values[index]
        if self._mode == "favorites":
            if not value:
                return
            kind, payload = value
            if kind == "folder":
                self.app.set_folder_filter(str(payload), toggle=False)
                self.app.show_view("library")
            elif kind == "album":
                self.app.set_album_filter(str(payload), toggle=False)
                self.app.show_view("library")
            return
        if self._mode == "playlists":
            if value == getattr(self.app, "playlist_filter", None):
                return
            self.app.set_playlist_filter(value)
        elif self._mode == "albums":
            if value == getattr(self.app, "album_filter", None):
                return
            self.app.set_album_filter(value)
        elif self._mode == "artists":
            if value == getattr(self.app, "artist_filter", None):
                return
            self.app.set_artist_filter(value)
        elif self._mode == "genres":
            if value == getattr(self.app, "genre_filter", None):
                return
            self.app.set_genre_filter(value)
        elif self._mode == "years":
            try:
                current = int(self.app.year_filter) if self.app.year_filter else None
            except (TypeError, ValueError):
                current = None
            if value == current:
                return
            self.app.set_year_filter(value)
        else:
            if value == getattr(self.app, "folder_filter", None):
                return
            self.app.set_folder_filter(value)
        self.app.show_view("library")

    def _on_favorite_album_click(self, event) -> None:
        if self._mode != "favorites":
            return
        iid = self.item_list.identify_row(event.y)
        try:
            index = int(iid)
        except (TypeError, ValueError):
            return
        if index < 0 or index >= len(self._values):
            return
        value = self._values[index]
        current = getattr(self.app, "album_filter", None)
        if (isinstance(value, tuple) and value[0] == "album" and current
                and str(value[1]).casefold() == str(current).casefold()):
            self._skip_favorite_album_select = True
            self.app.set_album_filter(None, toggle=False)
            self.after_idle(self._clear_favorite_album_select_skip)

    def _clear_favorite_album_select_skip(self) -> None:
        self._skip_favorite_album_select = False

    def _on_double_click(self, event) -> str | None:
        if self._mode != "favorites":
            return None
        iid = self.item_list.identify_row(event.y)
        try:
            index = int(iid)
        except (TypeError, ValueError):
            return "break"
        if index < 0 or index >= len(self._values):
            return "break"
        value = self._values[index]
        if isinstance(value, tuple) and value[0] == "song":
            self.app.play_track_id(int(value[1]))
        return "break"

    def _item_menu(self, event) -> str:
        iid = self.item_list.identify_row(event.y)
        if not iid:
            return "break"
        try:
            index = int(iid)
        except ValueError:
            return "break"
        if index < 0 or index >= len(self._values):
            return "break"
        value = self._values[index]
        if value is None:
            return "break"
        self.item_list.selection_set(iid)
        if self._mode == "favorites":
            if value:
                kind, payload = value
                return self._favorite_menu(event, kind, payload)
            return "break"
        if self._mode == "folders":
            return self._folder_menu(event, str(value))
        if self._mode == "albums":
            return self._favorite_menu(event, "album", str(value), str(value))
        if self._mode == "playlists":
            return self._playlist_menu(event, int(value))
        return "break"

    def _folder_menu(self, event, path: str) -> str:
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.SELECT, activeforeground=theme.TEXT,
                       bd=1, relief="solid", font=theme.font(9))
        menu.add_command(label="Show in File Explorer",
                         command=lambda: self.app.reveal_path(path))
        menu.add_command(label="Rescan folder",
                         command=lambda: self.app.rescan_folder(path))
        menu.add_separator()
        self._add_favorite_command(menu, "folder", path)
        menu.add_separator()
        menu.add_command(label="Remove folder from library",
                         command=lambda: self.app.remove_folder(path))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _favorite_menu(self, event, kind: str, value: Any,
                       label: str | None = None) -> str:
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.SELECT, activeforeground=theme.TEXT,
                       bd=1, relief="solid", font=theme.font(9))
        self._add_favorite_command(menu, kind, value, label)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _add_favorite_command(self, menu: tk.Menu, kind: str, value: Any,
                              label: str | None = None) -> None:
        if not self.app.favorites_enabled:
            return
        is_favorite = self.app.db.is_favorite(kind, value)
        text = "Remove from favourites" if is_favorite else "Add to favourites"
        if label:
            text += f" ({label})"
        menu.add_command(label=text,
                         command=lambda: self.app.toggle_favorite(kind, value))

    def _playlist_menu(self, event, playlist_id: int) -> str:
        playlist = next(
            (item for item in self._playlists
             if int(item["id"]) == int(playlist_id)),
            {},
        )
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.SELECT, activeforeground=theme.TEXT,
                       bd=1, relief="solid", font=theme.font(9))
        menu.add_command(label="Play playlist",
                         command=lambda: self.app.play_playlist(playlist_id))
        menu.add_command(label="Add current song",
                         command=lambda: self.app.add_current_to_playlist(playlist_id))
        menu.add_separator()
        menu.add_command(label="Change image\u2026",
                         command=lambda: self.app.choose_playlist_cover(playlist_id))
        if playlist.get("has_cover"):
            menu.add_command(label="Remove image",
                             command=lambda: self.app.reset_playlist_cover(playlist_id))
        menu.add_separator()
        menu.add_command(label="Export as M3U\u2026",
                         command=lambda: self.app.export_playlist_m3u_dialog(
                             playlist_id))
        menu.add_separator()
        menu.add_command(label="Rename playlist\u2026",
                         command=lambda: self.app.rename_playlist_dialog(playlist_id))
        menu.add_command(label="Delete playlist",
                         command=lambda: self.app.delete_playlist_dialog(playlist_id))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"
