"""Left folder rail with the supplied logo and library summary."""
from __future__ import annotations

import os
import tkinter as tk
from pathlib import Path
from tkinter import ttk
from typing import Any

from .. import artwork, formatting, icons, theme
from ..ui_controls import RoundButton


class Sidebar(tk.Frame):
    def __init__(self, master: tk.Misc, app: Any):
        super().__init__(master, bg=theme.SIDEBAR, width=220)
        self.app = app
        self.grid_propagate(False)
        self.pack_propagate(False)
        self._filter: str | None = None
        self._paths: list[str | None] = []
        self._updating = False
        self._logo_photo = None
        self._build()

    # ------------------------------------------------------------------ layout
    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(2, weight=1)

        logo_row = tk.Frame(self, bg=theme.SIDEBAR)
        logo_row.grid(row=0, column=0, sticky="ew", padx=16, pady=(18, 14))
        logo = artwork.logo_photo(42, theme.SIDEBAR)
        if logo is not None:
            self._logo_photo = logo
            tk.Label(logo_row, image=logo, bg=theme.SIDEBAR, bd=0).pack(side="left")
        text = tk.Frame(logo_row, bg=theme.SIDEBAR)
        text.pack(side="left", padx=(10, 0))
        tk.Label(text, text="MusicWrapper", bg=theme.SIDEBAR, fg=theme.TEXT,
                 font=theme.font(13, "bold", display=True), bd=0,
                 highlightthickness=0).pack(anchor="w")

        header = tk.Frame(self, bg=theme.SIDEBAR)
        header.grid(row=1, column=0, sticky="ew", padx=(16, 10), pady=(8, 6))
        tk.Label(header, text="FOLDERS", bg=theme.SIDEBAR, fg=theme.MUTED,
                 font=theme.font(8, "bold"), bd=0,
                 highlightthickness=0).pack(side="left")
        add_button = RoundButton(
            header, text="Add", icon=icons.photo(header, "plus", 16, theme.ICON),
            command=self.app.add_folder_dialog, kind="tool",
            surface=theme.SIDEBAR, radius=7,
        )
        add_button.pack(side="right")

        list_row = tk.Frame(self, bg=theme.SIDEBAR)
        list_row.grid(row=2, column=0, sticky="nsew", padx=(10, 6), pady=(0, 8))
        list_row.grid_rowconfigure(0, weight=1)
        list_row.grid_columnconfigure(0, weight=1)
        self.folder_list = tk.Listbox(
            list_row, bg=theme.SIDEBAR, fg=theme.TEXT,
            selectbackground=theme.SELECT, selectforeground=theme.TEXT,
            relief="flat", bd=0, highlightthickness=0, activestyle="none",
            exportselection=False, font=theme.font(9),
        )
        self.folder_list.grid(row=0, column=0, sticky="nsew")
        scrollbar = ttk.Scrollbar(list_row, orient="vertical",
                                  command=self.folder_list.yview)
        scrollbar.grid(row=0, column=1, sticky="ns")
        self.folder_list.configure(yscrollcommand=scrollbar.set)
        self.folder_list.bind("<<ListboxSelect>>", self._on_select)
        self.folder_list.bind("<Button-3>", self._folder_menu)

        footer = tk.Frame(self, bg=theme.SIDEBAR)
        footer.grid(row=3, column=0, sticky="ew", padx=14, pady=(0, 14))
        tk.Frame(footer, bg=theme.BORDER, height=1).pack(fill="x", pady=(0, 10))
        self.summary_title = tk.Label(footer, text="0 songs", bg=theme.SIDEBAR,
                                      fg=theme.TEXT, font=theme.font(9, "bold"),
                                      bd=0, highlightthickness=0)
        self.summary_title.pack(anchor="w")
        self.summary_sub = tk.Label(footer, text="Add a folder",
                                    bg=theme.SIDEBAR, fg=theme.MUTED, font=theme.font(8),
                                    bd=0, highlightthickness=0)
        self.summary_sub.pack(anchor="w", pady=(1, 0))

    # ------------------------------------------------------------------ public
    def set_filter(self, path: str | None) -> None:
        self._filter = path
        target = 0
        if path is not None:
            normal = os.path.normcase(os.path.normpath(path))
            for index, candidate in enumerate(self._paths):
                if candidate is not None and os.path.normcase(candidate) == normal:
                    target = index
                    break
        self._updating = True
        try:
            if self.folder_list.size() > target:
                self.folder_list.selection_clear(0, "end")
                self.folder_list.selection_set(target)
                self.folder_list.see(target)
        finally:
            self._updating = False

    def refresh_folders(self, folders: list[dict[str, Any]]) -> None:
        self.folder_list.delete(0, "end")
        self._paths = [None]
        self.folder_list.insert("end", "All songs")
        for folder in folders:
            path = str(folder["path"])
            name = Path(path).name or path
            self._paths.append(path)
            self.folder_list.insert("end", name)
        self.set_filter(self.app.folder_filter)

    def refresh_stats(self, stats: dict[str, Any]) -> None:
        tracks = int(stats.get("tracks", 0))
        if tracks <= 0:
            self.summary_title.configure(text="0 songs")
            self.summary_sub.configure(text="Add a folder")
            return
        artists = int(stats.get("artists", 0))
        self.summary_title.configure(text=f"{tracks:,} songs")
        self.summary_sub.configure(
            text=f"{formatting.duration_long(stats.get('seconds', 0))} \u00b7 {artists:,} artists"
        )

    # ------------------------------------------------------------------ events
    def _on_select(self, _event=None) -> None:
        if self._updating:
            return
        selection = self.folder_list.curselection()
        if not selection:
            return
        index = selection[0]
        if index >= len(self._paths):
            return
        path = self._paths[index]
        self.app.set_folder_filter(path)
        self.app.show_view("library")

    def _folder_menu(self, event) -> None:
        index = self.folder_list.nearest(event.y)
        if index < 0 or index >= len(self._paths):
            return
        path = self._paths[index]
        if path is None:
            return
        self.folder_list.selection_clear(0, "end")
        self.folder_list.selection_set(index)
        menu = tk.Menu(self, tearoff=0, bg=theme.PANEL, fg=theme.TEXT,
                       activebackground=theme.SELECT, activeforeground=theme.TEXT,
                       bd=1, relief="solid", font=theme.font(9))
        menu.add_command(label="Show in File Explorer",
                         command=lambda: self.app.reveal_path(path))
        menu.add_command(label="Rescan folder",
                         command=lambda: self.app.rescan_folder(path))
        menu.add_separator()
        menu.add_command(label="Remove folder from library",
                         command=lambda: self.app.remove_folder(path))
        try:
            menu.tk_popup(event.x_root, event.y_root)
        finally:
            menu.grab_release()
