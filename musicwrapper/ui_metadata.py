"""Themed dialog for editing a track's tags and embedded cover art."""
from __future__ import annotations

import io
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from typing import Any, Callable

from PIL import Image, ImageOps, ImageTk

from . import artwork, config, theme, win_theme
from .ui_controls import RoundButton

SaveCallback = Callable[[dict[str, Any], bytes | None, bool], str | None]


class MetadataDialog(tk.Toplevel):
    """Edit title, artist, album, genre, year, track number and cover art."""

    def __init__(self, master: tk.Misc, track: dict[str, Any],
                 on_save: SaveCallback):
        super().__init__(master)
        self.track = track
        self.on_save = on_save
        self._art_data: bytes | None = None
        self._remove_art = False
        self._art_photo: ImageTk.PhotoImage | None = None
        self._saving = False
        self._grab_active = False

        self.withdraw()
        self.title(f"Edit metadata - {track.get('title') or 'Song'}")
        self.configure(bg=theme.BG)
        self.resizable(False, False)
        try:
            self.transient(master.winfo_toplevel())
        except tk.TclError:
            pass
        self._apply_icon()

        self.title_var = tk.StringVar(value=str(track.get("title") or ""))
        self.artist_var = tk.StringVar(value=str(track.get("artist") or ""))
        self.album_var = tk.StringVar(value=str(track.get("album") or ""))
        self.genre_var = tk.StringVar(value=str(track.get("genre") or ""))
        year = track.get("year")
        track_no = track.get("track_number")
        disc_no = track.get("disc_number")
        self.year_var = tk.StringVar(value="" if year in (None, "") else str(year))
        self.track_var = tk.StringVar(
            value="" if track_no in (None, "") else str(track_no)
        )
        self.disc_var = tk.StringVar(
            value="" if disc_no in (None, "") else str(disc_no)
        )

        self._build()
        self._show_cover(track.get("art_key"))
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.bind("<Escape>", lambda _event: self.close())
        # A grab must not survive a minimize/Show desktop, otherwise Windows can
        # leave the owner window stuck minimized behind the dialog.
        self.bind("<Map>", self._on_map, add="+")
        self.bind("<Unmap>", self._on_unmap, add="+")

        self.update_idletasks()
        self._center()
        self.deiconify()
        self.lift()
        try:
            win_theme.apply_window(self)
        except tk.TclError:
            pass
        self._acquire_grab()
        self.after(120, self._apply_native_theme)
        self.title_entry.focus_set()

    # ------------------------------------------------------------------ layout
    def _apply_icon(self) -> None:
        if config.LOGO_ICO.exists():
            try:
                self.iconbitmap(default=str(config.LOGO_ICO))
            except tk.TclError:
                pass

    def _apply_native_theme(self) -> None:
        try:
            if self.winfo_exists():
                win_theme.apply_window(self)
        except Exception:
            pass

    def _on_map(self, event) -> None:
        if event.widget is not self:
            return
        self._acquire_grab()
        # Restoring from a minimized/Show-desktop state can reset the native
        # caption colours; put them back once the window has settled.
        self.after(120, self._apply_native_theme)

    def _on_unmap(self, event) -> None:
        if event.widget is not self:
            return
        self.release_grab()

    def _acquire_grab(self) -> None:
        if self._grab_active:
            return
        try:
            self.grab_set()
            self._grab_active = True
        except tk.TclError:
            pass

    def release_grab(self) -> None:
        self._grab_active = False
        try:
            self.grab_release()
        except tk.TclError:
            pass

    def _center(self) -> None:
        parent = self.master.winfo_toplevel()
        width, height = self.winfo_reqwidth(), self.winfo_reqheight()
        try:
            x = parent.winfo_rootx() + max(0, (parent.winfo_width() - width) // 2)
            y = parent.winfo_rooty() + max(0, (parent.winfo_height() - height) // 2)
        except tk.TclError:
            x = (self.winfo_screenwidth() - width) // 2
            y = (self.winfo_screenheight() - height) // 2
        x = max(8, min(x, self.winfo_screenwidth() - width - 8))
        y = max(8, min(y, self.winfo_screenheight() - height - 8))
        self.geometry(f"+{x}+{y}")

    def _build(self) -> None:
        card = ttk.Frame(self, style="Outlined.TFrame", padding=18)
        card.pack(fill="both", expand=True, padx=16, pady=16)

        header = ttk.Frame(card, style="Card.TFrame")
        header.grid(row=0, column=0, columnspan=2, sticky="ew")
        ttk.Label(header, text="Edit metadata", style="CardTitle.TLabel").pack(
            anchor="w"
        )
        ttk.Label(
            header,
            text=("Changes are written to the audio file when supported; "
                  "otherwise they are stored in MusicWrapper."),
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(2, 12))

        form = ttk.Frame(card, style="Card.TFrame")
        form.grid(row=1, column=0, sticky="nsew", padx=(0, 18))
        form.grid_columnconfigure(1, weight=1)

        self.title_entry = self._field(form, 0, "Title", self.title_var)
        self._field(form, 1, "Artist", self.artist_var)
        self._field(form, 2, "Album", self.album_var)
        self._field(form, 3, "Genre", self.genre_var)

        numbers = ttk.Frame(form, style="Card.TFrame")
        numbers.grid(row=4, column=0, columnspan=2, sticky="ew")
        ttk.Label(numbers, text="Year", style="CardMuted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        ttk.Entry(numbers, textvariable=self.year_var, width=8,
                  justify="center").pack(side="left", padx=(0, 16))
        ttk.Label(numbers, text="Track number", style="CardMuted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        ttk.Entry(numbers, textvariable=self.track_var, width=6,
                  justify="center").pack(side="left", padx=(0, 16))
        ttk.Label(numbers, text="Disc number", style="CardMuted.TLabel").pack(
            side="left", padx=(0, 6)
        )
        ttk.Entry(numbers, textvariable=self.disc_var, width=6,
                  justify="center").pack(side="left")
        ttk.Label(
            form, text="Blank fields clear their existing tags.",
            style="CardMuted.TLabel",
        ).grid(row=5, column=0, columnspan=2, sticky="w", pady=(10, 0))

        cover = ttk.Frame(card, style="Card.TFrame")
        cover.grid(row=1, column=1, sticky="n", padx=(6, 0))
        ttk.Label(cover, text="Cover art", style="CardMuted.TLabel").pack(
            anchor="w", pady=(0, 6)
        )
        holder = tk.Frame(
            cover, bg=theme.SURFACE_3, width=124, height=124,
            highlightthickness=1, highlightbackground=theme.BORDER,
        )
        holder.pack()
        holder.pack_propagate(False)
        self.cover_label = tk.Label(holder, bg=theme.SURFACE_3, bd=0)
        self.cover_label.pack(fill="both", expand=True)
        buttons = ttk.Frame(cover, style="Card.TFrame")
        buttons.pack(fill="x", pady=(8, 0))
        RoundButton(
            buttons, text="Choose\u2026", command=self._choose_cover,
            kind="normal", surface=theme.PANEL, radius=7,
        ).pack(side="left")
        RoundButton(
            buttons, text="Remove", command=self._remove_cover,
            kind="normal", surface=theme.PANEL, radius=7,
        ).pack(side="left", padx=(6, 0))

        path = str(self.track.get("path") or "")
        ttk.Label(
            card, text=path, style="CardMuted.TLabel",
            wraplength=620, justify="left",
        ).grid(row=2, column=0, columnspan=2, sticky="w", pady=(16, 0))

        self.error_label = ttk.Label(
            card, text="", style="CardMuted.TLabel", foreground=theme.RED,
            wraplength=620, justify="left",
        )
        self.error_label.grid(row=3, column=0, columnspan=2, sticky="w",
                              pady=(8, 0))

        actions = ttk.Frame(card, style="Card.TFrame")
        actions.grid(row=4, column=0, columnspan=2, sticky="ew", pady=(14, 0))
        RoundButton(
            actions, text="Clear metadata", command=self._clear_metadata,
            kind="normal", surface=theme.PANEL, radius=8,
        ).pack(side="left")
        RoundButton(
            actions, text="Cancel", command=self.close, kind="normal",
            surface=theme.PANEL, radius=8,
        ).pack(side="right")
        self.save_button = RoundButton(
            actions, text="Save changes", command=self._save, kind="accent",
            surface=theme.PANEL, radius=8,
        )
        self.save_button.pack(side="right", padx=(0, 8))

    def _field(self, parent: ttk.Frame, row: int, label: str,
               var: tk.StringVar) -> ttk.Entry:
        ttk.Label(parent, text=label, style="CardMuted.TLabel").grid(
            row=row, column=0, sticky="w", pady=(0, 7)
        )
        entry = ttk.Entry(parent, textvariable=var, width=40)
        entry.grid(row=row, column=1, sticky="ew", pady=(0, 7))
        return entry

    # ------------------------------------------------------------------ cover
    def _show_cover(self, art_key: str | None) -> None:
        photo = artwork.cover_photo(art_key, 120, self.cover_label)
        self._art_photo = photo
        self.cover_label.configure(image=photo)

    def _preview_bytes(self, data: bytes) -> ImageTk.PhotoImage:
        background = theme.SURFACE_3
        with Image.open(io.BytesIO(data)) as source:
            source = ImageOps.exif_transpose(source).convert("RGB")
            image = ImageOps.fit(source, (120, 120), Image.LANCZOS)
        image = artwork.rounded(
            image, artwork.radius_for(120, 0.12), background
        )
        return ImageTk.PhotoImage(image)

    def _choose_cover(self) -> None:
        path = filedialog.askopenfilename(
            parent=self,
            title="Choose cover art",
            filetypes=[
                ("Images", "*.jpg *.jpeg *.png *.webp *.gif *.bmp"),
                ("All files", "*.*"),
            ],
        )
        if not path:
            return
        try:
            with open(path, "rb") as handle:
                data = handle.read()
            from .metadata import image_mime
            image_mime(data)
            photo = self._preview_bytes(data)
        except Exception as exc:
            self.error_label.configure(text=str(exc))
            return
        self._art_data = data
        self._remove_art = False
        self._art_photo = photo
        self.cover_label.configure(image=photo)
        self.error_label.configure(text="")

    def _remove_cover(self) -> None:
        self._art_data = None
        self._remove_art = True
        photo = artwork.cover_photo(None, 120, self.cover_label)
        self._art_photo = photo
        self.cover_label.configure(image=photo)
        self.error_label.configure(text="")

    # ------------------------------------------------------------------ actions
    def _save(self) -> None:
        if self._saving:
            return
        year_text = self.year_var.get().strip()
        track_text = self.track_var.get().strip()
        disc_text = self.disc_var.get().strip()
        if year_text:
            if not year_text.isdigit() or not 1 <= int(year_text) <= 9999:
                self.error_label.configure(text="Year must be a number from 1 to 9999.")
                return
        if track_text:
            if not track_text.isdigit() or int(track_text) < 0:
                self.error_label.configure(text="Track number must be a whole number.")
                return
        if disc_text:
            if not disc_text.isdigit() or int(disc_text) < 0:
                self.error_label.configure(text="Disc number must be a whole number.")
                return
        values = {
            "title": self.title_var.get().strip(),
            "artist": self.artist_var.get().strip(),
            "album": self.album_var.get().strip(),
            "genre": self.genre_var.get().strip(),
            "year": int(year_text) if year_text else None,
            "track_number": int(track_text) if track_text else None,
            "disc_number": int(disc_text) if disc_text else None,
        }
        self._commit(values, self._art_data, self._remove_art)

    def _clear_metadata(self) -> None:
        if self._saving:
            return
        confirmed = messagebox.askyesno(
            "Clear metadata",
            "Clear all tags and cover art for this song?",
            parent=self,
        )
        if not confirmed:
            return
        self._commit(
            {
                "title": "",
                "artist": "",
                "album": "",
                "genre": "",
                "year": None,
                "track_number": None,
                "disc_number": None,
            },
            None,
            True,
        )

    def _commit(self, values: dict[str, Any], art_data: bytes | None,
                remove_art: bool) -> None:
        self.error_label.configure(text="")
        self._saving = True
        self.save_button.state(["disabled"])
        try:
            error = self.on_save(values, art_data, remove_art)
        finally:
            self._saving = False
            try:
                if self.winfo_exists():
                    self.save_button.state(["!disabled"])
            except tk.TclError:
                pass
        if error:
            try:
                self.error_label.configure(text=error)
            except tk.TclError:
                pass
            return
        self.close()

    def close(self) -> None:
        self.release_grab()
        try:
            self.destroy()
        except tk.TclError:
            pass
