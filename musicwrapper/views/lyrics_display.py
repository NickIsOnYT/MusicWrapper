"""Spotify-style auto-scrolling timed lyrics display widget."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk
from typing import Callable

from .. import lyrics, theme


class LyricsDisplay(ttk.Frame):
    """Auto-scrolling lyrics view with Previous / Current / Upcoming styling."""

    def __init__(
        self,
        master: tk.Misc,
        *,
        surface: str | None = None,
        on_seek_ms: Callable[[int], None] | None = None,
        empty_text: str = "No lyrics for this song",
    ) -> None:
        super().__init__(master, style="Card.TFrame")
        self._surface = surface or theme.PANEL
        self._on_seek_ms = on_seek_ms
        self._empty_text = empty_text
        self._lines: list[lyrics.LyricLine] = []
        self._active_index: int | None = None
        self._line_ranges: list[tuple[str, str]] = []
        self._scroll_after: str | None = None
        self._scroll_target: float = 0.0
        self._scroll_current: float = 0.0
        self._resize_after: str | None = None
        self._last_width = 0
        self._last_height = 0
        self._base_active_pt = 17
        self._base_muted_pt = 12
        self._configured_tags: set[str] = set()

        self.grid_rowconfigure(0, weight=1)
        self.grid_columnconfigure(0, weight=1)

        self.text = tk.Text(
            self,
            bg=self._surface,
            fg=theme.MUTED,
            bd=0,
            highlightthickness=0,
            relief="flat",
            wrap="word",
            cursor="arrow",
            padx=12,
            pady=0,
            state="disabled",
            takefocus=False,
            exportselection=False,
        )
        self.text.grid(row=0, column=0, sticky="nsew")
        self.text.bind("<Configure>", self._on_configure)
        self.text.bind("<Button-1>", self._on_click)
        self.text.bind("<MouseWheel>", self._on_mousewheel)
        self.bind("<Destroy>", self._on_destroy, add="+")

        self._configure_tags()
        self._render()

    # ------------------------------------------------------------------ public
    def set_lyrics(self, lines: list[lyrics.LyricLine]) -> None:
        ordered = lyrics.sort_lines(lines)
        if ordered == self._lines:
            return
        self._lines = ordered
        self._active_index = None
        self._render()

    def update_position(self, position_ms: int) -> None:
        if not self._lines:
            return
        new_index = lyrics.active_lyric_index(self._lines, position_ms)
        if new_index == self._active_index:
            return
        old_index = self._active_index
        self._active_index = new_index
        self._apply_active_tags(old_index, new_index)
        self._scroll_to_active(animate=True)

    def refresh_theme(self, surface: str | None = None) -> None:
        if surface is not None:
            self._surface = surface
        self.text.configure(bg=self._surface, fg=theme.MUTED)
        self._configure_tags()
        self._render()

    # ------------------------------------------------------------------ rendering
    def _scaled_sizes(self) -> tuple[int, int]:
        w = max(240, self._last_width or 420)
        h = max(160, self._last_height or 260)
        # Scale text smoothly with widget size, similar to Spotify's lyrics pane
        scale = min(max(w / 420.0, 0.85), max(h / 240.0, 0.85), 1.65)
        active_pt = max(14, min(30, int(round(17 * scale))))
        muted_pt = max(11, min(20, int(round(12.5 * scale))))
        return active_pt, muted_pt

    def _configure_tags(self) -> None:
        active_pt, muted_pt = self._scaled_sizes()
        self._base_active_pt = active_pt
        self._base_muted_pt = muted_pt
        self._configured_tags.clear()

        self.text.tag_configure(
            "empty",
            foreground=theme.MUTED,
            font=theme.font(muted_pt),
            justify="center",
        )
        self.text.tag_configure(
            "spacer",
            font=theme.font(8),
            justify="center",
        )

    def _chunk_pt(self, styles: frozenset[str], base_pt: int) -> int:
        """Resolve the font size in points for one styled text chunk."""
        for style in styles:
            if style.startswith("fs") and style[2:].isdigit():
                percent = int(style[2:])
                return max(8, min(64, int(round(base_pt * percent / 100))))
        if "large" in styles:
            return max(8, int(round(base_pt * 1.4)))
        if "small" in styles:
            return max(8, int(round(base_pt * 0.72)))
        return base_pt

    def _ensure_tag(self, name: str, *, state: str, align: str, pt: int,
                    style: str, accent: bool) -> None:
        """Create a text tag on demand for one style combination."""
        if name in self._configured_tags:
            return
        self._configured_tags.add(name)
        display = state == "active"
        family = theme.DISPLAY if display else theme.FAMILY
        fg = theme.ACCENT if accent else (
            theme.TEXT if display else theme.MUTED
        )
        if style == "b":
            font = theme.font(pt, "bold", display=display)
        elif style == "i":
            font = theme.font(pt, "italic", display=display)
        elif style == "bi":
            font = (family, max(8, pt), "bold", "italic")
        else:
            font = theme.font(pt, "normal", display=display)
        spacing = (12, 12) if display else (6, 6)
        self.text.tag_configure(
            name,
            foreground=fg,
            font=font,
            justify=align,
            spacing1=spacing[0],
            spacing3=spacing[1],
        )

    def _chunk_tag(self, state: str, align: str, styles: frozenset[str],
                   base_pt: int) -> str:
        pt = self._chunk_pt(styles, base_pt)
        bold = "bold" in styles
        italic = "italic" in styles
        style = "bi" if bold and italic else "b" if bold else "i" if italic else "n"
        accent = "accent" in styles
        name = f"lyr_{state}_{align[0]}_{pt}_{style}{'_acc' if accent else ''}"
        self._ensure_tag(name, state=state, align=align, pt=pt,
                         style=style, accent=accent)
        return name

    def _render(self) -> None:
        self._line_ranges.clear()
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")

        if not self._lines:
            self.text.insert("end", "\n\n\n" + self._empty_text, ("empty",))
            self.text.configure(state="disabled")
            return

        # Top breathing room so the first line can center nicely
        self.text.insert("end", "\n\n", ("spacer",))

        for idx, line in enumerate(self._lines):
            start = self.text.index("end-1c")
            is_active = idx == self._active_index
            state = "active" if is_active else "muted"
            base_pt = self._base_active_pt if is_active else self._base_muted_pt
            align = lyrics.line_alignment(line.text)
            base_tag = self._chunk_tag(state, align, frozenset(), base_pt)
            rows = lyrics.parse_lyric_segments(line.text)
            if not any(rows):
                self.text.insert("end", "♪", (base_tag,))
            else:
                for r_idx, row in enumerate(rows):
                    if r_idx > 0:
                        self.text.insert("end", "\n", (base_tag,))
                    if not row:
                        self.text.insert("end", " ", (base_tag,))
                        continue
                    for chunk, styles in row:
                        tags = (self._chunk_tag(state, align, styles, base_pt),)
                        self.text.insert("end", chunk, tags)
            self.text.insert("end", "\n", (base_tag,))
            end = self.text.index("end-1c")
            self._line_ranges.append((start, end))

        # Bottom breathing room so the last line can center nicely
        self.text.insert("end", "\n\n\n", ("spacer",))
        self.text.configure(state="disabled")
        self._scroll_to_active(animate=False)

    def _apply_active_tags(self, old_index: int | None,
                           new_index: int | None) -> None:
        if not self._line_ranges:
            return
        # Re-render cleanly if inline style tags need switching between active/muted
        self._render()

    # ------------------------------------------------------------------ scrolling
    def _scroll_to_active(self, *, animate: bool = True) -> None:
        if not self._line_ranges:
            return
        target_idx = 0 if self._active_index is None else self._active_index
        if target_idx < 0 or target_idx >= len(self._line_ranges):
            return
        start, end = self._line_ranges[target_idx]
        try:
            self.text.update_idletasks()
            total_lines = int(self.text.index("end-1c").split(".")[0])
            if total_lines <= 1:
                return
            dline = self.text.dlineinfo(start)
            height = max(1, self.text.winfo_height())
            # Compute target fraction so the active line sits near vertical center
            start_line = int(start.split(".")[0])
            end_line = int(end.split(".")[0])
            mid_line = (start_line + end_line) / 2.0
            frac = max(0.0, min(1.0, (mid_line - 1.0) / max(1.0, total_lines - 1.0)))
            # Offset by half the visible fraction
            first_vis, last_vis = self.text.yview()
            vis_span = max(0.05, last_vis - first_vis)
            target = max(0.0, min(max(0.0, 1.0 - vis_span), frac - vis_span * 0.42))
            if dline is not None and not animate:
                self.text.yview_moveto(target)
                self._scroll_current = target
                return
            self._scroll_target = target
            self._scroll_current = first_vis
            if not animate:
                self.text.yview_moveto(target)
                self._scroll_current = target
                return
            self._start_scroll_animation()
        except tk.TclError:
            pass

    def _start_scroll_animation(self) -> None:
        if self._scroll_after is not None:
            return
        self._step_scroll()

    def _step_scroll(self) -> None:
        self._scroll_after = None
        diff = self._scroll_target - self._scroll_current
        if abs(diff) < 0.002:
            try:
                self.text.yview_moveto(self._scroll_target)
            except tk.TclError:
                pass
            self._scroll_current = self._scroll_target
            return
        self._scroll_current += diff * 0.28
        try:
            self.text.yview_moveto(self._scroll_current)
            self._scroll_after = self.after(16, self._step_scroll)
        except tk.TclError:
            self._scroll_after = None

    # ------------------------------------------------------------------ events
    def _on_configure(self, event: tk.Event) -> None:
        w = int(getattr(event, "width", 0) or 0)
        h = int(getattr(event, "height", 0) or 0)
        if w == self._last_width and h == self._last_height:
            return
        self._last_width = w
        self._last_height = h
        if self._resize_after is not None:
            try:
                self.after_cancel(self._resize_after)
            except tk.TclError:
                pass
        self._resize_after = self.after(60, self._apply_resize)

    def _apply_resize(self) -> None:
        self._resize_after = None
        # Font sizes are derived from the widget size, so tags must be
        # rebuilt and the text re-rendered on resize.
        self._configure_tags()
        self._render()

    def _on_click(self, event: tk.Event) -> None:
        if self._on_seek_ms is None or not self._line_ranges:
            return
        try:
            index = self.text.index(f"@{event.x},{event.y}")
            clicked_line = int(index.split(".")[0])
        except (tk.TclError, ValueError):
            return
        for idx, (start, end) in enumerate(self._line_ranges):
            s_line = int(start.split(".")[0])
            e_line = int(end.split(".")[0])
            if s_line <= clicked_line <= e_line:
                self._on_seek_ms(self._lines[idx].time_ms)
                return

    def _on_mousewheel(self, event: tk.Event) -> str:
        delta = -1 if event.delta > 0 else 1
        try:
            self.text.yview_scroll(delta * 2, "units")
        except tk.TclError:
            pass
        return "break"

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        for after_id in (self._scroll_after, self._resize_after):
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._scroll_after = None
        self._resize_after = None
