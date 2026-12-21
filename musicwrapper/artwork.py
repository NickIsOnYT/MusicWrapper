"""Load cover art and the user-supplied application logo."""
from __future__ import annotations

from collections import OrderedDict
from io import BytesIO
from pathlib import Path
from typing import Any

from PIL import Image, ImageChops, ImageDraw, ImageOps, ImageTk
from tkinter import ttk

from . import config, icons, theme

_ART_CACHE: OrderedDict[tuple[str, int, int], tuple[Image.Image, int]] = OrderedDict()
# Decoded square cover images keyed by (art_key, mtime_ns, source_size).  The
# same cover is shown at several sizes; keeping one decoded source avoids
# reopening and decoding the file for every size.
_SOURCE_CACHE: OrderedDict[tuple[str, int, int], tuple[Image.Image, int]] = OrderedDict()
_UNKNOWN_CACHE: OrderedDict[tuple[int, str], Image.Image] = OrderedDict()
_CACHE_LIMIT = 256
# Bound decoded artwork by memory instead of a small entry count.  Entry-count
# limits make large libraries reload every cover on each redraw (the cache
# thrashes), while a byte budget keeps memory in check and still holds
# thousands of small thumbnails.
_ART_CACHE_LIMIT_BYTES = 64 * 1024 * 1024
_ART_CACHE_LIMIT_ENTRIES = 8192
_SOURCE_CACHE_LIMIT_BYTES = 48 * 1024 * 1024
_SOURCE_CACHE_LIMIT_ENTRIES = 1024
_SOURCE_SIZE = 256
_art_cache_bytes = 0
_source_cache_bytes = 0
_cache_generation = 0


def cache_generation() -> int:
    """Monotonic counter bumped whenever all artwork caches are cleared."""
    return _cache_generation


def _image_weight(image: Image.Image | None) -> int:
    if image is None:
        return 64
    bands = max(1, len(image.getbands()))
    return image.width * image.height * bands + 512


def _cache_put(cache: OrderedDict, key: Any, value: Any,
               limit: int = _CACHE_LIMIT) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > limit:
        cache.popitem(last=False)


def _bounded_put(cache: OrderedDict, key: Any, image: Image.Image,
                 limit_bytes: int, limit_entries: int,
                 current_bytes: int) -> int:
    old = cache.pop(key, None)
    if old is not None:
        current_bytes -= old[1]
    weight = _image_weight(image)
    cache[key] = (image, weight)
    current_bytes += weight
    while cache and (
        len(cache) > limit_entries or current_bytes > limit_bytes
    ):
        _removed_key, (_removed_image, removed_weight) = cache.popitem(last=False)
        current_bytes -= removed_weight
    return max(0, current_bytes)


def _art_cache_put(key: tuple[str, int, int], image: Image.Image) -> None:
    global _art_cache_bytes
    _art_cache_bytes = _bounded_put(
        _ART_CACHE, key, image, _ART_CACHE_LIMIT_BYTES,
        _ART_CACHE_LIMIT_ENTRIES, _art_cache_bytes,
    )


def _source_cache_put(key: tuple[str, int, int], image: Image.Image) -> None:
    global _source_cache_bytes
    _source_cache_bytes = _bounded_put(
        _SOURCE_CACHE, key, image, _SOURCE_CACHE_LIMIT_BYTES,
        _SOURCE_CACHE_LIMIT_ENTRIES, _source_cache_bytes,
    )


def _source_image(art_key: str, mtime_ns: int, path: Path,
                  size: int) -> Image.Image | None:
    source_size = max(_SOURCE_SIZE, int(size))
    key = (art_key, mtime_ns, source_size)
    cached = _SOURCE_CACHE.get(key)
    if cached is not None:
        _SOURCE_CACHE.move_to_end(key)
        return cached[0]
    try:
        with Image.open(path) as source:
            source = ImageOps.exif_transpose(source)
            square = ImageOps.fit(
                source.convert("RGB"), (source_size, source_size),
                Image.LANCZOS,
            )
    except Exception:
        return None
    _source_cache_put(key, square)
    return square


def load_art(art_key: str | None, size: int) -> Image.Image | None:
    """Return square cover art from the metadata cache, or None.

    Cached images are treated as immutable; callers that modify an image must
    copy it first.
    """
    if not art_key:
        return None
    size = max(1, int(size))
    path = config.ART_CACHE_DIR / f"{art_key}.img"
    try:
        mtime_ns = path.stat().st_mtime_ns
    except OSError:
        return None
    key = (str(art_key), size, mtime_ns)
    cached = _ART_CACHE.get(key)
    if cached is not None:
        _ART_CACHE.move_to_end(key)
        return cached[0]
    source = _source_image(str(art_key), mtime_ns, path, size)
    if source is None:
        return None
    if source.size == (size, size):
        image = source
    else:
        image = ImageOps.fit(source, (size, size), Image.LANCZOS)
    _art_cache_put(key, image)
    return image


