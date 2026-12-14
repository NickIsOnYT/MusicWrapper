"""Separate top-level windows for Settings and Wrapped."""
from __future__ import annotations

import tkinter as tk
import re
from typing import Any, Callable

from . import config, theme, win_theme
from .views.settings import SettingsView
from .views.wrapped import WrappedView


def fit_geometry(window: tk.Misc, geometry: str) -> str:
    """Clamp a Tk geometry string to the available primary-screen area."""
    screen_w = max(320, int(window.winfo_screenwidth()))
    screen_h = max(240, int(window.winfo_screenheight()))
    max_w = max(320, screen_w - 32)
    max_h = max(240, screen_h - 80)
    match = re.fullmatch(r"\s*(\d+)x(\d+)(?:([+-]\d+)([+-]\d+))?\s*", geometry)
    if not match:
        return geometry
    width = max(320, min(int(match.group(1)), max_w))
    height = max(240, min(int(match.group(2)), max_h))
    if match.group(3) is None:
        x = (screen_w - width) // 2
        y = (screen_h - height) // 2
    else:
        x, y = int(match.group(3)), int(match.group(4))
    x = max(0, min(x, screen_w - width))
    y = max(0, min(y, screen_h - height))
    return f"{width}x{height}+{x}+{y}"


def center_geometry(window: tk.Misc, geometry: str) -> str:
    """Fit a geometry string and center its size on the current screen."""
    fitted = fit_geometry(window, geometry)
    match = re.fullmatch(r"(\d+)x(\d+)[+-]\d+[+-]\d+", fitted)
    if not match:
        return fitted
    width, height = int(match.group(1)), int(match.group(2))
    x = max(0, (int(window.winfo_screenwidth()) - width) // 2)
    y = max(0, (int(window.winfo_screenheight()) - height) // 2)
    return f"{width}x{height}+{x}+{y}"


class BaseWindow(tk.Toplevel):
    """A themed, resizable window hosting one of the app views."""

    def __init__(self, app: Any, title: str,
                 factory: Callable[[tk.Misc, Any], tk.Widget],
                 geometry: str | None = None,
                 size: str = "960x700",
                 minsize: tuple[int, int] = (720, 520),
                 focus: bool = True):
        super().__init__(app.root)
        self.app = app
        self.withdraw()
        self.title(title)
        self.configure(bg=theme.BG)
        screen_w = int(self.winfo_screenwidth())
        screen_h = int(self.winfo_screenheight())
        max_w = max(320, screen_w - 32)
        max_h = max(240, screen_h - 80)
        self.minsize(min(minsize[0], max_w), min(minsize[1], max_h))
        self.maxsize(screen_w, screen_h)
        self.geometry(center_geometry(self, geometry or size))
        try:
            self.transient(app.root)
        except tk.TclError:
            pass
        self._apply_icon()
        self.view = factory(self, app)
        self.view.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _e: self.close())
        for sequence in ("<Map>", "<FocusIn>", "<FocusOut>"):
            self.bind(sequence, self._apply_native_theme, add="+")
        self.deiconify()
        self.lift()
        try:
            self.update_idletasks()
            win_theme.apply_window(self)
        except Exception:
            pass
        self.after(120, self._apply_native_theme)
        if focus:
            self.focus_force()

    def _apply_native_theme(self, _event=None) -> None:
        try:
            if self.winfo_exists():
                win_theme.apply_window(self)
        except Exception:
            pass
        if _event is not None:
            # DWM can reset the caption after the restore animation finishes.
            try:
                self.after(220, win_theme.apply_window, self)
            except Exception:
                pass

    def _centered(self, size: str) -> str:
        return fit_geometry(self, size)

    def _apply_icon(self) -> None:
        if config.LOGO_ICO.exists():
            try:
                self.iconbitmap(default=str(config.LOGO_ICO))
                return
            except tk.TclError:
                pass

    def close(self) -> None:
        self.app._window_closed(self)
        try:
            self.destroy()
        except tk.TclError:
            pass


class SettingsWindow(BaseWindow):
    def __init__(self, app: Any, tab: int = 0, geometry: str | None = None,
                 focus: bool = True):
        super().__init__(
            app, f"{config.APP_NAME} Settings", SettingsView,
            geometry=geometry, size="880x720", minsize=(720, 540), focus=focus,
        )
        self.view.select_tab(tab)

    def close(self) -> None:
        try:
            self.view._save_wrapped()
        except Exception:
            pass
        try:
            self.view._flush_visualizer_save()
        except Exception:
            pass
        super().close()


class WrappedWindow(BaseWindow):
    def __init__(self, app: Any, year: int | str | None = None,
                 geometry: str | None = None, focus: bool = True):
        super().__init__(
            app, f"{config.APP_NAME} Wrapped", WrappedView,
            geometry=geometry, size="1120x780", minsize=(840, 560), focus=focus,
        )
        if year == "all":
            self.view._year = "all"
        elif year:
            try:
                self.view._year = int(year)
            except (TypeError, ValueError):
                pass
        self.view.refresh(force=True)
