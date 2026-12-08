"""Native confirmation dialogs."""
from __future__ import annotations

import tkinter as tk
from tkinter import messagebox


def ask_confirm(parent: tk.Misc, title: str, message: str,
                confirm_text: str = "Remove", destructive: bool = True) -> bool:
    return bool(messagebox.askyesno(title, message, parent=parent, icon="warning"))
