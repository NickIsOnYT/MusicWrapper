"""Windows taskbar thumbnail toolbar buttons (previous / play / next).

The taskbar API is only available on Windows and only once the main window has
a taskbar button, so every failure here is non-fatal: playback still works
through the normal controls.
"""
from __future__ import annotations

import ctypes
import logging
import os
from typing import Any, Callable

from . import config, icons

if os.name == "nt":
    from ctypes import wintypes
else:  # pragma: no cover - Windows API types are not available elsewhere
    wintypes = None  # type: ignore[assignment]

log = logging.getLogger(__name__)

WM_COMMAND = 0x0111
THBN_CLICKED = 0x1800

THB_ICON = 0x00000002
THB_TOOLTIP = 0x00000004
THB_FLAGS = 0x00000008
THBF_ENABLED = 0x00000000

IMAGE_ICON = 1
LR_LOADFROMFILE = 0x00000010
LR_DEFAULTSIZE = 0x00000040

_CLSID_TASKBAR_LIST = "{56FDF344-FD6D-11D0-958A-006097C9A090}"
_IID_TASKBAR_LIST3 = "{EA1AFB91-9E28-4B86-90E9-9E9F8A5EEFAF}"


if wintypes is not None:
    class THUMBBUTTON(ctypes.Structure):
        _fields_ = [
            ("dwMask", wintypes.DWORD),
            ("iId", wintypes.UINT),
            ("iBitmap", wintypes.UINT),
            ("hIcon", wintypes.HICON),
            ("szTip", wintypes.WCHAR * 260),
            ("dwFlags", wintypes.DWORD),
        ]
else:  # pragma: no cover - placeholder so the module imports on macOS
    class THUMBBUTTON:  # type: ignore[no-redef]
        pass


def _taskbar_interface() -> Any:
    """Build the comtypes interface lazily so non-Windows imports stay clean."""
    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT

    class ITaskbarList3(comtypes.IUnknown):
        _iid_ = GUID(_IID_TASKBAR_LIST3)
        _methods_ = [
            COMMETHOD([], HRESULT, "HrInit"),
            COMMETHOD([], HRESULT, "AddTab",
                      (["in"], wintypes.HWND, "hwnd")),
            COMMETHOD([], HRESULT, "DeleteTab",
                      (["in"], wintypes.HWND, "hwnd")),
            COMMETHOD([], HRESULT, "ActivateTab",
                      (["in"], wintypes.HWND, "hwnd")),
            COMMETHOD([], HRESULT, "SetActiveAlt",
                      (["in"], wintypes.HWND, "hwnd")),
            COMMETHOD([], HRESULT, "MarkFullscreenWindow",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], wintypes.BOOL, "fullscreen")),
            COMMETHOD([], HRESULT, "SetProgressValue",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], ctypes.c_ulonglong, "completed"),
                      (["in"], ctypes.c_ulonglong, "total")),
            COMMETHOD([], HRESULT, "SetProgressState",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], ctypes.c_int, "flags")),
            COMMETHOD([], HRESULT, "RegisterTab",
                      (["in"], wintypes.HWND, "tab"),
                      (["in"], wintypes.HWND, "mdi")),
            COMMETHOD([], HRESULT, "UnregisterTab",
                      (["in"], wintypes.HWND, "tab")),
            COMMETHOD([], HRESULT, "SetTabOrder",
                      (["in"], wintypes.HWND, "tab"),
                      (["in"], wintypes.HWND, "insert_before")),
            COMMETHOD([], HRESULT, "SetTabActive",
                      (["in"], wintypes.HWND, "tab"),
                      (["in"], wintypes.HWND, "mdi"),
                      (["in"], wintypes.DWORD, "reserved")),
            COMMETHOD([], HRESULT, "ThumbBarAddButtons",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], wintypes.UINT, "count"),
                      (["in"], ctypes.POINTER(THUMBBUTTON), "buttons")),
            COMMETHOD([], HRESULT, "ThumbBarUpdateButtons",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], wintypes.UINT, "count"),
                      (["in"], ctypes.POINTER(THUMBBUTTON), "buttons")),
            COMMETHOD([], HRESULT, "ThumbBarSetImageList",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], wintypes.HANDLE, "image_list")),
            COMMETHOD([], HRESULT, "SetOverlayIcon",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], wintypes.HICON, "icon"),
                      (["in"], wintypes.LPCWSTR, "description")),
            COMMETHOD([], HRESULT, "SetThumbnailTooltip",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], wintypes.LPCWSTR, "tip")),
            COMMETHOD([], HRESULT, "SetThumbnailClip",
                      (["in"], wintypes.HWND, "hwnd"),
                      (["in"], ctypes.c_void_p, "rect")),
        ]

    return ITaskbarList3


