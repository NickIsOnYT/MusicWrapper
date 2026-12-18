"""Small line-art icons drawn with Pillow, cached by name/size/colour."""
from __future__ import annotations

import math
import os
from collections import OrderedDict
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

from . import theme

_SCALE = 4
_CACHE: OrderedDict[tuple[str, int, str], Image.Image] = OrderedDict()
_CACHE_LIMIT = 512


def _line(draw: ImageDraw.ImageDraw, points, color: str, width: int) -> None:
    draw.line(points, fill=color, width=width, joint="curve")


def _arrow(draw: ImageDraw.ImageDraw, x: float, y: float, dx: float, dy: float,
           color: str, size: float) -> None:
    length = math.hypot(dx, dy) or 1.0
    tx, ty = dx / length, dy / length
    nx, ny = -ty, tx
    tip = (x + tx * size, y + ty * size)
    left = (x - tx * size * 0.35 + nx * size * 0.62,
            y - ty * size * 0.35 + ny * size * 0.62)
    right = (x - tx * size * 0.35 - nx * size * 0.62,
             y - ty * size * 0.35 - ny * size * 0.62)
    draw.polygon([tip, left, right], fill=color)


def _arc_arrow(draw: ImageDraw.ImageDraw, box, start: float, end: float,
               color: str, width: int, arrow: float) -> None:
    draw.arc(box, start=start, end=end, fill=color, width=width)
    cx = (box[0] + box[2]) / 2.0
    cy = (box[1] + box[3]) / 2.0
    rx = (box[2] - box[0]) / 2.0
    ry = (box[3] - box[1]) / 2.0
    radians = math.radians(end)
    x = cx + rx * math.cos(radians)
    y = cy + ry * math.sin(radians)
    # Clockwise tangent for PIL's angle system (0 = right, angles grow down).
    dx = -rx * math.sin(radians)
    dy = ry * math.cos(radians)
    _arrow(draw, x, y, dx, dy, color, arrow)


