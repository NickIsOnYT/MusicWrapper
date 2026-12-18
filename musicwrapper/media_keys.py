"""Global media-key control for Bluetooth headsets and multimedia keyboards.

Windows turns headset transport buttons and keyboard media keys into the
standard ``VK_MEDIA_*`` virtual keys. Registering those keys as global hotkeys
lets MusicWrapper respond while it is minimised to the tray or another window
has focus, without needing a native media session.

The hotkeys are owned by a small background thread with its own message loop.
Commands are delivered to the callback on that thread, so callers should hand
them to the UI thread (for example through a ``queue.Queue``).
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
from typing import Callable

if os.name == "nt":
    from ctypes import wintypes
else:  # pragma: no cover - Windows API types are not available elsewhere
    wintypes = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
PM_NOREMOVE = 0x0000
MOD_NOREPEAT = 0x4000

_VK_MEDIA_NEXT_TRACK = 0xB0
_VK_MEDIA_PREV_TRACK = 0xB1
_VK_MEDIA_STOP = 0xB2
_VK_MEDIA_PLAY_PAUSE = 0xB3

# (hotkey id, virtual key, command name)
_COMMANDS = (
    (1, _VK_MEDIA_PLAY_PAUSE, "toggle"),
    (2, _VK_MEDIA_NEXT_TRACK, "next"),
    (3, _VK_MEDIA_PREV_TRACK, "previous"),
    (4, _VK_MEDIA_STOP, "stop"),
)

_LABELS = {
    "toggle": "play/pause",
    "next": "next track",
    "previous": "previous track",
    "stop": "stop",
}


def available() -> bool:
    """Return whether global media keys can be registered on this system.

    The current implementation uses Windows global hotkeys; macOS relies on
    the player window's own controls and returns False here.
    """
    return os.name == "nt"


class MediaKeyListener:
    """Register the standard media keys and report presses to a callback."""

    def __init__(self, on_command: Callable[[str], None]):
        self._on_command = on_command
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._registered: tuple[str, ...] = ()

    @property
    def registered(self) -> tuple[str, ...]:
        with self._lock:
            return self._registered

    def start(self) -> bool:
        """Start listening; return True if at least one media key is active."""
        if not available():
            return False
        with self._lock:
            if self._thread is not None and self._thread.is_alive():
                return bool(self._registered)
            self._ready.clear()
            self._stop.clear()
            self._registered = ()
            thread = threading.Thread(
                target=self._run, name="musicwrapper-media-keys", daemon=True
            )
            self._thread = thread
        thread.start()
        self._ready.wait(1.2)
        with self._lock:
            running = self._thread is thread and thread.is_alive()
            registered = self._registered
        if not running or not registered:
            self.stop()
            return False
        return True

    def stop(self) -> None:
        """Unregister the hotkeys and stop the message-loop thread."""
        self._stop.set()
        with self._lock:
            thread, self._thread = self._thread, None
            thread_id, self._thread_id = self._thread_id, 0
        if thread is None:
            return
        if thread_id:
            try:
                user32 = ctypes.WinDLL("user32")
                user32.PostThreadMessageW(thread_id, WM_QUIT, 0, 0)
            except Exception:
                pass
        if thread is not threading.current_thread():
            thread.join(timeout=1.5)

    # ------------------------------------------------------------------ worker
    def _run(self) -> None:
        if os.name != "nt" or wintypes is None:
            self._ready.set()
            return
        try:
            user32 = ctypes.WinDLL("user32", use_last_error=True)
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._configure(user32, kernel32)
        except Exception:
            log.exception("Could not load the Windows media-key API")
            self._ready.set()
            return

        msg = wintypes.MSG()
        # Make sure this thread owns a message queue before registering.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, PM_NOREMOVE)

        registered: dict[int, str] = {}
        for ident, virtual_key, command in _COMMANDS:
            if user32.RegisterHotKey(None, ident, MOD_NOREPEAT, virtual_key):
                registered[ident] = command
            else:
                log.warning(
                    "Could not register the %s media key (error %s)",
                    _LABELS[command], ctypes.get_last_error(),
                )

        with self._lock:
            self._thread_id = int(kernel32.GetCurrentThreadId())
            self._registered = tuple(registered.values())
        self._ready.set()
        if not registered:
            return

        try:
            while not self._stop.is_set():
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                if msg.message == WM_HOTKEY:
                    command = registered.get(int(msg.wParam))
                    if command is None:
                        continue
                    try:
                        self._on_command(command)
                    except Exception:
                        log.exception("Media-key handler failed")
        finally:
            for ident in registered:
                try:
                    user32.UnregisterHotKey(None, ident)
                except Exception:
                    pass
            with self._lock:
                self._registered = ()

    @staticmethod
    def _configure(user32, kernel32) -> None:
        user32.RegisterHotKey.argtypes = [
            wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT,
        ]
        user32.RegisterHotKey.restype = wintypes.BOOL
        user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.UnregisterHotKey.restype = wintypes.BOOL
        user32.PeekMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
            wintypes.UINT, wintypes.UINT,
        ]
        user32.PeekMessageW.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [
            ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT,
            wintypes.UINT,
        ]
        user32.GetMessageW.restype = ctypes.c_int
        user32.PostThreadMessageW.argtypes = [
            wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
        ]
        user32.PostThreadMessageW.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.GetCurrentThreadId.argtypes = []
