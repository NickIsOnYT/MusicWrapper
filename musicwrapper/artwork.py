"""Load cover art and the user-supplied application logo."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image, ImageOps, ImageTk

from . import config, theme

_ART_CACHE: dict[tuple[str, int], Image.Image | None] = {}


def load_art(art_key: str | None, size: int) -> Image.Image | None:
    """Return square cover art from the metadata cache, or None."""
    if not art_key:
        return None
    key = (str(art_key), int(size))
    if key in _ART_CACHE:
        cached = _ART_CACHE[key]
        return cached.copy() if cached is not None else None
    path = config.ART_CACHE_DIR / f"{art_key}.img"
    image: Image.Image | None = None
    if path.exists():
        try:
            with Image.open(path) as source:
                source = ImageOps.exif_transpose(source)
                image = ImageOps.fit(source.convert("RGB"), (size, size), Image.LANCZOS)
        except Exception:
            image = None
    _ART_CACHE[key] = image
    return image.copy() if image is not None else None


def placeholder(size: int, bg: str | None = None) -> Image.Image:
    """A plain flat square used when a file has no embedded artwork."""
    return Image.new("RGB", (max(1, size), max(1, size)), bg or theme.SURFACE_3)


def _widget_bg(parent: Any) -> str | None:
    if parent is None:
        return None
    try:
        return str(parent.cget("bg"))
    except Exception:
        try:
            return str(parent.cget("background"))
        except Exception:
            return None


def cover_photo(art_key: str | None, size: int, parent: Any) -> ImageTk.PhotoImage:
    image = load_art(art_key, size)
    if image is None:
        image = placeholder(size, _widget_bg(parent))
    return ImageTk.PhotoImage(image)


def load_logo(size: int, background: str = theme.SIDEBAR) -> Image.Image | None:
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


def logo_photo(size: int, background: str = theme.SIDEBAR) -> ImageTk.PhotoImage | None:
    image = load_logo(size, background)
    return ImageTk.PhotoImage(image) if image is not None else None


def path_or_none(value: str | Path | None) -> Path | None:
    if not value:
        return None
    path = Path(value)
    return path if path.exists() else None