def _render(name: str, size: int, color: str) -> Image.Image:
    canvas = size * _SCALE
    image = Image.new("RGBA", (canvas, canvas), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)

    def p(value: float) -> float:
        return value / 24.0 * canvas

    def box(values) -> list[float]:
        return [p(v) for v in values]

    stroke = max(2, int(canvas * 0.085))
    thin = max(2, int(canvas * 0.07))
    dot = max(2.0, canvas * 0.045)

    if name == "play":
        draw.polygon([(p(8), p(5)), (p(19), p(12)), (p(8), p(19))], fill=color)
    elif name == "pause":
        draw.rounded_rectangle(box([7, 5, 10.4, 19]), radius=p(1), fill=color)
        draw.rounded_rectangle(box([13.6, 5, 17, 19]), radius=p(1), fill=color)
    elif name == "previous":
        draw.rounded_rectangle(box([6, 5, 8.4, 19]), radius=p(0.8), fill=color)
        draw.polygon([(p(18), p(5)), (p(9), p(12)), (p(18), p(19))], fill=color)
    elif name == "next":
        draw.rounded_rectangle(box([15.6, 5, 18, 19]), radius=p(0.8), fill=color)
        draw.polygon([(p(6), p(5)), (p(15), p(12)), (p(6), p(19))], fill=color)
    elif name in {"shuffle", "shuffle_active"}:
        active = name.endswith("_active")
        ink = theme.ACCENT if active else color
        _line(draw, [(p(3.5), p(7)), (p(9), p(7)), (p(15), p(17)), (p(19.5), p(17))],
              ink, stroke)
        _line(draw, [(p(3.5), p(17)), (p(9), p(17)), (p(15), p(7)), (p(19.5), p(7))],
              ink, stroke)
        _arrow(draw, p(19.5), p(17), 1, 0, ink, p(2.6))
        _arrow(draw, p(19.5), p(7), 1, 0, ink, p(2.6))
    elif name in {"repeat", "repeat_one", "repeat_active", "repeat_one_active"}:
        active = name.endswith("_active")
        ink = theme.ACCENT if active else color
        _arc_arrow(draw, box([5.5, 5.5, 18.5, 18.5]), 195, 330, ink, stroke, p(2.5))
        _arc_arrow(draw, box([5.5, 5.5, 18.5, 18.5]), 15, 150, ink, stroke, p(2.5))
        if "one" in name:
            _line(draw, [(p(12), p(9.2)), (p(12), p(15))], ink, stroke)
            _line(draw, [(p(10.4), p(10.8)), (p(12), p(9.2))], ink, stroke)
    elif name in {"volume", "volume_low", "volume_mute"}:
        draw.polygon(
            [(p(3.5), p(9)), (p(7.5), p(9)), (p(12.5), p(4.5)),
             (p(12.5), p(19.5)), (p(7.5), p(15)), (p(3.5), p(15))],
            fill=color,
        )
        if name == "volume":
            draw.arc(box([10, 8, 16, 16]), start=-55, end=55, fill=color, width=thin)
            draw.arc(box([10, 5, 19, 19]), start=-55, end=55, fill=color, width=thin)
        elif name == "volume_low":
            draw.arc(box([10, 7.5, 17, 16.5]), start=-55, end=55, fill=color, width=thin)
        else:
            _line(draw, [(p(15), p(9)), (p(20), p(15))], color, thin)
            _line(draw, [(p(20), p(9)), (p(15), p(15))], color, thin)
    elif name == "library":
        draw.rounded_rectangle(box([4, 5.5, 7.7, 18.5]), radius=p(1), fill=color)
        draw.rounded_rectangle(box([8.8, 4, 12.5, 18.5]), radius=p(1), fill=color)
        draw.rounded_rectangle(box([13.6, 6.5, 17.3, 18.5]), radius=p(1), fill=color)
        _line(draw, [(p(3), p(20)), (p(19), p(20))], color, thin)
    elif name == "wrapped":
        _line(draw, [(p(3.5), p(20)), (p(20.5), p(20))], color, thin)
        draw.rounded_rectangle(box([5, 13, 8.2, 19]), radius=p(0.8), fill=color)
        draw.rounded_rectangle(box([10.4, 8, 13.6, 19]), radius=p(0.8), fill=color)
        draw.rounded_rectangle(box([15.8, 4, 19, 19]), radius=p(0.8), fill=color)
    elif name == "settings":
        for y, knob in ((7, 8.5), (12, 15.5), (17, 10.5)):
            _line(draw, [(p(4), p(y)), (p(20), p(y))], color, thin)
            draw.ellipse(box([knob - 2, y - 2, knob + 2, y + 2]), fill=color)
    elif name == "plus":
        _line(draw, [(p(12), p(5)), (p(12), p(19))], color, stroke)
        _line(draw, [(p(5), p(12)), (p(19), p(12))], color, stroke)
    elif name in {"arrow_up", "arrow_down"}:
        if name == "arrow_up":
            _line(draw, [(p(12), p(19)), (p(12), p(6))], color, stroke)
            _arrow(draw, p(12), p(6), 0, -1, color, p(4.2))
        else:
            _line(draw, [(p(12), p(5)), (p(12), p(18))], color, stroke)
            _arrow(draw, p(12), p(18), 0, 1, color, p(4.2))
    elif name in {"expand", "collapse"}:
        if name == "expand":
            _line(draw, [(p(5.5), p(15)), (p(12), p(8.5)), (p(18.5), p(15))],
                  color, stroke)
        else:
            _line(draw, [(p(5.5), p(9)), (p(12), p(15.5)), (p(18.5), p(9))],
                  color, stroke)
    elif name == "playlist":
        _line(draw, [(p(3.5), p(6)), (p(15), p(6))], color, thin)
        _line(draw, [(p(3.5), p(11)), (p(12), p(11))], color, thin)
        _line(draw, [(p(3.5), p(16)), (p(15), p(16))], color, thin)
        _line(draw, [(p(17.5), p(10)), (p(17.5), p(19))], color, thin)
        draw.ellipse(box([15.2, 17, 19.6, 21]), fill=color)
    elif name == "trash":
        _line(draw, [(p(4), p(7)), (p(20), p(7))], color, thin)
        _line(draw, [(p(9.5), p(7)), (p(10.2), p(4.6)), (p(13.8), p(4.6)),
                     (p(14.5), p(7))], color, thin)
        _line(draw, [(p(6.2), p(7)), (p(7.3), p(20)), (p(16.7), p(20)),
                     (p(17.8), p(7))], color, thin)
        _line(draw, [(p(10), p(10.5)), (p(10.5), p(17))], color, thin)
        _line(draw, [(p(14), p(10.5)), (p(13.5), p(17))], color, thin)
    elif name == "edit":
        _line(draw, [(p(5), p(19)), (p(6.5), p(14.5)), (p(15.5), p(5.5)),
                     (p(18.5), p(8.5)), (p(9.5), p(17.5)), (p(5), p(19))],
              color, thin)
        _line(draw, [(p(13.8), p(7.2)), (p(16.8), p(10.2))], color, thin)
    elif name == "terminal":
        draw.rounded_rectangle(box([3.5, 5, 20.5, 19]), radius=p(1.6),
                               outline=color, width=thin)
        _line(draw, [(p(7), p(9)), (p(10), p(12)), (p(7), p(15))], color, thin)
        _line(draw, [(p(12.5), p(15)), (p(17), p(15))], color, thin)
    elif name == "search":
        draw.ellipse(box([4, 4, 15, 15]), outline=color, width=thin)
        _line(draw, [(p(14), p(14)), (p(20), p(20))], color, stroke)
    elif name == "folder":
        _line(draw, [(p(4), p(7)), (p(10), p(7)), (p(12), p(9)), (p(20), p(9)),
                     (p(20), p(19)), (p(4), p(19)), (p(4), p(7))], color, thin)
    elif name == "music":
        draw.ellipse(box([4.5, 15, 9, 20]), fill=color)
        draw.ellipse(box([13, 13, 17.5, 18]), fill=color)
        _line(draw, [(p(8.8), p(16.5)), (p(8.8), p(5)), (p(17.2), p(3)),
                     (p(17.2), p(14.5))], color, thin)
    elif name == "artist":
        draw.ellipse(box([9, 4.5, 15, 10.5]), outline=color, width=thin)
        draw.arc(box([4.5, 12.5, 19.5, 24]), start=180, end=360,
                 fill=color, width=thin)
    elif name == "genre":
        draw.rounded_rectangle(box([4, 7, 20, 17.5]), radius=p(2),
                               outline=color, width=thin)
        draw.ellipse(box([7.2, 10.6, 10.4, 13.8]), fill=color)
    elif name == "calendar":
        draw.rounded_rectangle(box([4, 6, 20, 20]), radius=p(1.5),
                               outline=color, width=thin)
        _line(draw, [(p(4), p(10.5)), (p(20), p(10.5))], color, thin)
        _line(draw, [(p(8), p(3.8)), (p(8), p(7.2))], color, thin)
        _line(draw, [(p(16), p(3.8)), (p(16), p(7.2))], color, thin)
        draw.rectangle(box([7.5, 13, 10.5, 16]), fill=color)
        draw.rectangle(box([13.5, 13, 16.5, 16]), fill=color)
    else:
        draw.ellipse(box([5, 5, 19, 19]), outline=color, width=stroke)

    return image.resize((size, size), Image.LANCZOS)


