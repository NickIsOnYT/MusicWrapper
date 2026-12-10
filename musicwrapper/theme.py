"""Neutral grey theme, light/dark palettes and native-looking ttk styling."""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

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
    "TOAST_BG": "#333333",
    "TOAST_FG": "#FFFFFF",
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
    "MUTED": "#A6A6A6",
    "FAINT": "#808080",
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
    "TOAST_BG": "#E8E8E8",
    "TOAST_FG": "#111111",
    "ICON": "#D4D4D4",
    "ICON_ACTIVE": "#FF9A57",
}

# Current palette values (kept as module globals for the rest of the app).
MODE = "light"
for _key, _value in LIGHT.items():
    globals()[_key] = _value

FAMILY = "Segoe UI"
DISPLAY = "Segoe UI"
MONO = "Consolas"


def init(root: tk.Misc) -> None:
    global FAMILY, DISPLAY, MONO
    families = set(tkfont.families(root))
    for name in ("Segoe UI", "Tahoma", "Arial", "DejaVu Sans"):
        if name in families:
            FAMILY = name
            break
    for name in ("Segoe UI Semibold", "Segoe UI", "Tahoma", "Arial", "DejaVu Sans"):
        if name in families:
            DISPLAY = name
            break
    for name in ("Consolas", "Cascadia Mono", "Courier New", "DejaVu Sans Mono"):
        if name in families:
            MONO = name
            break


def set_mode(mode: str) -> str:
    """Switch the active palette and update module-level colour names."""
    global MODE
    MODE = "dark" if str(mode).lower() == "dark" else "light"
    for key, value in (DARK if MODE == "dark" else LIGHT).items():
        globals()[key] = value
    return MODE


def font(size: int, weight: str = "normal", display: bool = False) -> tuple[str, int, str]:
    return (DISPLAY if display else FAMILY, size, weight)


def mono(size: int, weight: str = "normal") -> tuple[str, int, str]:
    return (MONO, size, weight)


def mix(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    a = tuple(int(c1.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    b = tuple(int(c2.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return "#" + "".join(f"{round(a[i] + (b[i] - a[i]) * t):02x}" for i in range(3))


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
    style = ttk.Style(root)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass

    base_font = font(9)
    style.configure(".", font=base_font)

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
        background=ACCENT,
        foreground=WHITE,
        bordercolor=ACCENT,
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        padding=(10, 5),
        relief="flat",
        borderwidth=1,
    )
    style.map(
        "Accent.TButton",
        background=[("pressed", ACCENT_HOVER), ("active", ACCENT_HOVER),
                    ("disabled", mix(ACCENT, PANEL, 0.62))],
        foreground=[("disabled", WHITE)],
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
        indicatorforeground=[("selected", WHITE)],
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
        indicatorforeground=[("selected", WHITE)],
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
        background=BUTTON_BG,
        foreground=TEXT_SOFT,
        bordercolor=BORDER,
        lightcolor=BUTTON_BG,
        darkcolor=BUTTON_BG,
        padding=(16, 9),
        borderwidth=0,
        relief="flat",
        shiftrelief=0,
        focusthickness=0,
    )
    style.map(
        "TNotebook.Tab",
        background=[("selected", PANEL), ("active", BUTTON_HOVER)],
        foreground=[("selected", TEXT), ("active", TEXT)],
        bordercolor=[("selected", PANEL)],
        lightcolor=[("selected", PANEL)],
        darkcolor=[("selected", PANEL)],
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
