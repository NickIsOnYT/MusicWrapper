"""Windows-native title bar and menu theming.

The standard Tk title bar and menu bar are drawn by Windows, so their colours
cannot be changed with ttk styles.  These helpers apply the supported DWM and
uxtheme preferences instead.  Everything is best-effort and silently ignored on
non-Windows systems (including macOS) or older Windows builds.
"""
from __future__ import annotations

import ctypes
import os

from . import theme

_DWMWA_USE_IMMERSIVE_DARK_MODE = 20
_DWMWA_USE_IMMERSIVE_DARK_MODE_OLD = 19
_DWMWA_BORDER_COLOR = 34
_DWMWA_CAPTION_COLOR = 35
_DWMWA_TEXT_COLOR = 36

_SWP_NOSIZE = 0x0001
_SWP_NOMOVE = 0x0002
_SWP_NOZORDER = 0x0004
_SWP_NOACTIVATE = 0x0010
_SWP_FRAMECHANGED = 0x0020

# uxtheme exports these by ordinal only.
_SET_PREFERRED_APP_MODE = 135
_FLUSH_MENU_THEMES = 136


def _uxtheme():
    if os.name != "nt":
        return None
    try:
        return ctypes.WinDLL("uxtheme")
    except Exception:
        return None


def _call_ordinal(dll, ordinal: int, argtypes, restype, *args):
    if dll is None:
        return None
    try:
        function = dll[ordinal]
        function.argtypes = list(argtypes)
        function.restype = restype
        return function(*args)
    except Exception:
        return None


def _flush_menus() -> None:
    _call_ordinal(_uxtheme(), _FLUSH_MENU_THEMES, (), None)


def prepare_app_mode(mode: str) -> None:
    """Tell Windows whether native menus and dialogs should be dark.

    Call this before creating or recreating the menu bar.
    """
    if os.name != "nt":
        return
    # 2 = ForceDark, 3 = ForceLight.
    desired = 2 if str(mode).lower() == "dark" else 3
    _call_ordinal(_uxtheme(), _SET_PREFERRED_APP_MODE,
                  (ctypes.c_int,), ctypes.c_int, desired)
    _flush_menus()


def _colorref(color: str) -> int:
    value = color.lstrip("#")
    red = int(value[0:2], 16)
    green = int(value[2:4], 16)
    blue = int(value[4:6], 16)
    return red | (green << 8) | (blue << 16)


def _set_dwm(dwm, hwnd, attribute: int, value, value_type) -> bool:
    try:
        dwm.DwmSetWindowAttribute.argtypes = [
            ctypes.c_void_p, ctypes.c_uint, ctypes.c_void_p, ctypes.c_uint,
        ]
        dwm.DwmSetWindowAttribute.restype = ctypes.c_long
        result = dwm.DwmSetWindowAttribute(
            hwnd, attribute, ctypes.byref(value), ctypes.sizeof(value_type)
        )
        return result == 0
    except Exception:
        return False


def apply_window(root) -> None:
    """Apply the current palette to the native title bar and menu bar."""
    if os.name != "nt":
        return
    try:
        state = str(root.state())
    except Exception:
        state = "normal"
    try:
        root.update_idletasks()
        user32 = ctypes.WinDLL("user32")
        user32.GetParent.argtypes = [ctypes.c_void_p]
        user32.GetParent.restype = ctypes.c_void_p
        hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
        if not hwnd:
            return

        dwm = ctypes.WinDLL("dwmapi")
        dark = ctypes.c_int(1 if theme.MODE == "dark" else 0)
        if not _set_dwm(dwm, hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE,
                        dark, ctypes.c_int):
            _set_dwm(dwm, hwnd, _DWMWA_USE_IMMERSIVE_DARK_MODE_OLD,
                     dark, ctypes.c_int)

        # Windows 11 also lets the caption, text and border colours be set.
        # These calls simply fail on Windows 10 and are ignored.
        for attribute, color in (
            (_DWMWA_CAPTION_COLOR, theme.BG),
            (_DWMWA_TEXT_COLOR, theme.TEXT),
            (_DWMWA_BORDER_COLOR, theme.BORDER),
        ):
            value = ctypes.c_uint(_colorref(color))
            _set_dwm(dwm, hwnd, attribute, value, ctypes.c_uint)

        # While a window is minimized or hidden, re-applying the DWM colours is
        # still useful (it survives the restore), but recalculating the frame
        # can interrupt the minimize/restore animation.
        if state in {"iconic", "withdrawn"}:
            return

        _flush_menus()
        user32.DrawMenuBar.argtypes = [ctypes.c_void_p]
        user32.DrawMenuBar.restype = ctypes.c_int
        user32.DrawMenuBar(hwnd)
        # Forcing a non-client frame recalculation on a maximized window can
        # knock Windows out of its restored/maximized state. The DWM attribute
        # changes above are enough while the window is zoomed.
        if state != "zoomed":
            user32.SetWindowPos.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p,
                ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.c_uint,
            ]
            user32.SetWindowPos.restype = ctypes.c_int
            user32.SetWindowPos(
                hwnd, None, 0, 0, 0, 0,
                _SWP_NOSIZE | _SWP_NOMOVE | _SWP_NOZORDER
                | _SWP_NOACTIVATE | _SWP_FRAMECHANGED,
            )
    except Exception:
        pass