def placeholder(size: int, bg: str | None = None) -> Image.Image:
    """Cover art fallback: the supplied unknown-track image, else flat grey."""
    size = max(1, int(size))
    background = bg or theme.SURFACE_3
    key = (size, background)
    cached = _UNKNOWN_CACHE.get(key)
    if cached is not None:
        _UNKNOWN_CACHE.move_to_end(key)
        return cached
    image: Image.Image | None = None
    if config.UNKNOWN_ART_PNG.exists():
        try:
            with Image.open(config.UNKNOWN_ART_PNG) as source:
                source = ImageOps.exif_transpose(source).convert("RGBA")
                base = Image.new("RGB", source.size, background)
                base.paste(source, mask=source.getchannel("A"))
                image = ImageOps.fit(base, (size, size), Image.LANCZOS)
        except Exception:
            image = None
    if image is None:
        image = Image.new("RGB", (size, size), background)
    _cache_put(_UNKNOWN_CACHE, key, image)
    return image


def _widget_bg(parent: Any) -> str | None:
    if parent is None:
        return None
    try:
        return str(parent.cget("bg"))
    except Exception:
        pass
    # ttk widgets do not expose -background directly; look up their style.
    try:
        style_name = str(parent.cget("style")) or "TFrame"
        background = ttk.Style(parent).lookup(style_name, "background")
        if background:
            return str(background)
    except Exception:
        pass
    try:
        return str(parent.cget("background"))
    except Exception:
        return None


