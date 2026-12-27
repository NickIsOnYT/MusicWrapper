"""Global media-key control for Bluetooth headsets and multimedia keyboards.

Keyboard media keys are captured with ``RegisterHotKey`` so MusicWrapper
responds while it is minimised to the tray or another window has focus.  On
Windows, a System Media Transport Controls (SMTC) session tied to the main
window also receives Bluetooth AVRCP and ``WM_APPCOMMAND`` transport buttons,
and exposes the current track and playback state to the OS media overlay.

The hotkeys are owned by a small background thread with its own message loop.
Commands are delivered from whichever listener thread saw the press, so
callers should hand them to the UI thread (for example through a
``queue.Queue``).
"""
from __future__ import annotations

import ctypes
import logging
import os
import threading
import time
from ctypes import wintypes
from typing import Any, Callable

log = logging.getLogger(__name__)

WM_HOTKEY = 0x0312
WM_QUIT = 0x0012
WM_TIMER = 0x0113
PM_NOREMOVE = 0x0000
MOD_NOREPEAT = 0x4000
_GA_ROOT = 2
# Hotkeys and the media session can both report one physical press.  Collapse
# only cross-source duplicates; fast consecutive presses from one source are
# genuine.  A tiny same-source window absorbs repeated OS callbacks.
_CROSS_SOURCE_DUPLICATE_WINDOW = 0.25
_SAME_SOURCE_DUPLICATE_WINDOW = 0.03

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


def _top_level_hwnd(hwnd: int) -> int:
    """Return the top-level window for a Tk widget handle."""
    try:
        user32 = ctypes.WinDLL("user32", use_last_error=True)
        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND
        root = user32.GetAncestor(wintypes.HWND(hwnd), _GA_ROOT)
        if root:
            return int(root)
    except Exception:
        pass
    return int(hwnd)


