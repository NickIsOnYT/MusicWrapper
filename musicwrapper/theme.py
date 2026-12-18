"""Neutral grey theme, light/dark palettes and native-looking ttk styling."""
from __future__ import annotations

import ctypes
import os
import sys
from pathlib import Path
import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

from . import config

# Palettes are applied to module globals by set_mode(), so every widget created
# after a mode switch picks up the new colours.
LIGHT = {
    "BG": "#F0F0F0",
    "BG_ALT": "#F7F7F7",
    "PANEL": "#FFFFFF",
    "PANEL_ALT": "#F7F7F7",
    "SIDEBAR": "#E7E7E7",
    "SURFACE": "#FFFFFF",
    "SURFACE_2": "#F7F7F7",
    "SURFACE_3": "#DCDCDC",
    "BORDER": "#C9C9C9",
    "BORDER_SOFT": "#E1E1E1",
    "TEXT": "#1F1F1F",
    "TEXT_SOFT": "#3A3A3A",
    "MUTED": "#666666",
    "FAINT": "#8C8C8C",
    "ACCENT": "#E56A17",
    "ACCENT_HOVER": "#C8580F",
    "ACCENT_SOFT": "#FCE4D2",
    "SELECT": "#DCEBFA",
    "ROW_ALT": "#F7F7F7",
    "WHITE": "#FFFFFF",
    "PINK": "#E56A17",
    "PINK_SOFT": "#F4A261",
    "RED": "#C42B1C",
    "GREEN": "#2E7D32",
    "BUTTON_BG": "#E1E1E1",
    "BUTTON_HOVER": "#DADADA",
    "BUTTON_PRESSED": "#D2D2D2",
    "BUTTON_DISABLED": "#EEEEEE",
    "HEADING_BG": "#E3E3E3",
    "HEADING_HOVER": "#D6D6D6",
    "SCROLL_BG": "#C6C6C6",
    "SCROLL_HOVER": "#AFAFAF",
    "SCROLL_PRESSED": "#9E9E9E",
    "SCROLL_ARROW": "#4D4D4D",
    "SCROLL_TROUGH": "#F7F7F7",
    "TROUGH": "#DCDCDC",
    "SCALE_TROUGH": "#C4C4C4",
    "SCALE_HANDLE": "#FFFFFF",
    "SCALE_HANDLE_ACTIVE": "#EDEDED",
    "SCALE_BORDER": "#8A8A8A",
    "SCALE_LIGHT": "#FFFFFF",
    "SCALE_DARK": "#B8B8B8",
    "BAR": "#F2B183",
    "TOAST_BG": "#E8E8E8",
    "TOAST_FG": "#111111",
    "TAB_BG": "#E3E3E3",
    "TAB_SELECTED": "#FFFFFF",
    "ICON": "#3A3A3A",
    "ICON_ACTIVE": "#C8580F",
}

DARK = {
    "BG": "#1B1B1B",
    "BG_ALT": "#202020",
    "PANEL": "#252525",
    "PANEL_ALT": "#2B2B2B",
    "SIDEBAR": "#181818",
    "SURFACE": "#252525",
    "SURFACE_2": "#2B2B2B",
    "SURFACE_3": "#333333",
    "BORDER": "#3D3D3D",
    "BORDER_SOFT": "#333333",
    "TEXT": "#F1F1F1",
    "TEXT_SOFT": "#D4D4D4",
    "MUTED": "#BDBDBD",
    "FAINT": "#A0A0A0",
    "ACCENT": "#F07B2A",
    "ACCENT_HOVER": "#FF9A57",
    "ACCENT_SOFT": "#3A2A1E",
    "SELECT": "#3B3B3B",
    "ROW_ALT": "#2A2A2A",
    "WHITE": "#FFFFFF",
    "PINK": "#F07B2A",
    "PINK_SOFT": "#C97A45",
    "RED": "#FF6B5E",
    "GREEN": "#7BC67E",
    "BUTTON_BG": "#2F2F2F",
    "BUTTON_HOVER": "#393939",
    "BUTTON_PRESSED": "#262626",
    "BUTTON_DISABLED": "#242424",
    "HEADING_BG": "#2B2B2B",
    "HEADING_HOVER": "#353535",
    "SCROLL_BG": "#3A3A3A",
    "SCROLL_HOVER": "#4A4A4A",
    "SCROLL_PRESSED": "#555555",
    "SCROLL_ARROW": "#C0C0C0",
    "SCROLL_TROUGH": "#202020",
    "TROUGH": "#333333",
    "SCALE_TROUGH": "#4F4F4F",
    "SCALE_HANDLE": "#D6D6D6",
    "SCALE_HANDLE_ACTIVE": "#F0F0F0",
    "SCALE_BORDER": "#EFEFEF",
    "SCALE_LIGHT": "#FFFFFF",
    "SCALE_DARK": "#8F8F8F",
    "BAR": "#8A5A38",
    "TOAST_BG": "#333333",
    "TOAST_FG": "#FFFFFF",
    "TAB_BG": "#232323",
    "TAB_SELECTED": "#343434",
    "ICON": "#D4D4D4",
    "ICON_ACTIVE": "#FF9A57",
}