def render(name: str, size: int = 18, color: str | None = None) -> Image.Image:
    colour = color or theme.ICON
    key = (name, int(size), colour)
    cached = _CACHE.get(key)
    if cached is not None:
        _CACHE.move_to_end(key)
    else:
        cached = _render(name, int(size), colour)
        _CACHE[key] = cached
        while len(_CACHE) > _CACHE_LIMIT:
            _CACHE.popitem(last=False)
    return cached.copy()


def photo(master: tk.Misc | None, name: str, size: int = 18,
          color: str | None = None) -> ImageTk.PhotoImage:
    return ImageTk.PhotoImage(render(name, size, color), master=master)


def nav_photo(master: tk.Misc, name: str, size: int = 18,
              active: bool = False) -> ImageTk.PhotoImage:
    color = theme.ICON_ACTIVE if active else theme.ICON
    return photo(master, name, size, color)


def apply_window_icon(window: tk.Misc, default: bool = False) -> ImageTk.PhotoImage | None:
    """Set the window icon using the native method for the platform.

    Windows uses the bundled .ico via ``iconbitmap``.  macOS Tk ignores
    ``iconbitmap`` for .ico files, so the PNG logo is loaded with Pillow and
    applied through ``iconphoto``; the same fallback keeps other platforms
    working without an icon.
    """
    from . import config

    if os.name == "nt" and config.LOGO_ICO.exists():
        try:
            window.iconbitmap(default=str(config.LOGO_ICO))
            return None
        except tk.TclError:
            pass
    if config.LOGO_PNG.exists():
        try:
            with Image.open(config.LOGO_PNG) as source:
                image = source.convert("RGBA")
                image.thumbnail((128, 128), Image.LANCZOS)
            photo = ImageTk.PhotoImage(image, master=window)
            window._window_icon_photo = photo  # type: ignore[attr-defined]
            window.iconphoto(bool(default), photo)
            return photo
        except Exception:
            pass
    return None
