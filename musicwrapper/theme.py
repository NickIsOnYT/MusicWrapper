"""Neutral grey theme and native-looking ttk styling."""
from __future__ import annotations

import tkinter as tk
from tkinter import font as tkfont
from tkinter import ttk

# Palette: plain Windows-style grey, white content panels, orange accent.
BG = "#F0F0F0"
BG_ALT = "#F7F7F7"
PANEL = "#FFFFFF"
PANEL_ALT = "#F7F7F7"
SIDEBAR = "#E7E7E7"
SURFACE = PANEL
SURFACE_2 = PANEL_ALT
SURFACE_3 = "#DCDCDC"
BORDER = "#C9C9C9"
BORDER_SOFT = "#E1E1E1"
TEXT = "#1F1F1F"
TEXT_SOFT = "#3A3A3A"
MUTED = "#666666"
FAINT = "#8C8C8C"
ACCENT = "#E56A17"
ACCENT_HOVER = "#C8580F"
ACCENT_SOFT = "#FCE4D2"
SELECT = "#DCEBFA"
ROW_ALT = "#F7F7F7"
WHITE = "#FFFFFF"
PINK = ACCENT
PINK_SOFT = "#F4A261"
RED = "#C42B1C"
GREEN = "#2E7D32"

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


def font(size: int, weight: str = "normal", display: bool = False) -> tuple[str, int, str]:
    return (DISPLAY if display else FAMILY, size, weight)


def mono(size: int, weight: str = "normal") -> tuple[str, int, str]:
    return (MONO, size, weight)


def mix(c1: str, c2: str, t: float) -> str:
    t = max(0.0, min(1.0, t))
    a = tuple(int(c1.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    b = tuple(int(c2.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4))
    return "#" + "".join(f"{round(a[i] + (b[i] - a[i]) * t):02x}" for i in range(3))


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

    style.configure("TLabel", background=BG, foreground=TEXT)
    style.configure("Panel.TLabel", background=PANEL, foreground=TEXT)
    style.configure("Muted.TLabel", background=BG, foreground=MUTED)
    style.configure("PanelMuted.TLabel", background=PANEL, foreground=MUTED)
    style.configure("Heading.TLabel", background=BG, foreground=TEXT,
                    font=font(16, "bold", display=True))
    style.configure("PanelHeading.TLabel", background=PANEL, foreground=TEXT,
                    font=font(11, "bold", display=True))
    style.configure("Caption.TLabel", background=PANEL, foreground=MUTED, font=font(8))
    style.configure("Card.TFrame", background=PANEL, relief="solid", borderwidth=1)
    style.configure("Card.TLabel", background=PANEL, foreground=TEXT)
    style.configure("CardMuted.TLabel", background=PANEL, foreground=MUTED)
    style.configure("CardCaption.TLabel", background=PANEL, foreground=FAINT,
                    font=font(8, "bold"))
    style.configure("CardTitle.TLabel", background=PANEL, foreground=TEXT,
                    font=font(12, "bold", display=True))
    style.configure("CardValue.TLabel", background=PANEL, foreground=TEXT,
                    font=font(22, "bold", display=True))

    style.configure(
        "TButton",
        background="#E1E1E1",
        foreground=TEXT,
        bordercolor=BORDER,
        lightcolor="#E1E1E1",
        darkcolor="#E1E1E1",
        padding=(10, 5),
        relief="flat",
        borderwidth=1,
    )
    style.map(
        "TButton",
        background=[("pressed", "#D2D2D2"), ("active", "#DADADA"), ("disabled", "#EEEEEE")],
        foreground=[("disabled", FAINT)],
        bordercolor=[("focus", ACCENT)],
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
        background=[("pressed", ACCENT_HOVER), ("active", ACCENT_HOVER), ("disabled", "#E9C9B4")],
        foreground=[("disabled", "#FFFFFF")],
    )
    style.configure(
        "Player.TButton",
        background=PANEL,
        foreground=TEXT_SOFT,
        bordercolor=PANEL,
        lightcolor=PANEL,
        darkcolor=PANEL,
        padding=(8, 3),
        relief="flat",
        borderwidth=1,
    )
    style.map(
        "Player.TButton",
        background=[("pressed", "#DADADA"), ("active", "#E8E8E8")],
        bordercolor=[("focus", ACCENT)],
    )
    style.configure(
        "Player.TCheckbutton",
        background=PANEL,
        foreground=TEXT_SOFT,
        indicatorcolor=WHITE,
        padding=(4, 3),
    )
    style.map(
        "Player.TCheckbutton",
        background=[("active", "#E8E8E8")],
        foreground=[("active", TEXT)],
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
        background=[("active", "#DADADA"), ("pressed", "#D2D2D2")],
        bordercolor=[("focus", ACCENT)],
    )

    style.configure(
        "Treeview",
        background=PANEL,
        fieldbackground=PANEL,
        foreground=TEXT,
        bordercolor=BORDER,
        borderwidth=1,
        relief="solid",
        rowheight=26,
        font=font(9),
    )
    style.map(
        "Treeview",
        background=[("selected", SELECT)],
        foreground=[("selected", TEXT)],
    )
    style.configure(
        "Treeview.Heading",
        background="#E3E3E3",
        foreground=TEXT,
        bordercolor=BORDER,
        relief="flat",
        borderwidth=1,
        padding=(6, 4),
        font=font(9, "bold"),
    )
    style.map(
        "Treeview.Heading",
        background=[("active", "#D6D6D6")],
        foreground=[("active", TEXT)],
    )

    style.configure(
        "Vertical.TScrollbar",
        background="#C6C6C6",
        troughcolor=BG_ALT,
        bordercolor=BG_ALT,
        arrowcolor="#4D4D4D",
        relief="flat",
        borderwidth=0,
        arrowsize=12,
        width=12,
    )
    style.map(
        "Vertical.TScrollbar",
        background=[("active", "#AFAFAF"), ("pressed", "#9E9E9E")],
    )

    style.configure(
        "TEntry",
        fieldbackground=WHITE,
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
        fieldbackground=WHITE,
        background="#E1E1E1",
        foreground=TEXT,
        arrowcolor=TEXT,
        bordercolor=BORDER,
        lightcolor="#E1E1E1",
        darkcolor="#E1E1E1",
        padding=(4, 3),
        relief="flat",
    )
    style.map(
        "TCombobox",
        fieldbackground=[("readonly", WHITE)],
        foreground=[("readonly", TEXT)],
        selectbackground=[("readonly", WHITE)],
        selectforeground=[("readonly", TEXT)],
        bordercolor=[("focus", ACCENT)],
    )
    root.option_add("*TCombobox*Listbox.background", WHITE)
    root.option_add("*TCombobox*Listbox.foreground", TEXT)
    root.option_add("*TCombobox*Listbox.selectBackground", SELECT)
    root.option_add("*TCombobox*Listbox.selectForeground", TEXT)
    root.option_add("*TCombobox*Listbox.borderWidth", 1)

    style.configure(
        "TLabelframe",
        background=PANEL,
        bordercolor=BORDER,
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
        troughcolor="#DCDCDC",
        background=ACCENT,
        bordercolor="#DCDCDC",
        lightcolor=ACCENT,
        darkcolor=ACCENT,
        thickness=6,
    )

    style.configure(
        "Horizontal.TScale",
        background=PANEL,
        troughcolor="#D0D0D0",
        bordercolor=BORDER,
        lightcolor="#E1E1E1",
        darkcolor="#E1E1E1",
    )