# The accent colour is chosen by the user, so it is kept apart from the two
# static palettes above and re-applied whenever the light/dark mode changes.
DEFAULT_ACCENT = "#EBA9BA"
ACCENT_COLOR = DEFAULT_ACCENT
ACCENT_TEXT = "#1F1F1F"
# Filled accent buttons use a deeper shade than the highlight accent so white
# text stays readable; these are derived in _apply_accent_globals().
ACCENT_BUTTON = DEFAULT_ACCENT
ACCENT_BUTTON_HOVER = DEFAULT_ACCENT
ACCENT_BUTTON_PRESSED = DEFAULT_ACCENT
ACCENT_BUTTON_TEXT = "#FFFFFF"
# Default button colour; used when no saved override exists.
DEFAULT_BUTTON_COLOR = "#633340"
BUTTON_COLOR_OVERRIDE: str | None = DEFAULT_BUTTON_COLOR

# Appearance preferences controlled from Settings.
SQUARE_ARTWORK = False
SQUARE_BUTTONS = False

# Current palette values (kept as module globals for the rest of the app).
MODE = "light"
for _key, _value in LIGHT.items():
    globals()[_key] = _value

if sys.platform == "darwin":
    _DEFAULT_FAMILY, _DEFAULT_DISPLAY = "Helvetica Neue", "Helvetica Neue"
    _DEFAULT_MONO = "Menlo"
elif os.name == "nt":
    _DEFAULT_FAMILY = _DEFAULT_DISPLAY = "Segoe UI"
    _DEFAULT_MONO = "Consolas"
else:
    _DEFAULT_FAMILY = _DEFAULT_DISPLAY = "DejaVu Sans"
    _DEFAULT_MONO = "DejaVu Sans Mono"
FAMILY = _DEFAULT_FAMILY
DISPLAY = _DEFAULT_DISPLAY
MONO = _DEFAULT_MONO
ORIGINAL_FAMILY = _DEFAULT_FAMILY
ORIGINAL_DISPLAY = _DEFAULT_DISPLAY
FONT_CHOICE = "atkinson"
_BUNDLED_FONT_FAMILY = "Atkinson Hyperlegible Next"
_BUNDLED_FONT_DIR = Path(__file__).resolve().parent.parent / "Assets" / "Fonts"
_PRIVATE_FONTS_REGISTERED = False
_REGISTERED_FONT_PATHS: set[str] = set()
FONT_SCALE = 100
EXTRA_FONT_FAMILY = ""
CUSTOM_FONT_FAMILIES: tuple[str, ...] = ()
SYSTEM_FONT_FAMILIES: tuple[str, ...] = ()
EXTRA_FONT_OPTIONS: tuple[tuple[str, str, str], ...] = ()
_BUILTIN_FONTS = {
    "atkinson": _BUNDLED_FONT_FAMILY,
    "open_sans": "Open Sans",
    "source_sans": "Source Sans 3",
    "inter": "Inter Variable",
}
_BUNDLED_FAMILY_NAMES = set(_BUILTIN_FONTS.values())


def _register_font_file_windows(resolved: str) -> bool:
    try:
        gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
        add_font = gdi32.AddFontResourceExW
        add_font.argtypes = (ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_void_p)
        add_font.restype = ctypes.c_int
        return bool(add_font(resolved, 0x10, None))
    except (AttributeError, OSError):
        return False


def _register_font_file_macos(resolved: str) -> bool:
    """Register one TTF/OTF privately with CoreText for this process."""
    try:
        cf = ctypes.CDLL(
            "/System/Library/Frameworks/CoreFoundation.framework/CoreFoundation"
        )
        ct = ctypes.CDLL(
            "/System/Library/Frameworks/CoreText.framework/CoreText"
        )
        create_url = cf.CFURLCreateFromFileSystemRepresentation
        create_url.argtypes = [
            ctypes.c_void_p, ctypes.c_char_p, ctypes.c_long, ctypes.c_ubyte,
        ]
        create_url.restype = ctypes.c_void_p
        cf.CFRelease.argtypes = [ctypes.c_void_p]
        cf.CFRelease.restype = None
        register = ct.CTFontManagerRegisterFontsForURL
        register.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p),
        ]
        register.restype = ctypes.c_ubyte

        path_bytes = os.fsencode(resolved)
        url = create_url(None, path_bytes, len(path_bytes), 0)
        if not url:
            return False
        error = ctypes.c_void_p()
        try:
            # kCTFontManagerScopeProcess = 4 keeps the font private to the app.
            if not register(url, 4, ctypes.byref(error)):
                return False
        finally:
            if error.value:
                cf.CFRelease(error)
            cf.CFRelease(url)
        return True
    except Exception:
        return False