def rounded(image: Image.Image, radius: int, background: str) -> Image.Image:
    """Give an artwork thumbnail small rounded corners."""
    image = image.convert("RGB")
    width, height = image.size
    radius = max(0, min(int(radius), width // 2, height // 2))
    if radius <= 0:
        return image
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=255)
    base = Image.new("RGB", (width, height), background)
    base.paste(image, (0, 0), mask)
    return base


def rounded_transparent(image: Image.Image, radius: int) -> Image.Image:
    """Round the corners of an RGBA image, leaving the outside transparent.

    Transparent corners let the current row/tile background show through, so a
    selected row never reveals triangular patches of an older background.
    """
    image = image.convert("RGBA").copy()
    width, height = image.size
    radius = max(0, min(int(radius), width // 2, height // 2))
    if radius <= 0:
        return image
    mask = Image.new("L", (width, height), 0)
    draw = ImageDraw.Draw(mask)
    draw.rounded_rectangle((0, 0, width - 1, height - 1), radius=radius, fill=255)
    existing_alpha = image.getchannel("A")
    image.putalpha(ImageChops.multiply(existing_alpha, mask))
    return image


def radius_for(size: int, factor: float = 0.12) -> int:
    """Corner radius for cover art, honouring the square-artwork setting."""
    if theme.SQUARE_ARTWORK:
        return 0
    return max(3, round(int(size) * factor))


def clear_caches() -> None:
    global _art_cache_bytes, _source_cache_bytes, _cache_generation
    _ART_CACHE.clear()
    _art_cache_bytes = 0
    _SOURCE_CACHE.clear()
    _source_cache_bytes = 0
    _UNKNOWN_CACHE.clear()
    _cache_generation += 1


def cover_photo(art_key: str | None, size: int, parent: Any) -> ImageTk.PhotoImage:
    size = max(1, int(size))
    background = _widget_bg(parent) or theme.SURFACE_3
    image = load_art(art_key, size)
    if image is None:
        image = placeholder(size, background)
    image = rounded_transparent(image, radius_for(size, 0.12))
    return ImageTk.PhotoImage(image)


def row_cover_photo(art_key: str | None, size: int, parent: Any,
                    background: str, playing: bool = False,
                    gutter: int = 0, gap: int = 0) -> ImageTk.PhotoImage:
    """Cover art with an optional play badge beside its left edge.

    ``gutter`` reserves a transparent strip to the left of the artwork. The
    badge is drawn inside that strip, so it never covers the cover itself, and
    rows that are not playing keep the same alignment with no visible badge.
    ``gap`` adds transparent spacing between the artwork's right edge and the
    adjacent row title.
    """
    size = max(1, int(size))
    gutter = max(0, int(gutter))
    gap = max(0, int(gap))
    image = load_art(art_key, size)
    if image is None:
        image = placeholder(size, background)
    cover = rounded_transparent(image, radius_for(size, 0.12))
    canvas = Image.new("RGBA", (size + gutter + gap, size), (0, 0, 0, 0))
    canvas.alpha_composite(cover, (gutter, 0))
    if playing:
        diameter = max(12, min(16, gutter, round(size * 0.40)))
        left = max(0, (gutter - diameter) // 2)
        top = (size - diameter) // 2
        overlay = Image.new("RGBA", (size + gutter + gap, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay)
        draw.ellipse(
            (left, top, left + diameter - 1, top + diameter - 1),
            fill=(0, 0, 0, 145),
        )
        arrow = icons.render(
            "play", max(7, round(diameter * 0.58)),
            theme.mix(theme.ACCENT, "#FFFFFF", 0.45),
        )
        overlay.alpha_composite(
            arrow,
            (left + (diameter - arrow.width) // 2,
             top + (diameter - arrow.height) // 2),
        )
        canvas = Image.alpha_composite(canvas, overlay)
    return ImageTk.PhotoImage(canvas, master=parent)


def cover_from_bytes(data: bytes | None, size: int,
                     background: str) -> Image.Image | None:
    """Decode stored playlist image bytes into a rounded square cover."""
    if not data:
        return None
    size = max(1, int(size))
    try:
        with Image.open(BytesIO(data)) as source:
            image = ImageOps.exif_transpose(source)
            image = ImageOps.fit(image.convert("RGB"), (size, size), Image.LANCZOS)
    except Exception:
        return None
    return rounded(image, radius_for(size, 0.11), background)


def read_cover_file(path: str | Path, size: int = 384) -> bytes | None:
    """Read an image file into compact square JPEG bytes for a cover."""
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source)
            image = ImageOps.fit(image.convert("RGB"), (size, size), Image.LANCZOS)
            output = BytesIO()
            image.save(output, "JPEG", quality=90)
            return output.getvalue()
    except Exception:
        return None


def playlist_cover(art_keys: list[str | None] | None, custom: bytes | None,
                   size: int, background: str) -> Image.Image:
    """Custom playlist image, or a 2x2 grid of the first four track covers."""
    size = max(1, int(size))
    if custom:
        image = cover_from_bytes(custom, size, background)
        if image is not None:
            return image
    keys = [key for key in (art_keys or []) if key is not None][:4]
    if not keys:
        canvas = Image.new("RGB", (size, size), theme.SURFACE_3)
        icon = icons.render("playlist", max(10, size // 2), theme.MUTED)
        canvas.paste(icon, ((size - icon.width) // 2, (size - icon.height) // 2), icon)
        return rounded(canvas, radius_for(size, 0.10), background)

    gap = max(1, size // 16)
    cell = max(1, (size - gap) // 2)
    canvas = Image.new("RGB", (size, size), background)
    positions = [(0, 0), (size - cell, 0), (0, size - cell), (size - cell, size - cell)]
    for key, position in zip(keys, positions):
        art = load_art(key, cell)
        if art is None:
            art = Image.new("RGB", (cell, cell), theme.SURFACE_3)
        else:
            art = rounded(art, radius_for(cell, 0.10), background)
        canvas.paste(art, position)
    return rounded(canvas, radius_for(size, 0.10), background)


def playlist_cover_photo(art_keys: list[str | None] | None, custom: bytes | None,
                         size: int, parent: Any,
                         background: str | None = None) -> ImageTk.PhotoImage:
    bg = background or _widget_bg(parent) or theme.SIDEBAR
    image = playlist_cover(art_keys, custom, size, bg)
    return ImageTk.PhotoImage(image, master=parent)


def album_cover_photo(custom: bytes | None, art_key: str | None, size: int,
                      parent: Any,
                      background: str | None = None) -> ImageTk.PhotoImage:
    """A custom album image when present, otherwise the album's artwork."""
    if custom:
        bg = background or _widget_bg(parent) or theme.SIDEBAR
        image = cover_from_bytes(custom, size, bg)
        if image is not None:
            return ImageTk.PhotoImage(image, master=parent)
    return cover_photo(art_key, size, parent)


def load_logo(size: int, background: str | None = None) -> Image.Image | None:
    background = background or theme.SIDEBAR
    path = config.LOGO_PNG
    if not path.exists():
        return None
    try:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(source).convert("RGBA")
            image.thumbnail((size, size), Image.LANCZOS)
            canvas = Image.new("RGBA", (size, size), background)
            if image.mode == "RGBA":
                canvas.alpha_composite(image, ((size - image.width) // 2,
                                               (size - image.height) // 2))
            else:
                canvas.paste(image, ((size - image.width) // 2,
                                     (size - image.height) // 2))
            return canvas.convert("RGB")
    except Exception:
        return None


def logo_photo(size: int, background: str | None = None) -> ImageTk.PhotoImage | None:
    image = load_logo(size, background)
    return ImageTk.PhotoImage(image) if image is not None else None


def path_or_none(value: str | Path | None) -> Path | None:
    if not value:
        return None
    path = Path(value)
    return path if path.exists() else None
