"""Shareable year-in-review poster: flat colours, no generated artwork."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw, ImageFont, ImageOps

from . import artwork, config, formatting, theme

POSTER_SIZE = (1080, 1920)


# --------------------------------------------------------------------------- fonts
_FONT_DIR = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"
_FONT_FILES = {
    "regular": ("segoeui.ttf", "arial.ttf"),
    "semibold": ("seguisb.ttf", "segoeuib.ttf", "arialbd.ttf"),
    "bold": ("segoeuib.ttf", "arialbd.ttf"),
}
_FONT_CACHE: dict[tuple[int, str], ImageFont.FreeTypeFont] = {}


def _font(size: int, weight: str = "regular") -> ImageFont.ImageFont:
    key = (size, weight)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    for name in _FONT_FILES.get(weight, _FONT_FILES["regular"]):
        path = _FONT_DIR / name
        if path.exists():
            try:
                font = ImageFont.truetype(str(path), size)
                _FONT_CACHE[key] = font
                return font
            except OSError:
                pass
    try:
        font = ImageFont.truetype("DejaVuSans.ttf", size)
    except OSError:
        font = ImageFont.load_default(size=size)
    _FONT_CACHE[key] = font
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


def generate_poster(stats: dict[str, Any], path: str | os.PathLike[str],
                    components: dict[str, bool] | None = None) -> Path:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    width, height = POSTER_SIZE
    margin = 72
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
    accent_ink = theme.mix(theme.ACCENT, "#000000", 0.32)
    border = palette["BORDER"]
    bar_bg = palette["BORDER_SOFT"]

    # Header: user's logo, app name and the year.
    logo = _logo(58, palette["BG"])
    if logo is not None:
        base.paste(logo.convert("RGB"), (margin, 58), logo)
    draw.text((margin + 74, 66), config.APP_NAME, font=_font(30, "bold"), fill=ink)
    draw.text((margin, 156), f"{year} WRAPPED", font=_font(76, "bold"), fill=ink)
    draw.line((margin, 248, width - margin, 248), fill=border, width=2)

    y = 286
    if enabled("summary"):
        # Big listening figure.
        draw.text((margin, y), "YOU LISTENED FOR", font=_font(17, "bold"),
                  fill=faint)
        minutes = int(round(stats.get("seconds", 0) / 60))
        minute_text = f"{minutes:,}"
        draw.text((margin - 3, y + 30), minute_text, font=_font(104, "bold"),
                  fill=ink)
        minute_width = draw.textlength(minute_text, font=_font(104, "bold"))
        draw.text((margin + minute_width + 16, y + 102), "MINUTES",
                  font=_font(26, "bold"), fill=accent_ink)
        draw.text(
            (margin, y + 170),
            f"across {formatting.number(stats.get('plays'))} plays  \u00b7  "
            f"{formatting.number(stats.get('tracks'))} tracks",
            font=_font(21), fill=muted,
        )
        y += 224

    if enabled("stats"):
        # Stat panel.
        panel_y = y
        draw.rectangle((margin, panel_y, width - margin, panel_y + 112),
                       fill=panel, outline=border, width=2)
        metrics = [
            ("ARTISTS", formatting.number(stats.get("artists"))),
            ("ALBUMS", formatting.number(stats.get("albums"))),
            ("LISTENING DAYS", formatting.number(stats.get("listening_days"))),
            ("LONGEST STREAK", f"{stats.get('longest_streak', 0)} days"),
        ]
        column = (width - margin * 2) / 4
        for index, (label, value) in enumerate(metrics):
            cx = margin + column * index + column / 2
            draw.text((cx, panel_y + 24), value, font=_font(36, "bold"),
                      fill=ink, anchor="ma")
            draw.text((cx, panel_y + 76), label, font=_font(13, "bold"),
                      fill=faint, anchor="ma")
            if index:
                x = margin + column * index
                draw.line((x, panel_y + 22, x, panel_y + 90), fill=border,
                          width=1)
        y += 160

    if enabled("artists"):
        # Top artists panel.
        section_y = y
        draw.text((margin, section_y), "TOP ARTISTS", font=_font(20, "bold"),
                  fill=ink)
        draw.rectangle((margin, section_y + 28, margin + 64, section_y + 32),
                       fill=accent)
        artists = stats.get("top_artists", [])[:5]
        panel_y = section_y + 52
        panel_h = 20 + len(artists) * 62
        draw.rectangle((margin, panel_y, width - margin, panel_y + panel_h),
                       fill=panel, outline=border, width=2)
        top_artist_plays = max([a.get("plays", 0) for a in artists] or [1])
        for index, artist in enumerate(artists):
            row_y = panel_y + 10 + index * 62
            draw.text((margin + 18, row_y + 12), f"{index + 1:02d}",
                      font=_font(15, "bold"), fill=faint)
            name = _fit(draw, str(artist.get("name", "")), _font(23, "semibold"),
                        620)
            draw.text((margin + 58, row_y + 5), name, font=_font(23, "semibold"),
                      fill=ink)
            draw.text((width - margin - 18, row_y + 12),
                      formatting.plays_label(int(artist.get("plays", 0))),
                      font=_font(15), fill=muted, anchor="ra")
            fraction = (
                artist.get("plays", 0) / top_artist_plays
                if top_artist_plays else 0
            )
            bar_x, bar_y = margin + 58, row_y + 44
            bar_w = width - margin * 2 - 76
            draw.rectangle((bar_x, bar_y, bar_x + bar_w, bar_y + 5),
                           fill=bar_bg)
            if fraction > 0:
                draw.rectangle(
                    (bar_x, bar_y, bar_x + max(4, bar_w * fraction), bar_y + 5),
                    fill=accent,
                )
        y = panel_y + panel_h + 48

    if enabled("tracks"):
        # Top tracks panel.
        section_y = y
        draw.text((margin, section_y), "TOP TRACKS", font=_font(20, "bold"),
                  fill=ink)
        draw.rectangle((margin, section_y + 28, margin + 60, section_y + 32),
                       fill=accent)
        tracks = stats.get("top_tracks", [])[:5]
        panel_y = section_y + 52
        panel_h = 20 + len(tracks) * 72
        draw.rectangle((margin, panel_y, width - margin, panel_y + panel_h),
                       fill=panel, outline=border, width=2)
        for index, track in enumerate(tracks):
            row_y = panel_y + 10 + index * 72
            art = artwork.load_art(track.get("art_key"), 48)
            if art is None:
                art = artwork.placeholder(48, bar_bg)
            base.paste(artwork.rounded(art, 6, bar_bg), (margin + 16, row_y))
            draw.text(
                (margin + 78, row_y + 1),
                _fit(draw, str(track.get("title", "")), _font(21, "semibold"),
                     590),
                font=_font(21, "semibold"), fill=ink,
            )
            draw.text(
                (margin + 78, row_y + 30),
                _fit(draw, str(track.get("artist", "")), _font(15), 590),
                font=_font(15), fill=muted,
            )
            draw.text((width - margin - 16, row_y + 12),
                      formatting.plays_label(int(track.get("plays", 0))),
                      font=_font(15), fill=muted, anchor="ra")
        y = panel_y + panel_h + 48

    if enabled("highlights"):
        # Bottom details.
        panel_y = y
        draw.rectangle((margin, panel_y, width - margin, panel_y + 124),
                       fill=panel, outline=border, width=2)
        draw.line((width / 2, panel_y + 16, width / 2, panel_y + 108),
                  fill=border, width=1)
        genre = str(stats.get("top_genre") or "No genre tags")
        draw.text((margin + 20, panel_y + 16), "TOP GENRE",
                  font=_font(13, "bold"), fill=faint)
        draw.text((margin + 20, panel_y + 42),
                  _fit(draw, genre, _font(28, "bold"), 420),
                  font=_font(28, "bold"), fill=ink)
        busiest = stats.get("busiest_day") or {}
        day_value = formatting.date_label(busiest.get("d")) or "\u2014"
        draw.text((width - margin - 20, panel_y + 16), "BUSIEST DAY",
                  font=_font(13, "bold"), fill=faint, anchor="ra")
        draw.text((width - margin - 20, panel_y + 42), day_value,
                  font=_font(28, "bold"), fill=ink, anchor="ra")

    target.parent.mkdir(parents=True, exist_ok=True)
    base.save(target, "PNG", optimize=True)
    return target