def _register_font_file(font_path: Path) -> bool:
    """Register one TTF/OTF privately, without system installation."""
    resolved = str(font_path.resolve())
    if resolved in _REGISTERED_FONT_PATHS:
        return True
    if os.name == "nt":
        registered = _register_font_file_windows(resolved)
    elif sys.platform == "darwin":
        registered = _register_font_file_macos(resolved)
    else:
        registered = False
    if registered:
        _REGISTERED_FONT_PATHS.add(resolved)
    return registered


def _private_fonts_supported() -> bool:
    return os.name == "nt" or sys.platform == "darwin"


def _register_bundled_fonts() -> bool:
    """Register bundled font files privately for the app process."""
    global _PRIVATE_FONTS_REGISTERED
    if _PRIVATE_FONTS_REGISTERED:
        return True
    if not _private_fonts_supported():
        return False
    files = [
        path for path in _BUNDLED_FONT_DIR.rglob("*")
        if path.is_file() and path.suffix.lower() in {".ttf", ".otf", ".ttc"}
    ]
    registered = [_register_font_file(path) for path in files]
    _PRIVATE_FONTS_REGISTERED = bool(files) and all(registered)
    return _PRIVATE_FONTS_REGISTERED


def _font_file_family(path: Path) -> str | None:
    try:
        from PIL import ImageFont

        return str(ImageFont.truetype(str(path), 12).getname()[0]).strip() or None
    except Exception:
        return None


def refresh_font_catalog(root: tk.Misc) -> tuple[tuple[str, str, str], ...]:
    """Register new custom fonts and list custom families before system fonts."""
    global CUSTOM_FONT_FAMILIES, SYSTEM_FONT_FAMILIES, EXTRA_FONT_OPTIONS
    config.CUSTOM_FONT_DIR.mkdir(parents=True, exist_ok=True)
    imported: set[str] = set()
    if _private_fonts_supported():
        for path in sorted(config.CUSTOM_FONT_DIR.iterdir(), key=lambda p: p.name.casefold()):
            if not path.is_file() or path.suffix.lower() not in {".ttf", ".otf", ".ttc"}:
                continue
            _register_font_file(path)
            family = _font_file_family(path)
            if family:
                imported.add(family)
    families = set(tkfont.families(root))
    imported &= families
    system = {
        name for name in families
        if (not name.startswith("Tk") and name not in _BUNDLED_FAMILY_NAMES
            and name not in imported)
    }
    CUSTOM_FONT_FAMILIES = tuple(sorted(imported, key=str.casefold))
    SYSTEM_FONT_FAMILIES = tuple(sorted(system, key=str.casefold))
    options = [
        (f"{name} (custom)", name, "custom")
        for name in CUSTOM_FONT_FAMILIES
    ]
    options.extend(
        (f"{name} (system)", name, "system")
        for name in SYSTEM_FONT_FAMILIES
    )
    EXTRA_FONT_OPTIONS = tuple(options)
    return EXTRA_FONT_OPTIONS


def init(
    root: tk.Misc,
    font_choice: str = "atkinson",
    extra_font_family: str = "",
    font_scale: int = 100,
) -> None:
    global FAMILY, DISPLAY, MONO, ORIGINAL_FAMILY, ORIGINAL_DISPLAY, FONT_SCALE
    _register_bundled_fonts()
    for path in config.CUSTOM_FONT_DIR.glob("*"):
        if path.is_file() and path.suffix.lower() in {".ttf", ".otf", ".ttc"}:
            _register_font_file(path)
    families = set(tkfont.families(root))
    if sys.platform == "darwin":
        family_candidates = (
            "SF Pro Text", "SF Pro", ".AppleSystemUIFont",
            "Helvetica Neue", "Helvetica", "Arial", "DejaVu Sans",
        )
        display_candidates = (
            "SF Pro Display", "SF Pro Text", "SF Pro",
            ".AppleSystemUIFont", "Helvetica Neue", ORIGINAL_FAMILY,
            "Helvetica", "Arial", "DejaVu Sans",
        )
        mono_candidates = (
            "SF Mono", "Menlo", "Monaco", "Courier New", "DejaVu Sans Mono",
        )
    else:
        family_candidates = ("Segoe UI", "Tahoma", "Arial", "DejaVu Sans")
        display_candidates = (
            "Segoe UI Semibold", ORIGINAL_FAMILY, "Tahoma", "Arial",
            "DejaVu Sans",
        )
        mono_candidates = (
            "Consolas", "Cascadia Mono", "Courier New", "DejaVu Sans Mono",
        )
    for name in family_candidates:
        if name in families:
            ORIGINAL_FAMILY = name
            break
    for name in display_candidates:
        if name in families:
            ORIGINAL_DISPLAY = name
            break
    for name in mono_candidates:
        if name in families:
            MONO = name
            break
    refresh_font_catalog(root)
    set_font_scale(font_scale)
    if font_choice in {"custom", "system"} and extra_font_family:
        set_extra_font(extra_font_family, font_choice)
    else:
        set_font_choice(font_choice)


