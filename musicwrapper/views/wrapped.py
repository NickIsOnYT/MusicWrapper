"""Year-in-review screen with plain cards, lists, charts and poster export."""
from __future__ import annotations

import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, ttk
from typing import Any, Callable

from PIL import ImageTk

from .. import artwork, formatting, theme, wrapped
from ..ui_charts import HourChart, MonthChart
from ..ui_controls import ScrollFrame


class WrappedView(ttk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._stats: dict[str, Any] | None = None
        self._year = 0
        self._dirty = True
        self._art_photos: list[ImageTk.PhotoImage] = []
        self._logo_photo: ImageTk.PhotoImage | None = None
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        header = ttk.Frame(self, style="TFrame")
        header.pack(fill="x", padx=24, pady=(22, 12))
        left = ttk.Frame(header, style="TFrame")
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="Wrapped", style="Heading.TLabel").pack(anchor="w")
        ttk.Label(left, text="Your listening year, built from your own metadata",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 0))

        controls = ttk.Frame(header, style="TFrame")
        controls.pack(side="right", anchor="n")
        ttk.Label(controls, text="Year", style="Muted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        self.year_var = tk.StringVar()
        self.year_box = ttk.Combobox(controls, textvariable=self.year_var, width=7,
                                     state="readonly", justify="center")
        self.year_box.pack(side="left", padx=(0, 8))
        self.year_box.bind("<<ComboboxSelected>>", self._year_selected)
        self.save_button = ttk.Button(controls, text="Save poster\u2026",
                                      style="Accent.TButton", command=self._save_poster)
        self.save_button.pack(side="left")

        self.scroll = ScrollFrame(self, bg=theme.BG)
        self.scroll.pack(fill="both", expand=True)
        self.body = ttk.Frame(self.scroll.inner, style="TFrame")
        self.body.pack(fill="both", expand=True, padx=24, pady=(2, 24))

    # ------------------------------------------------------------------ public
    def refresh(self, force: bool = False) -> None:
        if not force and not self._dirty and self._stats is not None:
            return
        years = self.app.db.play_years()
        current = self.app.now_year()
        if current not in years:
            years.append(current)
        years = sorted(set(years), reverse=True)
        self.year_box.configure(values=[str(y) for y in years])
        if self._year not in years:
            self._year = current
        self.year_var.set(str(self._year))
        self._stats = self.app.db.wrapped_stats(self._year)
        self._render()
        self._dirty = False

    def mark_dirty(self) -> None:
        self._dirty = True

    def _year_selected(self, _event=None) -> None:
        try:
            self._year = int(self.year_var.get())
        except ValueError:
            return
        self._stats = self.app.db.wrapped_stats(self._year)
        self._render()
        self.scroll.scroll_to_top()

    # ------------------------------------------------------------------ small pieces
    def _card(self, parent: tk.Misc, title: str, subtitle: str = "",
              padding: int | tuple[int, int] = 14) -> tuple[ttk.Frame, ttk.Frame]:
        card = ttk.Frame(parent, style="Card.TFrame", padding=padding)
        head = ttk.Frame(card, style="Card.TFrame")
        head.pack(fill="x", pady=(0, 8))
        ttk.Label(head, text=title, style="Card.TLabel",
                  font=theme.font(10, "bold")).pack(anchor="w")
        if subtitle:
            ttk.Label(head, text=subtitle, style="CardMuted.TLabel").pack(
                anchor="w", pady=(1, 0)
            )
        body = ttk.Frame(card, style="Card.TFrame")
        body.pack(fill="both", expand=True)
        return card, body

    def _stat_card(self, parent: tk.Misc, caption: str, value: str) -> None:
        card = ttk.Frame(parent, style="Card.TFrame", padding=(14, 12))
        card.pack(fill="both", expand=True)
        ttk.Label(card, text=value, style="CardValue.TLabel").pack(anchor="w")
        ttk.Label(card, text=caption, style="CardMuted.TLabel").pack(
            anchor="w", pady=(2, 0)
        )

    def _clickable(self, widget: tk.Misc, command: Callable[[], None]) -> None:
        try:
            widget.configure(cursor="hand2")
        except tk.TclError:
            pass
        widget.bind("<Button-1>", lambda _e: command())
        for child in widget.winfo_children():
            self._clickable(child, command)

    def _ranked_card(self, parent: tk.Misc, title: str, subtitle: str,
                     items: list[dict[str, Any]], art: bool = False,
                     on_select: Callable[[dict[str, Any]], None] | None = None,
                     empty_text: str = "No data yet.") -> ttk.Frame:
        card, body = self._card(parent, title, subtitle)
        if not items:
            ttk.Label(body, text=empty_text, style="CardMuted.TLabel",
                      wraplength=360, justify="left").pack(anchor="w", pady=(2, 8))
            return card

        for item in items:
            row = ttk.Frame(body, style="Card.TFrame")
            row.pack(fill="x", pady=(0, 7))
            column = 0
            if art:
                image = artwork.cover_photo(item.get("art_key"), 36, row)
                self._art_photos.append(image)
                label = tk.Label(row, image=image, bg=theme.PANEL, bd=0)
                label.grid(row=0, column=0, rowspan=2, sticky="w", padx=(0, 10))
                column = 1
            row.columnconfigure(column, weight=1)

            text = ttk.Frame(row, style="Card.TFrame")
            text.grid(row=0, column=column, sticky="ew")
            text.columnconfigure(0, weight=1)
            ttk.Label(text, text=str(item.get("title", "")), style="Card.TLabel",
                      font=theme.font(9, "bold"), anchor="w").grid(
                row=0, column=0, sticky="ew"
            )
            if item.get("subtitle"):
                ttk.Label(text, text=str(item["subtitle"]), style="CardMuted.TLabel",
                          anchor="w").grid(row=1, column=0, sticky="ew")
            ttk.Label(row, text=str(item.get("value", "")), style="CardMuted.TLabel",
                      anchor="e").grid(row=0, column=column + 1, sticky="ne",
                                       padx=(10, 0))

            bar = ttk.Progressbar(row, maximum=1.0, value=float(item.get("fraction", 0)))
            bar.grid(row=1, column=column, columnspan=2, sticky="ew", pady=(4, 0))

            if on_select is not None:
                raw = item.get("raw", item)
                self._clickable(row, lambda raw=raw: on_select(raw))
        return card

    # ------------------------------------------------------------------ render
    def _render(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self._art_photos.clear()
        stats = self._stats
        if stats is None:
            return
        if not stats.get("has_data"):
            self._render_empty(stats)
            self.save_button.state(["disabled"])
            self.scroll.bind_wheel()
            return
        self.save_button.state(["!disabled"])

        self._render_hero(stats)

        strip = ttk.Frame(self.body, style="TFrame")
        strip.pack(fill="x", pady=(0, 12))
        for index in range(4):
            strip.columnconfigure(index, weight=1, uniform="stats")
        cards = [
            ("Minutes listened", formatting.minutes(stats["seconds"])),
            ("Plays", formatting.number(stats["plays"])),
            ("Artists", formatting.number(stats["artists"])),
            ("Listening days", formatting.number(stats["listening_days"])),
        ]
        for index, (caption, value) in enumerate(cards):
            holder = ttk.Frame(strip, style="TFrame")
            holder.grid(row=0, column=index, sticky="nsew",
                        padx=(0 if index == 0 else 5, 0 if index == 3 else 5))
            self._stat_card(holder, caption, value)

        top_row = ttk.Frame(self.body, style="TFrame")
        top_row.pack(fill="x", pady=(0, 12))
        top_row.columnconfigure(0, weight=1, uniform="toprow")
        top_row.columnconfigure(1, weight=1, uniform="toprow")

        self._render_artists(top_row)
        self._render_tracks(top_row)

        middle = ttk.Frame(self.body, style="TFrame")
        middle.pack(fill="x", pady=(0, 12))
        middle.columnconfigure(0, weight=1, uniform="midrow")
        middle.columnconfigure(1, weight=1, uniform="midrow")

        self._render_albums(middle)
        self._render_genres(middle)

        month_card, month_body = self._card(
            self.body, "Listening by month",
            f"Plays, month by month \u00b7 busiest month: "
            f"{formatting.month_name(stats['peak_month'])}"
            if stats.get("peak_month") is not None else "Plays, month by month",
        )
        month_card.pack(fill="x", pady=(0, 12))
        month_chart = MonthChart(month_body, height=180)
        month_chart.pack(fill="x")
        month_chart.set_data(stats["month_plays"], stats["month_seconds"])

        bottom = ttk.Frame(self.body, style="TFrame")
        bottom.pack(fill="x")
        bottom.columnconfigure(0, weight=1, uniform="bottomrow")
        bottom.columnconfigure(1, weight=1, uniform="bottomrow")

        hours_subtitle = (
            f"Peak listening: {formatting.hour_label(stats['peak_hour'])}"
            if stats.get("peak_hour") is not None else "Plays by hour"
        )
        hours_card, hours_body = self._card(bottom, "Most active hours", hours_subtitle)
        hours_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        hour_chart = HourChart(hours_body, height=128)
        hour_chart.pack(fill="x")
        hour_chart.set_data(stats["hour_plays"])

        facts_card, facts_body = self._card(bottom, "Your year, in small moments")
        facts_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        for fact in self._facts(stats)[:5]:
            row = ttk.Frame(facts_body, style="Card.TFrame")
            row.pack(fill="x", pady=3)
            ttk.Label(row, text="\u2022", style="CardMuted.TLabel").pack(
                side="left", anchor="n"
            )
            ttk.Label(row, text=fact, style="Card.TLabel", wraplength=360,
                      justify="left", anchor="w").pack(
                side="left", padx=(7, 0), fill="x", expand=True
            )
        self.scroll.bind_wheel()

    def _render_hero(self, stats: dict[str, Any]) -> None:
        card = ttk.Frame(self.body, style="Card.TFrame", padding=(18, 16))
        card.pack(fill="x", pady=(0, 12))
        card.columnconfigure(0, weight=1)

        left = ttk.Frame(card, style="Card.TFrame")
        left.grid(row=0, column=0, sticky="ew")
        ttk.Label(left, text="YEAR IN REVIEW", style="CardCaption.TLabel").pack(anchor="w")
        ttk.Label(left, text=f"{stats.get('year', self._year)}",
                  style="Card.TLabel", font=theme.font(26, "bold", display=True)).pack(
            anchor="w", pady=(2, 2)
        )
        ttk.Label(
            left, text=f"{formatting.minutes(stats['seconds'])} minutes listened",
            style="Card.TLabel", font=theme.font(13, "bold"),
        ).pack(anchor="w")
        ttk.Label(
            left,
            text=f"{formatting.number(stats['plays'])} plays  \u00b7  "
                 f"{formatting.number(stats['tracks'])} tracks  \u00b7  "
                 f"{formatting.number(stats['artists'])} artists",
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(3, 0))
        if stats.get("top_genre"):
            ttk.Label(left, text=f"Top genre: {stats['top_genre']}",
                      style="CardMuted.TLabel").pack(anchor="w", pady=(2, 0))

        logo = artwork.logo_photo(64, theme.PANEL)
        if logo is not None:
            self._logo_photo = logo
            tk.Label(card, image=logo, bg=theme.PANEL, bd=0).grid(
                row=0, column=1, sticky="ne", padx=(16, 0)
            )

    def _render_artists(self, parent: tk.Misc) -> None:
        stats = self._stats or {}
        artists = stats.get("top_artists", [])[:5]
        peak = max([a.get("plays", 0) for a in artists] or [1])
        items = [
            {
                "title": artist.get("name", ""),
                "subtitle": f"{formatting.number(artist.get('tracks'))} tracks  \u00b7  "
                            f"{formatting.duration_long(artist.get('seconds'))}",
                "value": formatting.plays_label(int(artist.get("plays", 0))),
                "fraction": artist.get("plays", 0) / peak if peak else 0,
                "raw": artist,
            }
            for artist in artists
        ]
        card = self._ranked_card(
            parent, "Top artists", "Ranked by plays", items,
            on_select=lambda item: self.app.filter_library_by(item.get("name", "")),
            empty_text="No artist metadata yet.",
        )
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

    def _render_tracks(self, parent: tk.Misc) -> None:
        stats = self._stats or {}
        tracks = stats.get("top_tracks", [])[:5]
        peak = max([t.get("plays", 0) for t in tracks] or [1])
        items = [
            {
                "title": track.get("title", ""),
                "subtitle": f"{track.get('artist', '')}  \u00b7  "
                            f"{formatting.duration_long(track.get('seconds'))}",
                "value": formatting.plays_label(int(track.get("plays", 0))),
                "fraction": track.get("plays", 0) / peak if peak else 0,
                "art_key": track.get("art_key"),
                "raw": track,
            }
            for track in tracks
        ]
        card = self._ranked_card(
            parent, "Top tracks", "Your most-played songs", items, art=True,
            on_select=lambda item: self.app.play_track_id(int(item["id"])),
            empty_text="No track history yet.",
        )
        card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

    def _render_albums(self, parent: tk.Misc) -> None:
        stats = self._stats or {}
        albums = stats.get("top_albums", [])[:5]
        peak = max([a.get("plays", 0) for a in albums] or [1])
        items = [
            {
                "title": album.get("album", ""),
                "subtitle": album.get("artist", ""),
                "value": formatting.plays_label(int(album.get("plays", 0))),
                "fraction": album.get("plays", 0) / peak if peak else 0,
                "art_key": album.get("art_key"),
                "raw": album,
            }
            for album in albums
        ]
        card = self._ranked_card(
            parent, "Top albums", "The records you returned to", items, art=True,
            on_select=lambda item: self.app.filter_library_by(item.get("album", "")),
            empty_text="No album tags found.",
        )
        card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

    def _render_genres(self, parent: tk.Misc) -> None:
        stats = self._stats or {}
        genres = stats.get("top_genres", [])[:5]
        peak = max([g.get("plays", 0) for g in genres] or [1])
        items = [
            {
                "title": genre.get("name", ""),
                "subtitle": formatting.duration_long(genre.get("seconds")),
                "value": formatting.plays_label(int(genre.get("plays", 0))),
                "fraction": genre.get("plays", 0) / peak if peak else 0,
                "raw": genre,
            }
            for genre in genres
        ]
        card = self._ranked_card(
            parent, "Top genres", "The sound of your year", items,
            on_select=lambda item: self.app.filter_library_by(item.get("name", "")),
            empty_text="No genre tags found.",
        )
        card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

    def _facts(self, stats: dict[str, Any]) -> list[str]:
        facts: list[str] = []
        if stats.get("top_genre"):
            facts.append(f"{stats['top_genre']} was the soundtrack of your year.")
        busiest = stats.get("busiest_day")
        if busiest:
            facts.append(
                f"Your busiest day was {formatting.date_label(busiest['d'])}, "
                f"with {formatting.plays_label(int(busiest['plays']))}."
            )
        streak = int(stats.get("longest_streak") or 0)
        if streak > 1:
            facts.append(f"You listened on {streak} days in a row at your longest streak.")
        repeat = stats.get("top_day_track")
        if repeat and repeat.get("plays", 0) > 1:
            facts.append(
                f"\u201c{repeat['title']}\u201d got {repeat['plays']} spins in a single day."
            )
        first = stats.get("first_play")
        if first:
            when = datetime.fromtimestamp(first["started_at"])
            facts.append(
                f"First play of the year: \u201c{first['title']}\u201d by "
                f"{first['artist']} on {when.strftime('%B')} {when.day}."
            )
        if stats.get("peak_hour") is not None:
            facts.append(
                f"Your headphones were busiest around "
                f"{formatting.hour_label(stats['peak_hour'])}."
            )
        last = stats.get("last_play")
        if last:
            facts.append(f"Last heard: \u201c{last['title']}\u201d by {last['artist']}.")
        if not facts:
            facts.append("Keep listening \u2014 your story is still being written.")
        return facts

    def _render_empty(self, stats: dict[str, Any]) -> None:
        year = stats.get("year")
        card = ttk.Frame(self.body, style="Card.TFrame", padding=24)
        card.pack(fill="x", pady=(8, 0))
        holder = ttk.Frame(card, style="Card.TFrame")
        holder.pack(pady=48)
        ttk.Label(holder, text="\u266b", style="Card.TLabel",
                  font=theme.font(40)).pack(pady=(0, 12))
        ttk.Label(holder, text=f"Your {year} Wrapped isn't ready yet",
                  style="CardTitle.TLabel").pack()
        ttk.Label(
            holder,
            text="Play some music and come back. MusicWrapper builds your Wrapped\n"
                 "from your actual listening history and the metadata in your files.",
            style="CardMuted.TLabel", justify="center",
        ).pack(pady=(8, 16))
        ttk.Button(holder, text="Go to library", style="Accent.TButton",
                   command=lambda: self.app.show_view("library")).pack()

    # ------------------------------------------------------------------ export
    def _save_poster(self) -> None:
        stats = self._stats
        if not stats or not stats.get("has_data"):
            self.app.toast("Play some music first \u2014 your Wrapped is still empty.")
            return
        year = stats.get("year", self._year)
        path = filedialog.asksaveasfilename(
            parent=self, title="Save your Wrapped poster",
            defaultextension=".png",
            initialfile=f"musicwrapper-wrapped-{year}.png",
            filetypes=[("PNG image", "*.png")],
        )
        if not path:
            return
        self.app.root.configure(cursor="watch")
        self.app.root.update_idletasks()
        try:
            saved = wrapped.generate_poster(stats, path)
        except Exception as exc:
            self.app.toast(f"Could not save poster: {exc}")
            return
        finally:
            self.app.root.configure(cursor="")
        self.app.toast(f"Poster saved to {Path(saved).name}")
