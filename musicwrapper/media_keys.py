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
from ctypes import wintypes
from typing import Callable

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_TIMER = 0x0113
PM_NOREMOVE = 0x0000
MOD_NOREPEAT = 0x4000

# Thread-message timer used to retry hotkey registration.  Another program
# can steal a media key at runtime; when it exits we want to grab it back.
_RETRY_TIMER_ID = 0x4D57
_RETRY_INTERVAL_MS = 2000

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
    """Return whether global media keys can be registered on this system."""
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
        if not running:
            self.stop()
            return False
        # Registration may be incomplete (another app can hold the keys);
        # the worker keeps retrying, so the listener stays useful.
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

        # Retry missing registrations on a timer so keys released by other
        # programs are picked up again without restarting the listener.
        try:
            user32.SetTimer(None, _RETRY_TIMER_ID, _RETRY_INTERVAL_MS, None)
        except Exception:
            pass

        try:
            while not self._stop.is_set():
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result <= 0:
                    break
                if msg.message == WM_TIMER and msg.wParam == _RETRY_TIMER_ID:
                    self._retry_registrations(user32, registered)
                    continue
                if msg.message == WM_HOTKEY:
                    command = registered.get(int(msg.wParam))
                    if command is None:
                        continue
                    try:
                        self._on_command(command)
                    except Exception:
                        log.exception("Media-key handler failed")
        finally:
            try:
                user32.KillTimer(None, _RETRY_TIMER_ID)
            except Exception:
                pass
            for ident in registered:
                try:
                    user32.UnregisterHotKey(None, ident)
                except Exception:
                    pass
            with self._lock:
                self._registered = ()

    def _retry_registrations(self, user32, registered: dict[int, str]) -> None:
        """Re-attempt hotkeys that failed earlier or were released."""
        changed = False
        for ident, virtual_key, command in _COMMANDS:
            if ident in registered:
                continue
            if user32.RegisterHotKey(None, ident, MOD_NOREPEAT, virtual_key):
                registered[ident] = command
                changed = True
                log.info(
                    "Registered the %s media key", _LABELS[command]
                )
        if changed:
            with self._lock:
                self._registered = tuple(registered.values())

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
        user32.SetTimer.argtypes = [
            wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p,
        ]
        user32.SetTimer.restype = ctypes.c_size_t
        user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
        user32.KillTimer.restype = wintypes.BOOL
        kernel32.GetCurrentThreadId.restype = wintypes.DWORD
        kernel32.GetCurrentThreadId.argtypes = []
