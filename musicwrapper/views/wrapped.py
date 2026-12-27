"""Year-in-review window content with cards, lists, charts and poster export."""
from __future__ import annotations

import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from PIL import ImageTk

from .. import artwork, formatting, icons, theme, wrapped, wrapped_config
from ..ui_charts import HourChart, MonthChart
from ..ui_controls import RoundButton, ScrollFrame


ALL_TIME = "all"
ALL_TIME_LABEL = "All time"


class WrappedView(ttk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, style="TFrame")
        self.app = app
        self._stats: dict[str, Any] | None = None
        self._year: int | str = 0
        self._played_years: list[int] = []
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
        self.window_label = ttk.Label(left, text="", style="Muted.TLabel")
        self.window_label.pack(anchor="w", pady=(2, 0))

        controls = ttk.Frame(header, style="TFrame")
        controls.pack(side="right", anchor="n")
        ttk.Label(controls, text="Year", style="Muted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        self.year_var = tk.StringVar()
        self.year_box = ttk.Combobox(controls, textvariable=self.year_var, width=9,
                                     state="readonly", justify="center")
        self.year_box.pack(side="left", padx=(0, 8))
        self.year_box.bind("<<ComboboxSelected>>", self._year_selected)
        self.tracking_button = RoundButton(
            controls, text="Tracking info", command=self._show_tracking_info,
            kind="normal", surface=theme.BG, radius=8,
        )
        self.tracking_button.state(["disabled"])
        self.save_button = RoundButton(
            controls, text="Save poster\u2026",
            icon=icons.photo(controls, "folder", 14, theme.ACCENT_BUTTON_TEXT),
            command=self._save_poster, kind="accent",
            surface=theme.BG, radius=8,
        )
        self.save_button.pack(side="left")
        self._sync_tracking_button(
            wrapped_config.load(self.app.db).show_tracking_note
        )

        self.scroll = ScrollFrame(self, bg=theme.BG)
        self.scroll.pack(fill="both", expand=True)
        self.body = ttk.Frame(self.scroll.inner, style="TFrame")
        self.body.pack(fill="both", expand=True, padx=24, pady=(2, 24))

    # ------------------------------------------------------------------ public
    def refresh(self, force: bool = False) -> None:
        if not force and not self._dirty and self._stats is not None:
            return
        played_years = set(self.app.db.play_years())
        self._played_years = sorted(played_years)
        settings = wrapped_config.load(self.app.db)
        now = datetime.now()
        current = self.app.now_year()
        active = wrapped_config.year_for(now.timestamp(), settings)
        years = sorted(played_years | {current}, reverse=True)
        self.year_box.configure(values=[ALL_TIME_LABEL] + [str(y) for y in years])
        if self._year != ALL_TIME and self._year not in years:
            if active is not None and active in played_years:
                self._year = active
            elif played_years:
                self._year = max(played_years)
            else:
                self._year = current
        self.year_var.set(
            ALL_TIME_LABEL if self._year == ALL_TIME else str(self._year)
        )
        self._stats = self.app.wrapped_stats(self._year)
        self._update_window_label()
        self._render()
        self._dirty = False

    def mark_dirty(self) -> None:
        self._dirty = True

    def _update_window_label(self) -> None:
        if self._year == ALL_TIME:
            if len(self._played_years) >= 2:
                text = (
                    f"All-time listening "
                    f"({self._played_years[0]}-{self._played_years[-1]})"
                )
            else:
                text = "All-time listening across all years"
            self.window_label.configure(text=text)
            return
        settings = wrapped_config.load(self.app.db)
        self.window_label.configure(
            text=f"Counting {wrapped_config.describe(int(self._year), settings)}"
        )

    def _year_selected(self, _event=None) -> None:
        selected = self.year_var.get()
        if selected == ALL_TIME_LABEL:
            self._year = ALL_TIME
        else:
            try:
                self._year = int(selected)
            except ValueError:
                return
        self._stats = self.app.wrapped_stats(self._year)
        self._update_window_label()
        self._render()
        self.scroll.scroll_to_top()

    # ------------------------------------------------------------------ small pieces
    def _card(self, parent: tk.Misc, title: str, subtitle: str = "",
              padding: int | tuple[int, int] = 14) -> tuple[ttk.Frame, ttk.Frame]:
        card = ttk.Frame(parent, style="Outlined.TFrame", padding=padding)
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
        card = ttk.Frame(parent, style="Outlined.TFrame", padding=(14, 12))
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
                image = artwork.album_cover_photo(
                    item.get("cover"), item.get("art_key"), 36, row
                )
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
    def _sync_tracking_button(self, visible: bool) -> None:
        if visible:
            if self.tracking_button.winfo_manager() != "pack":
                self.tracking_button.pack(
                    side="left", before=self.save_button, padx=(0, 6)
                )
        elif self.tracking_button.winfo_manager():
            self.tracking_button.pack_forget()

    def _render(self) -> None:
        for child in self.body.winfo_children():
            child.destroy()
        self._art_photos.clear()
        settings = wrapped_config.load(self.app.db)
        self._sync_tracking_button(settings.show_tracking_note)
        stats = self._stats
        if stats is None:
            if settings.show_tracking_note:
                self.tracking_button.state(["disabled"])
            return
        note = self._tracking_note(stats) if settings.show_tracking_note else ""
        self.tracking_button.state(
            ["!disabled"] if note else ["disabled"]
        )
        if not stats.get("has_data"):
            self._render_empty(stats)
            self.save_button.state(["disabled"])
            self.scroll.bind_wheel()
            return
        components = self._components = settings.components
        self.save_button.state(["!disabled"])

        if components.get("summary", True):
            self._render_hero(stats)

        if components.get("stats", True):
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
                            padx=(0 if index == 0 else 5,
                                  0 if index == 3 else 5))
                self._stat_card(holder, caption, value)
        self._render_pair([
            render for key, render in (
                ("artists", self._render_artists),
                ("tracks", self._render_tracks),
            ) if components.get(key, True)
        ])
        self._render_pair([
            render for key, render in (
                ("albums", self._render_albums),
                ("genres", self._render_genres),
            ) if components.get(key, True)
        ])

        if components.get("months", True):
            month_card, month_body = self._card(
                self.body, "Listening by month"
            )
            month_card.pack(fill="x", pady=(0, 12))
            month_chart = MonthChart(month_body, height=180)
            month_chart.pack(fill="x")
            month_chart.set_data(stats["month_plays"], stats["month_seconds"])

        self._render_pair([
            render for key, render in (
                ("hours", self._render_hours),
                ("highlights", self._render_facts),
            ) if components.get(key, True)
        ], pady=(0, 0))

        if not any(components.values()):
            self._render_all_disabled()
        self.scroll.bind_wheel()

    def _render_pair(self, renderers: list[Callable[[tk.Misc], ttk.Frame]],
                     pady: tuple[int, int] = (0, 12)) -> None:
        """Place one or two cards side by side, or full width on their own."""
        if not renderers:
            return
        row = ttk.Frame(self.body, style="TFrame")
        row.pack(fill="x", pady=pady)
        count = len(renderers)
        for index in range(count):
            row.columnconfigure(index, weight=1, uniform="pair")
        for index, render in enumerate(renderers):
            card = render(row)
            card.grid(
                row=0, column=index, sticky="nsew",
                padx=(0 if index == 0 else 6,
                      0 if index == count - 1 else 6),
            )

    def _render_hours(self, parent: tk.Misc) -> ttk.Frame:
        stats = self._stats or {}
        card, body = self._card(parent, "Most active hours")
        chart = HourChart(body, height=128)
        chart.pack(fill="x")
        chart.set_data(stats.get("hour_plays", [0] * 24))
        return card

    def _render_facts(self, parent: tk.Misc) -> ttk.Frame:
        stats = self._stats or {}
        card, body = self._card(parent, "Highlights")
        for fact in self._facts(stats)[:5]:
            row = ttk.Frame(body, style="Card.TFrame")
            row.pack(fill="x", pady=3)
            ttk.Label(row, text="\u2022", style="CardMuted.TLabel").pack(
                side="left", anchor="n"
            )
            ttk.Label(row, text=fact, style="Card.TLabel", wraplength=360,
                      justify="left", anchor="w").pack(
                side="left", padx=(7, 0), fill="x", expand=True
            )
        return card

    def _render_all_disabled(self) -> None:
        card = ttk.Frame(self.body, style="Outlined.TFrame", padding=24)
        card.pack(fill="x", pady=(8, 0))
        ttk.Label(
            card, text="All Wrapped sections are turned off.",
            style="CardTitle.TLabel",
        ).pack(anchor="w")
        ttk.Label(
            card, text="Turn sections back on in Settings > Wrapped.",
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(4, 0))

    def _render_hero(self, stats: dict[str, Any]) -> None:
        card = ttk.Frame(self.body, style="Outlined.TFrame", padding=(18, 12))
        card.pack(fill="x", pady=(0, 12))
        card.columnconfigure(0, weight=1)

        left = ttk.Frame(card, style="Card.TFrame")
        left.grid(row=0, column=0, sticky="w")
        hero_label = (
            ALL_TIME_LABEL
            if stats.get("year", self._year) == ALL_TIME
            else f"{stats.get('year', self._year)}"
        )
        ttk.Label(left, text=hero_label,
                  style="Card.TLabel", font=theme.font(22, "bold", display=True)).pack(
            anchor="w", pady=(0, 2)
        )
        track_count = int(stats["tracks"])
        ttk.Label(
            left,
            text=f"{formatting.number(track_count)} track"
                 f"{'' if track_count == 1 else 's'}",
            style="CardMuted.TLabel",
        ).pack(anchor="w")

        logo = artwork.logo_photo(64, theme.PANEL)
        if logo is not None:
            self._logo_photo = logo
            tk.Label(card, image=logo, bg=theme.PANEL, bd=0).grid(
                row=0, column=1, sticky="e", padx=(16, 0)
            )

    def _render_artists(self, parent: tk.Misc) -> ttk.Frame:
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
        return self._ranked_card(
            parent, "Top artists", "", items,
            on_select=lambda item: self.app.filter_library_by(item.get("name", "")),
            empty_text="No artist data.",
        )

    def _render_tracks(self, parent: tk.Misc) -> ttk.Frame:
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
                "cover": track.get("cover"),
                "raw": track,
            }
            for track in tracks
        ]
        return self._ranked_card(
            parent, "Top tracks", "", items, art=True,
            on_select=lambda item: self.app.play_track_id(int(item["id"])),
            empty_text="No track history.",
        )

    def _render_albums(self, parent: tk.Misc) -> ttk.Frame:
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
                "cover": album.get("cover"),
                "raw": album,
            }
            for album in albums
        ]
        return self._ranked_card(
            parent, "Top albums", "", items, art=True,
            on_select=lambda item: self.app.filter_library_by(item.get("album", "")),
            empty_text="No album data.",
        )

    def _render_genres(self, parent: tk.Misc) -> ttk.Frame:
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
        return self._ranked_card(
            parent, "Top genres", "", items,
            on_select=lambda item: self.app.filter_library_by(item.get("name", "")),
            empty_text="No genre data.",
        )

    def _show_tracking_info(self) -> None:
        stats = self._stats
        if not stats:
            return
        settings = wrapped_config.load(self.app.db)
        note = self._tracking_note(stats) if settings.show_tracking_note else ""
        if not note:
            return
        messagebox.showinfo(
            "Tracking info", f"{note}.", parent=self.winfo_toplevel()
        )

    def _tracking_note(self, stats: dict[str, Any]) -> str:
        """Describe when this year's listening data starts.

        The date comes from the earliest play inside the selected year's
        counting window, so an old Wrapped never claims tracking began today.
        """
        first = stats.get("first_play")
        if not first:
            return ""
        try:
            when = datetime.fromtimestamp(float(first["started_at"]))
        except (KeyError, TypeError, ValueError, OSError, OverflowError):
            return ""
        if stats.get("year") == ALL_TIME:
            return f"Tracking began {when.strftime('%B')} {when.day}, {when.year}"
        return f"Tracking began {when.strftime('%B')} {when.day}"

    def _facts(self, stats: dict[str, Any]) -> list[str]:
        facts: list[str] = []
        busiest = stats.get("busiest_day")
        if busiest:
            facts.append(
                f"Busiest day: {formatting.date_label(busiest['d'])} "
                f"({formatting.plays_label(int(busiest['plays']))})."
            )
        streak = int(stats.get("longest_streak") or 0)
        if streak > 1:
            facts.append(f"Longest streak: {streak} days.")
        repeat = stats.get("top_day_track")
        if repeat and repeat.get("plays", 0) > 1:
            facts.append(
                f"Most in one day: \u201c{repeat['title']}\u201d ({repeat['plays']} plays)."
            )
        first = stats.get("first_play")
        if first:
            when = datetime.fromtimestamp(first["started_at"])
            facts.append(
                f"First play: \u201c{first['title']}\u201d - {first['artist']}, "
                f"{when.strftime('%B')} {when.day}."
            )
        if stats.get("peak_hour") is not None:
            facts.append(
                f"Most active hour: {formatting.hour_label(stats['peak_hour'])}."
            )
        last = stats.get("last_play")
        if last:
            facts.append(f"Last play: \u201c{last['title']}\u201d - {last['artist']}.")
        if not facts:
            facts.append("No listening history.")
        return facts

    def _render_empty(self, stats: dict[str, Any]) -> None:
        year = stats.get("year")
        card = ttk.Frame(self.body, style="Outlined.TFrame", padding=24)
        card.pack(fill="x", pady=(8, 0))
        holder = ttk.Frame(card, style="Card.TFrame")
        holder.pack(pady=48)
        image = artwork.cover_photo(None, 80, card)
        self._art_photos.append(image)
        tk.Label(holder, image=image, bg=theme.PANEL, bd=0).pack(pady=(0, 12))
        empty_heading = (
            "No listening history yet"
            if year == ALL_TIME else f"No listening history for {year}"
        )
        ttk.Label(holder, text=empty_heading,
                  style="CardTitle.TLabel").pack()
        ttk.Label(holder, text="Play some music to build this view.",
                  style="CardMuted.TLabel").pack(pady=(8, 16))
        RoundButton(
            holder, text="Go to library",
            icon=icons.photo(holder, "library", 14, theme.ACCENT_BUTTON_TEXT),
            command=lambda: self.app.show_view("library"), kind="accent",
            surface=theme.PANEL, radius=8,
        ).pack()

    # ------------------------------------------------------------------ export
    def _save_poster(self) -> None:
        stats = self._stats
        if not stats or not stats.get("has_data"):
            self.app.toast("No listening history to export.")
            return
        year = stats.get("year", self._year)
        slug = "all-time" if year == ALL_TIME else str(year)
        path = filedialog.asksaveasfilename(
            parent=self, title="Save your Wrapped poster",
            defaultextension=".png",
            initialfile=f"musicwrapper-wrapped-{slug}.png",
            filetypes=[("PNG image", "*.png")],
        )
        if not path:
            return
        self.app.root.configure(cursor="watch")
        window = self.winfo_toplevel()
        window.configure(cursor="watch")
        window.update_idletasks()
        try:
            settings = wrapped_config.load(self.app.db)
            saved = wrapped.generate_poster(
                stats, path, settings.components, settings.show_tracking_note
            )
        except Exception as exc:
            self.app.toast(f"Could not save poster: {exc}")
            return
        finally:
            window.configure(cursor="")
            self.app.root.configure(cursor="")
        self.app.toast(f"Poster saved to {Path(saved).name}")
