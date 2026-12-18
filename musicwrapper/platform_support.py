"""Small cross-platform helpers and capability flags.

Windows remains the primary tested platform; the macOS branches are kept in
one place so every module agrees on names, modifiers and labels.
"""
from __future__ import annotations

import sys
import tkinter as tk
from typing import Callable

IS_MAC = sys.platform == "darwin"
IS_WINDOWS = sys.platform == "win32"

# Text shown in menus and prompts.
SHORTCUT_LABEL = "Cmd" if IS_MAC else "Ctrl"
REVEAL_LABEL = "Show in Finder" if IS_MAC else "Show in File Explorer"

# Mouse-event state bit used for additive selection.  Tk on macOS reports the
# Command key as one of the Mod masks rather than ControlMask, so accept the
# Mod1/Mod2 bits there as well.
if IS_MAC:
    TOGGLE_MASK = 0x0004 | 0x0008 | 0x0010
else:
    TOGGLE_MASK = 0x0004
SHIFT_MASK = 0x0001


def bind_context_menu(widget: tk.Misc, callback: Callable) -> None:
    """Bind right-click for context menus.

    Tk on macOS can report the secondary mouse button as Button-2, while
    Windows and most Tk builds use Button-3.  Binding both on macOS makes
    right-click and Control-click open the same menu.
    """
    widget.bind("<Button-3>", callback)
    if IS_MAC:
        widget.bind("<Button-2>", callback)


def bind_shortcut(widget: tk.Misc, key: str, callback: Callable) -> None:
    """Bind a keyboard shortcut using Cmd on macOS and Ctrl elsewhere."""
    modifier = "Command" if IS_MAC else "Control"
    widget.bind(f"<{modifier}-{key}>", callback)


def shortcut_label(text: str) -> str:
    """Translate menu accelerator text such as ``Ctrl+Shift+L`` for macOS."""
    if IS_MAC:
        return text.replace("Ctrl+", "Cmd+")
    return text


def is_maximized(window: tk.Misc) -> bool:
    """Return whether a top-level window is currently zoomed/maximized."""
    try:
        if str(window.state()) == "zoomed":
            return True
    except tk.TclError:
        return False
    if IS_MAC:
        try:
            return bool(int(window.attributes("-zoomed")))
        except (tk.TclError, TypeError, ValueError):
            return False
    return False


def maximize_window(window: tk.Misc) -> bool:
    """Maximize/zoom a window using the best native Tk call available."""
    try:
        window.state("zoomed")
        return True
    except tk.TclError:
        pass
    if IS_MAC:
        try:
            window.attributes("-zoomed", True)
            return True
        except tk.TclError:
            pass
    return False


def restore_window(window: tk.Misc) -> bool:
    """Leave the zoomed/maximized state, keeping the restored geometry."""
    try:
        if str(window.state()) == "zoomed":
            window.state("normal")
            return True
    except tk.TclError:
        pass
    if IS_MAC:
        try:
            if bool(int(window.attributes("-zoomed"))):
                window.attributes("-zoomed", False)
                return True
        except (tk.TclError, TypeError, ValueError):
            pass
    return False