class ThumbarButtons:
    """Attach previous/play-pause/next buttons to the taskbar thumbnail."""

    def __init__(self, root: Any, on_previous: Callable[[], None],
                 on_toggle: Callable[[], None],
                 on_next: Callable[[], None]) -> None:
        self._root = root
        self._on_previous = on_previous
        self._on_toggle = on_toggle
        self._on_next = on_next
        self._hwnd = 0
        self._taskbar: Any = None
        self._subclass: Any = None
        self._icons: dict[str, int] = {}
        self._added = False
        self._playing = False
        self._visible = True
        self._taskbar_created = 0

    # ------------------------------------------------------------------ setup
    @staticmethod
    def available() -> bool:
        if os.name != "nt":
            return False
        try:
            import comtypes  # noqa: F401
        except Exception:
            return False
        return True

    def start(self) -> bool:
        """Create the COM object and add the buttons when possible."""
        if os.name != "nt":
            return False
        try:
            import comtypes

            user32 = ctypes.windll.user32
            comctl32 = ctypes.windll.comctl32
            if not self._configure_ctypes(user32, comctl32):
                return False

            hwnd = self._window_handle()
            if not hwnd:
                return False
            self._hwnd = hwnd

            self._taskbar_created = user32.RegisterWindowMessageW(
                "TaskbarButtonCreated"
            )
            self._subclass = _SUBCLASSPROC(self._wndproc)
            comctl32.SetWindowSubclass(self._hwnd, self._subclass, 1, 0)

            interface = _taskbar_interface()
            self._taskbar = comtypes.CoCreateInstance(
                comtypes.GUID(_CLSID_TASKBAR_LIST), interface=interface
            )
            self._taskbar.HrInit()

            self._make_icons(user32)
            self.ensure()
            return True
        except Exception:
            log.warning("Taskbar thumbnail buttons are unavailable", exc_info=True)
            self._release()
            return False

    @staticmethod
    def _configure_ctypes(user32: Any, comctl32: Any) -> bool:
        try:
            user32.RegisterWindowMessageW.argtypes = [wintypes.LPCWSTR]
            user32.RegisterWindowMessageW.restype = wintypes.UINT
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.DestroyIcon.argtypes = [wintypes.HICON]
            user32.DestroyIcon.restype = wintypes.BOOL

            comctl32.SetWindowSubclass.argtypes = [
                wintypes.HWND, _SUBCLASSPROC, ctypes.c_size_t, ctypes.c_size_t,
            ]
            comctl32.SetWindowSubclass.restype = wintypes.BOOL
            comctl32.RemoveWindowSubclass.argtypes = [
                wintypes.HWND, _SUBCLASSPROC, ctypes.c_size_t,
            ]
            comctl32.RemoveWindowSubclass.restype = wintypes.BOOL
            comctl32.DefSubclassProc.argtypes = [
                wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM,
            ]
            comctl32.DefSubclassProc.restype = ctypes.c_ssize_t
        except Exception:
            return False
        return True

    def _window_handle(self) -> int:
        try:
            handle = self._root.wm_frame()
        except Exception:
            return 0
        try:
            return int(str(handle), 0)
        except (TypeError, ValueError):
            return 0

    def _make_icons(self, user32: Any) -> None:
        folder = config.DATA_DIR / "taskbar"
        folder.mkdir(parents=True, exist_ok=True)
        for name in ("previous", "play", "pause", "next"):
            path = folder / f"{name}.ico"
            image = icons.render(name, 64, "#FFFFFF")
            image.save(
                path, format="ICO",
                sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)],
            )
            handle = user32.LoadImageW(
                None, str(path), IMAGE_ICON, 0, 0,
                LR_LOADFROMFILE | LR_DEFAULTSIZE,
            )
            if not handle:
                raise OSError(f"Could not load taskbar icon {name!r}")
            self._icons[name] = handle

    # ------------------------------------------------------------------ public
    def ensure(self) -> None:
        """Add the buttons (or re-add them after Explorer restarts)."""
        if self._taskbar is None or not self._hwnd or not self._icons:
            return
        if not self._visible:
            return
        if self._added:
            self._update_play_button()
            return
        try:
            buttons = self._buttons()
            array = (THUMBBUTTON * len(buttons))(*buttons)
            self._taskbar.ThumbBarAddButtons(self._hwnd, len(buttons), array)
            self._added = True
        except Exception:
            # The taskbar button may not exist yet; the registered
            # TaskbarButtonCreated message will call ensure() again.
            log.debug("Taskbar buttons not added yet", exc_info=True)

    def set_playing(self, playing: bool) -> None:
        self._playing = bool(playing)
        self._update_play_button()

    def set_visible(self, visible: bool) -> None:
        """Show or hide the buttons without destroying the window subclass."""
        visible = bool(visible)
        if visible == self._visible:
            if visible:
                self.ensure()
            return
        self._visible = visible
        if self._taskbar is None or not self._hwnd:
            return
        if visible:
            self.ensure()
            return
        # THBF_HIDDEN alone leaves an empty slot in the thumbnail, so the gap
        # would remain. Recreating the taskbar tab drops the whole thumbnail
        # toolbar, and the buttons are added again when re-enabled.
        self._recreate_taskbar_tab()

    def _recreate_taskbar_tab(self) -> None:
        """Drop and restore the taskbar button so the empty toolbar disappears."""
        try:
            self._taskbar.DeleteTab(self._hwnd)
            self._taskbar.AddTab(self._hwnd)
        except Exception:
            log.debug("Could not recreate the taskbar tab", exc_info=True)
        self._added = False

    def stop(self) -> None:
        self._release()

    # ------------------------------------------------------------------ internal
    def _button(self, button_id: int, icon: str, tip: str) -> THUMBBUTTON:
        button = THUMBBUTTON()
        button.dwMask = THB_ICON | THB_TOOLTIP | THB_FLAGS
        button.iId = button_id
        button.iBitmap = 0
        button.hIcon = self._icons[icon]
        button.szTip = tip
        button.dwFlags = THBF_ENABLED
        return button

    def _buttons(self) -> list[THUMBBUTTON]:
        return [
            self._button(1, "previous", "Previous"),
            self._button(
                2, "pause" if self._playing else "play",
                "Pause" if self._playing else "Play",
            ),
            self._button(3, "next", "Next"),
        ]

    def _update_play_button(self) -> None:
        if not self._added or not self._visible or self._taskbar is None:
            return
        try:
            button = self._button(
                2, "pause" if self._playing else "play",
                "Pause" if self._playing else "Play",
            )
            array = (THUMBBUTTON * 1)(button)
            self._taskbar.ThumbBarUpdateButtons(self._hwnd, 1, array)
        except Exception:
            log.debug("Could not update the taskbar play button", exc_info=True)

    def _wndproc(self, hwnd: int, message: int, wparam: int, lparam: int,
                 _subclass_id: int, _ref_data: int) -> int:
        try:
            if self._taskbar_created and message == self._taskbar_created:
                self._added = False
                self.ensure()
            elif message == WM_COMMAND:
                if ((wparam >> 16) & 0xFFFF) == THBN_CLICKED:
                    self._click(wparam & 0xFFFF)
        except Exception:
            log.exception("Taskbar button message failed")
        try:
            return ctypes.windll.comctl32.DefSubclassProc(
                hwnd, message, wparam, lparam
            )
        except Exception:
            return 0

    def _click(self, button_id: int) -> None:
        if button_id == 1:
            self._on_previous()
        elif button_id == 2:
            self._on_toggle()
        elif button_id == 3:
            self._on_next()

    def _release(self) -> None:
        if self._hwnd and self._subclass is not None:
            try:
                ctypes.windll.comctl32.RemoveWindowSubclass(
                    self._hwnd, self._subclass, 1
                )
            except Exception:
                pass
        self._subclass = None
        self._hwnd = 0
        for handle in self._icons.values():
            try:
                ctypes.windll.user32.DestroyIcon(handle)
            except Exception:
                pass
        self._icons.clear()
        self._taskbar = None
        self._added = False


if os.name == "nt" and wintypes is not None:
    _SUBCLASSPROC = ctypes.WINFUNCTYPE(
        ctypes.c_ssize_t,
        wintypes.HWND,
        wintypes.UINT,
        wintypes.WPARAM,
        wintypes.LPARAM,
        ctypes.c_size_t,
        ctypes.c_size_t,
    )
else:  # pragma: no cover - Windows only
    _SUBCLASSPROC = None  # type: ignore[assignment]
