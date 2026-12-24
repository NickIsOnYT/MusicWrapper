"""Library screen: a plain table of songs with search, sorting and folder tools."""
from __future__ import annotations

import bisect
import json
import os
from collections import OrderedDict
import tkinter as tk
import tkinter.font as tkfont
from datetime import datetime
from tkinter import ttk
from typing import Any, Iterable

from PIL import ImageTk

from .. import artwork, formatting, icons, theme
from ..db import album_identity_key
from ..ui_controls import RoundButton


def _to_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _to_float(value: Any, default: float = 0.0) -> float:
    try:
        return float(value)
    except (TypeError, ValueError, OverflowError):
        return default


def _path_under(path: str, root: str) -> bool:
    norm_path = os.path.normcase(os.path.normpath(str(path)))
    norm_root = os.path.normcase(os.path.normpath(str(root)))
    prefix = norm_root if norm_root.endswith(os.sep) else norm_root + os.sep
    return norm_path == norm_root or norm_path.startswith(prefix)

# Every column the table can show. The order here is the order used on screen.
COLUMN_SPECS: dict[str, tuple[str, int, str]] = {
    "num": ("#", 46, "center"),
    "title": ("Title", 300, "w"),
    "artist": ("Artist", 190, "w"),
    "album": ("Album", 210, "w"),
    "genre": ("Genre", 130, "w"),
    "year": ("Year", 72, "center"),
    "track": ("Track", 64, "e"),
    "disc": ("Disc", 64, "e"),
    "added": ("Date added", 118, "w"),
    "path": ("Path", 280, "w"),
    "time": ("Time", 64, "e"),
}
COLUMN_ORDER = tuple(COLUMN_SPECS)
HEADINGS = {key: spec[0] for key, spec in COLUMN_SPECS.items()}
WIDTHS = {key: spec[1] for key, spec in COLUMN_SPECS.items()}
# Representative values used to keep the small, fixed columns readable even
# when the window is narrow. Text columns are allowed to shrink much further.
COLUMN_SAMPLES = {
    "num": "000",
    "year": "2006",
    "track": "100",
    "disc": "10",
    "added": "2024-12-31",
    "time": "10:00",
}
COLUMN_MIN_FLOORS = {
    "num": 24,
    "title": 72,
    "artist": 64,
    "album": 64,
    "genre": 48,
    "year": 36,
    "track": 34,
    "disc": 34,
    "added": 64,
    "path": 72,
    "time": 46,
}
DEFAULT_COLUMNS = ("num", "title", "artist", "album", "genre", "time")
COLUMNS = DEFAULT_COLUMNS
DETAIL_PLUS_DEFAULT = ("artist", "album", "genre", "time")
DETAIL_PLUS_COLUMNS = DETAIL_PLUS_DEFAULT
TIME_SPACER = "space"
SPACER_WIDTH = 18
SORTABLE_COLUMNS = {"title", "artist", "album", "genre", "year", "track", "added", "time"}
SORT_OPTIONS = (
    ("artist", "Artist"),
    ("title", "Title"),
    ("album", "Album"),
    ("genre", "Genre"),
    ("year", "Year"),
    ("track", "Track number"),
    ("added", "Date added"),
    ("time", "Length"),
)
SORT_LABELS = dict(SORT_OPTIONS)
SORT_KEYS = tuple(key for key, _label in SORT_OPTIONS)
VIEW_OPTIONS = (
    ("details", "Details"),
    ("details_plus", "Details+"),
    ("grid", "Grid"),
)
VIEW_LABELS = dict(VIEW_OPTIONS)
VIEW_KEYS = tuple(key for key, _label in VIEW_OPTIONS)
GRID_COVER = 128
GRID_TILE_W = 158
GRID_TILE_H = 200
GRID_SECTION_H = 24
GRID_GAP = 14
GRID_PAD = 14
DETAILS_DISC_ROW_H = 20
DETAILS_TRACK_ROW_H = 58
ROW_BADGE_GUTTER = 28
ROW_TITLE_GAP = 10


