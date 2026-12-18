"""Shareable year-in-review poster: flat colours, no generated artwork."""
from __future__ import annotations

import os
import sys
from collections import OrderedDict
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import artwork, config, formatting, theme

# 4K portrait (2160 x 3840). The layout is designed in 1080 x 1920 units and
# scaled up, so every stroke and glyph is rendered at the full 4K resolution.
POSTER_SIZE = (2160, 3840)
LOGICAL_WIDTH = 1080.0


# --------------------------------------------------------------------------- fonts
_FONT_DIR = Path(__file__).resolve().parent.parent / "Assets" / "Fonts"
if sys.platform == "darwin":
    _SYSTEM_FONT_DIRS = (
        Path("/System/Library/Fonts"),
        Path("/System/Library/Fonts/Supplemental"),
        Path("/Library/Fonts"),
    )
elif os.name == "nt":
    _SYSTEM_FONT_DIRS = (
        Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts",
    )
else:
    _SYSTEM_FONT_DIRS = (
        Path("/usr/share/fonts"),
        Path("/usr/local/share/fonts"),
    )
_FONT_FILES = {
    "regular": (
        "AtkinsonHyperlegibleNext-Regular.ttf",
        "segoeui.ttf", "HelveticaNeue.ttc", "Helvetica.ttc",
        "Arial.ttf", "arial.ttf",
    ),
    "semibold": (
        "AtkinsonHyperlegibleNext-SemiBold.ttf",
        "seguisb.ttf", "segoeuib.ttf", "HelveticaNeue.ttc",
        "Arial Bold.ttf", "arialbd.ttf",
    ),
    "bold": (
        "AtkinsonHyperlegibleNext-Bold.ttf",
        "segoeuib.ttf", "HelveticaNeue.ttc", "Arial Bold.ttf", "arialbd.ttf",
    ),
}
_FONT_CACHE: OrderedDict[tuple[int, str], ImageFont.FreeTypeFont] = OrderedDict()
_FONT_CACHE_LIMIT = 64


def _font(size: int, weight: str = "regular") -> ImageFont.ImageFont:
    key = (size, weight)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        _FONT_CACHE.move_to_end(key)
        return cached
    for directory in (_FONT_DIR, *_SYSTEM_FONT_DIRS):
        for name in _FONT_FILES.get(weight, _FONT_FILES["regular"]):
            path = directory / name
            if not path.exists():
                continue
            try:
                font = ImageFont.truetype(str(path), size)
                _FONT_CACHE[key] = font
                _FONT_CACHE.move_to_end(key)
                while len(_FONT_CACHE) > _FONT_CACHE_LIMIT:
                    _FONT_CACHE.popitem(last=False)
                return font
            except OSError:
                pass
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        font = ImageFont.load_default(size=size)
    _FONT_CACHE[key] = font
    _FONT_CACHE.move_to_end(key)
    while len(_FONT_CACHE) > _FONT_CACHE_LIMIT:
        _FONT_CACHE.popitem(last=False)
    return font


def _fit(draw: ImageDraw.ImageDraw, text: str, font: ImageFont.ImageFont,
         max_width: float) -> str:
    if not text:
        return ""
    if draw.textlength(text, font=font) <= max_width:
        return text
    ellipsis = "\u2026"
    limit = max_width - draw.textlength(ellipsis, font=font)
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if draw.textlength(text[:mid], font=font) <= limit:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ellipsis


