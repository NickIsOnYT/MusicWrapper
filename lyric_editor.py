"""Launch the MusicWrapper Lyric Editor."""
from __future__ import annotations

import ctypes
import logging
import os
import sys


def _configure_windows() -> None:
    if os.name != "nt":
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(
            "MusicWrapper.LyricEditor.1"
        )
    except Exception:
        pass


def main() -> None:
    _configure_windows()
    from musicwrapper import config

    handlers: list[logging.Handler] = [
        logging.FileHandler(config.DATA_DIR / "lyric_editor.log", encoding="utf-8"),
    ]
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    log = logging.getLogger("musicwrapper.lyric_editor")
    try:
        from musicwrapper.lyric_editor import main as run_editor

        run_editor()
    except Exception:
        log.exception("Lyric editor crashed")
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                "Lyric editor",
                f"Lyric editor could not start.\n\n"
                f"See the log for details:\n{config.DATA_DIR / 'lyric_editor.log'}",
                parent=root,
            )
            root.destroy()
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