def set_font_choice(choice: str) -> str:
    """Select a bundled family or the system font detected at startup."""
    global FONT_CHOICE, FAMILY, DISPLAY, EXTRA_FONT_FAMILY
    key = str(choice).strip().lower()
    if key == "original":
        FONT_CHOICE = "original"
        FAMILY, DISPLAY = ORIGINAL_FAMILY, ORIGINAL_DISPLAY
    else:
        if key == "atkinson hyperlegible next":
            key = "atkinson"
        elif key == "open sans":
            key = "open_sans"
        elif key == "source sans 3":
            key = "source_sans"
        elif key == "inter variable" or key == "inter":
            key = "inter"
        if key not in _BUILTIN_FONTS:
            key = "atkinson"
        FONT_CHOICE = key
        FAMILY = DISPLAY = _BUILTIN_FONTS[key]
    EXTRA_FONT_FAMILY = ""
    return FONT_CHOICE


def set_extra_font(family: str, source: str) -> str:
    """Use an imported or installed font family across the entire UI."""
    global FONT_CHOICE, FAMILY, DISPLAY, EXTRA_FONT_FAMILY
    source = "custom" if source == "custom" else "system"
    family = str(family).strip()
    available = CUSTOM_FONT_FAMILIES if source == "custom" else SYSTEM_FONT_FAMILIES
    if family not in available:
        return set_font_choice("original")
    FONT_CHOICE = source
    EXTRA_FONT_FAMILY = family
    FAMILY = DISPLAY = family
    return FONT_CHOICE


def font_choice_label(choice: str | None = None) -> str:
    selected = FONT_CHOICE if choice is None else choice
    if selected == "custom" or selected == "system":
        return ""
    if str(selected).lower() == "original":
        return f"{ORIGINAL_FAMILY} (original)"
    key = str(selected).lower()
    return _BUILTIN_FONTS.get(key, str(selected))


def font_choices() -> tuple[str, ...]:
    return (*_BUILTIN_FONTS.values(), font_choice_label("original"))


def font_choice_for_label(label: str) -> str | None:
    if label == font_choice_label("original"):
        return "original"
    for key, family in _BUILTIN_FONTS.items():
        if label == family:
            return key
    return None


def extra_font_for_label(label: str) -> tuple[str, str] | None:
    for option_label, family, source in EXTRA_FONT_OPTIONS:
        if option_label == label:
            return family, source
    return None


def extra_font_label() -> str:
    if FONT_CHOICE not in {"custom", "system"} or not EXTRA_FONT_FAMILY:
        return ""
    suffix = "custom" if FONT_CHOICE == "custom" else "system"
    return f"{EXTRA_FONT_FAMILY} ({suffix})"


def _sized(size: int) -> int:
    # Atkinson's clearer, open letterforms have a slightly shorter visual
    # height; a one point bump keeps compact controls from looking shrunken.
    base = size + 1 if FONT_CHOICE == "atkinson" and size <= 11 else size
    return max(1, round(base * FONT_SCALE / 100))


def set_font_scale(value: int | float) -> int:
    global FONT_SCALE
    try:
        parsed = int(round(float(value)))
    except (TypeError, ValueError):
        parsed = 100
    FONT_SCALE = max(70, min(160, parsed))
    return FONT_SCALE


def set_mode(mode: str) -> str:
    """Switch the active palette and update module-level colour names."""
    global MODE
    MODE = "dark" if str(mode).lower() == "dark" else "light"
    for key, value in (DARK if MODE == "dark" else LIGHT).items():
        globals()[key] = value
    _apply_accent_globals()
    return MODE


def font(size: int, weight: str = "normal", display: bool = False) -> tuple[str, int, str]:
    return (DISPLAY if display else FAMILY, _sized(size), weight)


def mono(size: int, weight: str = "normal") -> tuple[str, int, str]:
    # Keep the chosen family consistent across the complete interface. The
    # original option retains its familiar monospaced face for larger values.
    family = MONO if FONT_CHOICE == "original" and size > 9 else FAMILY
    return (family, _sized(size), weight)


