"""Single-instance guard.

Windows uses named events; macOS uses a per-profile file lock plus a Unix
domain socket to wake the running process.  Both include the data folder in
the identifier, so separate profiles (and the headless test suite, which uses
a temporary ``MUSICWRAPPER_DATA_DIR``) never block each other.
"""
from __future__ import annotations

import ctypes
import hashlib
import logging
import os
import sys
import threading
from pathlib import Path
from typing import Callable

log = logging.getLogger("musicwrapper")

ERROR_ALREADY_EXISTS = 183
WAIT_OBJECT_0 = 0x00000000
WAIT_TIMEOUT = 0x00000102
WAIT_FAILED = 0xFFFFFFFF
_POLL_MS = 250


def available() -> bool:
    """True when the platform can enforce a single instance."""
    return os.name == "nt" or sys.platform == "darwin"


def _profile_digest(data_dir: str) -> str:
    return hashlib.sha1(
        str(data_dir).casefold().encode("utf-8")
    ).hexdigest()[:16]


def _event_name(data_dir: str) -> str:
    return f"Local\\MusicWrapper.SingleInstance.{_profile_digest(data_dir)}"


class AlreadyRunning(Exception):
    """Raised when this process should activate an existing instance instead."""


class InstanceGuard:
    """Claims a per-profile lock and reports later launch attempts."""

    def __init__(self, data_dir: str):
        if os.name == "nt":
            self._impl = _WindowsGuard(data_dir)
        elif sys.platform == "darwin":
            self._impl = _PosixGuard(data_dir)
        else:
            self._impl = _NullGuard()

    def claim(self, on_activate: Callable[[], None]) -> bool:
        """Become the primary instance.

        Returns ``False`` when another process already owns the profile; in
        that case it is woken up and this process should exit.  On unsupported
        platforms, or if the guard cannot be created, returns ``True``.
        """
        return self._impl.claim(on_activate)

    def release(self) -> None:
        self._impl.release()


class _NullGuard:
    def claim(self, on_activate: Callable[[], None]) -> bool:
        return True

    def release(self) -> None:
        return None


class _WindowsGuard:
    """Windows named-event implementation."""

    def __init__(self, data_dir: str):
        self._name = _event_name(data_dir)
        self._handle: int | None = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._callback: Callable[[], None] | None = None
        self._kernel32 = None
        if os.name == "nt":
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


class _PosixGuard:
    """macOS single-instance guard using flock and a Unix domain socket."""

    def __init__(self, data_dir: str):
        digest = _profile_digest(data_dir)
        uid = os.getuid() if hasattr(os, "getuid") else 0
        # AF_UNIX paths are limited to ~104 bytes on macOS, so keep this short.
        self._socket_path = f"/tmp/mw-{uid}-{digest}.sock"
        self._lock_path = Path(data_dir) / ".single-instance.lock"
        self._lock_fd: int | None = None
        self._server = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._callback: Callable[[], None] | None = None

    def claim(self, on_activate: Callable[[], None]) -> bool:
        try:
            import fcntl
            import socket
        except Exception:
            log.debug("Single-instance support is unavailable", exc_info=True)
            return True

        lock_fd = None
        try:
            self._lock_path.parent.mkdir(parents=True, exist_ok=True)
            lock_fd = os.open(
                str(self._lock_path), os.O_RDWR | os.O_CREAT, 0o600
            )
            try:
                fcntl.flock(lock_fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                import errno

                os.close(lock_fd)
                if exc.errno not in (errno.EACCES, errno.EAGAIN):
                    log.warning("Could not lock the single-instance file: %s", exc)
                    return True
                # Another process holds the profile lock; ask it to activate.
                self._signal_existing(socket)
                return False
        except Exception:
            log.debug("Could not create the single-instance lock",
                      exc_info=True)
            if lock_fd is not None:
                try:
                    os.close(lock_fd)
                except OSError:
                    pass
            return True

        self._lock_fd = lock_fd
        server = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        try:
            try:
                os.unlink(self._socket_path)
            except FileNotFoundError:
                pass
            server.bind(self._socket_path)
            server.listen(1)
            server.settimeout(0.25)
        except Exception:
            log.debug("Could not create the single-instance socket",
                      exc_info=True)
            try:
                server.close()
            except Exception:
                pass
            self._release_lock()
            return True

        self._server = server
        self._stop.clear()
        self._callback = on_activate
        self._thread = threading.Thread(
            target=self._serve, name="MusicWrapperInstance", daemon=True,
        )
        self._thread.start()
        return True

    def release(self) -> None:
        self._stop.set()
        self._callback = None
        server, self._server = self._server, None
        thread, self._thread = self._thread, None
        if server is not None:
            try:
                server.close()
            except Exception:
                pass
        if thread is not None and thread is not threading.current_thread():
            thread.join(timeout=1.0)
        try:
            os.unlink(self._socket_path)
        except OSError:
            pass
        self._release_lock()

    # ------------------------------------------------------------------ helpers
    def _release_lock(self) -> None:
        fd, self._lock_fd = self._lock_fd, None
        if fd is None:
            return
        try:
            import fcntl

            fcntl.flock(fd, fcntl.LOCK_UN)
        except Exception:
            pass
        try:
            os.close(fd)
        except OSError:
            pass

    def _signal_existing(self, socket_module) -> None:
        import time

        deadline = time.monotonic() + 0.8
        while time.monotonic() < deadline:
            client = socket_module.socket(
                socket_module.AF_UNIX, socket_module.SOCK_STREAM
            )
            try:
                client.settimeout(0.3)
                client.connect(self._socket_path)
                client.sendall(b"activate")
                return
            except OSError:
                time.sleep(0.05)
            finally:
                try:
                    client.close()
                except Exception:
                    pass
        log.debug("Could not reach the running MusicWrapper instance")

    def _serve(self) -> None:
        server = self._server
        if server is None:
            return
        while not self._stop.is_set():
            try:
                conn, _address = server.accept()
            except Exception:
                continue
            try:
                conn.settimeout(0.2)
                try:
                    conn.recv(64)
                except OSError:
                    pass
            finally:
                try:
                    conn.close()
                except Exception:
                    pass
            if self._stop.is_set():
                return
            callback = self._callback
            if callback is not None:
                try:
                    callback()
                except Exception:
                    log.exception("Single-instance callback failed")
