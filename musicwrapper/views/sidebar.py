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


def _album_folder_path(album: dict[str, Any]) -> str:
    folder = str(album.get("folder") or "").strip()
    if folder:
        return folder
    key = str(album.get("album_key") or "")
    parts = key.split("\x1f")
    if len(parts) >= 3 and parts[-2] == "folder":
        return parts[-1]
    return ""


def _album_split_mode(album: dict[str, Any]) -> str:
    mode = str(album.get("split_mode") or "").strip()
    if mode in {"artist", "folder"}:
        return mode
    parts = str(album.get("album_key") or "").split("\x1f")
    if len(parts) >= 3 and parts[-2] in {"artist", "folder"}:
        return parts[-2]
    return ""


def _album_has_custom_artist(album: dict[str, Any]) -> bool:
    if album.get("album_artist_custom"):
        return True
    if "album_artist_override" in album:
        return bool(str(album.get("album_artist_override") or "").strip())
    return bool(str(album.get("album_artist") or "").strip())


def album_default_artist(album: dict[str, Any]) -> str:
    """Return the automatic second-line label for one sidebar album row."""
    if str(album.get("album") or "").strip().casefold() == "unknown album":
        return ""
    mode = _album_split_mode(album)
    if mode == "folder" and not album.get("group_id"):
        folder = _album_folder_path(album)
        return (Path(folder).name or folder) if folder else ""
    return str(album.get("artist") or "").strip()


def album_artist_display(album: dict[str, Any]) -> str:
    """Return the custom album artist or the automatic subtitle fallback."""
    if album.get("album_artist_custom"):
        return str(album.get("album_artist_override") or "").strip()
    if "album_artist_override" in album:
        override = str(album.get("album_artist_override") or "").strip()
        if override:
            return override
    elif str(album.get("album_artist") or "").strip():
        return str(album.get("album_artist")).strip()
    default = str(album.get("album_artist_default") or "").strip()
    if default:
        return default
    return album_default_artist(album)


