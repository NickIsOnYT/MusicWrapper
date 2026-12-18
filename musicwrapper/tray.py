"""Optional system-tray icon, shown at launch or when the window is closed.

The tray runs on its own thread (pystray owns that loop).  Callers get their
callbacks invoked from that thread, so the application should only enqueue
events there and handle them on the Tk main loop.
"""
from __future__ import annotations

import logging
import sys
import threading
import time
from typing import Any, Callable

from . import config

log = logging.getLogger(__name__)


class TrayIcon:
    """A thin wrapper around :mod:`pystray` that degrades gracefully."""

    def __init__(self, on_show: Callable[[], None], on_quit: Callable[[], None],
                 on_action: Callable[[str], None] | None = None,
                 title: str = config.APP_NAME):
        self._on_show = on_show
        self._on_quit = on_quit
        self._on_action = on_action
        self._title = title
        self._icon: Any = None
        self._thread: threading.Thread | None = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ support
    @staticmethod
    def available() -> bool:
        # pystray's macOS backend needs an NSApplication run loop on the main
        # thread; MusicWrapper runs Tk there and hosts the tray on a worker
        # thread, so disable the tray instead of risking a crash.
        if sys.platform == "darwin":
            return False
        try:
            import pystray  # noqa: F401
            from PIL import Image  # noqa: F401
        except Exception:
            return False
        return True

    @staticmethod
    def _image():
        from PIL import Image

        path = config.LOGO_PNG
        try:
            if path.exists():
                image = Image.open(path).convert("RGBA")
                image.thumbnail((64, 64), Image.LANCZOS)
                return image
        except Exception:
            pass
        return Image.new("RGBA", (64, 64), (0, 0, 0, 0))

    # ------------------------------------------------------------------ public
    def show(self, message: str | None = None) -> bool:
        """Create (or reuse) the tray icon and start its event loop."""
        if not self.available():
            return False
        with self._lock:
            if self._icon is None:
                try:
                    import pystray

                    menu = pystray.Menu(
                        pystray.MenuItem(
                            f"Open {self._title}", self._show, default=True
                        ),
                        pystray.Menu.SEPARATOR,
                        pystray.MenuItem(
                            "Previous", lambda *_a: self._action("previous")
                        ),
                        pystray.MenuItem(
                            "Play/Pause", lambda *_a: self._action("toggle")
                        ),
                        pystray.MenuItem(
                            "Next", lambda *_a: self._action("next")
                        ),
                        pystray.Menu.SEPARATOR,
                        pystray.MenuItem("Quit", self._quit),
                    )
                    self._icon = pystray.Icon(
                        "MusicWrapper", self._image(), self._title, menu
                    )
                except Exception:
                    self._icon = None
                    return False
                self._thread = threading.Thread(
                    target=self._run, args=(self._icon,),
                    name="musicwrapper-tray", daemon=True,
                )
                self._thread.start()
            icon, thread = self._icon, self._thread
        assert icon is not None
        # Give the icon thread a moment to add the icon to the notification
        # area. Never hide the app window unless the icon is really visible.
        deadline = time.monotonic() + 2.0
        while time.monotonic() < deadline:
            if icon.visible:
                break
            if thread is not None and not thread.is_alive():
                break
            time.sleep(0.01)
        if not icon.visible:
            log.error("The tray icon failed to start.")
            with self._lock:
                if self._icon is icon:
                    self._icon = None
                    self._thread = None
            try:
                icon.stop()
            except Exception:
                pass
            return False
        if message:
            self.notify(message)
        return True

    def notify(self, message: str) -> None:
        icon = self._icon
        if icon is None:
            return
        try:
            icon.notify(message, self._title)
        except Exception:
            pass

    def stop(self) -> None:
        with self._lock:
            icon, thread = self._icon, self._thread
            self._icon = None
            self._thread = None
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass
        if thread is not None and thread.is_alive():
            try:
                thread.join(timeout=0.8)
            except RuntimeError:
                pass

    # ------------------------------------------------------------------ internal
    def _run(self, icon: Any) -> None:
        try:
            icon.run()
        except Exception:
            log.exception("The tray icon stopped unexpectedly.")

    def _show(self, *_args) -> None:
        try:
            self._on_show()
        except Exception:
            pass

    def _quit(self, *_args) -> None:
        try:
            self._on_quit()
        except Exception:
            pass

    def _action(self, action: str) -> None:
        if self._on_action is None:
            return
        try:
            self._on_action(action)
        except Exception:
            log.exception("Tray action %r failed.", action)