class LibraryView(ttk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._all_tracks: list[dict[str, Any]] = []
        self._visible: list[dict[str, Any]] = []
        saved_sort = ""
        try:
            saved_sort = self.app.db.get_setting("library_sort", "artist") or "artist"
        except Exception:
            saved_sort = "artist"
        self._sort_key = saved_sort if saved_sort in SORT_KEYS else "artist"
        try:
            direction = self.app.db.get_setting("library_sort_dir", "asc") or "asc"
        except Exception:
            direction = "asc"
        self._ascending = direction != "desc"
        try:
            saved_view = self.app.db.get_setting("library_view", "details") or "details"
        except Exception:
            saved_view = "details"
        self._view_mode = saved_view if saved_view in VIEW_LABELS else "details"
        self._columns = self._load_columns()
        self._search = ""
        self._search_after: str | None = None
        self._playing_id: int | None = None
        self._selected_id: int | None = None
        self._selected_ids: set[int] = set()
        self._selection_anchor_id: int | None = None
        self._pending_tree_click_id: int | None = None
        self._syncing_tree_selection = False
        self._empty_mode = ""
        self._empty_photo: ImageTk.PhotoImage | None = None
        self._search_icon: ImageTk.PhotoImage | None = None
        self._art_cache: OrderedDict[Any, ImageTk.PhotoImage] = OrderedDict()
        self._art_cache_weights: dict[Any, int] = {}
        self._art_cache_bytes = 0
        self._art_generation = artwork.cache_generation()
        self._tree_photos: dict[int, ImageTk.PhotoImage] = {}
        self._tree_row_iids: list[str] = []
        self._tree_rows: dict[str, tuple[Any, ...]] = {}
        self._tree_order: list[str] = []
        self._grid_photos: list[ImageTk.PhotoImage] = []
        self._scroll_after: str | None = None
        self._details_rows: list[tuple[str, Any, int, int]] = []
        self._details_offsets: list[int] = []
        self._details_total_height = 0
        self._details_first = 0.0
        self._details_rendering = False
        self._details_layout_after: str | None = None
        self._details_track_rows: dict[int, int] = {}
        self._column_fit_after: str | None = None
        self._column_width_overrides: dict[str, int] = self._load_column_widths()
        self._widths_before_resize: dict[str, int] = {}
        self._resizing_columns = False
        self._details_font: tkfont.Font | None = None
        self._details_separator_font: tkfont.Font | None = None
        self._details_photos: list[ImageTk.PhotoImage] = []
        self._details_redraw_after: str | None = None
        self._column_minimums: dict[str, int] = {}
        self._grid_redraw_after: str | None = None
        self._grid_rendering = False
        self._grid_first = 0.0
        self._grid_layout_cache: dict[int, list[tuple[str, Any]]] = {}
        self._grid_row_cache: dict[int, Any] = {}
        self._grid_hover_index: int | None = None
        self._visible_ids_cache: set[int] = set()
        self._visible_index: dict[int, int] = {}
        self._playlist_ids_cache: dict[int, set[int]] = {}
        self._rendered_signature: Any = None
        self._tree_ids: list[int] = []
        self._tree_photo_range: tuple[int, int] = (-1, -1)
        self._tree_photo_after: str | None = None
        self._tree_row_keys: dict[str, Any] = {}
        self._tree_row_map: dict[int, int] = {}
        self._tree_render_meta: Any = None
        self._suppress_search = False
        self._fit_cache: OrderedDict[tuple[Any, ...], str] = OrderedDict()
        self._stats_cache: dict[str, Any] = {
            "tracks": 0, "seconds": 0, "artists": 0, "albums": 0,
        }
        self._stats_loaded = False
        self._visible_seconds = 0.0
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=24, pady=(22, 12))

        left = ttk.Frame(header, style="TFrame")
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="Library", style="Heading.TLabel").pack(anchor="w")
        self.subtitle_label = ttk.Label(left, text="", style="Muted.TLabel")
        self.subtitle_label.pack(anchor="w", pady=(2, 0))

        self.add_button = RoundButton(
            header, text="Add folder\u2026",
            icon=icons.photo(header, "plus", 16, theme.ACCENT_BUTTON_TEXT),
            command=self.app.add_folder_dialog, kind="accent",
            surface=theme.BG, radius=8,
        )
        self.add_button.pack(side="right", anchor="n")

        toolbar = ttk.Frame(self, style="TFrame")
        toolbar.pack(fill="x", padx=24, pady=(0, 10))

        self._search_icon = icons.photo(toolbar, "search", 16, theme.MUTED)
        search_icon = ttk.Label(toolbar, image=self._search_icon, style="Muted.TLabel")
        search_icon.pack(side="left", padx=(0, 4))
        ttk.Label(toolbar, text="Search", style="Muted.TLabel").pack(side="left", padx=(0, 6))
        self.search_var = tk.StringVar()
        self.search_entry = ttk.Entry(toolbar, textvariable=self.search_var, width=28)
        self.search_entry.pack(side="left")
        self.search_entry.bind("<Escape>", lambda _e: self._clear_search())
        self.search_var.trace_add("write", self._on_search)

        self.filter_chip = tk.Label(
            toolbar, text="", bg=theme.ACCENT_SOFT, fg=theme.ACCENT_HOVER,
            font=theme.font(8, "bold"), padx=9, pady=3, cursor="hand2",
            bd=0, highlightthickness=0,
        )
        self.filter_chip.bind("<Button-1>", lambda _e: self.app.clear_filters())

        self.play_all_button = RoundButton(
            toolbar, text="Play all",
            icon=icons.photo(toolbar, "play", 14, theme.ICON),
            command=self._play_all, kind="normal", surface=theme.BG, radius=8,
        )
        self.play_all_button.pack(side="right")

        self.direction_button = RoundButton(
            toolbar, icon=icons.photo(toolbar, "arrow_up", 16, theme.ICON),
            command=self._toggle_direction, kind="icon", surface=theme.BG,
            radius=8,
        )
        self.direction_button.pack(side="right", padx=(0, 6))

        self.sort_var = tk.StringVar(value=SORT_LABELS.get(self._sort_key, "Artist"))
        self.sort_box = ttk.Combobox(
            toolbar, textvariable=self.sort_var, state="readonly", width=14,
            values=[label for _key, label in SORT_OPTIONS],
        )
        self.sort_box.pack(side="right")
        self.sort_box.bind("<<ComboboxSelected>>", self._sort_choice_changed)

        self.view_var = tk.StringVar(value=VIEW_LABELS[self._view_mode])
        self.view_box = ttk.Combobox(
            toolbar, textvariable=self.view_var, state="readonly", width=9,
            values=[label for _key, label in VIEW_OPTIONS],
        )
        self.view_box.pack(side="right", padx=(0, 6))
        self.view_box.bind("<<ComboboxSelected>>", self._view_choice_changed)

        self.scan_frame = ttk.Frame(self, style="TFrame")
        self.scan_progress = ttk.Progressbar(self.scan_frame, mode="indeterminate",
                                             length=140)
        self.scan_progress.pack(side="left", padx=(0, 10))
        self.scan_label = ttk.Label(self.scan_frame, text="", style="Muted.TLabel")
        self.scan_label.pack(side="left")

        self.card = ttk.Frame(self, style="Outlined.TFrame")
        self.card.pack(fill="both", expand=True, padx=24, pady=(0, 18))
        self.card.grid_rowconfigure(0, weight=1)
        self.card.grid_columnconfigure(0, weight=1)

        self.body = ttk.Frame(self.card, style="Card.TFrame")
        self.body.grid(row=0, column=0, sticky="nsew")

        self.tree_frame = ttk.Frame(self.body, style="Card.TFrame")
        self.tree = ttk.Treeview(self.tree_frame, columns=COLUMNS, show="headings",
                                 selectmode="extended")
        self.tree.grid(row=0, column=0, sticky="nsew")
        self.tree_scrollbar = ttk.Scrollbar(
            self.tree_frame, orient="vertical", command=self._library_yview
        )
        self.tree_scrollbar.grid(row=0, column=1, sticky="ns")
        self.tree.configure(yscrollcommand=self._on_tree_yscroll)
        self.tree_frame.grid_rowconfigure(0, weight=1)
        self.tree_frame.grid_columnconfigure(0, weight=1)

        self.details_canvas = tk.Canvas(
            self.tree_frame, bg=theme.PANEL, highlightthickness=0, bd=0,
        )
        self.details_canvas.configure(yscrollcommand=self._on_details_yscroll)
        self.details_canvas.bind("<Configure>", lambda _e: self._schedule_details_redraw())
        self.details_canvas.bind("<Button-1>", self._details_click)
        self.details_canvas.bind("<Double-1>", self._details_double_click)
        self.details_canvas.bind("<Button-3>", self._details_context_menu)
        self.details_canvas.bind("<Return>", lambda _e: self._play_selected())
        self.details_canvas.bind(
            "<Up>", lambda e: self._move_details_selection(-1, e),
        )
        self.details_canvas.bind(
            "<Down>", lambda e: self._move_details_selection(1, e),
        )
        self.details_canvas.bind(
            "<Home>", lambda e: self._move_details_to(0, e),
        )
        self.details_canvas.bind(
            "<End>", lambda e: self._move_details_to(-1, e),
        )
        self.details_canvas.bind("<Control-a>", self._select_all_event)
        self.details_canvas.bind("<Control-A>", self._select_all_event)
        self.tree.bind("<Configure>", self._on_tree_configure, add="+")

        self._configure_tree()
        self.tree.tag_configure("odd", background=theme.PANEL, foreground=theme.TEXT)
        self.tree.tag_configure("even", background=theme.ROW_ALT, foreground=theme.TEXT)
        self.tree.tag_configure(
            "playing", background=theme.ACCENT_SOFT, foreground=theme.ACCENT_HOVER,
            font=theme.font(9, "bold"),
        )
        self.tree.tag_configure(
            "disc_separator",
            background=theme.mix(theme.SURFACE_3, theme.WHITE, 0.08),
            foreground=theme.MUTED, font=theme.font(8, "bold"),
        )
        self.tree.bind("<Double-1>", self._double_click)
        self.tree.bind("<Return>", lambda _e: self._play_selected())
        self.tree.bind("<Button-3>", self._context_menu)
        self.tree.bind("<ButtonPress-1>", self._tree_press, add="+")
        self.tree.bind("<Button-1>", self._tree_click, add="+")
        self.tree.bind("<Control-a>", self._select_all_event)
        self.tree.bind("<Control-A>", self._select_all_event)
        self.tree.bind("<Up>", lambda e: self._move_tree_selection(-1, e))
        self.tree.bind("<Down>", lambda e: self._move_tree_selection(1, e))
        self.tree.bind("<Home>", lambda e: self._move_tree_to(0, e))
        self.tree.bind("<End>", lambda e: self._move_tree_to(-1, e))
        self.tree.bind("<B1-Motion>", self._tree_motion, add="+")
        self.tree.bind("<ButtonRelease-1>", self._tree_button_release, add="+")
        self.tree.bind("<<TreeviewSelect>>", self._on_tree_select)

        self.grid_frame = ttk.Frame(self.body, style="Card.TFrame")
        self.grid_frame.grid_rowconfigure(0, weight=1)
        self.grid_frame.grid_columnconfigure(0, weight=1)
        self.grid_canvas = tk.Canvas(
            self.grid_frame, bg=theme.PANEL, highlightthickness=0, bd=0,
        )
        self.grid_canvas.grid(row=0, column=0, sticky="nsew")
        self.grid_scrollbar = ttk.Scrollbar(
            self.grid_frame, orient="vertical", command=self.grid_canvas.yview,
        )
        self.grid_scrollbar.grid(row=0, column=1, sticky="ns")
        self.grid_canvas.configure(yscrollcommand=self._on_grid_yscroll)
        self.grid_canvas.bind("<Configure>", lambda _e: self._schedule_grid_redraw())
        self.grid_canvas.bind("<Button-1>", self._grid_click)
        self.grid_canvas.bind("<Double-1>", self._grid_double_click)
        self.grid_canvas.bind("<Button-3>", self._grid_context_menu)
        self.grid_canvas.bind("<Return>", lambda _e: self._play_selected())
        self.grid_canvas.bind("<Control-a>", self._select_all_event)
        self.grid_canvas.bind("<Control-A>", self._select_all_event)
        self.grid_canvas.bind("<Left>", lambda e: self._move_grid_selection(-1, e))
        self.grid_canvas.bind("<Right>", lambda e: self._move_grid_selection(1, e))
        self.grid_canvas.bind("<Up>", lambda e: self._move_grid_selection(-2, e))
        self.grid_canvas.bind("<Down>", lambda e: self._move_grid_selection(2, e))
        self.grid_canvas.bind("<Home>", lambda e: self._move_grid_to(0, e))
        self.grid_canvas.bind("<End>", lambda e: self._move_grid_to(-1, e))
        self.grid_canvas.bind("<Motion>", self._grid_motion)
        # Tk on Windows delivers the wheel to the focused widget, so listen on
        # the window and only react while the pointer is over the grid.
        self._toplevel = self.winfo_toplevel()
        self._wheel_binding = self._toplevel.bind(
            "<MouseWheel>", self._grid_wheel, add="+"
        )
        self._click_binding = self._toplevel.bind(
            "<Button-1>", self._toplevel_click, add="+"
        )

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
        self._sync_sort_controls()

    # ------------------------------------------------------------------ columns
    def _load_column_widths(self) -> dict[str, int]:
        try:
            raw = self.app.db.get_setting("library_column_widths", "")
        except Exception:
            raw = ""
        if not raw:
            return {}
        try:
            data = json.loads(str(raw))
        except (TypeError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        valid = {"#0", TIME_SPACER, *COLUMN_SPECS}
        widths: dict[str, int] = {}
        for key, value in data.items():
            if key not in valid:
                continue
            try:
                width = int(value)
            except (TypeError, ValueError):
                continue
            if width > 0:
                widths[str(key)] = width
        return widths

    def _persist_column_widths(self) -> None:
        try:
            self.app.db.set_setting(
                "library_column_widths", json.dumps(self._column_width_overrides)
            )
        except Exception:
            pass

    def _load_columns(self) -> tuple[str, ...]:
        try:
            raw = self.app.db.get_setting(
                "library_columns", ",".join(DEFAULT_COLUMNS)
            ) or ",".join(DEFAULT_COLUMNS)
        except Exception:
            raw = ",".join(DEFAULT_COLUMNS)
        chosen = {
            part.strip() for part in str(raw).split(",")
            if part.strip() in COLUMN_SPECS
        }
        chosen.add("title")
        if not chosen & set(DEFAULT_COLUMNS):
            chosen.update(DEFAULT_COLUMNS)
        return tuple(column for column in COLUMN_ORDER if column in chosen)

    def _persist_columns(self) -> None:
        try:
            self.app.db.set_setting("library_columns", ",".join(self._columns))
        except Exception:
            pass

    def _detail_columns(self) -> tuple[str, ...]:
        return tuple(
            column for column in self._columns
            if column not in {"num", "title"}
        )

    def _display_columns(self) -> tuple[str, ...]:
        columns = (
            self._detail_columns()
            if self._view_mode == "details_plus" else self._columns
        )
        if "time" not in columns:
            return columns
        result: list[str] = []
        for column in columns:
            result.append(column)
            if column == "time":
                result.append(TIME_SPACER)
        return tuple(result)

    def _column_minimum_widths(self) -> dict[str, int]:
        """Minimum widths that keep headings and short values readable.

        Long text columns are deliberately allowed to shrink; the small
        fixed columns (year, track, length, etc.) must not clip when the
        window is narrow or the user has a larger font scale.
        """
        try:
            style = ttk.Style(self.tree)
            heading_font = tkfont.Font(
                root=self.tree,
                font=style.lookup("Treeview.Heading", "font")
                or theme.font(9, "bold"),
            )
            body_style = (
                "LibraryLarge.Treeview"
                if self._view_mode == "details_plus" else "Library.Treeview"
            )
            body_font = tkfont.Font(
                root=self.tree,
                font=style.lookup(body_style, "font") or theme.font(9),
            )
        except tk.TclError:
            heading_font = body_font = tkfont.Font(
                root=self.tree, font=theme.font(9)
            )
        minimums: dict[str, int] = {}
        columns = (
            (("#0",) if self._view_mode == "details_plus" else ())
            + self._display_columns()
        )
        for column in columns:
            if column == TIME_SPACER:
                minimums[column] = SPACER_WIDTH
                continue
            if column == "#0":
                header = HEADINGS["title"]
                floor = 150
                sample = ""
            else:
                header = HEADINGS.get(column, "")
                floor = COLUMN_MIN_FLOORS.get(column, 44)
                sample = COLUMN_SAMPLES.get(column, "")
            header_width = heading_font.measure(header) + 24
            sample_width = body_font.measure(sample) + 16
            minimums[column] = max(floor, header_width, sample_width)
        return minimums

    def _configure_tree(self, *, preserve_widths: bool = False) -> None:
        style = "LibraryLarge.Treeview" if self._view_mode == "details_plus" else "Library.Treeview"
        self._column_minimums = self._column_minimum_widths()
        previous_widths: dict[str, int] = {}
        if preserve_widths:
            for column in ("#0", *self._display_columns()):
                try:
                    previous_widths[column] = int(self.tree.column(column, "width"))
                except (tk.TclError, ValueError):
                    continue
        if self._view_mode == "details_plus":
            rowheight = (
                DETAILS_DISC_ROW_H if self._sort_key == "track"
                else DETAILS_TRACK_ROW_H
            )
            ttk.Style(self).configure(style, rowheight=rowheight)
            columns = self._display_columns()
            self.tree.configure(columns=columns, show=("tree", "headings"),
                                style=style)
            self.tree.heading("#0", text=HEADINGS["title"], anchor="w",
                              command=lambda: self._sort_by("title"))
            self.tree.column(
                "#0", width=previous_widths.get("#0", WIDTHS["title"]),
                minwidth=self._column_minimums.get("#0", 150),
                stretch=False, anchor="w",
            )
        else:
            columns = self._display_columns()
            self.tree.configure(columns=columns, show="headings", style=style)
        for column in columns:
            if column == TIME_SPACER:
                self.tree.heading(column, text="", anchor="w")
                self.tree.column(
                    column, width=SPACER_WIDTH, minwidth=SPACER_WIDTH,
                    stretch=False, anchor="w",
                )
                continue
            _label, width, anchor = COLUMN_SPECS[column]
            self.tree.heading(
                column, text=HEADINGS[column], anchor=anchor,
                command=((lambda c=column: self._sort_by(c))
                         if column in SORTABLE_COLUMNS else ""),
            )
            self.tree.column(
                column, width=previous_widths.get(column, width),
                minwidth=self._column_minimums.get(
                    column, SPACER_WIDTH if column == "num" else 44
                ),
                stretch=False,
                anchor=anchor,
            )
        try:
            self._details_font = tkfont.Font(
                root=self.tree,
                font=ttk.Style(self.tree).lookup(style, "font") or theme.font(9),
            )
        except tk.TclError:
            self._details_font = tkfont.Font(root=self.tree, font=theme.font(9))
        self._details_separator_font = tkfont.Font(
            root=self.tree, font=theme.font(8, "bold"),
        )
        if not preserve_widths:
            self._schedule_column_fit()
        self._apply_selection_style()

    def _on_tree_configure(self, _event=None) -> None:
        self._schedule_details_layout()
        if not self._resizing_columns:
            self._schedule_column_fit()

    def _schedule_column_fit(self) -> None:
        if self._column_fit_after is None:
            self._column_fit_after = self.after_idle(self._fit_columns_to_width)

    def _cancel_column_fit(self) -> None:
        if self._column_fit_after is None:
            return
        try:
            self.after_cancel(self._column_fit_after)
        except tk.TclError:
            pass
        self._column_fit_after = None

    def _fit_columns_to_width(self) -> None:
        self._column_fit_after = None
        if not self.tree.winfo_exists() or self._resizing_columns:
            return
        available = max(1, self.tree.winfo_width() - 4)
        displayed: list[str] = []
        base: dict[str, int] = {}
        minimum = dict(self._column_minimums)
        if self._view_mode == "details_plus":
            displayed.append("#0")
            floor = minimum.setdefault("#0", 150)
            # Fit from the column's natural width, not from whatever width the
            # tree happens to have right now.  The first fit runs before the
            # window has been laid out and collapses every column to its
            # minimum; without this the small columns would stay collapsed
            # after the window grows (clipping years and track numbers).
            base["#0"] = max(
                self._column_width_overrides.get("#0", WIDTHS["title"]),
                floor,
            )
        for column in self._display_columns():
            displayed.append(column)
            if column == TIME_SPACER:
                base[column] = SPACER_WIDTH
                minimum[column] = SPACER_WIDTH
            else:
                floor = minimum.setdefault(
                    column, COLUMN_MIN_FLOORS.get(column, 44)
                )
                base[column] = max(
                    self._column_width_overrides.get(
                        column, COLUMN_SPECS[column][1]
                    ),
                    floor,
                )
        widths = dict(base)
        overflow = sum(widths.values()) - available
        flexible = [
            col for col in ("#0", "title", "path", "album", "artist",
                            "genre", "added")
            if col in widths
        ]
        # Prefer widening/shrinking columns the user has not manually sized.
        adjustable = [col for col in flexible
                      if col not in self._column_width_overrides]
        for candidates in (adjustable, flexible, displayed):
            while overflow > 0:
                eligible = [c for c in candidates if widths[c] > minimum[c]]
                if not eligible:
                    break
                share = max(1, (overflow + len(eligible) - 1) // len(eligible))
                for column in eligible:
                    reduction = min(share, widths[column] - minimum[column], overflow)
                    widths[column] -= reduction
                    overflow -= reduction
                    if overflow <= 0:
                        break
        spare = max(0, available - sum(widths.values()))
        if spare and adjustable:
            share, remainder = divmod(spare, len(adjustable))
            for index, column in enumerate(adjustable):
                widths[column] += share + (1 if index < remainder else 0)
        for column, width in widths.items():
            if column == "#0":
                self.tree.column(column, width=width, minwidth=minimum[column])
            else:
                self.tree.column(column, width=width, minwidth=minimum[column])
        if self._uses_details_canvas():
            self._schedule_details_redraw()

    def _uses_details_canvas(self) -> bool:
        return self._view_mode == "details_plus" and self._sort_key == "track"

    def _library_yview(self, *args) -> None:
        view = self.details_canvas if self._uses_details_canvas() else self.tree
        view.yview(*args)

    def _on_tree_yscroll(self, first: str, last: str) -> None:
        if self._uses_details_canvas():
            return
        self.tree_scrollbar.set(first, last)
        if self._view_mode == "details_plus":
            self._schedule_tree_photos()

    def _on_details_yscroll(self, first: str, last: str) -> None:
        if not self._uses_details_canvas():
            return
        self.tree_scrollbar.set(first, last)
        try:
            value = float(first)
        except (TypeError, ValueError):
            return
        if self._details_rendering:
            self._details_first = value
            return
        if abs(value - self._details_first) < 1e-9:
            return
        self._details_first = value
        self._schedule_details_redraw()

    def _schedule_details_layout(self, _event=None) -> None:
        if self._details_layout_after is None:
            self._details_layout_after = self.after_idle(self._layout_details_canvas)

    def _layout_details_canvas(self) -> None:
        self._details_layout_after = None
        if not self._uses_details_canvas():
            self.details_canvas.place_forget()
            return
        height, width = self.tree.winfo_height(), self.tree.winfo_width()
        if height <= 1 or width <= 1:
            return
        heading_height = 0
        for y in range(height):
            if self.tree.identify_region(width // 2, y) != "heading":
                heading_height = y
                break
        if heading_height <= 0:
            # ttk themes can report "nothing" at the left edge of the heading.
            # Keep the full native heading row visible in that case.
            heading_height = max(
                36, self._details_font.metrics("linespace") + 22
                if self._details_font is not None else 36,
            )
        self.details_canvas.place(
            x=0, y=heading_height, width=width,
            height=max(1, height - heading_height),
        )
        self._draw_details_canvas()

    def _apply_selection_style(self) -> None:
        """Show the playing track in accent colours even when it is selected."""
        style_name = (
            "LibraryLarge.Treeview"
            if self._view_mode == "details_plus" else "Library.Treeview"
        )
        playing_selected = (
            len(self._selected_ids) == 1
            and self._selected_id is not None
            and self._selected_id == self._playing_id
        )
        if playing_selected:
            background = theme.mix(theme.ACCENT_SOFT, theme.ACCENT, 0.28)
            foreground = theme.contrast_text(background)
        else:
            background = theme.SELECT
            foreground = theme.TEXT
        try:
            style = ttk.Style(self.tree)
            style.map(
                style_name,
                background=[("selected", background)],
                foreground=[("selected", foreground)],
            )
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ column menu
    def _column_menu(self, event) -> str:
        menu = tk.Menu(
            self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
            activebackground=theme.SELECT, activeforeground=theme.TEXT,
            disabledforeground=theme.MUTED,
            bd=1, relief="solid", font=theme.font(9),
        )
        menu.add_command(label="Choose columns", state="disabled")
        menu.add_separator()
        for column in COLUMN_ORDER:
            marker = "\u2713" if column in self._columns else " "
            menu.add_command(
                label=f"{marker}  {HEADINGS[column]}",
                command=lambda c=column: self._toggle_column(c),
                state="disabled" if column == "title" else "normal",
            )
        menu.add_separator()
        menu.add_command(label="Reset columns", command=self._reset_columns)
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
        return "break"

    def _toggle_column(self, column: str) -> None:
        if column not in COLUMN_SPECS or column == "title":
            return
        chosen = set(self._columns)
        if column in chosen:
            chosen.discard(column)
        else:
            chosen.add(column)
        if not chosen:
            return
        self._columns = tuple(c for c in COLUMN_ORDER if c in chosen)
        self._persist_columns()
        self._configure_tree()
        self._apply(preserve_scroll=False)

    def _reset_columns(self) -> None:
        self._columns = tuple(DEFAULT_COLUMNS)
        self._persist_columns()
        self._column_width_overrides.clear()
        self._persist_column_widths()
        self._configure_tree()
        self._apply(preserve_scroll=False)

    def _view_choice_changed(self, _event=None) -> None:
        label = self.view_var.get()
        key = next((k for k, text in VIEW_OPTIONS if text == label), None)
        if key is None or key == self._view_mode:
            return
        self._set_view_mode(key)

    def _set_view_mode(self, mode: str) -> None:
        if mode not in VIEW_LABELS:
            return
        self._view_mode = mode
        self._persist_view()
        self._sync_view_controls()
        self._configure_tree()
        self._apply(preserve_scroll=False)

    def _sync_view_controls(self) -> None:
        if not hasattr(self, "view_var"):
            return
        label = VIEW_LABELS.get(self._view_mode, "Details")
        if self.view_var.get() != label:
            self.view_var.set(label)

    def _persist_view(self) -> None:
        try:
            self.app.db.set_setting("library_view", self._view_mode)
        except Exception:
            pass

    # ------------------------------------------------------------------ grid
    def _on_grid_yscroll(self, first: str, last: str) -> None:
        self.grid_scrollbar.set(first, last)
        try:
            value = float(first)
        except (TypeError, ValueError):
            return
        if self._grid_rendering:
            self._grid_first = value
            return
        if abs(value - self._grid_first) < 1e-9:
            return
        self._grid_first = value
        self._schedule_grid_redraw()

    def _schedule_grid_redraw(self) -> None:
        if self._view_mode != "grid" or self._grid_redraw_after is not None:
            return
        self._grid_redraw_after = self.after_idle(self._render_grid)

    def _grid_layout(self, columns: int) -> list[tuple[str, Any]]:
        cached = self._grid_layout_cache.get(columns)
        if cached is not None:
            return cached
        rows: list[tuple[str, Any]] = []
        current: list[tuple[int, dict[str, Any]]] = []
        previous_group = None
        for index, track in enumerate(self._visible):
            if self._sort_key == "track":
                group, label = self._disc_group(track)
                if group != previous_group:
                    if current:
                        rows.append(("tracks", current))
                        current = []
                    rows.append(("separator", label))
                    previous_group = group
            current.append((index, track))
            if len(current) == columns:
                rows.append(("tracks", current))
                current = []
        if current:
            rows.append(("tracks", current))
        self._grid_layout_cache[columns] = rows
        return rows

    def _grid_row_tops(self, columns: int) -> tuple[list[int], int, list[int]]:
        cached = self._grid_row_cache.get(columns)
        if cached is not None:
            return cached  # type: ignore[return-value]
        layout = self._grid_layout(columns)
        tops: list[int] = []
        index_tops = [GRID_PAD] * len(self._visible)
        y = GRID_PAD
        total_height = GRID_PAD * 2
        for position, (kind, payload) in enumerate(layout):
            tops.append(y)
            row_height = GRID_SECTION_H if kind == "separator" else GRID_TILE_H
            if kind == "tracks":
                for track_index, _track in payload:
                    if 0 <= track_index < len(index_tops):
                        index_tops[track_index] = y
            total_height += row_height
            if position:
                total_height += GRID_GAP
            y += row_height + GRID_GAP
        result = (tops, max(GRID_PAD * 2, total_height), index_tops)
        self._grid_row_cache[columns] = result  # type: ignore[assignment]
        return result

    @staticmethod
    def _disc_group(track: dict[str, Any]) -> tuple[tuple[Any, ...], str]:
        album = str(track.get("album") or "Unknown Album").strip() or "Unknown Album"
        disc = _to_int(track.get("disc_number"), 0)
        album_key = album.casefold()
        # One album row can contain tracks by several artists (compilations,
        # collaborations, unknown albums); keep their discs under one header.
        base = (album_key,)
        name = album
        if disc <= 0:
            return (("no-disc", *base), f"{name} · No disc number")
        return (("disc", *base, disc), f"{name} · Disc {disc}")

    def _grid_metrics(self) -> tuple[int, int, int, int, int]:
        width = max(self.grid_canvas.winfo_width(), GRID_TILE_W + GRID_PAD * 2)
        columns = max(
            1, (width - GRID_PAD * 2 + GRID_GAP) // (GRID_TILE_W + GRID_GAP)
        )
        total_width = columns * GRID_TILE_W + (columns - 1) * GRID_GAP
        left = max(GRID_PAD, (width - total_width) // 2)
        layout = self._grid_layout(columns)
        rows = len(layout)
        _tops, total_height, _index_tops = self._grid_row_tops(columns)
        return width, columns, left, rows, total_height

    def _render_grid(self) -> None:
        self._grid_redraw_after = None
        if self._view_mode != "grid":
            return
        self._grid_rendering = True
        try:
            self._draw_grid()
        finally:
            self._grid_rendering = False
            try:
                self._grid_first = float(self.grid_canvas.yview()[0])
            except (tk.TclError, IndexError):
                self._grid_first = 0.0

    def _draw_grid(self) -> None:
        self._ensure_art_generation()
        canvas = self.grid_canvas
        canvas.delete("all")
        self._grid_photos = []
        if not self._visible:
            canvas.configure(scrollregion=(0, 0, max(1, canvas.winfo_width()), 1))
            return
        width, columns, left, rows, total_height = self._grid_metrics()
        canvas.configure(scrollregion=(0, 0, width, max(1, total_height)))
        view_top = canvas.canvasy(0)
        view_bottom = view_top + max(1, canvas.winfo_height())
        layout = self._grid_layout(columns)
        tops, _total, _index_tops = self._grid_row_tops(columns)
        first = max(0, bisect.bisect_right(tops, view_top - GRID_GAP) - 1)
        end = min(len(layout), bisect.bisect_left(tops, view_bottom + GRID_GAP) + 1)
        for row in range(first, end):
            kind, payload = layout[row]
            y = tops[row]
            if kind == "separator":
                canvas.create_line(left, y + 4, width - left, y + 4,
                                   fill=theme.BORDER, width=1)
                canvas.create_text(
                    left, y + 7, text=payload, anchor="nw",
                    fill=theme.MUTED, font=theme.font(8, "bold"),
                )
            else:
                for column, (index, track) in enumerate(payload):
                    x = left + column * (GRID_TILE_W + GRID_GAP)
                    self._draw_grid_tile(canvas, x, y, index, track)

    def _draw_grid_tile(self, canvas: tk.Canvas, x: int, y: int,
                        index: int, track: dict[str, Any]) -> None:
        selected = track.get("id") in self._selected_ids
        playing = track.get("id") == self._playing_id
        if playing and selected:
            fill = theme.mix(theme.ACCENT_SOFT, theme.ACCENT, 0.28)
            outline = theme.ACCENT_HOVER
            border_width = 3
        elif playing:
            fill, outline, border_width = theme.ACCENT_SOFT, theme.ACCENT, 2
        elif selected:
            fill, outline, border_width = theme.SELECT, theme.ACCENT, 2
        else:
            fill, outline, border_width = theme.PANEL, theme.BORDER, 1
        canvas.create_rectangle(
            x, y, x + GRID_TILE_W, y + GRID_TILE_H,
            fill=fill, outline=outline, width=border_width,
        )
        cover = self._art_photo(track.get("art_key"), GRID_COVER, canvas)
        self._grid_photos.append(cover)
        canvas.create_image(
            x + (GRID_TILE_W - GRID_COVER) // 2, y + 8,
            image=cover, anchor="nw",
        )
        if playing:
            canvas.create_polygon(
                x + 7, y + 7, x + 19, y + 13, x + 7, y + 19,
                fill=theme.ACCENT, outline=theme.ACCENT,
            )
        title = self._shorten(str(track.get("title") or "Unknown title"), 40)
        artist = self._shorten(str(track.get("artist") or "Unknown artist"), 34)
        canvas.create_text(
            x + GRID_TILE_W // 2, y + GRID_COVER + 14,
            text=title, width=GRID_TILE_W - 20, justify="center",
            anchor="n", fill=(theme.ACCENT_HOVER if playing else theme.TEXT),
            font=theme.font(9, "bold"),
        )
        canvas.create_text(
            x + GRID_TILE_W // 2, y + GRID_COVER + 44,
            text=artist, width=GRID_TILE_W - 20, justify="center",
            anchor="n", fill=theme.MUTED, font=theme.font(8),
        )

    _ART_CACHE_LIMIT_BYTES = 64 * 1024 * 1024
    _ART_CACHE_LIMIT_ENTRIES = 8192

    def _cache_photo(self, key: Any, photo: ImageTk.PhotoImage) -> ImageTk.PhotoImage:
        cache = self._art_cache
        if key in cache:
            self._art_cache_bytes -= self._art_cache_weights.pop(key, 0)
        weight = max(1, photo.width()) * max(1, photo.height()) * 4 + 512
        cache[key] = photo
        self._art_cache_weights[key] = weight
        self._art_cache_bytes += weight
        cache.move_to_end(key)
        while cache and (
            len(cache) > self._ART_CACHE_LIMIT_ENTRIES
            or self._art_cache_bytes > self._ART_CACHE_LIMIT_BYTES
        ):
            old_key, _old_photo = cache.popitem(last=False)
            self._art_cache_bytes -= self._art_cache_weights.pop(old_key, 0)
        if self._art_cache_bytes < 0:
            self._art_cache_bytes = 0
        return photo

    def _clear_art_cache(self) -> None:
        self._art_cache.clear()
        self._art_cache_weights.clear()
        self._art_cache_bytes = 0
        self._fit_cache.clear()

    def _forget_tree_photos(self) -> None:
        first, last = self._tree_photo_range
        if first >= 0 and self._tree_row_iids:
            for row in range(max(0, first), min(len(self._tree_row_iids), last)):
                try:
                    self.tree.item(self._tree_row_iids[row], image="")
                except tk.TclError:
                    pass
        self._tree_photos.clear()
        self._tree_photo_range = (-1, -1)

    def _ensure_art_generation(self) -> None:
        generation = artwork.cache_generation()
        if generation == self._art_generation:
            return
        self._art_generation = generation
        self._clear_art_cache()
        self._forget_tree_photos()
        self._grid_photos.clear()
        self._details_photos.clear()
        if self._view_mode == "grid":
            if not self._grid_rendering:
                self._schedule_grid_redraw()
        elif self._uses_details_canvas():
            if not self._details_rendering:
                self._schedule_details_redraw()
        elif self._view_mode == "details_plus":
            self._schedule_tree_photos()

    def clear_caches(self) -> None:
        """Drop widget-level image caches after artwork caches changed."""
        self._art_generation = artwork.cache_generation()
        self._clear_art_cache()
        self._forget_tree_photos()
        self._grid_photos.clear()
        self._details_photos.clear()
        self._empty_photo = None
        if self._view_mode == "grid":
            self._schedule_grid_redraw()
        elif self._uses_details_canvas():
            self._schedule_details_redraw()
        elif self._view_mode == "details_plus":
            self._schedule_tree_photos()

    def _art_photo(self, art_key: str | None, size: int,
                   parent: tk.Misc) -> ImageTk.PhotoImage:
        self._ensure_art_generation()
        key = (self._art_generation, art_key, int(size))
        photo = self._art_cache.get(key)
        if photo is not None:
            self._art_cache.move_to_end(key)
            return photo
        photo = artwork.cover_photo(art_key, size, parent)
        return self._cache_photo(key, photo)

    @staticmethod
    def _shorten(text: str, limit: int) -> str:
        return text if len(text) <= limit else text[:limit - 1].rstrip() + "\u2026"

    def _grid_index_at(self, x: int, y: int) -> int | None:
        if not self._visible:
            return None
        _width, columns, left, _rows, _height = self._grid_metrics()
        if x < left:
            return None
        column = int((x - left) // (GRID_TILE_W + GRID_GAP))
        if column < 0 or column >= columns:
            return None
        cell_x = left + column * (GRID_TILE_W + GRID_GAP)
        if x > cell_x + GRID_TILE_W:
            return None
        content_y = self.grid_canvas.canvasy(y)
        layout = self._grid_layout(columns)
        tops, _total, _index_tops = self._grid_row_tops(columns)
        row = bisect.bisect_right(tops, content_y) - 1
        if row < 0 or row >= len(layout):
            return None
        kind, payload = layout[row]
        row_height = GRID_SECTION_H if kind == "separator" else GRID_TILE_H
        if not (tops[row] <= content_y <= tops[row] + row_height):
            return None
        if kind != "tracks":
            return None
        if column >= len(payload):
            return None
        return payload[column][0]

    def _grid_click(self, event) -> None:
        self.grid_canvas.focus_set()
        index = self._grid_index_at(event.x, event.y)
        if index is None:
            self._clear_selection()
            return
        self._handle_click_selection(
            int(self._visible[index]["id"]), getattr(event, "state", 0)
        )

    def _grid_double_click(self, event) -> None:
        if getattr(event, "state", 0) & (self._SHIFT_MASK | self._CONTROL_MASK):
            self._grid_click(event)
            return
        index = self._grid_index_at(event.x, event.y)
        if index is not None:
            self._play_id(int(self._visible[index]["id"]))

    def _grid_context_menu(self, event) -> str:
        index = self._grid_index_at(event.x, event.y)
        if index is None:
            return "break"
        track = self._visible[index]
        self._context_select_track(int(track["id"]))
        self._open_track_menu(track, event.x_root, event.y_root)
        return "break"

    def _grid_wheel(self, event) -> str | None:
        if self._view_mode == "grid" and self.grid_canvas.winfo_ismapped():
            canvas = self.grid_canvas
        elif self._uses_details_canvas() and self.details_canvas.winfo_ismapped():
            canvas = self.details_canvas
        else:
            return None
        try:
            pointer_x, pointer_y = canvas.winfo_pointerxy()
            left = canvas.winfo_rootx()
            top = canvas.winfo_rooty()
        except tk.TclError:
            return None
        if not (left <= pointer_x < left + canvas.winfo_width()
                and top <= pointer_y < top + canvas.winfo_height()):
            return None
        step = -3 if getattr(event, "delta", 0) > 0 else 3
        canvas.yview_scroll(step, "units")
        return "break"

    def _grid_motion(self, event) -> None:
        index = self._grid_index_at(event.x, event.y)
        if index == self._grid_hover_index:
            return
        self._grid_hover_index = index
        self.grid_canvas.configure(cursor="hand2" if index is not None else "")

    # ------------------------------------------------------------------ data
    def invalidate_playlist_cache(self, playlist_id: int | None = None) -> None:
        if playlist_id is None:
            self._playlist_ids_cache.clear()
        else:
            try:
                self._playlist_ids_cache.pop(int(playlist_id), None)
            except (TypeError, ValueError):
                self._playlist_ids_cache.clear()

    def refresh(self, preserve_scroll: bool = True) -> None:
        previous = self._current_scroll() if preserve_scroll else 0.0
        self._all_tracks = self.app.apply_wav_overrides(self.app.db.all_tracks())
        try:
            self._stats_cache = self.app.db.library_stats() or self._stats_cache
        except Exception:
            pass
        self._stats_loaded = True
        self._playlist_ids_cache.clear()
        self._apply(preserve_scroll, previous)

    def refresh_view(self, preserve_scroll: bool = True) -> None:
        """Re-apply filters, search and sorting without reloading the library."""
        previous = self._current_scroll() if preserve_scroll else 0.0
        self._apply(preserve_scroll, previous)

    def update_track(
        self, old_id: Any, updated: dict[str, Any],
        preserve_scroll: bool = True,
    ) -> None:
        """Replace one track in memory and re-apply without a full DB reload."""
        wanted: set[int] = set()
        for value in (old_id, updated.get("id")):
            try:
                wanted.add(int(value))
            except (TypeError, ValueError):
                continue
        replaced = False
        if wanted:
            for index, track in enumerate(self._all_tracks):
                if _to_int(track.get("id"), -1) in wanted:
                    self._all_tracks[index] = dict(updated)
                    replaced = True
                    break
        if not replaced:
            self.refresh(preserve_scroll=preserve_scroll)
            return
        self._stats_loaded = False
        self.refresh_view(preserve_scroll=preserve_scroll)

    def remove_tracks(
        self, track_ids: Iterable[Any], preserve_scroll: bool = True,
    ) -> None:
        """Drop removed tracks from memory and re-apply without a full reload."""
        ids: set[int] = set()
        for value in track_ids:
            try:
                ids.add(int(value))
            except (TypeError, ValueError):
                continue
        if not ids:
            return
        self._all_tracks = [
            track for track in self._all_tracks
            if _to_int(track.get("id"), -1) not in ids
        ]
        self._stats_loaded = False
        self.refresh_view(preserve_scroll=preserve_scroll)

    def _current_scroll(self) -> float:
        try:
            if self._view_mode == "grid":
                view = self.grid_canvas
            elif self._uses_details_canvas():
                view = self.details_canvas
            else:
                view = self.tree
            return float(view.yview()[0])
        except (tk.TclError, IndexError):
            return 0.0

    def _on_search(self, *_args) -> None:
        if self._suppress_search:
            return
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

    def _playlist_filter(self) -> int | None:
        return getattr(self.app, "playlist_filter", None)

    def _album_filter(self) -> str | None:
        return getattr(self.app, "album_filter", None)

    def _album_filter_key(self) -> str | None:
        app = getattr(self, "app", None)
        return getattr(app, "album_filter_key", None) if app else None

    def _album_splits(self) -> dict[str, str]:
        app = getattr(self, "app", None)
        if app is None:
            return {}
        return getattr(app, "album_splits", None) or {}

    def _album_group_tracks(self) -> dict[int, str]:
        app = getattr(self, "app", None)
        if app is None:
            return {}
        groups = getattr(app, "album_groups", None) or {}
        tracks = groups.get("tracks", {}) if isinstance(groups, dict) else {}
        return tracks if isinstance(tracks, dict) else {}

    def _album_group_targets(self, album_name: str) -> list[dict[str, Any]]:
        app = getattr(self, "app", None)
        if app is None:
            return []
        groups = getattr(app, "album_groups", None) or {}
        info = groups.get("groups", {}) if isinstance(groups, dict) else {}
        if not isinstance(info, dict):
            return []
        key = str(album_name or "").strip().casefold()
        targets = [
            group for group in info.values()
            if isinstance(group, dict)
            and str(
                group.get("album_key") or group.get("album") or ""
            ).strip().casefold() == key
        ]
        targets.sort(key=lambda group: (
            str(group.get("label") or "").casefold(),
            str(group.get("group_id") or ""),
        ))
        return targets

    def _artist_filter(self) -> str | None:
        return getattr(self.app, "artist_filter", None)

    def _genre_filter(self) -> str | None:
        return getattr(self.app, "genre_filter", None)

    def _year_filter(self) -> int | None:
        value = getattr(self.app, "year_filter", None)
        try:
            return int(value) if value is not None else None
        except (TypeError, ValueError):
            return None

    def _filtered(self) -> list[dict[str, Any]]:
        tracks = self._all_tracks
        folder = self._folder_filter()
        playlist_id = self._playlist_filter()
        album = self._album_filter()
        album_identity = self._album_filter_key()
        album_splits = self._album_splits()
        album_group_tracks = self._album_group_tracks()
        artist = self._artist_filter()
        genre = self._genre_filter()
        year = self._year_filter()
        query = self._search.strip().casefold()

        playlist_ids: set[int] | None = None
        if playlist_id is not None:
            try:
                pid = int(playlist_id)
            except (TypeError, ValueError):
                pid = None
            if pid is None:
                playlist_ids = set()
            else:
                playlist_ids = self._playlist_ids_cache.get(pid)
                if playlist_ids is None:
                    try:
                        playlist_ids = self.app.db.playlist_track_ids(pid)
                    except Exception:
                        playlist_ids = set()
                    self._playlist_ids_cache[pid] = playlist_ids

        album_key = str(album).strip().casefold() if album else None
        artist_key = str(artist).strip().casefold() if artist else None
        genre_key = str(genre).strip().casefold() if genre else None
        folder_norm = folder_prefix = None
        if folder:
            folder_norm = os.path.normcase(os.path.normpath(str(folder)))
            folder_prefix = (
                folder_norm if folder_norm.endswith(os.sep)
                else folder_norm + os.sep
            )
        if (playlist_ids is None and album_key is None
                and album_identity is None and artist_key is None
                and genre_key is None and year is None and folder_norm is None
                and not query):
            return list(tracks)

        result: list[dict[str, Any]] = []
        for track in tracks:
            if playlist_ids is not None:
                try:
                    if int(track.get("id")) not in playlist_ids:
                        continue
                except (TypeError, ValueError):
                    continue
            if album_key is not None or album_identity is not None:
                if album_identity is not None:
                    try:
                        group_id = album_group_tracks.get(int(track["id"]))
                    except (KeyError, TypeError, ValueError):
                        group_id = None
                    track_key = album_identity_key(
                        track.get("album"), track.get("artist"),
                        track.get("path"), album_splits, group_id,
                    )
                    if track_key != album_identity:
                        continue
                else:
                    value = str(
                        track.get("album") or "Unknown Album"
                    ).strip()
                    if (value or "Unknown Album").casefold() != album_key:
                        continue
            if artist_key is not None:
                value = str(track.get("artist") or "Unknown Artist").strip()
                if (value or "Unknown Artist").casefold() != artist_key:
                    continue
            if genre_key is not None:
                value = str(track.get("genre") or "Unknown Genre").strip()
                if (value or "Unknown Genre").casefold() != genre_key:
                    continue
            if year is not None and _to_int(track.get("year"), 0) != year:
                continue
            if folder_norm is not None:
                path = str(track.get("path") or "")
                if not path:
                    continue
                norm_path = os.path.normcase(os.path.normpath(path))
                if not (norm_path == folder_norm
                        or norm_path.startswith(folder_prefix)):
                    continue
            if query:
                if (query not in str(track.get("title", "")).casefold()
                        and query not in str(track.get("artist", "")).casefold()
                        and query not in str(track.get("album", "")).casefold()
                        and query not in str(track.get("genre", "")).casefold()):
                    continue
            result.append(track)
        return result

    def _sort_tracks(self, tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        sort_key = self._sort_key
        reverse = not self._ascending
        if sort_key == "title":
            key = lambda t: (
                str(t.get("title", "")).casefold(),
                str(t.get("artist", "")).casefold(),
            )
        elif sort_key == "artist":
            key = lambda t: (
                str(t.get("artist", "")).casefold(),
                str(t.get("album", "")).casefold(),
                _to_int(t.get("disc_number"), 0),
                _to_int(t.get("track_number"), 0),
                str(t.get("title", "")).casefold(),
            )
        elif sort_key == "album":
            key = lambda t: (
                str(t.get("album", "")).casefold(),
                _to_int(t.get("disc_number"), 0),
                _to_int(t.get("track_number"), 0),
                str(t.get("title", "")).casefold(),
            )
        elif sort_key == "track":
            def key(t):
                artist = (
                    str(t.get("artist", "")).strip().casefold()
                    or "unknown artist"
                )
                album = (str(t.get("album", "")).strip().casefold()
                         or "unknown album")
                disc = _to_int(t.get("disc_number"), 0)
                track_number = _to_int(t.get("track_number"), 0)
                title = str(t.get("title", "")).casefold()
                missing_track = track_number <= 0
                return (
                    album, artist, disc <= 0, disc, missing_track,
                    title if missing_track else track_number, artist, title,
                )
        elif sort_key == "genre":
            key = lambda t: (
                str(t.get("genre", "")).casefold(),
                str(t.get("artist", "")).casefold(),
                str(t.get("title", "")).casefold(),
            )
        elif sort_key == "year":
            key = lambda t: (
                _to_int(t.get("year"), 0),
                str(t.get("artist", "")).casefold(),
                str(t.get("album", "")).casefold(),
                _to_int(t.get("disc_number"), 0),
                _to_int(t.get("track_number"), 0),
                str(t.get("title", "")).casefold(),
            )
        elif sort_key == "added":
            key = lambda t: (
                _to_float(t.get("added_at"), 0.0),
                str(t.get("artist", "")).casefold(),
                str(t.get("album", "")).casefold(),
                str(t.get("title", "")).casefold(),
            )
        elif sort_key == "time":
            key = lambda t: (
                _to_float(t.get("duration"), 0.0),
                str(t.get("artist", "")).casefold(),
                str(t.get("title", "")).casefold(),
            )
        else:
            key = lambda t: (str(t.get("title", "")).casefold(),)
        return sorted(tracks, key=key, reverse=reverse)

    def _apply(self, preserve_scroll: bool = True, previous: float = 0.0) -> None:
        self._visible = self._sort_tracks(self._filtered())
        visible_ids: set[int] = set()
        visible_index: dict[int, int] = {}
        seconds = 0.0
        for index, track in enumerate(self._visible):
            seconds += _to_float(track.get("duration"), 0.0)
            if track.get("id") is None:
                continue
            try:
                track_id = int(track["id"])
            except (TypeError, ValueError):
                continue
            visible_ids.add(track_id)
            visible_index[track_id] = index
        self._visible_ids_cache = visible_ids
        self._visible_index = visible_index
        self._visible_seconds = seconds
        self._grid_layout_cache.clear()
        self._grid_row_cache.clear()
        self._grid_hover_index = None
        self._prune_selection()
        if self._view_mode == "grid":
            if not preserve_scroll:
                try:
                    self.grid_canvas.yview_moveto(0)
                except tk.TclError:
                    pass
            self._update_labels()
            self._update_empty_state()
            self._schedule_grid_redraw()
        else:
            if not preserve_scroll and self._uses_details_canvas():
                self.details_canvas.yview_moveto(0)
            self._render_tree()
            self._update_labels()
            self._update_empty_state()
            self._update_headings()
        if preserve_scroll:
            if self._scroll_after is not None:
                try:
                    self.after_cancel(self._scroll_after)
                except tk.TclError:
                    pass
            self._scroll_after = self.after_idle(
                lambda: self._finish_scroll_restore(previous)
            )

    def _finish_scroll_restore(self, previous: float) -> None:
        self._scroll_after = None
        try:
            if self.winfo_exists():
                self._restore_scroll(previous)
        except tk.TclError:
            pass

    def _restore_scroll(self, previous: float) -> None:
        try:
            if self._view_mode == "grid":
                view = self.grid_canvas
            elif self._uses_details_canvas():
                view = self.details_canvas
            else:
                view = self.tree
            view.yview_moveto(previous)
        except tk.TclError:
            pass

    # ------------------------------------------------------------------ render
    def _row_photo(self, art_key: str | None, playing: bool,
                   background: str) -> ImageTk.PhotoImage:
        self._ensure_art_generation()
        key = (self._art_generation, "row", art_key, 40, background,
               bool(playing), ROW_BADGE_GUTTER, ROW_TITLE_GAP)
        photo = self._art_cache.get(key)
        if photo is not None:
            self._art_cache.move_to_end(key)
            return photo
        photo = artwork.row_cover_photo(
            art_key, 40, self.tree, background, playing,
            gutter=ROW_BADGE_GUTTER, gap=ROW_TITLE_GAP,
        )
        return self._cache_photo(key, photo)

    @staticmethod
    def _detail_plus_title(track: dict[str, Any], playing: bool = False) -> str:
        # The play badge sits in a reserved gutter to the left of the cover.
        return str(track.get("title", ""))

    @staticmethod
    def _added_label(value: Any) -> str:
        try:
            stamp = float(value or 0)
        except (TypeError, ValueError):
            return ""
        if stamp <= 0:
            return ""
        try:
            return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d")
        except (OverflowError, OSError, ValueError):
            return ""

    def _cell(self, track: dict[str, Any], column: str, index: int) -> str:
        if column == "num":
            return (
                "\u25b6" if track.get("id") == self._playing_id
                else str(index + 1)
            )
        if column == "title":
            return str(track.get("title", ""))
        if column == "artist":
            return str(track.get("artist", ""))
        if column == "album":
            album = str(track.get("album", ""))
            return "" if album == "Unknown Album" else album
        if column == "genre":
            genre = str(track.get("genre", ""))
            return "" if genre == "Unknown Genre" else genre
        if column == "year":
            year = _to_int(track.get("year"), 0)
            return str(year) if year > 0 else ""
        if column == "track":
            value = _to_int(track.get("track_number"), 0)
            return str(value) if value else ""
        if column == "disc":
            value = _to_int(track.get("disc_number"), 0)
            return str(value) if value else ""
        if column == "added":
            return self._added_label(track.get("added_at"))
        if column == "path":
            return str(track.get("path", ""))
        if column == "time":
            return formatting.duration(_to_float(track.get("duration"), 0.0))
        return ""

    def _row_values(self, track: dict[str, Any], index: int,
                    detail_plus: bool,
                    columns: tuple[str, ...] | None = None) -> tuple[str, ...]:
        if columns is None:
            columns = self._display_columns()
        return tuple(
            "" if column == TIME_SPACER else self._cell(track, column, index)
            for column in columns
        )

    def _make_details_rows(self) -> list[tuple[str, Any, int, int]]:
        rows: list[tuple[str, Any, int, int]] = []
        offsets: list[int] = []
        track_rows: dict[int, int] = {}
        previous_group = None
        total = 0
        disc_height = self._details_disc_height()
        for index, track in enumerate(self._visible):
            group, label = self._disc_group(track)
            if group != previous_group:
                offsets.append(total)
                rows.append(("separator", label, -1, disc_height))
                total += disc_height
            previous_group = group
            offsets.append(total)
            row_index = len(rows)
            rows.append(("track", track, index, DETAILS_TRACK_ROW_H))
            if track.get("id") is not None:
                try:
                    track_rows[int(track["id"])] = row_index
                except (TypeError, ValueError):
                    pass
            total += DETAILS_TRACK_ROW_H
        self._details_offsets = offsets
        self._details_total_height = total
        self._details_track_rows = track_rows
        return rows

    def _details_disc_height(self) -> int:
        font = self._details_separator_font
        return max(
            DETAILS_DISC_ROW_H,
            (font.metrics("linespace") + 6) if font is not None else 0,
        )

    def _fit_details_text(self, text: str, width: int,
                          font: tkfont.Font | None = None) -> str:
        measure_font = font or self._details_font
        if not text or width <= 0 or measure_font is None:
            return "" if width <= 0 else text
        cache_key = (id(measure_font), text, width)
        cached = self._fit_cache.get(cache_key)
        if cached is not None:
            self._fit_cache.move_to_end(cache_key)
            return cached
        if measure_font.measure(text) <= width:
            result = text
        else:
            low, high = 0, len(text)
            while low < high:
                middle = (low + high + 1) // 2
                if measure_font.measure(text[:middle].rstrip() + "…") <= width:
                    low = middle
                else:
                    high = middle - 1
            result = text[:low].rstrip() + "…" if low else "…"
        self._fit_cache[cache_key] = result
        self._fit_cache.move_to_end(cache_key)
        while len(self._fit_cache) > 4096:
            self._fit_cache.popitem(last=False)
        return result

    def _draw_details_canvas(self) -> None:
        if not self._uses_details_canvas() or not self.details_canvas.winfo_exists():
            return
        canvas = self.details_canvas
        self._details_rendering = True
        try:
            self._ensure_art_generation()
            canvas.delete("all")
            self._details_photos = []
            width = max(1, canvas.winfo_width())
            rows = self._details_rows
            offsets = self._details_offsets
            if len(offsets) != len(rows):
                offsets = []
                total = 0
                for _kind, _value, _index, height in rows:
                    offsets.append(total)
                    total += height
                self._details_offsets = offsets
                self._details_total_height = total
            total_height = self._details_total_height
            canvas.configure(scrollregion=(0, 0, width, max(1, total_height)))

            title_width = int(self.tree.column("#0", "width"))
            columns = [
                (column, int(self.tree.column(column, "width")))
                for column in self._display_columns()
            ]
            view_top = max(0.0, canvas.canvasy(0))
            view_height = max(1, canvas.winfo_height())
            view_bottom = view_top + view_height
            if rows:
                first = max(0, bisect.bisect_right(offsets, view_top) - 1)
                end = min(len(rows), bisect.bisect_left(offsets, view_bottom) + 1)
            else:
                first = end = 0
            for row_index in range(first, end):
                kind, payload, index, row_height = rows[row_index]
                y = offsets[row_index]
                if kind == "separator":
                    fill = theme.mix(theme.SURFACE_3, theme.WHITE, 0.08)
                    canvas.create_rectangle(
                        0, y, width, y + row_height, fill=fill, outline="",
                    )
                    label = self._fit_details_text(
                        str(payload), width - 16, self._details_separator_font,
                    )
                    canvas.create_text(
                        8, y + row_height / 2, text=label, anchor="w",
                        fill=theme.TEXT_SOFT,
                        font=self._details_separator_font or theme.font(8, "bold"),
                    )
                    continue

                track = payload
                playing = track.get("id") == self._playing_id
                selected = track.get("id") in self._selected_ids
                if playing and selected:
                    fill = theme.mix(theme.ACCENT_SOFT, theme.ACCENT, 0.28)
                    foreground = theme.contrast_text(fill)
                elif playing:
                    fill, foreground = theme.ACCENT_SOFT, theme.ACCENT_HOVER
                elif selected:
                    fill, foreground = theme.SELECT, theme.TEXT
                else:
                    fill = theme.PANEL if index % 2 == 0 else theme.ROW_ALT
                    foreground = theme.TEXT
                canvas.create_rectangle(
                    0, y, width, y + row_height, fill=fill, outline="",
                )
                photo = self._row_photo(track.get("art_key"), playing, fill)
                self._details_photos.append(photo)
                image_x = 4
                canvas.create_image(
                    image_x, y + (row_height - 40) // 2, image=photo, anchor="nw",
                )
                title_x = image_x + photo.width()
                title = self._fit_details_text(
                    str(track.get("title") or ""), title_width - title_x - 8,
                )
                canvas.create_text(
                    title_x, y + row_height / 2, text=title, anchor="w",
                    fill=foreground, font=self._details_font or theme.font(9),
                )

                x = title_width
                for column, column_width in columns:
                    if column == TIME_SPACER:
                        x += column_width
                        continue
                    value = self._fit_details_text(
                        self._cell(track, column, index), column_width - 16,
                    )
                    anchor = COLUMN_SPECS[column][2]
                    text_x = (x + 8 if anchor == "w" else
                              x + column_width - 8 if anchor == "e" else
                              x + column_width / 2)
                    canvas.create_text(
                        text_x, y + row_height / 2, text=value, anchor=anchor,
                        fill=foreground, font=self._details_font or theme.font(9),
                    )
                    x += column_width
        finally:
            self._details_rendering = False
            try:
                self._details_first = float(self.details_canvas.yview()[0])
            except (tk.TclError, IndexError):
                pass

    def _details_row_at(self, y: int) -> int | None:
        if not self._details_rows or len(self._details_offsets) != len(self._details_rows):
            return None
        content_y = self.details_canvas.canvasy(y)
        index = bisect.bisect_right(self._details_offsets, content_y) - 1
        if index < 0 or index >= len(self._details_rows):
            return None
        kind, _value, track_index, height = self._details_rows[index]
        top = self._details_offsets[index]
        if not (top <= content_y < top + height):
            return None
        return track_index if kind == "track" else None

    def _details_click(self, event) -> None:
        self.details_canvas.focus_set()
        index = self._details_row_at(event.y)
        if index is None:
            self._clear_selection()
            return
        self._handle_click_selection(
            int(self._visible[index]["id"]), getattr(event, "state", 0)
        )

    def _details_double_click(self, event) -> None:
        if getattr(event, "state", 0) & (self._SHIFT_MASK | self._CONTROL_MASK):
            self._details_click(event)
            return
        index = self._details_row_at(event.y)
        if index is not None:
            self._play_id(int(self._visible[index]["id"]))

    def _details_context_menu(self, event) -> str:
        index = self._details_row_at(event.y)
        if index is None:
            return "break"
        track = self._visible[index]
        self._context_select_track(int(track["id"]))
        self._open_track_menu(track, event.x_root, event.y_root)
        return "break"

    def _move_details_selection(self, direction: int, event=None) -> str:
        if not self._visible:
            return "break"
        current = (
            self._visible_index.get(self._selected_id)
            if self._selected_id is not None else None
        )
        if current is None:
            index = 0 if direction > 0 else len(self._visible) - 1
        else:
            index = max(0, min(len(self._visible) - 1, current + direction))
        return self._move_details_to(index, event)

    def _move_details_to(self, index: int, event=None) -> str:
        if not self._visible:
            return "break"
        if index < 0:
            index = len(self._visible) - 1
        index = max(0, min(len(self._visible) - 1, index))
        track_id = int(self._visible[index]["id"])
        self._keyboard_select(track_id, event)
        self._scroll_details_to(track_id)
        return "break"

    def _render_tree(self) -> None:
        self._ensure_art_generation()
        detail_plus = self._view_mode == "details_plus"
        if self._uses_details_canvas():
            children = self.tree.get_children()
            if children:
                self.tree.delete(*children)
            self._tree_photos = {}
            self._tree_photo_range = (-1, -1)
            self._tree_row_iids = []
            self._tree_ids = []
            self._tree_row_map = {}
            self._tree_row_keys = {}
            self._tree_render_meta = None
            self._details_rows = self._make_details_rows()
            selection = self.tree.selection()
            if selection:
                self.tree.selection_remove(*selection)
            self._schedule_details_layout()
            self._apply_selection_style()
            return
        self.details_canvas.place_forget()
        display_columns = self._display_columns()
        sort_by_track = self._sort_key == "track"
        row_specs: list[tuple[str, Any, int, str, int | None]] = []
        iids: list[str] = []
        ids: list[int | None] = []
        previous_group = None
        separator_index = 0
        for index, track in enumerate(self._visible):
            if sort_by_track:
                group, label = self._disc_group(track)
                if group != previous_group:
                    iid = f"disc-separator-{separator_index}"
                    separator_index += 1
                    row_specs.append(("separator", label, -1, iid, None))
                    iids.append(iid)
                    ids.append(None)
                previous_group = group
            try:
                track_id = int(track["id"]) if track.get("id") is not None else None
            except (TypeError, ValueError):
                track_id = None
            if track_id is None:
                continue
            iid = str(track_id)
            row_specs.append(("track", track, index, iid, track_id))
            iids.append(iid)
            ids.append(track_id)
        meta = (self._view_mode, self._sort_key, display_columns)
        same_structure = (
            self._tree_render_meta == meta
            and self._tree_row_iids == iids
            and self._tree_ids == ids
        )
        if same_structure:
            for kind, payload, index, iid, track_id in row_specs:
                if kind == "separator":
                    label = str(payload)
                    values = tuple(
                        label if column == "title" else ""
                        for column in display_columns
                    )
                    key = ("sep", label, values)
                    if self._tree_row_keys.get(iid) == key:
                        continue
                    self._tree_row_keys[iid] = key
                    try:
                        self.tree.item(
                            iid, text=label if detail_plus else "",
                            values=values, tags=("disc_separator",),
                        )
                    except tk.TclError:
                        pass
                    continue
                track = payload
                playing = track_id == self._playing_id
                if playing:
                    tags: tuple[str, ...] = ("playing",)
                    background = theme.ACCENT_SOFT
                else:
                    odd = index % 2 == 0
                    tags = ("odd" if odd else "even",)
                    background = theme.PANEL if odd else theme.ROW_ALT
                values = self._row_values(
                    track, index, detail_plus, display_columns
                )
                title = self._detail_plus_title(track, playing) if detail_plus else ""
                key = (
                    values, tags,
                    (title, track.get("art_key")) if detail_plus else None,
                )
                if self._tree_row_keys.get(iid) == key:
                    continue
                self._tree_row_keys[iid] = key
                try:
                    if detail_plus:
                        if track_id in self._tree_photos:
                            photo = self._row_photo(
                                track.get("art_key"), playing, background
                            )
                            self._tree_photos[track_id] = photo
                            self.tree.item(
                                iid, text=title, image=photo,
                                values=values, tags=tags,
                            )
                        else:
                            self.tree.item(
                                iid, text=title, values=values, tags=tags,
                                image="",
                            )
                    else:
                        self.tree.item(iid, values=values, tags=tags)
                except tk.TclError:
                    pass
            self._sync_tree_selection()
            return

        # Reconcile the existing Treeview rows instead of deleting and
        # re-inserting the whole list on every filter, search or sort.
        self._forget_tree_photos()
        children = list(self.tree.get_children())
        desired = set(iids)
        obsolete = [child for child in children if child not in desired]
        if obsolete:
            self.tree.delete(*obsolete)
            for child in obsolete:
                self._tree_row_keys.pop(child, None)
        existing = {child for child in children if child in desired}
        desired_existing = [iid for iid in iids if iid in existing]
        current_existing = [child for child in children if child in existing]
        if desired_existing != current_existing:
            for iid in desired_existing:
                try:
                    self.tree.move(iid, "", "end")
                except tk.TclError:
                    pass

        for position, (kind, payload, index, iid, track_id) in enumerate(row_specs):
            is_new = iid not in existing
            if kind == "separator":
                label = str(payload)
                values = tuple(
                    label if column == "title" else ""
                    for column in display_columns
                )
                key = ("sep", label, values)
                if not is_new and self._tree_row_keys.get(iid) == key:
                    continue
                self._tree_row_keys[iid] = key
                try:
                    if is_new:
                        self.tree.insert(
                            "", position, iid=iid,
                            text=label if detail_plus else "",
                            values=values, tags=("disc_separator",),
                        )
                    else:
                        self.tree.item(
                            iid, text=label if detail_plus else "",
                            values=values, tags=("disc_separator",),
                            image="",
                        )
                except tk.TclError:
                    pass
                continue
            track = payload
            playing = track_id == self._playing_id
            if playing:
                tags = ("playing",)
            else:
                odd = index % 2 == 0
                tags = ("odd" if odd else "even",)
            values = self._row_values(track, index, detail_plus, display_columns)
            title = self._detail_plus_title(track, playing) if detail_plus else ""
            key = (
                values, tags,
                (title, track.get("art_key")) if detail_plus else None,
            )
            if not is_new and self._tree_row_keys.get(iid) == key:
                continue
            self._tree_row_keys[iid] = key
            try:
                if is_new:
                    if detail_plus:
                        self.tree.insert(
                            "", position, iid=iid, text=title,
                            values=values, tags=tags,
                        )
                    else:
                        self.tree.insert(
                            "", position, iid=iid, values=values, tags=tags,
                        )
                elif detail_plus:
                    self.tree.item(
                        iid, text=title, values=values, tags=tags, image="",
                    )
                else:
                    self.tree.item(iid, values=values, tags=tags)
            except tk.TclError:
                pass
        self._tree_row_iids = iids
        self._tree_ids = ids
        self._tree_row_map = {
            track_id: position for position, track_id in enumerate(ids)
            if track_id is not None
        }
        self._tree_render_meta = meta
        try:
            self.tree.yview_moveto(0.0)
        except tk.TclError:
            pass
        self.tree_scrollbar.set(0, 1)
        if detail_plus:
            self._schedule_tree_photos()
        self._sync_tree_selection()

    def _schedule_tree_photos(self) -> None:
        if self._view_mode != "details_plus" or self._uses_details_canvas():
            return
        if self._tree_photo_after is not None:
            return
        try:
            self._tree_photo_after = self.after_idle(self._update_tree_photos)
        except tk.TclError:
            self._tree_photo_after = None

    def _update_tree_photos(self) -> None:
        self._ensure_art_generation()
        self._tree_photo_after = None
        if self._view_mode != "details_plus" or self._uses_details_canvas():
            self._tree_photos.clear()
            self._tree_photo_range = (-1, -1)
            return
        total_rows = len(self._tree_row_iids)
        if total_rows <= 0:
            self._tree_photos.clear()
            self._tree_photo_range = (-1, -1)
            return
        try:
            first_fraction, last_fraction = self.tree.yview()
        except tk.TclError:
            return
        start = max(0, int(first_fraction * total_rows) - 4)
        end = min(total_rows, int(last_fraction * total_rows) + 6)
        old_start, old_end = self._tree_photo_range
        if (start, end) == (old_start, old_end):
            return
        if old_start >= 0:
            for row in range(old_start, min(old_end, total_rows)):
                if start <= row < end:
                    continue
                track_id = self._tree_ids[row]
                if track_id is None or track_id not in self._tree_photos:
                    continue
                try:
                    self.tree.item(self._tree_row_iids[row], image="")
                except tk.TclError:
                    pass
                self._tree_photos.pop(track_id, None)
        for row in range(start, end):
            track_id = self._tree_ids[row]
            if track_id is None or track_id in self._tree_photos:
                continue
            index = self._visible_index.get(track_id)
            if index is None:
                continue
            track = self._visible[index]
            playing = track_id == self._playing_id
            background = (
                theme.ACCENT_SOFT if playing
                else (theme.PANEL if index % 2 == 0 else theme.ROW_ALT)
            )
            photo = self._row_photo(track.get("art_key"), playing, background)
            self._tree_photos[track_id] = photo
            try:
                self.tree.item(self._tree_row_iids[row], image=photo)
            except tk.TclError:
                pass
        self._tree_photo_range = (start, end)

    def _update_labels(self) -> None:
        if not self._stats_loaded:
            try:
                stats = self.app.db.library_stats() or self._stats_cache
            except Exception:
                stats = self._stats_cache
            self._stats_cache = stats
            self._stats_loaded = True
        stats = self._stats_cache
        total = int(stats.get("tracks", 0))
        visible = len(self._visible)
        folder = self._folder_filter()
        playlist_id = self._playlist_filter()
        album = self._album_filter()
        artist = self._artist_filter()
        genre = self._genre_filter()
        year = self._year_filter()
        search_active = bool(self._search.strip())
        chip = ""
        filtered = bool(
            folder or playlist_id is not None or album or artist or genre
            or year is not None
        )
        if folder:
            name = os.path.basename(os.path.normpath(folder)) or folder
            self.subtitle_label.configure(text=f"Showing music from {name}")
            chip = f"Folder: {name}  \u00d7"
        elif playlist_id is not None:
            item = self.app.db.get_playlist(int(playlist_id))
            name = str(item.get("name") if item else "Playlist")
            self.subtitle_label.configure(text=f"Showing playlist {name}")
            chip = f"Playlist: {name}  \u00d7"
        elif album:
            self.subtitle_label.configure(text=f"Showing album {album}")
            chip = f"Album: {album}  \u00d7"
        elif artist:
            self.subtitle_label.configure(text=f"Showing songs by {artist}")
            chip = f"Artist: {artist}  \u00d7"
        elif genre:
            self.subtitle_label.configure(text=f"Showing {genre} songs")
            chip = f"Genre: {genre}  \u00d7"
        elif year is not None:
            self.subtitle_label.configure(text=f"Showing songs from {year}")
            chip = f"Year: {year}  \u00d7"
        else:
            if total:
                self.subtitle_label.configure(
                    text=f"{total:,} songs \u00b7 "
                         f"{formatting.duration_long(stats.get('seconds', 0))}"
                )
            else:
                self.subtitle_label.configure(text="")

        if chip:
            self.filter_chip.configure(text=chip)
            if not self.filter_chip.winfo_ismapped():
                self.filter_chip.pack(side="left", padx=(10, 0))
        else:
            self.filter_chip.pack_forget()

        parts = [f"{visible:,} of {total:,} songs"
                 if (search_active or filtered) else f"{total:,} songs"]
        if visible:
            parts.append(formatting.duration_long(self._visible_seconds))
        self.footer_label.configure(text="  \u00b7  ".join(parts))

        label = SORT_LABELS.get(self._sort_key, self._sort_key.title())
        if self._sort_key == "time":
            direction = "shortest" if self._ascending else "longest"
        elif self._sort_key in {"year", "added"}:
            direction = "oldest" if self._ascending else "newest"
        elif self._sort_key == "track":
            direction = "lowest" if self._ascending else "highest"
        else:
            direction = "A-Z" if self._ascending else "Z-A"
        self.sort_label.configure(
            text=f"Sorted by {label.lower()} ({direction} first)"
        )

    def _update_headings(self) -> None:
        if self._view_mode == "details_plus":
            arrow = ""
            if self._sort_key == "title":
                arrow = "  \u2191" if self._ascending else "  \u2193"
            self.tree.heading("#0", text=HEADINGS["title"] + arrow)
        for column in self._display_columns():
            if column in {TIME_SPACER, "num"}:
                self.tree.heading(
                    column, text="" if column == TIME_SPACER else HEADINGS[column]
                )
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

        image = artwork.cover_photo(None, 72, self.empty_frame)
        self._empty_photo = image
        tk.Label(holder, image=image, bg=theme.PANEL, bd=0).pack(pady=(0, 12))

        if mode == "search":
            title = "No songs found"
            message = "Try another search."
            button_text, command = "Clear search", self._clear_search
        elif mode == "folder":
            title = "Nothing here yet"
            message = "No songs match this folder, playlist or album."
            button_text, command = "Show all songs", self.app.clear_filters
        else:
            title = "Your library is empty"
            message = "Add a folder to scan for music."
            button_text, command = "Add a folder", self.app.add_folder_dialog

        ttk.Label(holder, text=title, style="CardTitle.TLabel").pack()
        ttk.Label(holder, text=message, style="CardMuted.TLabel",
                  justify="center").pack(pady=(7, 16))
        accent = mode == "library"
        button = RoundButton(
            holder, text=button_text,
            icon=icons.photo(holder, "plus" if accent else "library", 14,
                             theme.ACCENT_BUTTON_TEXT if accent else theme.ICON),
            command=command, kind="accent" if accent else "normal",
            surface=theme.PANEL, radius=8,
        )
        button.pack()

    def _update_empty_state(self) -> None:
        total = len(self._all_tracks)
        visible = len(self._visible)
        if total == 0:
            mode = "library"
        elif visible == 0:
            mode = "search" if self._search.strip() else "folder"
        else:
            mode = ""
        if mode:
            if mode != self._empty_mode or not self.empty_frame.winfo_ismapped():
                self._build_empty(mode)
            self.tree_frame.pack_forget()
            self.grid_frame.pack_forget()
            self.empty_frame.pack(fill="both", expand=True)
            self.play_all_button.state(["disabled"])
            if mode == "library":
                self.add_button.pack_forget()
            elif not self.add_button.winfo_ismapped():
                self.add_button.pack(side="right", anchor="n")
        else:
            self.empty_frame.pack_forget()
            if self._view_mode == "grid":
                self.tree_frame.pack_forget()
                self.grid_frame.pack(fill="both", expand=True)
                self._schedule_grid_redraw()
            else:
                self.grid_frame.pack_forget()
                self.tree_frame.pack(fill="both", expand=True)
            self.play_all_button.state(["!disabled"])
            if not self.add_button.winfo_ismapped():
                self.add_button.pack(side="right", anchor="n")

    # ------------------------------------------------------------------ sorting
    def _sort_by(self, column: str) -> None:
        if column == "num":
            return
        if column == self._sort_key:
            self._ascending = not self._ascending
        else:
            self._sort_key = column
            self._ascending = True
        self._persist_sort()
        self._sync_sort_controls()
        self._configure_tree(preserve_widths=True)
        self._apply(preserve_scroll=False)

    def _sort_choice_changed(self, _event=None) -> None:
        label = self.sort_var.get()
        key = next((k for k, text in SORT_OPTIONS if text == label), None)
        if key is None:
            return
        if key != self._sort_key:
            self._sort_key = key
            self._ascending = True
        self._persist_sort()
        self._sync_sort_controls()
        self._configure_tree(preserve_widths=True)
        self._apply(preserve_scroll=False)

    def _toggle_direction(self) -> None:
        self._ascending = not self._ascending
        self._persist_sort()
        self._sync_sort_controls()
        self._apply(preserve_scroll=False)

    def _sync_sort_controls(self) -> None:
        if not hasattr(self, "sort_var"):
            return
        label = SORT_LABELS.get(self._sort_key, "Artist")
        if self.sort_var.get() != label:
            self.sort_var.set(label)
        name = "arrow_up" if self._ascending else "arrow_down"
        self.direction_button.set_icon(
            icons.photo(self.direction_button, name, 16, theme.ICON)
        )

    def _persist_sort(self) -> None:
        try:
            self.app.db.set_setting("library_sort", self._sort_key)
            self.app.db.set_setting(
                "library_sort_dir", "asc" if self._ascending else "desc"
            )
        except Exception:
            pass

    # ------------------------------------------------------------------ selection
    _SHIFT_MASK = 0x0001
    _CONTROL_MASK = 0x0004

    def _visible_ids(self) -> set[int]:
        return self._visible_ids_cache

    def _prune_selection(self) -> None:
        visible_ids = self._visible_ids_cache
        self._selected_ids.intersection_update(visible_ids)
        if self._selected_id not in self._selected_ids:
            if self._selected_ids:
                self._selected_id = min(
                    self._selected_ids,
                    key=lambda tid: self._visible_index.get(tid, len(self._visible)),
                )
            else:
                self._selected_id = None
        if self._selection_anchor_id not in visible_ids:
            self._selection_anchor_id = self._selected_id
        if self._pending_tree_click_id not in visible_ids:
            self._pending_tree_click_id = None

    def _sync_tree_selection(self) -> None:
        self._syncing_tree_selection = True
        try:
            current = self.tree.selection()
            desired = {
                str(track_id) for track_id in self._selected_ids
                if track_id in self._visible_ids_cache
            }
            iids = [
                iid for iid in self._tree_row_iids if iid in desired
            ]
            if set(current) != set(iids) or len(current) != len(iids):
                if current:
                    self.tree.selection_remove(*current)
                if iids:
                    self.tree.selection_set(*iids)
            if self._selected_id is not None:
                iid = str(self._selected_id)
                if iid in desired and self.tree.exists(iid):
                    self.tree.focus(iid)
        except tk.TclError:
            pass
        finally:
            self._syncing_tree_selection = False
        self._apply_selection_style()

    def _sync_current_view_selection(self) -> None:
        if self._view_mode == "grid":
            self._schedule_grid_redraw()
        elif self._uses_details_canvas():
            self._draw_details_canvas()
        else:
            self._sync_tree_selection()

    def _on_tree_select(self, _event=None) -> None:
        if self._uses_details_canvas() or self._syncing_tree_selection:
            return
        visible_ids = self._visible_ids_cache
        selected_ids: set[int] = set()
        for iid in self.tree.selection():
            try:
                track_id = int(iid)
            except (TypeError, ValueError):
                continue
            if track_id in visible_ids:
                selected_ids.add(track_id)
        self._selected_ids = selected_ids
        if not selected_ids:
            self._selected_id = None
            self._selection_anchor_id = None
            self._pending_tree_click_id = None
            self._apply_selection_style()
            return
        clicked = self._pending_tree_click_id
        self._pending_tree_click_id = None
        try:
            focus_id = int(self.tree.focus())
        except (TypeError, ValueError):
            focus_id = None
        if clicked in selected_ids:
            self._selected_id = clicked
        elif focus_id in selected_ids:
            self._selected_id = focus_id
        elif self._selected_id not in selected_ids:
            self._selected_id = min(
                selected_ids,
                key=lambda tid: self._visible_index.get(tid, len(self._visible)),
            )
        if self._selection_anchor_id is None:
            self._selection_anchor_id = self._selected_id
        self._apply_selection_style()

    def _tree_press(self, event):
        """Handle Explorer-style row selection before the Treeview class binding."""
        region = self.tree.identify_region(event.x, event.y)
        if region in {"heading", "separator"}:
            self._pending_tree_click_id = None
            return None
        iid = self.tree.identify_row(event.y)
        if not iid:
            self._pending_tree_click_id = None
            return None
        try:
            track_id = int(iid)
        except (TypeError, ValueError):
            # Disc separator rows are not selectable; stop the Treeview class
            # binding from highlighting them as if they were tracks.
            self._pending_tree_click_id = None
            return "break"
        self.tree.focus_set()
        self._handle_click_selection(track_id, getattr(event, "state", 0))
        return "break"

    def _handle_click_selection(self, track_id: int, state: int = 0) -> None:
        visible_ids = self._visible_ids_cache
        if track_id not in visible_ids:
            return
        ctrl = bool(state & self._CONTROL_MASK)
        shift = bool(state & self._SHIFT_MASK)
        if shift and self._selection_anchor_id in visible_ids:
            anchor_index = self._visible_index.get(
                self._selection_anchor_id, 0
            )
            target_index = self._visible_index.get(track_id, 0)
            low, high = sorted((anchor_index, target_index))
            range_ids = {
                int(track["id"]) for track in self._visible[low:high + 1]
                if track.get("id") is not None
            }
            if ctrl:
                self._selected_ids.update(range_ids)
            else:
                self._selected_ids = range_ids
            self._selected_id = track_id
        elif ctrl:
            if track_id in self._selected_ids:
                self._selected_ids.discard(track_id)
                if self._selected_id == track_id:
                    if self._selected_ids:
                        self._selected_id = min(
                            self._selected_ids,
                            key=lambda tid: self._visible_index.get(
                                tid, len(self._visible)
                            ),
                        )
                    else:
                        self._selected_id = None
            else:
                self._selected_ids.add(track_id)
                self._selected_id = track_id
            self._selection_anchor_id = track_id
        else:
            self._selected_ids = {track_id}
            self._selected_id = track_id
            self._selection_anchor_id = track_id
        self._pending_tree_click_id = None
        self._sync_current_view_selection()

    def _keyboard_select(self, track_id: int, event=None) -> None:
        """Apply Explorer-like keyboard selection (plain, Shift or Ctrl+Shift)."""
        state = getattr(event, "state", 0)
        if state & self._SHIFT_MASK:
            self._handle_click_selection(
                track_id, state & (self._SHIFT_MASK | self._CONTROL_MASK)
            )
        else:
            self._handle_click_selection(track_id, 0)

    def _move_tree_selection(self, direction: int, event=None) -> str:
        if not self._visible:
            return "break"
        current = (
            self._visible_index.get(self._selected_id)
            if self._selected_id is not None else None
        )
        if current is None:
            index = 0 if direction > 0 else len(self._visible) - 1
        else:
            index = max(0, min(len(self._visible) - 1, current + direction))
        return self._move_tree_to(index, event)

    def _move_tree_to(self, index: int, event=None) -> str:
        if not self._visible:
            return "break"
        if index < 0:
            index = len(self._visible) - 1
        index = max(0, min(len(self._visible) - 1, index))
        track_id = int(self._visible[index]["id"])
        self._keyboard_select(track_id, event)
        iid = str(track_id)
        if self.tree.exists(iid):
            self.tree.see(iid)
        return "break"

    def _move_grid_selection(self, direction: int, event=None) -> str:
        if not self._visible:
            return "break"
        current = (
            self._visible_index.get(self._selected_id)
            if self._selected_id is not None else None
        )
        last = len(self._visible) - 1
        if current is None:
            return self._move_grid_to(0 if direction > 0 else -1, event)
        if direction == -2:
            index = max(0, current - self._grid_metrics()[1])
        elif direction == 2:
            index = min(last, current + self._grid_metrics()[1])
        elif direction < 0:
            index = max(0, current - 1)
        else:
            index = min(last, current + 1)
        return self._move_grid_to(index, event)

    def _move_grid_to(self, index: int, event=None) -> str:
        if not self._visible:
            return "break"
        if index < 0:
            index = len(self._visible) - 1
        index = max(0, min(len(self._visible) - 1, index))
        track_id = int(self._visible[index]["id"])
        self._keyboard_select(track_id, event)
        self._scroll_grid_to(track_id)
        return "break"

    def _context_select_track(self, track_id: int) -> None:
        if track_id not in self._visible_ids_cache:
            return
        self._pending_tree_click_id = None
        if track_id not in self._selected_ids:
            self._selected_ids = {track_id}
            self._selected_id = track_id
            self._selection_anchor_id = track_id
            self._sync_current_view_selection()
            return
        self._selected_id = track_id
        self._selection_anchor_id = track_id
        if self._view_mode == "grid":
            self._schedule_grid_redraw()
        elif self._uses_details_canvas():
            self._draw_details_canvas()
        else:
            iid = str(track_id)
            if self.tree.exists(iid):
                self.tree.focus(iid)
            self._apply_selection_style()

    def _select_all_event(self, _event=None):
        if self._view_mode == "grid":
            self.grid_canvas.focus_set()
        elif self._uses_details_canvas():
            self.details_canvas.focus_set()
        else:
            self.tree.focus_set()
        self.select_all_visible()
        return "break"

    def select_all_visible(self) -> None:
        ids = [
            int(track["id"]) for track in self._visible
            if track.get("id") is not None
        ]
        self._selected_ids = set(ids)
        self._selected_id = ids[0] if ids else None
        self._selection_anchor_id = self._selected_id
        self._pending_tree_click_id = None
        self._sync_current_view_selection()

    def _clear_selection(self) -> None:
        tree_selection = (
            self.tree.selection() if self._view_mode != "grid" else ()
        )
        if (not self._selected_ids and self._selected_id is None
                and not tree_selection):
            self._selection_anchor_id = None
            self._pending_tree_click_id = None
            return
        self._selected_ids.clear()
        self._selected_id = None
        self._selection_anchor_id = None
        self._pending_tree_click_id = None
        if self._view_mode == "grid":
            self._schedule_grid_redraw()
            return
        if self._uses_details_canvas():
            self._draw_details_canvas()
            return
        self._sync_tree_selection()

    @staticmethod
    def _is_descendant(widget: tk.Misc | None, ancestor: tk.Misc | None) -> bool:
        while widget is not None and ancestor is not None:
            if widget is ancestor:
                return True
            try:
                parent_name = widget.winfo_parent()
            except tk.TclError:
                break
            if not parent_name:
                break
            try:
                widget = widget.nametowidget(parent_name)
            except (KeyError, tk.TclError):
                break
        return False

    def _toplevel_click(self, event) -> None:
        widget = getattr(event, "widget", None)
        if not isinstance(widget, tk.Misc):
            return
        try:
            if widget.winfo_toplevel() is not self._toplevel:
                return
        except tk.TclError:
            return
        if widget in (
            self.tree,
            self.grid_canvas,
            self.details_canvas,
            self.tree_scrollbar,
            self.grid_scrollbar,
        ):
            return
        menu_bar = getattr(self.app, "menu_bar", None)
        if self._is_descendant(widget, menu_bar):
            return
        self._clear_selection()

    def _tree_click(self, event) -> None:
        # Clicking the blank area below the last row clears the selection.
        region = self.tree.identify_region(event.x, event.y)
        if region == "separator":
            # Do not let a pending auto-fit undo the column resize the user is
            # about to start.
            self._cancel_column_fit()
            self._resizing_columns = True
            self._widths_before_resize = self._current_column_widths()
            return
        if self.tree.identify_row(event.y):
            return
        if region == "heading":
            return
        self._clear_selection()

    def _tree_motion(self, _event=None) -> None:
        if not self._resizing_columns:
            return
        # Treeview columns redraw themselves while dragging, but the custom
        # details canvas is painted from the column widths, so it needs a
        # repaint as soon as the separator moves.
        if self._uses_details_canvas():
            self._schedule_details_redraw()

    def _schedule_details_redraw(self) -> None:
        if self._details_redraw_after is None:
            self._details_redraw_after = self.after_idle(
                self._redraw_details_canvas
            )

    def _redraw_details_canvas(self) -> None:
        self._details_redraw_after = None
        if self._uses_details_canvas():
            self._draw_details_canvas()

    def _tree_button_release(self, _event=None) -> None:
        if not self._resizing_columns:
            return
        self._resizing_columns = False
        widths = self._current_column_widths()
        changed = False
        for column, width in widths.items():
            if self._widths_before_resize.get(column) != width:
                self._column_width_overrides[column] = width
                changed = True
        self._widths_before_resize = {}
        if changed:
            self._persist_column_widths()
            if self._uses_details_canvas():
                self._redraw_details_canvas()

    def _current_column_widths(self) -> dict[str, int]:
        widths: dict[str, int] = {}
        for column in ("#0", *self._display_columns()):
            try:
                widths[column] = int(self.tree.column(column, "width"))
            except (tk.TclError, ValueError):
                continue
        return widths

    def selected_tracks(self) -> list[dict[str, Any]]:
        """Return all selected tracks in their current display order."""
        selected = self._selected_ids
        if not selected:
            return []
        visible = self._visible
        if len(selected) * 2 >= len(visible):
            return [
                track for track in visible
                if track.get("id") in selected
            ]
        index_map = self._visible_index
        indices = sorted(
            index for track_id in selected
            if (index := index_map.get(track_id)) is not None
        )
        return [visible[index] for index in indices]

    def selected_track(self) -> dict[str, Any] | None:
        track_id = self._selected_id
        if track_id is not None:
            index = self._visible_index.get(track_id)
            if index is not None and 0 <= index < len(self._visible):
                return self._visible[index]
        selected = self.selected_tracks()
        return selected[0] if selected else None

    def select_track(self, track_id: int) -> None:
        track_id = int(track_id)
        if track_id not in self._visible_ids_cache:
            return
        self._selected_ids = {track_id}
        self._selected_id = track_id
        self._selection_anchor_id = track_id
        self._pending_tree_click_id = None
        if self._view_mode == "grid":
            self._scroll_grid_to(track_id)
            self._schedule_grid_redraw()
            return
        if self._uses_details_canvas():
            self._scroll_details_to(track_id)
            self._draw_details_canvas()
            return
        self._sync_tree_selection()
        iid = str(track_id)
        if self.tree.exists(iid):
            self.tree.see(iid)

    def _scroll_details_to(self, track_id: int) -> None:
        row_index = self._details_track_rows.get(track_id)
        if row_index is None or row_index >= len(self._details_rows):
            return
        if row_index >= len(self._details_offsets):
            return
        top = self._details_offsets[row_index]
        total = self._details_total_height
        row_height = self._details_rows[row_index][3]
        view_top = self.details_canvas.canvasy(0)
        view_height = max(1, self.details_canvas.winfo_height())
        if top < view_top:
            self.details_canvas.yview_moveto(top / max(1, total))
        elif top + row_height > view_top + view_height:
            self.details_canvas.yview_moveto(
                max(0.0, (top + row_height - view_height)
                    / max(1, total))
            )

    def _scroll_grid_to(self, track_id: int) -> None:
        index = self._visible_index.get(track_id)
        if index is None:
            return
        _width, columns, _left, _rows, total_height = self._grid_metrics()
        if total_height <= 0:
            return
        _tops, _height, index_tops = self._grid_row_tops(columns)
        if index < 0 or index >= len(index_tops):
            return
        tile_top = index_tops[index]
        view_top = self.grid_canvas.canvasy(0)
        view_height = max(1, self.grid_canvas.winfo_height())
        if tile_top < view_top:
            self.grid_canvas.yview_moveto(tile_top / total_height)
        elif tile_top + GRID_TILE_H > view_top + view_height:
            self.grid_canvas.yview_moveto(
                max(0.0, (tile_top + GRID_TILE_H - view_height) / total_height)
            )

    # ------------------------------------------------------------------ actions

    def _double_click(self, event) -> str:
        if getattr(event, "state", 0) & (self._SHIFT_MASK | self._CONTROL_MASK):
            self._tree_press(event)
            # Stop the Treeview class double-click binding from toggling the
            # row again after our modifier-aware selection handler ran.
            return "break"
        iid = self.tree.identify_row(event.y)
        if iid:
            try:
                self._play_id(int(iid))
            except ValueError:
                pass
        return "break"

    def _play_selected(self) -> None:
        track = self.selected_track()
        if track is not None:
            self._play_id(int(track["id"]))

    def _play_id(self, track_id: int) -> None:
        index = self._visible_index.get(track_id)
        if index is not None:
            self.app.play_tracks(self._visible, index)

    def _play_all(self) -> None:
        if self._visible:
            self.app.play_tracks(self._visible, 0)

    def _clear_search(self) -> None:
        if self._search_after is not None:
            try:
                self.after_cancel(self._search_after)
            except tk.TclError:
                pass
            self._search_after = None
        had_search = bool(self._search or self.search_var.get())
        self._suppress_search = True
        try:
            self.search_var.set("")
        finally:
            self._suppress_search = False
        self._search = ""
        self.search_entry.focus_set()
        if had_search:
            self._apply(preserve_scroll=False)

    def set_search_text(self, text: str) -> None:
        if self._search_after is not None:
            try:
                self.after_cancel(self._search_after)
            except tk.TclError:
                pass
            self._search_after = None
        self._suppress_search = True
        try:
            self.search_var.set(text)
        finally:
            self._suppress_search = False
        self._search = text
        self._apply(preserve_scroll=False)
        self.search_entry.focus_set()

    def set_search_focus(self) -> None:
        self.search_entry.focus_set()
        self.search_entry.select_range(0, "end")

    def _context_menu(self, event) -> str | None:
        if self.tree.identify_region(event.x, event.y) == "heading":
            return self._column_menu(event)
        iid = self.tree.identify_row(event.y)
        if not iid:
            return None
        try:
            track_id = int(iid)
        except (TypeError, ValueError):
            return "break"
        index = self._visible_index.get(track_id)
        if index is not None:
            track = self._visible[index]
            self._context_select_track(track_id)
            self._open_track_menu(track, event.x_root, event.y_root)
        return None

    def _open_track_menu(self, track: dict[str, Any], x_root: int,
                         y_root: int) -> None:
        track_id = int(track["id"])
        tracks = self.selected_tracks()
        if not any(int(item["id"]) == track_id for item in tracks):
            tracks = [track]
        multiple = len(tracks) > 1
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.SELECT, activeforeground=theme.TEXT,
                       bd=1, relief="solid", font=theme.font(9))
        if multiple:
            menu.add_command(
                label=f"Play selected ({len(tracks):,})",
                command=lambda items=list(tracks): self.app.play_tracks(items, 0),
            )
            menu.add_command(
                label="Add selected to queue",
                command=lambda items=list(tracks): self.app.enqueue_tracks(items),
            )
        else:
            menu.add_command(label="Play", command=lambda: self._play_id(track_id))
            menu.add_command(label="Play next", command=lambda: self.app.play_next(track))
            menu.add_command(
                label="Add to queue",
                command=lambda: self.app.enqueue_tracks([track]),
            )
        if self.app.favorites_enabled:
            menu.add_separator()
            ids = [int(item["id"]) for item in tracks]
            try:
                favorite_ids = self.app.db.favorite_values("song")
            except Exception:
                favorite_ids = set()
            all_favorite = all(str(item_id) in favorite_ids for item_id in ids)
            if multiple:
                label = (f"Remove {len(ids):,} from favourites" if all_favorite
                         else f"Add {len(ids):,} to favourites")
            else:
                label = ("Remove from favourites" if all_favorite
                         else "Add to favourites")
            menu.add_command(
                label=label,
                command=lambda items=ids, favorite=not all_favorite:
                    self.app.set_tracks_favorite(items, favorite),
            )
        self._add_playlist_menu(menu, tracks)
        if not multiple and len(self._visible) > 1:
            self._add_playlist_menu(menu, self._visible, bulk=True)
        if not multiple:
            menu.add_command(
                label="Notes\u2026",
                command=lambda: self.app.edit_track_notes(track),
            )
            menu.add_command(
                label="Edit metadata\u2026",
                command=lambda: self.app.edit_metadata(track),
            )
            menu.add_separator()
            menu.add_command(label="Show in File Explorer",
                             command=lambda: self.app.reveal_path(track["path"]))
        album_names = {
            (str(item.get("album") or "").strip() or "Unknown Album").casefold()
            for item in tracks
        }
        if len(album_names) == 1:
            album_name = (
                str(tracks[0].get("album") or "").strip() or "Unknown Album"
            )
            if album_name.casefold() == "unknown album":
                album_name = "Unknown Album"
            menu.add_separator()
            menu.add_command(
                label="Separate selected songs as album\u2026",
                command=lambda items=list(tracks):
                    self.app.separate_selected_album(items),
            )
            targets = self._album_group_targets(album_name)
            if targets:
                album_menu = tk.Menu(
                    menu, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                    activebackground=theme.SELECT, activeforeground=theme.TEXT,
                    bd=1, relief="solid", font=theme.font(9),
                )
                for group in targets:
                    target_id = str(group.get("group_id") or "")
                    if not target_id:
                        continue
                    label = str(group.get("label") or "").strip() or album_name
                    album_menu.add_command(
                        label=label,
                        command=(
                            lambda target=target_id, items=list(tracks):
                            self.app.add_tracks_to_album_group(target, items)
                        ),
                    )
                menu.add_cascade(
                    label="Add selected songs to split album",
                    menu=album_menu,
                )
        menu.add_separator()
        if multiple:
            menu.add_command(
                label=f"Remove {len(tracks):,} from library",
                command=lambda items=list(tracks): self.app.remove_tracks(items),
            )
        else:
            menu.add_command(label="Remove from library",
                             command=lambda item=track: self.app.remove_track(item))
        try:
            menu.tk_popup(x_root, y_root)
        finally:
            menu.grab_release()

    def _add_playlist_menu(self, menu: tk.Menu, tracks: list[dict[str, Any]],
                           bulk: bool = False) -> None:
        if not tracks:
            return
        sub = tk.Menu(
            menu, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
            activebackground=theme.SELECT, activeforeground=theme.TEXT,
            bd=1, relief="solid", font=theme.font(9),
        )
        try:
            playlists = self.app.db.playlists()
        except Exception:
            playlists = []
        if playlists:
            for item in playlists:
                sub.add_command(
                    label=str(item.get("name") or "Playlist"),
                    command=(lambda pid=int(item["id"]), items=tracks:
                             self.app.add_to_playlist(pid, items)),
                )
        else:
            sub.add_command(label="No playlists yet", state="disabled")
        sub.add_separator()
        sub.add_command(
            label="New playlist\u2026",
            command=lambda items=tracks: self.app.create_playlist_with(items),
        )
        if bulk:
            label = f"Add all {len(tracks):,} shown to playlist"
        elif len(tracks) > 1:
            label = f"Add selected {len(tracks):,} to playlist"
        else:
            label = "Add to playlist"
        menu.add_cascade(label=label, menu=sub)

    def set_now_playing(self, track_id: int | None) -> None:
        old = self._playing_id
        self._playing_id = track_id
        if self._view_mode == "grid":
            self._schedule_grid_redraw()
            return
        if self._uses_details_canvas():
            self._schedule_details_redraw()
            return
        number_index: int | None = None
        if self._view_mode != "details_plus":
            try:
                number_index = self._display_columns().index("num")
            except ValueError:
                number_index = None
        changed = False
        for value_id in {old, track_id}:
            if value_id is None:
                continue
            index = self._visible_index.get(value_id)
            if index is None:
                continue
            iid = str(value_id)
            if not self.tree.exists(iid):
                continue
            track = self._visible[index]
            is_playing = value_id == track_id
            if is_playing:
                tags = ("playing",)
                background = theme.ACCENT_SOFT
            else:
                odd = index % 2 == 0
                tags = ("odd" if odd else "even",)
                background = theme.PANEL if odd else theme.ROW_ALT
            if self._view_mode == "details_plus":
                title = self._detail_plus_title(track, is_playing)
                values = tuple(self.tree.item(iid, "values") or ())
                row_map = self._tree_row_map.get(value_id)
                first_row, last_row = self._tree_photo_range
                visible_row = (
                    row_map is not None and first_row >= 0
                    and first_row <= row_map < last_row
                )
                if visible_row:
                    photo = self._row_photo(
                        track.get("art_key"), is_playing, background,
                    )
                    self._tree_photos[value_id] = photo
                    self.tree.item(
                        iid, text=title, image=photo, tags=tags,
                    )
                else:
                    self.tree.item(iid, text=title, tags=tags)
                self._tree_row_keys[iid] = (
                    values, tags, (title, track.get("art_key")),
                )
                changed = True
                continue
            row_key = self._tree_row_keys.get(iid)
            values = list(self.tree.item(iid, "values"))
            if not values:
                continue
            if number_index is not None and number_index < len(values):
                values[number_index] = "\u25b6" if is_playing else str(index + 1)
            self.tree.item(iid, values=values, tags=tags)
            self._tree_row_keys[iid] = (tuple(values), tags, None)
            changed = True
        if changed:
            self._apply_selection_style()

    def destroy(self) -> None:
        if self._search_after is not None:
            try:
                self.after_cancel(self._search_after)
            except tk.TclError:
                pass
            self._search_after = None
        if self._details_layout_after is not None:
            try:
                self.after_cancel(self._details_layout_after)
            except tk.TclError:
                pass
            self._details_layout_after = None
        if self._column_fit_after is not None:
            try:
                self.after_cancel(self._column_fit_after)
            except tk.TclError:
                pass
            self._column_fit_after = None
        if self._grid_redraw_after is not None:
            try:
                self.after_cancel(self._grid_redraw_after)
            except tk.TclError:
                pass
            self._grid_redraw_after = None
        if self._details_redraw_after is not None:
            try:
                self.after_cancel(self._details_redraw_after)
            except tk.TclError:
                pass
            self._details_redraw_after = None
        if self._tree_photo_after is not None:
            try:
                self.after_cancel(self._tree_photo_after)
            except tk.TclError:
                pass
            self._tree_photo_after = None
        if self._scroll_after is not None:
            try:
                self.after_cancel(self._scroll_after)
            except tk.TclError:
                pass
            self._scroll_after = None
        self._clear_art_cache()
        self._tree_photos.clear()
        self._grid_photos.clear()
        self._details_photos.clear()
        self._empty_photo = None
        self._search_icon = None
        if getattr(self, "_wheel_binding", None):
            try:
                self._toplevel.unbind("<MouseWheel>", self._wheel_binding)
            except tk.TclError:
                pass
            self._wheel_binding = None
        if getattr(self, "_click_binding", None):
            try:
                self._toplevel.unbind("<Button-1>", self._click_binding)
            except tk.TclError:
                pass
            self._click_binding = None
        super().destroy()

    def set_scan_status(self, text: str | None, active: bool) -> None:
        if active:
            self.scan_label.configure(text=text or "Scanning\u2026")
            if not self.scan_frame.winfo_ismapped():
                self.scan_frame.pack(fill="x", padx=24, pady=(0, 8), before=self.card)
                self.scan_progress.start(12)
        else:
            self.scan_progress.stop()
            self.scan_frame.pack_forget()