def album_display_details(album: dict[str, Any]) -> tuple[str, str]:
    """Return (title, subtitle) shown for one sidebar album row."""
    name = str(album.get("album") or "").strip()
    if not name:
        return "", ""
    if album.get("group_id"):
        title = str(album.get("group_label") or "").strip() or name
    else:
        title = name
    return title, album_artist_display(album)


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
        self._photo_specs: list[Any] = []
        self._row_images: dict[str, Any] = {}
        self._photo_range: tuple[int, int] = (-1, -1)
        self._photo_after: str | None = None
        self._album_artist_labels: dict[str, tk.Label] = {}
        self._album_subtitles: dict[str, str] = {}
        self._album_label_after: str | None = None
        self._lookup: dict[Any, int] = {}
        self._rendered_signature: Any = None
        self._cover_cache: dict[int, tuple[float, bytes | None]] = {}
        self._cover_keys_cache: dict[int, tuple[float, tuple[Any, ...]]] = {}
        self._photo_cache: OrderedDict[Any, Any] = OrderedDict()
        self._photo_cache_weights: dict[Any, int] = {}
        self._photo_cache_bytes = 0
        self._photo_generation = artwork.cache_generation()
        self._updating = False
        self._ignore_next_select = False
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
        self.list_scrollbar = ttk.Scrollbar(list_row, orient="vertical",
                                            command=self.item_list.yview)
        self.list_scrollbar.grid(row=0, column=1, sticky="ns")
        self.item_list.configure(yscrollcommand=self._on_list_yscroll)
        self.item_list.bind(
            "<Configure>", self._on_list_configure, add="+"
        )
        self.item_list.bind("<<TreeviewSelect>>", self._on_select)
        self.item_list.bind(
            "<<TreeviewSelect>>", self._on_album_selection_change, add="+"
        )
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
        if self._photo_after is not None:
            try:
                self.after_cancel(self._photo_after)
            except tk.TclError:
                pass
            self._photo_after = None
        if self._album_label_after is not None:
            try:
                self.after_cancel(self._album_label_after)
            except tk.TclError:
                pass
            self._album_label_after = None
        self._clear_album_artist_labels()
        self._row_images.clear()
        self._values.clear()
        self._photo_specs.clear()
        self._cover_cache.clear()
        self._cover_keys_cache.clear()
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

    def _current_scroll(self) -> float | None:
        try:
            return float(self.item_list.yview()[0])
        except (tk.TclError, IndexError, TypeError, ValueError):
            return None

    def _restore_scroll(self, position: float | None) -> None:
        if position is None:
            return
        moveto = getattr(self.item_list, "yview_moveto", None)
        if moveto is None:
            return
        try:
            moveto(max(0.0, min(1.0, position)))
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ album subtitles
    def _clear_album_artist_labels(self) -> None:
        labels = getattr(self, "_album_artist_labels", None)
        if not labels:
            return
        for label in list(labels.values()):
            try:
                label.destroy()
            except tk.TclError:
                pass
        labels.clear()

    def _schedule_album_artist_labels(self) -> None:
        if self._mode != "albums":
            return
        if getattr(self, "_album_label_after", None) is not None:
            return
        try:
            self._album_label_after = self.after_idle(
                self._sync_album_artist_labels
            )
        except (tk.TclError, AttributeError):
            self._album_label_after = None

    def _sync_album_artist_labels(self) -> None:
        self._album_label_after = None
        if getattr(self, "_mode", None) != "albums":
            self._clear_album_artist_labels()
            return
        subtitles = getattr(self, "_album_subtitles", None) or {}
        labels = getattr(self, "_album_artist_labels", None)
        if labels is None:
            labels = self._album_artist_labels = {}
        if not subtitles:
            self._clear_album_artist_labels()
            return
        try:
            selected = set(self.item_list.selection())
        except (tk.TclError, AttributeError):
            selected = set()
        try:
            style = ttk.Style(self)
            indent = int(style.lookup("Sidebar.Treeview", "indent") or 12)
        except Exception:
            indent = 12
        try:
            from tkinter import font as tkfont
            linespace = int(tkfont.Font(font=theme.font(9)).metrics("linespace"))
        except Exception:
            linespace = 17
        visible: set[str] = set()
        for iid, subtitle in subtitles.items():
            try:
                bbox = self.item_list.bbox(iid, "#0")
            except (tk.TclError, AttributeError):
                bbox = None
            if not bbox:
                continue
            try:
                bx, by, bw, bh = (int(value) for value in bbox)
            except (TypeError, ValueError):
                continue
            if bh <= 0 or bw <= 0:
                continue
            visible.add(iid)
            label = labels.get(iid)
            if label is None:
                label = tk.Label(
                    self.item_list, text="", bg=theme.SIDEBAR,
                    fg=theme.ALBUM_ARTIST, font=theme.font(9),
                    anchor="nw", justify="left", bd=0,
                    highlightthickness=0, padx=0, pady=0,
                )
                label.bind(
                    "<Button-1>",
                    lambda event, row_iid=iid:
                        self._on_album_subtitle_click(event, row_iid),
                )
                label.bind(
                    "<Button-3>",
                    lambda event, row_iid=iid:
                        self._on_album_subtitle_menu(event, row_iid),
                )
                for sequence in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                    label.bind(
                        sequence,
                        lambda event: self._on_album_subtitle_wheel(event),
                    )
                labels[iid] = label
            background = theme.SELECT if iid in selected else theme.SIDEBAR
            label.configure(
                text="  " + subtitle, bg=background, fg=theme.ALBUM_ARTIST,
                font=theme.font(9),
            )
            offset = indent + 34 + 4
            top = by + max(1, (bh - 2 * linespace) // 2)
            sub_y = top + linespace
            label.place(
                x=max(0, bx + offset), y=max(0, sub_y),
                width=max(1, bw - offset),
                height=max(1, by + bh - sub_y),
            )
        for iid in list(labels):
            if iid not in visible:
                label = labels.pop(iid)
                try:
                    label.destroy()
                except tk.TclError:
                    pass

    def _on_album_selection_change(self, _event=None) -> None:
        if getattr(self, "_mode", None) == "albums":
            self._sync_album_artist_labels()

    def _on_album_subtitle_click(self, _event, iid: str) -> str:
        try:
            already = tuple(self.item_list.selection()) == (iid,)
            self.item_list.selection_set(iid)
            self.item_list.focus(iid)
            if already and not self._updating:
                self._on_select()
            self._sync_album_artist_labels()
        except (tk.TclError, AttributeError):
            pass
        return "break"

    def _on_album_subtitle_menu(self, event, iid: str) -> str:
        try:
            index = int(iid)
        except (TypeError, ValueError):
            return "break"
        if index < 0 or index >= len(self._values):
            return "break"
        value = self._values[index]
        album = self._album_for_key(value)
        if album is None:
            return "break"
        self._ignore_next_select = True
        self._updating = True
        try:
            self.item_list.selection_set(iid)
            self.item_list.focus(iid)
        finally:
            self._updating = False
        try:
            self.after_idle(self._clear_ignore_select)
        except (tk.TclError, AttributeError):
            pass
        self._sync_album_artist_labels()
        return self._album_menu(event, album)

    def _on_album_subtitle_wheel(self, event) -> str:
        delta = getattr(event, "delta", 0)
        num = getattr(event, "num", 0)
        if num == 4:
            units = -1
        elif num == 5:
            units = 1
        elif delta:
            units = -1 if delta > 0 else 1
            units *= max(1, abs(int(delta)) // 120)
        else:
            return "break"
        try:
            self.item_list.yview_scroll(units, "units")
        except (tk.TclError, AttributeError):
            pass
        return "break"

    def sync_selection(self, *, reveal: bool = True) -> None:
        target = 0
        if self._mode == "folders":
            current = getattr(self.app, "folder_filter", None)
            if current:
                normal = os.path.normcase(os.path.normpath(str(current)))
                target = self._lookup.get(normal, 0)
        elif self._mode == "playlists":
            current = getattr(self.app, "playlist_filter", None)
            if current is not None:
                target = self._lookup.get(current, 0)
        elif self._mode == "artists":
            current = getattr(self.app, "artist_filter", None)
            if current:
                target = self._lookup.get(str(current).casefold(), 0)
        elif self._mode == "genres":
            current = getattr(self.app, "genre_filter", None)
            if current:
                target = self._lookup.get(str(current).casefold(), 0)
        elif self._mode == "years":
            current = getattr(self.app, "year_filter", None)
            if current is not None:
                try:
                    target = self._lookup.get(int(current), 0)
                except (TypeError, ValueError):
                    target = 0
        elif self._mode == "favorites":
            folder = getattr(self.app, "folder_filter", None)
            album = getattr(self.app, "album_filter", None)
            if folder:
                normal = os.path.normcase(os.path.normpath(str(folder)))
                target = self._lookup.get(("folder", normal), 0)
            elif album:
                target = self._lookup.get(
                    ("album", str(album).casefold()), 0
                )
        else:
            current = (
                getattr(self.app, "album_filter_key", None)
                or getattr(self.app, "album_filter", None)
            )
            if current:
                target = self._lookup.get(str(current).casefold(), 0)
        if not self._values:
            return
        try:
            target = int(target)
        except (TypeError, ValueError):
            target = 0
        target = max(0, min(target, len(self._values) - 1))
        iid = str(target)
        if not self.item_list.exists(iid):
            return
        try:
            already_selected = tuple(self.item_list.selection()) == (iid,)
        except tk.TclError:
            already_selected = False
        try:
            focused = self.item_list.focus() == iid
        except tk.TclError:
            focused = False
        if already_selected and focused:
            return
        self._updating = True
        try:
            if not already_selected:
                self.item_list.selection_set(iid)
            if not focused:
                self.item_list.focus(iid)
            if reveal and not already_selected:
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
        used: set[str] = {"All songs"}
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
        rows: list[tuple[str, str, str, dict[str, Any], str, bool]] = []
        for album in self._albums:
            name = str(album.get("album") or "").strip()
            if not name:
                continue
            key = str(album.get("album_key") or name.casefold())
            if key in seen:
                continue
            seen.add(key)
            title, subtitle = album_display_details(album)
            mode = _album_split_mode(album)
            custom_artist = _album_has_custom_artist(album)
            rows.append((
                key, title, subtitle, album, mode, custom_artist
            ))
        folder_counts: dict[str, int] = {}
        for _key, _title, subtitle, album, mode, custom_artist in rows:
            if (mode == "folder" and not album.get("group_id")
                    and not custom_artist and subtitle):
                folder_counts[subtitle] = folder_counts.get(subtitle, 0) + 1
        for key, title, subtitle, album, mode, custom_artist in rows:
            if (mode == "folder" and not album.get("group_id")
                    and not custom_artist and subtitle
                    and folder_counts.get(subtitle, 0) > 1):
                folder = _album_folder_path(album)
                if folder:
                    subtitle = folder
            label = f"{title}\n{subtitle}" if subtitle else title
            items.append((key, label, album))
        return items

    def _album_for_key(self, key: Any) -> dict[str, Any] | None:
        value = str(key)
        for album in self._albums:
            name = str(album.get("album") or "").strip()
            album_key = str(album.get("album_key") or name.casefold())
            if album_key == value:
                return album
        return None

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

    def _forget_visible_photos(self) -> None:
        old_start, old_end = self._photo_range
        if old_start >= 0:
            for row in range(old_start, min(old_end, len(self._values))):
                iid = str(row)
                if iid not in self._row_images:
                    continue
                self._row_images.pop(iid, None)
                try:
                    self.item_list.item(iid, image="")
                except tk.TclError:
                    pass
        else:
            self._row_images.clear()
        self._photo_range = (-1, -1)

    def _ensure_photo_generation(self) -> None:
        generation = artwork.cache_generation()
        if generation == self._photo_generation:
            return
        self._photo_generation = generation
        self._photo_cache.clear()
        self._photo_cache_weights.clear()
        self._photo_cache_bytes = 0
        self._cover_cache.clear()
        self._cover_keys_cache.clear()
        self._forget_visible_photos()

    def clear_caches(self) -> None:
        """Drop widget-level image caches after the artwork caches changed."""
        self._photo_generation = artwork.cache_generation()
        self._photo_cache.clear()
        self._photo_cache_weights.clear()
        self._photo_cache_bytes = 0
        self._cover_cache.clear()
        self._cover_keys_cache.clear()
        self._forget_visible_photos()
        self._rendered_signature = None
        if self._values:
            self._render_list()

    def invalidate_playlist_covers(self) -> None:
        """Refresh playlist covers after a track's artwork key changed."""
        self._cover_keys_cache.clear()
        for full_key in list(self._photo_cache.keys()):
            if not (isinstance(full_key, tuple) and len(full_key) == 2):
                continue
            key = full_key[1]
            if not (isinstance(key, tuple) and key and key[0] == "playlist"):
                continue
            self._photo_cache.pop(full_key, None)
            self._photo_cache_bytes -= self._photo_cache_weights.pop(full_key, 0)
        if self._photo_cache_bytes < 0:
            self._photo_cache_bytes = 0
        self._forget_visible_photos()
        if self._values:
            self._schedule_visible_photos()

    def _cached_photo(self, key: Any, factory):
        self._ensure_photo_generation()
        full_key = (self._photo_generation, key)
        cached = self._photo_cache.get(full_key)
        if cached is not None:
            self._photo_cache.move_to_end(full_key)
            return cached
        photo = factory()
        weight = max(1, photo.width()) * max(1, photo.height()) * 4 + 512
        if full_key in self._photo_cache:
            self._photo_cache_bytes -= self._photo_cache_weights.pop(full_key, 0)
        self._photo_cache[full_key] = photo
        self._photo_cache_weights[full_key] = weight
        self._photo_cache_bytes += weight
        self._photo_cache.move_to_end(full_key)
        while self._photo_cache and (
            len(self._photo_cache) > self._PHOTO_CACHE_LIMIT_ENTRIES
            or self._photo_cache_bytes > self._PHOTO_CACHE_LIMIT_BYTES
        ):
            old_key, _old_photo = self._photo_cache.popitem(last=False)
            self._photo_cache_bytes -= self._photo_cache_weights.pop(old_key, 0)
        if self._photo_cache_bytes < 0:
            self._photo_cache_bytes = 0
        return photo

    def _photo_from_spec(self, spec: Any):
        if spec is None:
            return None
        kind = spec[0]
        if kind == "icon":
            _kind, name, size = spec
            return self._cached_photo(
                ("icon", name, size, theme.ICON),
                lambda: icons.photo(
                    self.item_list, name, size, theme.ICON
                ),
            )
        if kind == "album":
            _kind, payload, size = spec
            if isinstance(payload, dict):
                album_key = payload.get("album_key")
                art_key = payload.get("art_key")
                cover = payload.get("cover")
                updated = payload.get("cover_updated") or 0
                cache_key = (
                    "album", size, album_key, art_key, bool(cover), updated,
                )
                return self._cached_photo(
                    cache_key,
                    lambda: artwork.album_cover_photo(
                        cover, art_key, size, self.item_list
                    ),
                )
            art_key = payload
            return self._cached_photo(
                ("album", size, art_key),
                lambda: artwork.cover_photo(art_key, size, self.item_list),
            )
        if kind == "cover":
            _kind, art_key, size = spec
            return self._cached_photo(
                ("cover", size, art_key),
                lambda key=art_key: artwork.cover_photo(
                    key, size, self.item_list
                ),
            )
        if kind == "playlist":
            _kind, playlist, size = spec
            playlist_id = int(playlist["id"])
            updated = float(playlist.get("updated_at") or 0)
            cached = self._cover_keys_cache.get(playlist_id)
            if cached is not None and cached[0] == updated:
                art_keys = cached[1]
            else:
                try:
                    art_keys = tuple(
                        self.app.db.playlist_cover_keys(playlist_id)
                    )
                except Exception:
                    art_keys = ()
                self._cover_keys_cache[playlist_id] = (updated, art_keys)
            cover = self._playlist_cover_bytes(playlist)
            key = (
                "playlist", playlist_id, updated, art_keys, bool(cover), size,
            )
            return self._cached_photo(
                key,
                lambda: artwork.playlist_cover_photo(
                    list(art_keys), cover, size, self.item_list, theme.SIDEBAR
                ),
            )
        return None

    def _on_list_configure(self, _event=None) -> None:
        self._schedule_visible_photos()
        self._schedule_album_artist_labels()

    def _on_list_yscroll(self, first: str, last: str) -> None:
        self.list_scrollbar.set(first, last)
        self._schedule_visible_photos()
        self._schedule_album_artist_labels()

    def _schedule_visible_photos(self) -> None:
        if self._photo_after is not None:
            return
        try:
            self._photo_after = self.after_idle(self._update_visible_photos)
        except tk.TclError:
            self._photo_after = None

    def _update_visible_photos(self) -> None:
        self._photo_after = None
        self._ensure_photo_generation()
        total = len(self._values)
        if total <= 0:
            self._row_images.clear()
            self._photo_range = (-1, -1)
            return
        try:
            height = self.item_list.winfo_height()
        except tk.TclError:
            return
        if height <= 1:
            start, end = 0, min(total, 40)
        else:
            try:
                first, last = self.item_list.yview()
            except tk.TclError:
                return
            start = max(0, int(first * total) - 4)
            end = min(total, int(last * total) + 6)
        old_start, old_end = self._photo_range
        if (start, end) == (old_start, old_end):
            return
        if old_start >= 0:
            for row in range(old_start, min(old_end, total)):
                if start <= row < end:
                    continue
                iid = str(row)
                if iid in self._row_images:
                    self._row_images.pop(iid, None)
                    try:
                        self.item_list.item(iid, image="")
                    except tk.TclError:
                        pass
        for row in range(start, end):
            iid = str(row)
            if iid in self._row_images:
                continue
            if row >= len(self._photo_specs):
                continue
            spec = self._photo_specs[row]
            if spec is None:
                continue
            try:
                photo = self._photo_from_spec(spec)
            except Exception:
                photo = None
            if photo is None:
                continue
            self._row_images[iid] = photo
            try:
                self.item_list.item(iid, image=photo)
            except tk.TclError:
                pass
        self._photo_range = (start, end)

    def _spec_for_item(self, value: Any, payload: Any) -> Any:
        size = 34
        if self._mode == "folders":
            return ("icon", payload or "folder", size)
        if self._mode in {"artists", "genres", "years"}:
            return ("icon", payload or "music", size)
        if self._mode == "albums":
            if value is None:
                return ("icon", "library", size)
            return ("album", payload, size)
        if value is None:
            return ("icon", "library", size)
        return ("playlist", payload or {}, size)

    def _build_lookup(self) -> None:
        lookup: dict[Any, int] = {}
        mode = self._mode
        for index, value in enumerate(self._values):
            if mode == "folders":
                if value is None:
                    continue
                lookup[os.path.normcase(os.path.normpath(str(value)))] = index
            elif mode == "playlists":
                if value is not None:
                    lookup[value] = index
            elif mode == "years":
                if value is None:
                    continue
                try:
                    lookup[int(value)] = index
                except (TypeError, ValueError):
                    continue
            elif mode == "favorites":
                if not isinstance(value, tuple) or len(value) != 2:
                    continue
                kind, item_value = value
                if kind == "folder":
                    key = ("folder", os.path.normcase(
                        os.path.normpath(str(item_value))
                    ))
                    lookup[key] = index
                elif kind == "album":
                    lookup[("album", str(item_value).casefold())] = index
            else:
                if value is not None:
                    lookup[str(value).casefold()] = index
        self._lookup = lookup

    def _render_list(self) -> None:
        if self._mode == "favorites":
            self._render_favorites()
            return
        if self._mode != "albums":
            self._album_subtitles = {}
            self._clear_album_artist_labels()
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
        if self._mode == "playlists":
            sig_items = tuple(
                (
                    value, label,
                    float(payload.get("updated_at") or 0) if payload else 0.0,
                    bool(payload.get("has_cover")) if payload else False,
                    int(payload.get("track_count") or 0) if payload else 0,
                )
                for value, label, payload in items
            )
        elif self._mode == "albums":
            sig_items = tuple(
                (
                    value, label,
                    str(payload.get("album_key") or "") if payload else "",
                    str(payload.get("artist") or "") if payload else "",
                    str(payload.get("art_key") or "") if payload else "",
                    str(payload.get("split_mode") or "") if payload else "",
                    bool(payload.get("cover")) if payload else False,
                    float(payload.get("cover_updated") or 0) if payload else 0.0,
                    str(payload.get("group_id") or "") if payload else "",
                    str(payload.get("group_label") or "") if payload else "",
                    str(payload.get("album_artist_override") or "") if payload else "",
                )
                for value, label, payload in items
            )
        else:
            sig_items = tuple(
                (value, label, payload) for value, label, payload in items
            )
        signature = (self._mode, sig_items)
        if signature == self._rendered_signature:
            self.sync_selection(reveal=False)
            if self._mode == "albums":
                self._schedule_album_artist_labels()
            return
        same_mode = (
            isinstance(self._rendered_signature, tuple)
            and len(self._rendered_signature) == 2
            and self._rendered_signature[0] == self._mode
        )
        scroll_position = self._current_scroll() if same_mode else None
        self._values = [value for value, _label, _payload in items]
        self._photo_specs = [
            self._spec_for_item(value, payload)
            for value, _label, payload in items
        ]
        self._build_lookup()
        album_mode = self._mode == "albums"
        subtitles: dict[str, str] = {}
        self._updating = True
        try:
            children = self.item_list.get_children()
            if children:
                self.item_list.delete(*children)
            self._row_images = {}
            self._photo_range = (-1, -1)
            for index, (_value, label, _payload) in enumerate(items):
                text = str(label)
                if album_mode:
                    title, sep, subtitle = text.partition("\n")
                    if sep and subtitle:
                        subtitles[str(index)] = subtitle
                        text = f"{title}\n "
                    else:
                        text = title
                self.item_list.insert(
                    "", "end", iid=str(index),
                    text="  " + text.replace("\n", "\n  "),
                )
        finally:
            self._updating = False
        if album_mode:
            self._album_subtitles = subtitles
            self._schedule_album_artist_labels()
        self._rendered_signature = signature
        self._restore_scroll(scroll_position)
        self._schedule_visible_photos()
        self.sync_selection(reveal=not same_mode)

    def _render_favorites(self) -> None:
        self._album_subtitles = {}
        self._clear_album_artist_labels()
        signature = (
            "favorites",
            tuple(
                (
                    item.get("kind"), item.get("value"), item.get("title"),
                    item.get("artist"), item.get("path"), item.get("track_id"),
                    item.get("folder_art_key"), item.get("album_art_key"),
                    item.get("song_art_key"),
                )
                for item in self._favorites
            ),
        )
        if signature == self._rendered_signature:
            self.sync_selection(reveal=False)
            return
        same_mode = (
            isinstance(self._rendered_signature, tuple)
            and len(self._rendered_signature) >= 1
            and self._rendered_signature[0] == "favorites"
        )
        scroll_position = self._current_scroll() if same_mode else None
        new_values: list[Any] = []
        new_specs: list[Any] = []
        rows: list[tuple[str, str, str, bool, tuple[str, ...]]] = []
        groups = (
            ("folder", "Folders", "folder"),
            ("album", "Albums", "library"),
            ("song", "Songs", "music"),
        )
        row = 0
        for kind, title, icon in groups:
            members = [item for item in self._favorites if item["kind"] == kind]
            parent = str(row)
            new_values.append(None)
            new_specs.append(None)
            rows.append(("", parent, title, True, ("favorite_heading",)))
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
                    label = str(
                        item.get("title")
                        or Path(str(item.get("path") or "")).stem
                        or "Unknown title"
                    )
                    artist = str(item.get("artist") or "")
                    if artist:
                        label += f"  -  {artist}"
                    payload = int(item["track_id"])
                    art_key = item.get("song_art_key")
                spec = (
                    ("cover", art_key, 30) if art_key
                    else ("icon", icon, 30)
                )
                new_values.append((kind, payload))
                new_specs.append(spec)
                rows.append((parent, str(row), "   " + label, False, ()))
                row += 1
        if not self._favorites:
            new_values.append(None)
            new_specs.append(None)
            rows.append(("", str(row), "No favourites yet", False, ()))
        self._updating = True
        try:
            children = self.item_list.get_children()
            if children:
                self.item_list.delete(*children)
            self._row_images = {}
            self._photo_range = (-1, -1)
            for parent, iid, text, is_open, tags in rows:
                self.item_list.insert(
                    parent, "end", iid=iid, text=text,
                    open=is_open, tags=tags,
                )
        finally:
            self._updating = False
        self._values = new_values
        self._photo_specs = new_specs
        self._build_lookup()
        self._rendered_signature = signature
        self._restore_scroll(scroll_position)
        self._schedule_visible_photos()
        self.sync_selection(reveal=not same_mode)

    # ------------------------------------------------------------------ events
    def _on_mode_change(self, _event=None) -> None:
        if self._updating:
            return
        mode = MODE_KEYS.get(self.mode_var.get(), "folders")
        if mode != self._mode:
            self.app.set_sidebar_mode(mode)

    def _on_select(self, _event=None) -> None:
        if self._ignore_next_select:
            self._ignore_next_select = False
            return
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
                current = getattr(self.app, "folder_filter", None)
                if current and (
                    os.path.normcase(os.path.normpath(str(current)))
                    == os.path.normcase(os.path.normpath(str(payload)))
                ):
                    return
                self.app.set_folder_filter(str(payload), toggle=False)
                self.app.show_view("library")
            elif kind == "album":
                current = getattr(self.app, "album_filter", None)
                current_key = getattr(self.app, "album_filter_key", None)
                if (current and current_key is None and
                        str(current).casefold() == str(payload).casefold()):
                    return
                self.app.set_album_filter(str(payload), toggle=False)
                self.app.show_view("library")
            return
        if self._mode == "playlists":
            if value == getattr(self.app, "playlist_filter", None):
                return
            self.app.set_playlist_filter(value)
        elif self._mode == "albums":
            current = getattr(self.app, "album_filter", None)
            current_key = getattr(self.app, "album_filter_key", None)
            if value is None:
                if not current and not current_key:
                    return
                self.app.set_album_filter(None)
            else:
                if current_key is not None:
                    if str(current_key).casefold() == str(value).casefold():
                        return
                elif current and (
                    str(current).casefold() == str(value).casefold()
                ):
                    return
                album = self._album_for_key(value)
                name = (
                    str(album.get("album"))
                    if album and album.get("album") else str(value)
                )
                self.app.set_album_filter(name, album_key=str(value))
        elif self._mode == "artists":
            current = getattr(self.app, "artist_filter", None)
            if value is None:
                if not current:
                    return
            elif current and str(current).casefold() == str(value).casefold():
                return
            self.app.set_artist_filter(value)
        elif self._mode == "genres":
            current = getattr(self.app, "genre_filter", None)
            if value is None:
                if not current:
                    return
            elif current and str(current).casefold() == str(value).casefold():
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
            current = getattr(self.app, "folder_filter", None)
            if value is None:
                if not current:
                    return
            elif current and (
                os.path.normcase(os.path.normpath(str(current)))
                == os.path.normcase(os.path.normpath(str(value)))
            ):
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
        current_key = getattr(self.app, "album_filter_key", None)
        if (isinstance(value, tuple) and value[0] == "album" and current
                and current_key is None
                and str(value[1]).casefold() == str(current).casefold()):
            self._skip_favorite_album_select = True
            self.app.set_album_filter(None, toggle=False)
            self.after_idle(self._clear_favorite_album_select_skip)

    def _clear_favorite_album_select_skip(self) -> None:
        self._skip_favorite_album_select = False

    def _clear_ignore_select(self) -> None:
        self._ignore_next_select = False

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
        self._ignore_next_select = True
        self._updating = True
        try:
            self.item_list.selection_set(iid)
            self.item_list.focus(iid)
        finally:
            self._updating = False
        self.after_idle(self._clear_ignore_select)
        if self._mode == "favorites":
            if value:
                kind, payload = value
                return self._favorite_menu(event, kind, payload)
            return "break"
        if self._mode == "folders":
            return self._folder_menu(event, str(value))
        if self._mode == "albums":
            album = self._album_for_key(value)
            if album is not None:
                return self._album_menu(event, album)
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

    def _album_menu(self, event, album: dict[str, Any]) -> str:
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.SELECT, activeforeground=theme.TEXT,
                       bd=1, relief="solid", font=theme.font(9))
        name = str(album.get("album") or "")
        menu.add_command(
            label="Set album artist\u2026",
            command=lambda a=album: self.app.set_album_artist(a),
        )
        if _album_has_custom_artist(album):
            menu.add_command(
                label="Reset album artist",
                command=lambda a=album: self.app.reset_album_artist(a),
            )
        menu.add_separator()
        menu.add_command(
            label="Change cover image\u2026",
            command=lambda a=album: self.app.choose_album_cover(a),
        )
        menu.add_command(
            label="Use cover from a song\u2026",
            command=lambda a=album: self.app.choose_album_song_cover(a),
        )
        if album.get("has_cover"):
            menu.add_command(
                label="Reset album cover",
                command=lambda a=album: self.app.reset_album_cover(a),
            )
        menu.add_separator()
        self._add_favorite_command(menu, "album", name, name)
        menu.add_separator()
        mode = album.get("split_mode")
        album_name_key = name.strip().casefold()
        has_groups = bool(album.get("group_id")) or any(
            other.get("group_id")
            and str(other.get("album") or "").strip().casefold()
            == album_name_key
            for other in self._albums
        )
        menu.add_command(
            label="Separate same-name albums by artist",
            command=lambda a=album: self.app.separate_album(a, "artist"),
            state="disabled" if mode == "artist" else "normal",
        )
        menu.add_command(
            label="Separate same-name albums by folder",
            command=lambda a=album: self.app.separate_album(a, "folder"),
            state="disabled" if mode == "folder" else "normal",
        )
        if mode or has_groups:
            menu.add_command(
                label="Merge same-name albums",
                command=lambda a=album: self.app.merge_album(a),
            )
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