class MediaKeyListener:
    """Register the standard media keys and report presses to a callback.

    On Windows, keyboard media keys are captured with global hotkeys and a
    System Media Transport Controls session receives Bluetooth AVRCP and
    WM_APPCOMMAND button presses.  The session also exposes the current track
    to the Windows media controls and keeps the Play/Pause button in sync with
    the playback state.
    """

    def __init__(self, on_command: Callable[[str], None]):
        self._on_command = on_command
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._thread_id = 0
        self._ready = threading.Event()
        self._stop = threading.Event()
        self._registered: tuple[str, ...] = ()
        self._smtc: Any = None
        self._smtc_token: Any = None
        self._smtc_handler: Any = None
        self._smtc_status: Any = None
        self._smtc_type: Any = None
        self._delivery_lock = threading.Lock()
        self._last_delivery: dict[str, tuple[str, float]] = {}

    @property
    def registered(self) -> tuple[str, ...]:
        with self._lock:
            return self._registered

    @property
    def session_active(self) -> bool:
        """Return whether the Windows media session is active."""
        return self._smtc is not None

    def start(self, hwnd: int | None = None) -> bool:
        """Start listening; return True if hotkeys or a media session are active."""
        if not available():
            return False
        with self._lock:
            existing = self._thread is not None and self._thread.is_alive()
            if not existing:
                self._ready.clear()
                self._stop.clear()
                self._registered = ()
                thread = threading.Thread(
                    target=self._run, name="musicwrapper-media-keys", daemon=True
                )
                self._thread = thread
        if existing:
            if hwnd is not None:
                self._start_session(hwnd)
            return True
        thread.start()
        self._ready.wait(1.2)
        with self._lock:
            running = self._thread is thread and thread.is_alive()
        if hwnd is not None:
            self._start_session(hwnd)
        if not running and self._smtc is None:
            self.stop()
            return False
        return True

    def stop(self) -> None:
        """Unregister the hotkeys and stop the message-loop thread."""
        self._stop.set()
        self._stop_session()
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

    # ----------------------------------------------------------- media session
    def _start_session(self, hwnd: int) -> None:
        if self._smtc is not None:
            return
        try:
            import winrt.runtime as winrt_runtime
            from winrt.windows.media import (
                MediaPlaybackStatus,
                MediaPlaybackType,
                SystemMediaTransportControlsButton,
            )
            from winrt.windows.media.interop import get_for_window
        except Exception as exc:
            log.info("Windows media session controls unavailable: %s", exc)
            return
        try:
            try:
                winrt_runtime.init_apartment(
                    winrt_runtime.ApartmentType.SINGLE_THREADED
                )
            except Exception:
                pass
            smtc = get_for_window(_top_level_hwnd(hwnd))
            smtc.is_enabled = True
            for name in (
                "is_play_enabled", "is_pause_enabled", "is_next_enabled",
                "is_previous_enabled", "is_stop_enabled",
            ):
                try:
                    setattr(smtc, name, True)
                except Exception:
                    pass
            commands = {
                SystemMediaTransportControlsButton.PLAY: "play",
                SystemMediaTransportControlsButton.PAUSE: "pause",
                SystemMediaTransportControlsButton.STOP: "stop",
                SystemMediaTransportControlsButton.NEXT: "next",
                SystemMediaTransportControlsButton.PREVIOUS: "previous",
            }

            def on_button_pressed(_sender: Any, args: Any) -> None:
                try:
                    command = commands.get(args.button)
                except Exception:
                    command = None
                if command is None:
                    return
                self._deliver(command, "session")

            token = smtc.add_button_pressed(on_button_pressed)
            smtc.playback_status = MediaPlaybackStatus.STOPPED
            self._smtc = smtc
            self._smtc_token = token
            self._smtc_handler = on_button_pressed
            self._smtc_status = MediaPlaybackStatus
            self._smtc_type = MediaPlaybackType
            log.info("Windows media session controls ready")
        except Exception:
            log.exception("Could not start Windows media session controls")

    def _stop_session(self) -> None:
        smtc, self._smtc = self._smtc, None
        token, self._smtc_token = self._smtc_token, None
        self._smtc_handler = None
        if smtc is None:
            return
        if token is not None:
            try:
                smtc.remove_button_pressed(token)
            except Exception:
                pass
        try:
            smtc.is_enabled = False
        except Exception:
            pass
        self._smtc_status = None
        self._smtc_type = None

    def set_track(self, track: dict[str, Any] | None) -> None:
        """Show the current track in the Windows media session."""
        smtc = self._smtc
        if smtc is None:
            return
        try:
            updater = smtc.display_updater
            if not track:
                updater.clear_all()
                updater.update()
                return
            updater.type = self._smtc_type.MUSIC
            props = updater.music_properties
            props.title = str(track.get("title") or "")
            props.artist = str(
                track.get("artist") or track.get("album_artist") or ""
            )
            props.album_title = str(track.get("album") or "")
            updater.update()
        except Exception:
            log.debug("Could not update the Windows media session", exc_info=True)

    def update_playback_state(
        self, playing: bool, has_track: bool = True
    ) -> None:
        """Keep the Windows media session status in sync with playback."""
        smtc = self._smtc
        statuses = self._smtc_status
        if smtc is None or statuses is None:
            return
        try:
            if not has_track:
                smtc.playback_status = statuses.STOPPED
            elif playing:
                smtc.playback_status = statuses.PLAYING
            else:
                smtc.playback_status = statuses.PAUSED
        except Exception:
            log.debug("Could not update the Windows media session state",
                      exc_info=True)

    # ------------------------------------------------------------------ delivery
    def _deliver(self, command: str, source: str) -> None:
        key = "play_pause" if command in {"play", "pause", "toggle"} else command
        now = time.monotonic()
        with self._delivery_lock:
            previous = self._last_delivery.get(key)
            if previous is not None:
                previous_source, previous_at = previous
                window = (
                    _CROSS_SOURCE_DUPLICATE_WINDOW
                    if previous_source != source
                    else _SAME_SOURCE_DUPLICATE_WINDOW
                )
                delta = now - previous_at
                if 0.0 <= delta < window:
                    return
            self._last_delivery[key] = (source, now)
        try:
            self._on_command(command)
        except Exception:
            log.exception("Media-key handler failed")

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
                    self._deliver(command, "hotkey")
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