def mix(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    a = tuple(int(c1.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    b = tuple(int(c2.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return "#" + "".join(f"{round(a[i] + (b[i] - a[i]) * t):02x}" for i in range(3))


def normalise_hex(value: str | None) -> str | None:
    """Return a canonical ``#rrggbb`` colour, or None if it is invalid."""
    text = str(value or "").strip()
    if not text:
        return None
    if not text.startswith("#"):
        text = "#" + text
    if len(text) != 7:
        return None
    try:
        int(text[1:], 16)
    except ValueError:
        return None
    return text.lower()


def _luminance(color: str) -> float:
    channels = []
    for index in (1, 3, 5):
        value = int(color[index:index + 2], 16) / 255.0
        channels.append(
            value / 12.92 if value <= 0.04045
            else ((value + 0.055) / 1.055) ** 2.4
        )
    return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2]


def contrast_text(color: str | None) -> str:
    """Pick dark or white text for a filled accent surface."""
    normalised = normalise_hex(color)
    if normalised is None:
        return "#1F1F1F"
    return "#1F1F1F" if _luminance(normalised) > 0.42 else "#FFFFFF"


def _darken_for_button(accent: str, target: float = 0.17) -> str:
    """Darken light accents until filled buttons read well with white text."""
    if _luminance(accent) <= target:
        return accent
    low, high = 0.0, 0.8
    for _ in range(14):
        middle = (low + high) / 2
        if _luminance(mix(accent, "#000000", middle)) > target:
            low = middle
        else:
            high = middle
    return mix(accent, "#000000", high)


def _apply_accent_globals() -> None:
    global ACCENT, ACCENT_HOVER, ACCENT_SOFT, ACCENT_TEXT, PINK, PINK_SOFT
    global BAR, ICON_ACTIVE
    global ACCENT_BUTTON, ACCENT_BUTTON_HOVER, ACCENT_BUTTON_PRESSED
    global ACCENT_BUTTON_TEXT
    accent = ACCENT_COLOR
    ACCENT = accent
    if MODE == "dark":
        ACCENT_HOVER = mix(accent, "#FFFFFF", 0.22)
        ACCENT_SOFT = mix(accent, PANEL, 0.78)
        BAR = mix(accent, PANEL, 0.52)
    else:
        ACCENT_HOVER = mix(accent, "#000000", 0.24)
        ACCENT_SOFT = mix(accent, PANEL, 0.76)
        BAR = mix(accent, PANEL, 0.48)
    ACCENT_BUTTON = BUTTON_COLOR_OVERRIDE or _darken_for_button(accent)
    if MODE == "dark":
        ACCENT_BUTTON_HOVER = mix(ACCENT_BUTTON, "#FFFFFF", 0.14)
        ACCENT_BUTTON_PRESSED = mix(ACCENT_BUTTON, "#000000", 0.14)
    else:
        ACCENT_BUTTON_HOVER = mix(ACCENT_BUTTON, "#000000", 0.14)
        ACCENT_BUTTON_PRESSED = mix(ACCENT_BUTTON, "#000000", 0.24)
    ACCENT_BUTTON_TEXT = contrast_text(ACCENT_BUTTON)
    PINK = ACCENT
    PINK_SOFT = ACCENT_HOVER
    ICON_ACTIVE = ACCENT_HOVER
    ACCENT_TEXT = contrast_text(accent)


def set_accent(color: str | None) -> str:
    """Choose the accent colour and derive matching hover/soft variants."""
    global ACCENT_COLOR
    normalised = normalise_hex(color)
    if normalised is None:
        normalised = DEFAULT_ACCENT
    ACCENT_COLOR = normalised
    _apply_accent_globals()
    return ACCENT_COLOR


def set_button_color(color: str | None) -> str:
    """Choose an explicit fill for accent buttons, or auto-derive from accent."""
    global BUTTON_COLOR_OVERRIDE
    BUTTON_COLOR_OVERRIDE = normalise_hex(color) if color else None
    _apply_accent_globals()
    return BUTTON_COLOR_OVERRIDE or ""


def set_square_artwork(enabled: bool) -> bool:
    global SQUARE_ARTWORK
    SQUARE_ARTWORK = bool(enabled)
    return SQUARE_ARTWORK


def set_square_buttons(enabled: bool) -> bool:
    global SQUARE_BUTTONS
    SQUARE_BUTTONS = bool(enabled)
    return SQUARE_BUTTONS


_apply_accent_globals()


def _label(style: ttk.Style, name: str, background: str, foreground: str,
           **options) -> None:
    """Configure a label style with no border or focus outline."""
    style.configure(
        name,
        background=background,
        foreground=foreground,
        bordercolor=background,
        lightcolor=background,
        darkcolor=background,
        borderwidth=0,
        relief="flat",
        **options,
    )


def apply_ttk(root: tk.Misc) -> None:
    from .ui_controls import install_entry_arrow_navigation
    install_entry_arrow_navigation(root)
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    base_font = font(9)
    style.configure(".", font=base_font)

    # The themed paned-window sash otherwise falls back to the platform's
    # bright default, which is especially stark against the dark sidebar.
    sash_color = "#4A4A4A" if MODE == "dark" else BORDER
    style.configure(
        "TPanedwindow", background=sash_color,
        sashthickness=5, sashrelief="flat",
    )

    style.configure("TFrame", background=BG)
    style.configure("Panel.TFrame", background=PANEL)
    style.configure("Sidebar.TFrame", background=SIDEBAR)

    # Cards used for content have no border of their own; only the outer card
    # gets a single outline. This prevents nested frames from drawing boxes
    # around rows and labels.
    style.configure("Card.TFrame", background=PANEL, relief="flat", borderwidth=0)
    style.configure(
        "Outlined.TFrame",
        background=PANEL,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        relief="solid",
        borderwidth=1,
    )

    _label(style, "TLabel", BG, TEXT)
    _label(style, "Panel.TLabel", PANEL, TEXT)
    _label(style, "Muted.TLabel", BG, MUTED)
    _label(style, "PanelMuted.TLabel", PANEL, MUTED)
    _label(style, "Heading.TLabel", BG, TEXT,
           font=font(16, "bold", display=True))
    _label(style, "PanelHeading.TLabel", PANEL, TEXT,
           font=font(11, "bold", display=True))
    _label(style, "Caption.TLabel", PANEL, MUTED, font=font(8))
    _label(style, "Card.TLabel", PANEL, TEXT)
    _label(style, "CardMuted.TLabel", PANEL, MUTED)
    _label(style, "CardCaption.TLabel", PANEL, FAINT, font=font(8, "bold"))
    _label(style, "CardTitle.TLabel", PANEL, TEXT,
           font=font(12, "bold", display=True))
    _label(style, "CardValue.TLabel", PANEL, TEXT,
           font=font(22, "bold", display=True))

    style.configure(
        "TButton",
        background=BUTTON_BG,
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=BUTTON_BG,
        darkcolor=BUTTON_BG,
        padding=(10, 5),
        relief="flat",
        borderwidth=1,
    )
    style.map(
        "TButton",
        background=[("pressed", BUTTON_PRESSED), ("active", BUTTON_HOVER),
                    ("disabled", BUTTON_DISABLED)],
        foreground=[("disabled", FAINT)],
        bordercolor=[("disabled", BUTTON_DISABLED)],
    )
    style.configure(
        "Accent.TButton",
        background=ACCENT_BUTTON,
        foreground=ACCENT_BUTTON_TEXT,
        bordercolor=ACCENT_BUTTON,
        lightcolor=ACCENT_BUTTON,
        darkcolor=ACCENT_BUTTON,
        padding=(10, 5),
        relief="flat",
        borderwidth=1,
    )
    style.map(
        "Accent.TButton",
        background=[("pressed", ACCENT_BUTTON_PRESSED),
                    ("active", ACCENT_BUTTON_HOVER),
                    ("disabled", mix(ACCENT_BUTTON, PANEL, 0.62))],
        foreground=[("disabled", ACCENT_BUTTON_TEXT)],
    )
    style.configure(
        "Player.TButton",
        background=PANEL,
        foreground=TEXT_SOFT,
        bordercolor=PANEL,
        lightcolor=PANEL,
        darkcolor=PANEL,
        padding=(7, 4),
        relief="flat",
        borderwidth=0,
    )
    style.map(
        "Player.TButton",
        background=[("pressed", BUTTON_PRESSED), ("active", BUTTON_HOVER),
                    ("disabled", PANEL)],
        foreground=[("disabled", FAINT)],
    )
    style.configure(
        "Icon.TButton",
        background=PANEL,
        foreground=TEXT_SOFT,
        bordercolor=PANEL,
        lightcolor=PANEL,
        darkcolor=PANEL,
        padding=(5, 4),
        relief="flat",
        borderwidth=0,
    )
    style.map(
        "Icon.TButton",
        background=[("pressed", BUTTON_PRESSED), ("active", BUTTON_HOVER),
                    ("disabled", PANEL)],
    )
    style.configure(
        "IconActive.TButton",
        background=ACCENT_SOFT,
        foreground=ACCENT_HOVER,
        bordercolor=ACCENT_SOFT,
        lightcolor=ACCENT_SOFT,
        darkcolor=ACCENT_SOFT,
        padding=(5, 4),
        relief="flat",
        borderwidth=0,
    )
    style.map(
        "IconActive.TButton",
        background=[("pressed", ACCENT_SOFT), ("active", ACCENT_SOFT),
                    ("disabled", PANEL)],
    )
    style.configure(
        "Player.TCheckbutton",
        background=PANEL,
        foreground=TEXT_SOFT,
        indicatorbackground=PANEL,
        indicatorforeground=ACCENT,
        upperbordercolor=BORDER,
        lowerbordercolor=BORDER,
        padding=(4, 3),
    )
    style.map(
        "Player.TCheckbutton",
        background=[("active", BUTTON_HOVER)],
        foreground=[("active", TEXT)],
        indicatorbackground=[("selected", ACCENT)],
        indicatorforeground=[("selected", ACCENT_TEXT)],
    )
    style.configure(
        "Settings.TCheckbutton",
        background=PANEL,
        foreground=TEXT,
        indicatorbackground=SURFACE_3,
        indicatorforeground=ACCENT,
        upperbordercolor=BORDER,
        lowerbordercolor=BORDER,
        padding=(0, 6),
        font=font(10),
    )
    style.map(
        "Settings.TCheckbutton",
        background=[("active", PANEL)],
        foreground=[("active", TEXT)],
        indicatorbackground=[("selected", ACCENT)],
        indicatorforeground=[("selected", ACCENT_TEXT)],
    )
    style.configure(
        "Tool.TButton",
        background=SIDEBAR,
        foreground=TEXT_SOFT,
        bordercolor=SIDEBAR,
        lightcolor=SIDEBAR,
        darkcolor=SIDEBAR,
        padding=(7, 4),
        relief="flat",
        borderwidth=1,
    )
    style.map(
        "Tool.TButton",
        background=[("active", BUTTON_HOVER), ("pressed", BUTTON_PRESSED)],
    )

    style.configure(
        "TNotebook",
        background=BG,
        bordercolor=BG,
        lightcolor=BG,
        darkcolor=BG,
        borderwidth=0,
        padding=(0, 0, 0, 0),
        tabmargins=(0, 6, 0, 2),
    )
    style.configure(
        "TNotebook.Tab",
        background=TAB_BG,
        foreground=TEXT_SOFT,
        bordercolor=BORDER,
        lightcolor=TAB_BG,
        darkcolor=TAB_BG,
        padding=(16, 9),
        borderwidth=0,
        relief="flat",
        shiftrelief=0,
        focusthickness=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", TAB_SELECTED), ("active", BUTTON_HOVER)],
        foreground=[("selected", TEXT), ("active", TEXT)],
        bordercolor=[("selected", TAB_SELECTED)],
        lightcolor=[("selected", TAB_SELECTED)],
        darkcolor=[("selected", TAB_SELECTED)],
        # clam changes the selected tab's padding by default, which makes the
        # tab shrink and appear to sink when clicked. Keep one geometry.
        padding=[("selected", "16 9"), ("!selected", "16 9")],
    )

    style.configure(
        "Treeview",
        background=PANEL,
        fieldbackground=PANEL,
        foreground=TEXT,
        bordercolor=PANEL,
        lightcolor=PANEL,
        darkcolor=PANEL,
        borderwidth=0,
        relief="flat",
        rowheight=26,
        font=font(9),
    )
    style.map(
        "Treeview",
        background=[("selected", SELECT)],
        foreground=[("selected", TEXT)],
    )
    # The library uses its own style so its selected-row colours can be
    # remapped when the playing track is selected, without affecting the queue.
    style.configure(
        "Library.Treeview",
        background=PANEL,
        fieldbackground=PANEL,
        foreground=TEXT,
        bordercolor=PANEL,
        lightcolor=PANEL,
        darkcolor=PANEL,
        borderwidth=0,
        relief="flat",
        rowheight=26,
        font=font(9),
    )
    style.map(
        "Library.Treeview",
        background=[("selected", SELECT)],
        foreground=[("selected", TEXT)],
    )
    style.configure(
        "Sidebar.Treeview",
        background=SIDEBAR,
        fieldbackground=SIDEBAR,
        foreground=TEXT,
        bordercolor=SIDEBAR,
        lightcolor=SIDEBAR,
        darkcolor=SIDEBAR,
        borderwidth=0,
        relief="flat",
        rowheight=42,
        indent=12,
        font=font(9),
    )
    style.map(
        "Sidebar.Treeview",
        background=[("selected", SELECT)],
        foreground=[("selected", TEXT)],
    )
    style.configure(
        "LibraryLarge.Treeview",
        background=PANEL,
        fieldbackground=PANEL,
        foreground=TEXT,
        bordercolor=PANEL,
        lightcolor=PANEL,
        darkcolor=PANEL,
        borderwidth=0,
        relief="flat",
        rowheight=58,
        font=font(9),
    )
    style.configure("LibraryLarge.Treeview.Item", padding=(4, 0, 0, 0))
    style.layout(
        "LibraryLarge.Treeview.Item",
        [
            (
                "Treeitem.padding",
                {
                    "sticky": "nswe",
                    "children": [
                        ("Treeitem.image", {"side": "left", "sticky": ""}),
                        ("Treeitem.text", {"sticky": "nswe"}),
                    ],
                },
            )
        ],
    )
    style.map(
        "LibraryLarge.Treeview",
        background=[("selected", SELECT)],
        foreground=[("selected", TEXT)],
    )
    style.configure(
        "Treeview.Heading",
        background=HEADING_BG,
        foreground=TEXT,
        bordercolor=HEADING_BG,
        lightcolor=HEADING_BG,
        darkcolor=HEADING_BG,
        relief="flat",
        borderwidth=0,
        padding=(6, 5),
        font=font(9, "bold"),
    )
    style.map(
        "Treeview.Heading",
        background=[("active", HEADING_HOVER)],
        foreground=[("active", TEXT)],
    )

    style.configure(
        "Vertical.TScrollbar",
        background=SCROLL_BG,
        troughcolor=SCROLL_TROUGH,
        bordercolor=SCROLL_TROUGH,
        lightcolor=SCROLL_BG,
        darkcolor=SCROLL_BG,
        arrowcolor=SCROLL_ARROW,
        relief="flat",
        borderwidth=0,
        arrowsize=12,
        width=12,
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", SCROLL_HOVER), ("pressed", SCROLL_PRESSED)],
    )

    style.configure(
        "TEntry",
        fieldbackground=PANEL,
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor=BORDER,
        darkcolor=BORDER,
        insertcolor=TEXT,
        padding=(4, 3),
        relief="flat",
    )
    style.map(
        "TEntry",
        bordercolor=[("focus", ACCENT)],
        lightcolor=[("focus", ACCENT)],
        darkcolor=[("focus", ACCENT)],
    )

    style.configure(
        "TCombobox",
        fieldbackground=PANEL,
        background=BUTTON_BG,
        foreground=TEXT,
        arrowcolor=TEXT_SOFT,
        bordercolor=BORDER,
        lightcolor=BUTTON_BG,
        darkcolor=BUTTON_BG,
        padding=(4, 3),
        relief="flat",
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", PANEL)],
        foreground=[("readonly", TEXT)],
        selectbackground=[("readonly", PANEL)],
        selectforeground=[("readonly", TEXT)],
        bordercolor=[("focus", ACCENT)],
    )
    root.option_add("*TCombobox*Listbox.background", PANEL)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECT)
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT)
    root.option_add("*TCombobox*Listbox.borderWidth", 0)

    style.configure(
        "Sidebar.TCombobox",
        fieldbackground=SIDEBAR,
        background=BUTTON_BG,
        foreground=TEXT,
        arrowcolor=TEXT_SOFT,
        bordercolor=BORDER,
        lightcolor=BUTTON_BG,
        darkcolor=BUTTON_BG,
        padding=(4, 3),
        relief="flat",
    )
    style.map(
        "Sidebar.TCombobox",
        fieldbackground=[("readonly", SIDEBAR)],
        foreground=[("readonly", TEXT)],
        selectbackground=[("readonly", SIDEBAR)],
        selectforeground=[("readonly", TEXT)],
        bordercolor=[("focus", ACCENT)],
    )

    style.configure(
        "TLabelframe",
        background=PANEL,
        bordercolor=BORDER,
        lightcolor=PANEL,
        darkcolor=PANEL,
        relief="solid",
        borderwidth=1,
    )
    style.configure(
        "TLabelframe.Label",
        background=PANEL,
        foreground=TEXT,
        font=font(9, "bold"),
    )

    style.configure(
        "Horizontal.TProgressbar",
        troughcolor=TROUGH,
        background=ACCENT,
        bordercolor=TROUGH,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        borderwidth=0,
        thickness=6,
    )

    style.configure(
        "Horizontal.TScale",
        background=SCALE_HANDLE,
        troughcolor=SCALE_TROUGH,
        bordercolor=SCALE_BORDER,
        lightcolor=SCALE_LIGHT,
        darkcolor=SCALE_DARK,
        borderwidth=1,
        sliderlength=18,
        gripsize=8,
    )
    style.map(
        "Horizontal.TScale",
        background=[("active", SCALE_HANDLE_ACTIVE), ("pressed", ACCENT)],
        bordercolor=[("active", ACCENT)],
        lightcolor=[("pressed", ACCENT)],
        darkcolor=[("pressed", ACCENT)],
    )