def _logo(size: int, background: str) -> Image.Image | None:
    if not config.LOGO_PNG.exists():
        return None
    try:
        with Image.open(config.LOGO_PNG) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((size, size), Image.LANCZOS)
            canvas = Image.new("RGBA", (size, size), background)
            canvas.alpha_composite(image, ((size - image.width) // 2,
                                           (size - image.height) // 2))
            return canvas
    except Exception:
        return None


def _tracking_note(stats: dict[str, Any]) -> str:
    first = stats.get("first_play")
    if not first:
        return ""
    try:
        when = datetime.fromtimestamp(float(first["started_at"]))
    except (KeyError, TypeError, ValueError, OSError, OverflowError):
        return ""
    if stats.get("year") == "all":
        return f"Tracking began {when.strftime('%B')} {when.day}, {when.year}"
    return f"Tracking began {when.strftime('%B')} {when.day}"


def _poster_facts(stats: dict[str, Any]) -> list[str]:
    facts: list[str] = []
    streak = int(stats.get("longest_streak") or 0)
    if streak > 1:
        facts.append(f"Longest streak: {streak} days.")
    repeat = stats.get("top_day_track")
    if repeat and repeat.get("plays", 0) > 1:
        facts.append(
            f"Most in one day: \u201c{repeat['title']}\u201d "
            f"({repeat['plays']} plays)."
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
    return facts


def generate_poster(stats: dict[str, Any], path: str | os.PathLike[str],
                    components: dict[str, bool] | None = None,
                    show_tracking_note: bool = True) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    width, height = POSTER_SIZE
    scale = width / LOGICAL_WIDTH

    def u(value: float) -> int:
        return int(round(value * scale))

    def fnt(size: int, weight: str = "regular") -> ImageFont.ImageFont:
        return _font(max(8, u(size)), weight)

    def line_width(value: float = 1) -> int:
        return max(1, u(value))

    year = stats.get("year", datetime.now().year)

    def enabled(key: str) -> bool:
        return components is None or bool(components.get(key, True))

    palette = theme.DARK if theme.MODE == "dark" else theme.LIGHT
    base = Image.new("RGB", (width, height), palette["BG"])
    draw = ImageDraw.Draw(base)
    panel = palette["PANEL"]
    ink = palette["TEXT"]
    muted = palette["MUTED"]
    faint = palette["FAINT"]
    accent = theme.ACCENT
    border = palette["BORDER"]
    bar_bg = palette["BORDER_SOFT"]

    margin = 72
    content_w = LOGICAL_WIDTH - margin * 2

    # ---------------------------------------------------------------- helpers
    def panel_box(x: float, y: float, w: float, h: float) -> None:
        draw.rectangle(
            (u(x), u(y), u(x + w), u(y + h)),
            fill=panel, outline=border, width=line_width(2),
        )

    def section_title(x: float, y: float, text: str) -> None:
        draw.text((u(x), u(y)), text, font=fnt(20, "bold"), fill=ink)
        draw.rectangle(
            (u(x), u(y + 28), u(x + 64), u(y + 32)), fill=accent,
        )

    def empty_row(x: float, y: float, w: float, text: str) -> None:
        draw.text((u(x + 18), u(y + 16)), text, font=fnt(16), fill=muted)

    # ---------------------------------------------------------------- header
    logo = _logo(u(58), palette["BG"])
    if logo is not None:
        base.paste(logo.convert("RGB"), (u(margin), u(58)), logo)
    draw.text(
        (u(margin + 74), u(66)), config.APP_NAME, font=fnt(30, "bold"), fill=ink
    )
    header_title = "ALL-TIME WRAPPED" if year == "all" else f"{year} WRAPPED"
    draw.text(
        (u(margin), u(156)), header_title, font=fnt(76, "bold"), fill=ink
    )
    note = _tracking_note(stats) if show_tracking_note else ""
    if note:
        draw.text(
            (u(LOGICAL_WIDTH - margin), u(198)), note, font=fnt(15),
            fill=faint, anchor="ra",
        )
    draw.line(
        (u(margin), u(248), u(LOGICAL_WIDTH - margin), u(248)),
        fill=border, width=line_width(2),
    )

    y = 286
    if enabled("summary"):
        draw.text(
            (u(margin), u(y)), "YOU LISTENED FOR", font=fnt(17, "bold"),
            fill=faint,
        )
        minutes = int(round(stats.get("seconds", 0) / 60))
        minute_text = f"{minutes:,}"
        draw.text(
            (u(margin - 3), u(y + 30)), minute_text, font=fnt(104, "bold"),
            fill=ink,
        )
        minute_width = draw.textlength(minute_text, font=fnt(104, "bold"))
        draw.text(
            (u(margin) + minute_width + u(16), u(y + 102)), "MINUTES",
            font=fnt(26, "bold"), fill=muted,
        )
        draw.text(
            (u(margin), u(y + 170)),
            f"across {formatting.number(stats.get('plays'))} plays  \u00b7  "
            f"{formatting.number(stats.get('tracks'))} tracks",
            font=fnt(21), fill=muted,
        )
        y += 224

    if enabled("stats"):
        panel_y = y
        panel_box(margin, panel_y, content_w, 112)
        metrics = [
            ("ARTISTS", formatting.number(stats.get("artists"))),
            ("ALBUMS", formatting.number(stats.get("albums"))),
            ("LISTENING DAYS", formatting.number(stats.get("listening_days"))),
            ("LONGEST STREAK", f"{stats.get('longest_streak', 0)} days"),
        ]
        column = content_w / 4
        for index, (label, value) in enumerate(metrics):
            cx = margin + column * index + column / 2
            draw.text(
                (u(cx), u(panel_y + 24)), value, font=fnt(36, "bold"),
                fill=ink, anchor="ma",
            )
            draw.text(
                (u(cx), u(panel_y + 76)), label, font=fnt(13, "bold"),
                fill=faint, anchor="ma",
            )
            if index:
                x = margin + column * index
                draw.line(
                    (u(x), u(panel_y + 22), u(x), u(panel_y + 90)),
                    fill=border, width=line_width(1),
                )
        y += 160

    # ---------------------------------------------------------------- sections
    def draw_tracks(x: float, y_top: float, w: float) -> float:
        section_title(x, y_top, "TOP TRACKS")
        tracks = stats.get("top_tracks", [])[:5]
        panel_y = y_top + 52
        row_h = 66
        panel_h = 20 + max(1, len(tracks)) * row_h
        panel_box(x, panel_y, w, panel_h)
        if not tracks:
            empty_row(x, panel_y, w, "No track history.")
            return panel_y + panel_h
        peak = max([t.get("plays", 0) for t in tracks] or [1])
        for index, track in enumerate(tracks):
            row_y = panel_y + 10 + index * row_h
            art = artwork.load_art(track.get("art_key"), u(40))
            if art is None:
                art = artwork.placeholder(u(40), bar_bg)
            base.paste(
                artwork.rounded(art, u(6), bar_bg),
                (u(x + 16), u(row_y)),
            )
            draw.text(
                (u(x + 70), u(row_y + 2)),
                _fit(draw, str(track.get("title", "")),
                     fnt(19, "semibold"), u(w - 170)),
                font=fnt(19, "semibold"), fill=ink,
            )
            draw.text(
                (u(x + 70), u(row_y + 28)),
                _fit(draw, str(track.get("artist", "")), fnt(14), u(w - 170)),
                font=fnt(14), fill=muted,
            )
            draw.text(
                (u(x + w - 16), u(row_y + 8)),
                formatting.plays_label(int(track.get("plays", 0))),
                font=fnt(14), fill=muted, anchor="ra",
            )
            fraction = track.get("plays", 0) / peak if peak else 0
            bar_x, bar_y = x + 70, row_y + 52
            bar_w = w - 86
            draw.rectangle(
                (u(bar_x), u(bar_y), u(bar_x + bar_w), u(bar_y + 5)),
                fill=bar_bg,
            )
            if fraction > 0:
                draw.rectangle(
                    (u(bar_x), u(bar_y),
                     u(bar_x + max(6, bar_w * fraction)), u(bar_y + 5)),
                    fill=accent,
                )
        return panel_y + panel_h

    def draw_artists(x: float, y_top: float, w: float) -> float:
        section_title(x, y_top, "TOP ARTISTS")
        artists = stats.get("top_artists", [])[:5]
        panel_y = y_top + 52
        row_h = 48
        panel_h = 18 + max(1, len(artists)) * row_h
        panel_box(x, panel_y, w, panel_h)
        if not artists:
            empty_row(x, panel_y, w, "No artist history.")
            return panel_y + panel_h
        peak = max([a.get("plays", 0) for a in artists] or [1])
        for index, artist in enumerate(artists):
            row_y = panel_y + 10 + index * row_h
            draw.text(
                (u(x + 16), u(row_y + 10)), f"{index + 1:02d}",
                font=fnt(14, "bold"), fill=faint,
            )
            draw.text(
                (u(x + 52), u(row_y + 2)),
                _fit(draw, str(artist.get("name", "")),
                     fnt(18, "semibold"), u(w - 150)),
                font=fnt(18, "semibold"), fill=ink,
            )
            draw.text(
                (u(x + w - 16), u(row_y + 8)),
                formatting.plays_label(int(artist.get("plays", 0))),
                font=fnt(13), fill=muted, anchor="ra",
            )
            fraction = artist.get("plays", 0) / peak if peak else 0
            bar_x, bar_y = x + 52, row_y + 34
            bar_w = w - 68
            draw.rectangle(
                (u(bar_x), u(bar_y), u(bar_x + bar_w), u(bar_y + 4)),
                fill=bar_bg,
            )
            if fraction > 0:
                draw.rectangle(
                    (u(bar_x), u(bar_y),
                     u(bar_x + max(6, bar_w * fraction)), u(bar_y + 4)),
                    fill=accent,
                )
        return panel_y + panel_h

    def draw_albums(x: float, y_top: float, w: float) -> float:
        section_title(x, y_top, "TOP ALBUMS")
        albums = stats.get("top_albums", [])[:5]
        panel_y = y_top + 48
        row_h = 46
        panel_h = 16 + max(1, len(albums)) * row_h
        panel_box(x, panel_y, w, panel_h)
        if not albums:
            empty_row(x, panel_y, w, "No album history.")
            return panel_y + panel_h
        for index, album in enumerate(albums):
            row_y = panel_y + 8 + index * row_h
            art = artwork.load_art(album.get("art_key"), u(30))
            if art is None:
                art = artwork.placeholder(u(30), bar_bg)
            base.paste(
                artwork.rounded(art, u(4), bar_bg),
                (u(x + 14), u(row_y + 8)),
            )
            draw.text(
                (u(x + 54), u(row_y + 3)),
                _fit(draw, str(album.get("album", "")),
                     fnt(16, "semibold"), u(w - 150)),
                font=fnt(16, "semibold"), fill=ink,
            )
            draw.text(
                (u(x + 54), u(row_y + 23)),
                _fit(draw, str(album.get("artist", "")), fnt(12), u(w - 150)),
                font=fnt(12), fill=muted,
            )
            draw.text(
                (u(x + w - 14), u(row_y + 13)),
                formatting.plays_label(int(album.get("plays", 0))),
                font=fnt(12), fill=muted, anchor="ra",
            )
        return panel_y + panel_h

    def draw_genres(x: float, y_top: float, w: float) -> float:
        section_title(x, y_top, "TOP GENRES")
        genres = stats.get("top_genres", [])[:5]
        panel_y = y_top + 48
        row_h = 44
        panel_h = 16 + max(1, len(genres)) * row_h
        panel_box(x, panel_y, w, panel_h)
        if not genres:
            empty_row(x, panel_y, w, "No genre tags.")
            return panel_y + panel_h
        peak = max([g.get("plays", 0) for g in genres] or [1])
        for index, genre in enumerate(genres):
            row_y = panel_y + 8 + index * row_h
            draw.text(
                (u(x + 16), u(row_y + 2)),
                _fit(draw, str(genre.get("name", "")),
                     fnt(16, "semibold"), u(w - 150)),
                font=fnt(16, "semibold"), fill=ink,
            )
            draw.text(
                (u(x + w - 16), u(row_y + 4)),
                formatting.plays_label(int(genre.get("plays", 0))),
                font=fnt(12), fill=muted, anchor="ra",
            )
            fraction = genre.get("plays", 0) / peak if peak else 0
            bar_x, bar_y = x + 16, row_y + 28
            bar_w = w - 32
            draw.rectangle(
                (u(bar_x), u(bar_y), u(bar_x + bar_w), u(bar_y + 4)),
                fill=bar_bg,
            )
            if fraction > 0:
                draw.rectangle(
                    (u(bar_x), u(bar_y),
                     u(bar_x + max(6, bar_w * fraction)), u(bar_y + 4)),
                    fill=accent,
                )
        return panel_y + panel_h

    def draw_months(x: float, y_top: float, w: float) -> float:
        section_title(x, y_top, "LISTENING BY MONTH")
        panel_y = y_top + 48
        panel_h = 150
        panel_box(x, panel_y, w, panel_h)
        values = list(stats.get("month_plays", [0] * 12))[:12]
        values += [0] * (12 - len(values))
        peak = max(values or [1]) or 1
        labels = ("J", "F", "M", "A", "M", "J", "J", "A", "S", "O", "N", "D")
        inner_x = x + 16
        inner_w = w - 32
        slot = inner_w / 12
        baseline = panel_y + panel_h - 26
        max_h = panel_h - 52
        for index, value in enumerate(values):
            bar_w = slot * 0.56
            bar_x = inner_x + index * slot + (slot - bar_w) / 2
            bar_h = max(3, max_h * (value / peak if peak else 0))
            draw.rectangle(
                (u(bar_x), u(baseline - bar_h), u(bar_x + bar_w), u(baseline)),
                fill=accent if value else bar_bg,
            )
        draw.line(
            (u(inner_x), u(baseline), u(inner_x + inner_w), u(baseline)),
            fill=border, width=line_width(1),
        )
        for index, label in enumerate(labels):
            cx = inner_x + index * slot + slot / 2
            draw.text(
                (u(cx), u(baseline + 6)), label, font=fnt(11, "bold"),
                fill=faint, anchor="ma",
            )
        return panel_y + panel_h

    def draw_hours(x: float, y_top: float, w: float) -> float:
        section_title(x, y_top, "MOST ACTIVE HOURS")
        panel_y = y_top + 48
        panel_h = 150
        panel_box(x, panel_y, w, panel_h)
        values = list(stats.get("hour_plays", [0] * 24))[:24]
        values += [0] * (24 - len(values))
        peak = max(values or [1]) or 1
        inner_x = x + 14
        inner_w = w - 28
        slot = inner_w / 24
        baseline = panel_y + panel_h - 26
        max_h = panel_h - 52
        for index, value in enumerate(values):
            bar_w = max(2.0, slot * 0.62)
            bar_x = inner_x + index * slot + (slot - bar_w) / 2
            bar_h = max(2, max_h * (value / peak if peak else 0))
            draw.rectangle(
                (u(bar_x), u(baseline - bar_h), u(bar_x + bar_w), u(baseline)),
                fill=accent if value else bar_bg,
            )
        draw.line(
            (u(inner_x), u(baseline), u(inner_x + inner_w), u(baseline)),
            fill=border, width=line_width(1),
        )
        for index, label in ((0, "12a"), (6, "6a"), (12, "12p"), (18, "6p")):
            cx = inner_x + index * slot + slot / 2
            draw.text(
                (u(cx), u(baseline + 6)), label, font=fnt(11, "bold"),
                fill=faint, anchor="ma",
            )
        return panel_y + panel_h

    def draw_highlights(x: float, y_top: float, w: float) -> float:
        facts = _poster_facts(stats)[:4]
        section_title(x, y_top, "HIGHLIGHTS")
        panel_y = y_top + 48
        panel_h = 34 + max(1, len(facts)) * 26
        panel_box(x, panel_y, w, panel_h)
        if not facts:
            empty_row(x, panel_y, w, "No listening history.")
            return panel_y + panel_h
        for index, fact in enumerate(facts):
            draw.text(
                (u(x + 18), u(panel_y + 14 + index * 26)),
                _fit(draw, fact, fnt(15), u(w - 36)),
                font=fnt(15), fill=ink,
            )
        return panel_y + panel_h

    left_drawers = [
        ("tracks", draw_tracks),
        ("albums", draw_albums),
        ("months", draw_months),
    ]
    right_drawers = [
        ("artists", draw_artists),
        ("genres", draw_genres),
        ("hours", draw_hours),
    ]
    left_sections = [(name, fn) for name, fn in left_drawers if enabled(name)]
    right_sections = [(name, fn) for name, fn in right_drawers if enabled(name)]

    columns_y = y + 30
    if left_sections and right_sections:
        gap = 36
        column_w = (content_w - gap) / 2
        left_x = margin
        right_x = margin + column_w + gap
        left_y = columns_y
        for _name, fn in left_sections:
            left_y = fn(left_x, left_y, column_w) + 26
        right_y = columns_y
        for _name, fn in right_sections:
            right_y = fn(right_x, right_y, column_w) + 26
        columns_y = max(left_y, right_y) - 26 + 16
    elif left_sections or right_sections:
        drawer_x = margin
        drawer_w = content_w
        for _name, fn in (left_sections or right_sections):
            columns_y = fn(drawer_x, columns_y, drawer_w) + 26
        columns_y = columns_y - 26 + 16

    if enabled("highlights"):
        draw_highlights(margin, columns_y, content_w)

    target.parent.mkdir(parents=True, exist_ok=True)
    base.save(target, "PNG", optimize=True)
    return target
