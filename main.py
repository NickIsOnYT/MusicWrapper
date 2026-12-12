"""Launch MusicWrapper."""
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
            "MusicWrapper.MusicPlayer.1"
        )
    except Exception:
        pass


def main() -> None:
    _configure_windows()
    from musicwrapper import config
    from musicwrapper.log_window import log_bus

    handlers: list[logging.Handler] = [
        logging.FileHandler(config.LOG_PATH, encoding="utf-8"),
    ]
    # pythonw.exe has no stdout/stderr; only attach the stream handler when a
    # console is actually present.
    if sys.stderr is not None:
        handlers.append(logging.StreamHandler(sys.stderr))
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        handlers=handlers,
        force=True,
    )
    log_bus()
    log = logging.getLogger("musicwrapper")
    from musicwrapper.single_instance import AlreadyRunning

    try:
        from musicwrapper.app import MusicWrapperApp

        app = MusicWrapperApp()
        app.run()
    except AlreadyRunning:
        log.info("MusicWrapper is already running; brought it to the front.")
        return
    except Exception:
        log.exception("MusicWrapper crashed")
        try:
            import tkinter as tk
            from tkinter import messagebox

            root = tk.Tk()
            root.withdraw()
            messagebox.showerror(
                config.APP_NAME,
                f"{config.APP_NAME} could not start.\n\n"
                f"See the log for details:\n{config.LOG_PATH}",
                parent=root,
            )
            root.destroy()
        except Exception:
            pass
        raise


if __name__ == "__main__":
    main()
