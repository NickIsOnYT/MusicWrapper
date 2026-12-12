"""Single-instance guard.

Windows named events are used both to detect an existing MusicWrapper process
and to ask it to come to the front.  The event name includes the data folder,
so separate profiles (and the headless test suite, which uses a temporary
``MUSICWRAPPER_DATA_DIR``) never block each other.
"""
from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import threading
from typing import Callable

log = logging.getLogger("musicwrapper")

ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
_POLL_MS = 250


def available() -> bool:
    """True when the platform can enforce a single instance."""
    return os.name == "nt"


def _event_name(data_dir: str) -> str:
    digest = hashlib.sha1(
        str(data_dir).casefold().encode("utf-8")
    ).hexdigest()[:16]
    return f"Local\\MusicWrapper.SingleInstance.{digest}"


class AlreadyRunning(Exception):
    """Raised when this process should activate an existing instance instead."""


class InstanceGuard:
    """Claims a per-user event and reports later launch attempts."""

    def __init__(self, data_dir: str):
        self._name = _event_name(data_dir)
        self._handle: int | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._callback: Callable[[], None] | None = None
        self._kernel32 = None
        if available():
            self._kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            self._kernel32.CreateEventW.restype = ctypes.c_void_p
            self._kernel32.CreateEventW.argtypes = [
                ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                ctypes.c_wchar_p,
            ]
            self._kernel32.SetEvent.argtypes = [ctypes.c_void_p]
            self._kernel32.SetEvent.restype = ctypes.c_int
            self._kernel32.WaitForSingleObject.argtypes = [
                ctypes.c_void_p, ctypes.c_uint32,
            ]
            self._kernel32.WaitForSingleObject.restype = ctypes.c_uint32
            self._kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            self._kernel32.CloseHandle.restype = ctypes.c_int

    def claim(self, on_activate: Callable[[], None]) -> bool:
        """Become the primary instance.

        Returns ``False`` when another process already owns the event; in that
        case it is woken up and this process should exit.  On unsupported
        platforms, or if the event cannot be created, returns ``True``.
        """
        self._stop.clear()
        handle, already = self._create()
        if handle is None:
            return True
        if already:
            try:
                self._kernel32.SetEvent(ctypes.c_void_p(handle))
            except Exception:
                log.debug("Could not activate the running instance",
                          exc_info=True)
            finally:
                self._kernel32.CloseHandle(ctypes.c_void_p(handle))
            return False
        self._handle = handle
        self._callback = on_activate
        self._thread = threading.Thread(
            target=self._wait, name="MusicWrapperInstance", daemon=True,
        )
        self._thread.start()
        return True

    def release(self) -> None:
        """Stop listening and remove the event so a new copy may start."""
        self._stop.set()
        self._callback = None
        handle, self._handle = self._handle, None
        thread, self._thread = self._thread, None
        if self._kernel32 is None:
            return
        if handle is not None:
            try:
                # Wake the waiter immediately so it can observe the stop flag.
                self._kernel32.SetEvent(ctypes.c_void_p(handle))
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        if handle is not None:
            try:
                self._kernel32.CloseHandle(ctypes.c_void_p(handle))
            except Exception:
                pass

    # ------------------------------------------------------------------ helpers
    def _create(self) -> tuple[int | None, bool]:
        kernel = self._kernel32
        if kernel is None:
            return None, False
        ctypes.set_last_error(0)
        handle = kernel.CreateEventW(None, 0, 0, self._name)
        if not handle:
            log.warning("Could not create the single-instance event (error %s)",
                        ctypes.get_last_error())
            return None, False
        return handle, ctypes.get_last_error() == ERROR_ALREADY_EXISTS

    def _wait(self) -> None:
        kernel = self._kernel32
        handle = self._handle
        if kernel is None or handle is None:
            return
        while not self._stop.is_set():
            result = kernel.WaitForSingleObject(
                ctypes.c_void_p(handle), _POLL_MS
            )
            if result == WAIT_OBJECT_0:
                if self._stop.is_set():
                    return
                callback = self._callback
                if callback is not None:
                    try:
                        callback()
                    except Exception:
                        log.exception("Single-instance callback failed")
            elif result not in (WAIT_TIMEOUT, WAIT_OBJECT_0):
                if result != WAIT_FAILED:
                    log.debug("Single-instance wait ended with %#x", result)
                return
