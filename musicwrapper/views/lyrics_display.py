"""Spotify-style auto-scrolling timed lyrics display widget."""
from __future__ import annotations

import re
import time
import tkinter as tk
import zlib
from tkinter import font as tkfont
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
        animations_enabled: bool = True,
    ) -> None:
        super().__init__(master, style="Card.TFrame")
        self._surface = surface or theme.PANEL
        self._on_seek_ms = on_seek_ms
        self._empty_text = empty_text
        self._animations_enabled = bool(animations_enabled)
        self._lines: list[lyrics.LyricLine] = []
        self._active_index: int | None = None
        self._line_ranges: list[tuple[str, str]] = []
        self._line_render: list[tuple[list, str, bool, list[str]]] = []
        self._transitions: dict[int, dict] = {}
        self._trans_after: str | None = None
        self._scroll_after: str | None = None
        self._scroll_target: float = 0.0
        self._scroll_current: float = 0.0
        self._scroll_anim_idx: int | None = None
        self._scroll_start_px: float | None = None
        self._scroll_start_time = 0.0
        self._scroll_duration = 0.0
        self._scroll_last_px: float | None = None
        self._resize_after: str | None = None
        self._recenter_after: str | None = None
        self._recenter_retries = 0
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
        self._scroll_to_active(animate=False)

    def update_position(self, position_ms: int) -> None:
        if not self._lines:
            return
        new_index = lyrics.active_lyric_index(self._lines, position_ms)
        if new_index == self._active_index:
            return
        old_index = self._active_index
        self._active_index = new_index
        self._apply_active_tags(old_index, new_index)
        self._scroll_to_active(animate=self._animations_enabled)

    def recenter(self) -> None:
        """Scroll the active lyric back to center once the widget has been
        re-shown and its geometry has settled."""
        if self._recenter_after is not None:
            try:
                self.after_cancel(self._recenter_after)
            except tk.TclError:
                pass
            self._recenter_after = None
        self._recenter_retries = 0
        self._recenter_after = self.after_idle(self._do_recenter)

    def _do_recenter(self) -> None:
        self._recenter_after = None
        if self._viewport_ready():
            self._recenter_retries = 0
            self._scroll_to_active(animate=False)
            return
        # Geometry may not have settled yet right after grid(); retry a
        # few times, then give up (widget may legitimately be hidden).
        self._recenter_retries += 1
        if self._recenter_retries <= 10:
            self._recenter_after = self.after(50, self._do_recenter)

    def refresh_theme(self, surface: str | None = None) -> None:
        if surface is not None:
            self._surface = surface
        self.text.configure(bg=self._surface, fg=theme.MUTED)
        self._configure_tags()
        self._render()
        self._scroll_to_active(animate=False)

    def set_animations_enabled(self, enabled: bool) -> None:
        """Enable or disable smooth lyric scrolling and colour fades."""
        enabled = bool(enabled)
        if enabled == self._animations_enabled:
            return
        self._animations_enabled = enabled
        if enabled:
            return
        if self._trans_after is not None:
            try:
                self.after_cancel(self._trans_after)
            except tk.TclError:
                pass
            self._trans_after = None
        transitions = list(self._transitions.items())
        self._transitions.clear()
        for idx, tr in transitions:
            self._render_lyric_line(idx, tr["state"])
        if transitions:
            self._prune_tween_tags()
        if self._scroll_after is not None:
            try:
                self.after_cancel(self._scroll_after)
            except tk.TclError:
                pass
            self._scroll_after = None
        self._scroll_to_active(animate=False)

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
            return max(8, int(round(base_pt * 1.7)))
        if "small" in styles:
            return max(8, int(round(base_pt * 0.72)))
        return base_pt

    @staticmethod
    def _is_small_style(styles: frozenset[str]) -> bool:
        return (
            "small" in styles
            and "large" not in styles
            and not any(style.startswith("fs") for style in styles)
        )

    def _row_newline_styles(
        self, row: list[tuple[str, frozenset[str]]], base_pt: int
    ) -> frozenset[str]:
        """Pick the largest font style in *row* for its newline tag.

        Tk sizes a display line from all characters on it, including its
        trailing newline. Using the row's own largest style keeps small
        text rows from inheriting the full-size blank space.
        """
        if not row:
            return frozenset()
        best_styles = row[0][1]
        best_pt = self._chunk_pt(best_styles, base_pt)
        for _chunk, styles in row[1:]:
            pt = self._chunk_pt(styles, base_pt)
            if pt > best_pt:
                best_pt = pt
                best_styles = styles
        return best_styles

    def _ensure_tag(self, name: str, *, state: str, align: str, pt: int,
                    style: str, accent: bool,
                    family: str | None = None, tight: bool = False,
                    small: bool = False, fg: str | None = None) -> None:
        """Create a text tag on demand for one style combination."""
        if name in self._configured_tags:
            return
        self._configured_tags.add(name)
        display = state == "active"
        fg = theme.ACCENT if accent else (
            fg or (theme.TEXT if display else theme.MUTED)
        )
        bold = style in ("b", "bi")
        italic = style in ("i", "bi")
        if family:
            try:
                if family not in tkfont.families(self):
                    family = None
            except tk.TclError:
                family = None
        if family:
            sized = max(1, round(pt * theme.FONT_SCALE / 100))
            if bold and italic:
                font = (family, sized, "bold", "italic")
            elif bold:
                font = (family, sized, "bold")
            elif italic:
                font = (family, sized, "normal", "italic")
            else:
                font = (family, sized)
        elif style == "b":
            font = theme.font(pt, "bold", display=display)
        elif style == "i":
            font = theme.font(pt, "italic", display=display)
        elif style == "bi":
            font = (theme.DISPLAY if display else theme.FAMILY,
                    max(8, pt), "bold", "italic")
        else:
            font = theme.font(pt, "normal", display=display)
        if tight:
            spacing = ((2, 2) if small else (4, 4)) if display else (
                (1, 1) if small else (2, 2)
            )
        else:
            spacing = ((6, 6) if small else (12, 12)) if display else (
                (3, 3) if small else (6, 6)
            )
        self.text.tag_configure(
            name,
            foreground=fg,
            font=font,
            justify=align,
            spacing1=spacing[0],
            spacing3=spacing[1],
        )

    def _chunk_tag(self, state: str, align: str, styles: frozenset[str],
                   base_pt: int, tight: bool = False,
                   fg: str | None = None) -> str:
        pt = self._chunk_pt(styles, base_pt)
        bold = "bold" in styles
        italic = "italic" in styles
        style = "bi" if bold and italic else "b" if bold else "i" if italic else "n"
        accent = "accent" in styles
        family = next((s[3:] for s in styles if s.startswith("ff:")), None)
        fam_part = ""
        if family:
            safe = re.sub(r"[^0-9A-Za-z]+", "_", family).strip("_")
            crc = zlib.crc32(family.encode("utf-8", "replace")) & 0xFFFF
            fam_part = f"_{safe[:24]}_{crc:04x}"
        small = self._is_small_style(styles)
        fg_part = f"_{fg[1:]}" if fg else ""
        name = (f"lyr_{state}_{align[0]}_{pt}_{style}{fam_part}"
                f"{'_t' if tight else ''}{'_sm' if small else ''}"
                f"{'_acc' if accent else ''}{fg_part}")
        self._ensure_tag(name, state=state, align=align, pt=pt,
                         style=style, accent=accent, family=family,
                         tight=tight, small=small, fg=fg)
        return name

    def _render(self) -> None:
        self._line_ranges.clear()
        self._line_render.clear()
        self._transitions.clear()
        if self._trans_after is not None:
            try:
                self.after_cancel(self._trans_after)
            except tk.TclError:
                pass
            self._trans_after = None
        # delete/reinsert resets the text widget's scroll offset to the top,
        # so remember it and restore afterwards to keep scrolling smooth.
        try:
            prev_scroll = float(self.text.yview()[0])
        except (tk.TclError, ValueError, TypeError):
            prev_scroll = None
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")

        if not self._lines:
            self.text.insert("end", "\n\n\n" + self._empty_text, ("empty",))
            self._restore_scroll(prev_scroll)
            self.text.configure(state="disabled")
            return

        # Top breathing room so the first line can center nicely
        self.text.insert("end", "\n\n", ("spacer",))

        for idx, line in enumerate(self._lines):
            start = self.text.index("end-1c")
            is_active = idx == self._active_index
            dehl = lyrics.line_dehighlight(line.text)
            state = "active" if (is_active and not dehl) else "muted"
            base_pt = self._base_active_pt if state == "active" else self._base_muted_pt
            align = lyrics.line_alignment(line.text)
            rows = lyrics.parse_lyric_segments(line.text)
            tight = len(rows) > 1
            base_tag = self._chunk_tag(state, align, frozenset(), base_pt,
                                       tight=tight)
            row_starts: list[str] = []
            if not any(rows):
                # The placeholder note keeps the active (highlighted) style
                # even on [D] de-highlighted lines.
                note_state = "active" if is_active else "muted"
                note_pt = (self._base_active_pt if is_active
                           else self._base_muted_pt)
                note_tag = self._chunk_tag(note_state, align, frozenset(),
                                           note_pt)
                row_starts.append(self.text.index("end-1c"))
                self._line_render.append((rows, align, dehl, row_starts))
                self.text.insert("end", "♪", (note_tag,))
                self.text.insert("end", "\n", (base_tag,))
            else:
                for row in rows:
                    row_starts.append(self.text.index("end-1c"))
                    row_styles = self._row_newline_styles(row, base_pt)
                    row_tag = self._chunk_tag(state, align, row_styles,
                                              base_pt, tight=tight)
                    if not row:
                        self.text.insert("end", " ", (row_tag,))
                    else:
                        for chunk, styles in row:
                            tags = (self._chunk_tag(
                                state, align, styles, base_pt, tight=tight
                            ),)
                            self.text.insert("end", chunk, tags)
                    self.text.insert("end", "\n", (row_tag,))
                self._line_render.append((rows, align, dehl, row_starts))
            end = self.text.index("end-1c")
            self._line_ranges.append((start, end))

        # Bottom breathing room so the last line can center nicely
        self.text.insert("end", "\n\n\n", ("spacer",))
        self._restore_scroll(prev_scroll)
        self.text.configure(state="disabled")

    def _restore_scroll(self, fraction: float | None) -> None:
        if fraction is None:
            return
        try:
            self.text.yview_moveto(fraction)
        except tk.TclError:
            pass

    def _render_lyric_line(self, idx: int, state: str, *,
                           fg: str | None = None,
                           note_fg: str | None = None) -> None:
        """Re-insert one lyric line's text with active/muted styling.

        Only the two lines whose state changed are rewritten, so the scroll
        position and surrounding lines are left completely untouched. The
        optional colour overrides drive the highlight transition tween.
        """
        if idx < 0 or idx >= len(self._line_ranges) or idx >= len(self._line_render):
            return
        rows, align, dehl, _row_starts = self._line_render[idx]
        start, end = self._line_ranges[idx]
        wants_active = state == "active"
        if wants_active and dehl:
            state = "muted"
        base_pt = (self._base_active_pt if state == "active"
                   else self._base_muted_pt)
        tight = len(rows) > 1
        base_tag = self._chunk_tag(state, align, frozenset(), base_pt,
                                   tight=tight, fg=fg)

        # The stored range covers the whole display line including its
        # terminating newline, so the newline must be re-inserted as well.
        # "_rpos" tracks the insertion point (right gravity keeps it after
        # each inserted chunk).
        # Remember the viewport's absolute pixel offset rather than its
        # yview fraction. Changing this line between active/muted sizes
        # changes the total content height, so restoring a fraction makes
        # the text visibly hop even though the scrollbar looks unchanged.
        try:
            self.text.update_idletasks()
            self._refresh_text_metrics()
            prev_first, _prev_last = self.text.yview()
            prev_total = self._raw_y_pixels("end")
            prev_top_px = prev_first * prev_total if prev_total > 0 else None
        except tk.TclError:
            prev_top_px = None
        self.text.configure(state="normal")
        self.text.delete(start, end)
        self.text.mark_set("_rpos", start)
        if not any(rows):
            note_state = "active" if wants_active else "muted"
            note_pt = (self._base_active_pt if wants_active
                       else self._base_muted_pt)
            note_tag = self._chunk_tag(note_state, align, frozenset(),
                                       note_pt, fg=note_fg)
            self.text.insert("_rpos", "♪", (note_tag,))
            self.text.insert("_rpos", "\n", (base_tag,))
        else:
            for row in rows:
                row_styles = self._row_newline_styles(row, base_pt)
                row_tag = self._chunk_tag(state, align, row_styles, base_pt,
                                          tight=tight, fg=fg)
                if not row:
                    self.text.insert("_rpos", " ", (row_tag,))
                else:
                    for chunk, styles in row:
                        tag = self._chunk_tag(state, align, styles, base_pt,
                                              tight=tight, fg=fg)
                        self.text.insert("_rpos", chunk, (tag,))
                self.text.insert("_rpos", "\n", (row_tag,))
        pos = self.text.index("_rpos")
        self.text.mark_unset("_rpos")
        self._line_ranges[idx] = (start, pos)
        self.text.configure(state="disabled")
        if prev_top_px is not None:
            try:
                self.text.update_idletasks()
                self._refresh_text_metrics()
                new_total = self._raw_y_pixels("end")
                if new_total > 0:
                    self.text.yview_moveto(prev_top_px / new_total)
            except tk.TclError:
                pass

    _TRANSITION_MS = 180

    @staticmethod
    def _hex_to_rgb(value: str) -> tuple[int, int, int]:
        value = value.lstrip("#")
        return tuple(int(value[i:i + 2], 16) for i in (0, 2, 4))  # type: ignore[return-value]

    @staticmethod
    def _lerp_color(a: str, b: str, t: float) -> str:
        ca, cb = LyricsDisplay._hex_to_rgb(a), LyricsDisplay._hex_to_rgb(b)
        mixed = tuple(round(ca[i] + (cb[i] - ca[i]) * t) for i in range(3))
        return "#{:02x}{:02x}{:02x}".format(*mixed)

    def _start_line_transition(self, idx: int, state: str,
                               dehl: bool) -> None:
        """Animate one line's highlight colour over _TRANSITION_MS.

        ``state`` is the requested visual state ("active"/"muted"). The
        size/style snaps to the final look immediately - tweening the font
        size made lines re-wrap mid-animation - and only the foreground
        colour fades. A de-highlighted line keeps muted text but its ♪
        note still fades to the active colour, matching the final render.
        """
        if not self._animations_enabled:
            self._transitions.pop(idx, None)
            self._render_lyric_line(idx, state)
            return
        wants_active = state == "active"
        was_active = state == "muted"
        if dehl:
            # De-highlighted text never takes the active look.
            from_text_fg = to_text_fg = theme.MUTED
        else:
            from_text_fg = theme.TEXT if was_active else theme.MUTED
            to_text_fg = theme.TEXT if wants_active else theme.MUTED
        from_note_fg = theme.TEXT if was_active else theme.MUTED
        to_note_fg = theme.TEXT if wants_active else theme.MUTED
        # If a tween is already running on this line, continue from its
        # current colour instead of snapping back to an endpoint.
        prev = self._transitions.get(idx)
        if prev is not None:
            from_text_fg, from_note_fg = prev["cur"]
        # Apply the final size/style right away so wrapping settles before
        # the colour fade begins, but paint the "from" colours so the fade
        # has somewhere to start from.
        self._render_lyric_line(idx, state, fg=from_text_fg,
                                note_fg=from_note_fg)
        self._transitions[idx] = {
            "state": state,
            "t0": time.monotonic(),
            "fg": (from_text_fg, to_text_fg),
            "note_fg": (from_note_fg, to_note_fg),
            "cur": (from_text_fg, from_note_fg),
        }
        self._start_transition_tick()

    def _start_transition_tick(self) -> None:
        if self._trans_after is None:
            self._trans_after = self.after(16, self._trans_tick)

    def _trans_tick(self) -> None:
        self._trans_after = None
        if not self._transitions:
            return
        now = time.monotonic()
        finished: list[int] = []
        for idx, tr in list(self._transitions.items()):
            t = min(1.0, (now - tr["t0"]) / (self._TRANSITION_MS / 1000.0))
            e = 1.0 - (1.0 - t) ** 3  # ease-out cubic
            fg = self._lerp_color(tr["fg"][0], tr["fg"][1], e)
            note_fg = self._lerp_color(tr["note_fg"][0], tr["note_fg"][1], e)
            tr["cur"] = (fg, note_fg)
            if t >= 1.0:
                finished.append(idx)
            else:
                self._render_lyric_line(idx, tr["state"], fg=fg,
                                        note_fg=note_fg)
        for idx in finished:
            tr = self._transitions.pop(idx)
            self._render_lyric_line(idx, tr["state"])
        if self._transitions:
            self._trans_after = self.after(16, self._trans_tick)
        else:
            self._prune_tween_tags()

    def _prune_tween_tags(self) -> None:
        """Drop the per-frame tags created while tweening - they all carry
        a trailing ``_rrggbb`` foreground suffix that canonical tags never
        have."""
        for name in list(self._configured_tags):
            if re.search(r"_[0-9a-f]{6}$", name):
                self._configured_tags.discard(name)
                try:
                    self.text.tag_delete(name)
                except tk.TclError:
                    pass

    def _apply_active_tags(self, old_index: int | None,
                           new_index: int | None) -> None:
        if not self._line_ranges:
            return
        for idx, state in ((old_index, "muted"), (new_index, "active")):
            if idx is None or idx >= len(self._line_render):
                continue
            dehl = self._line_render[idx][2]
            self._start_line_transition(idx, state, dehl)

    # ------------------------------------------------------------------ scrolling
    _SCROLL_FRAME_MS = 16
    _SCROLL_MIN_DURATION = 0.16
    _SCROLL_MAX_DURATION = 0.34

    def _refresh_text_metrics(self) -> None:
        """Force Tk to realize wrapped display lines everywhere.

        ``count -ypixels -update`` alone can keep stale offsets for tall
        wrapped lines that have not been laid out on screen yet; counting
        display lines first settles the full layout.
        """
        try:
            self.text.count("1.0", "end", "displaylines", "update")
        except tk.TclError:
            pass

    def _raw_y_pixels(self, index: str) -> int:
        value = self.text.count("1.0", index, "ypixels", "update")
        if isinstance(value, (tuple, list)):
            value = value[0] if value else 0
        return int(value or 0)

    def _y_pixels(self, index: str) -> int:
        """Return the vertical pixel offset of *index* from the text start."""
        self._refresh_text_metrics()
        return self._raw_y_pixels(index)

    def _center_metrics_for(self, idx: int) -> tuple[float, int] | None:
        """Return ``(target_top_px, total_px)`` for centering lyric *idx*.

        Tk's ypixels count works for offscreen lines and for blocks taller
        than the viewport, unlike dlineinfo which only measures visible
        lines. Blocks taller than the viewport align their first row near
        the top so the start of the lyric is readable.
        """
        if idx < 0 or idx >= len(self._line_ranges):
            return None
        try:
            self.text.update_idletasks()
            self._refresh_text_metrics()
            start, end = self._line_ranges[idx]
            total = self._raw_y_pixels("end")
            top = self._raw_y_pixels(start)
            bottom = self._raw_y_pixels(end)
            view_h = max(1, self.text.winfo_height())
        except tk.TclError:
            return None
        if total <= 0:
            return None
        height = max(1, bottom - top)
        if height >= view_h:
            target_top = top - 12.0
        else:
            target_top = top + height / 2.0 - view_h / 2.0
        max_top = max(0.0, total - view_h)
        target_top = max(0.0, min(max_top, target_top))
        return target_top, total

    def _center_fraction_for(self, idx: int) -> float | None:
        """Exact yview fraction that centers lyric *idx*'s whole block."""
        metrics = self._center_metrics_for(idx)
        if metrics is None:
            return None
        target_top, total = metrics
        return target_top / total

    def _viewport_ready(self) -> bool:
        """True when the text widget has real, settled geometry.

        While hidden or mid-relayout ``yview`` can transiently report the
        whole content as visible (span ≈ 1), which would collapse any scroll
        target to 0 and fling the lyrics back to the top.
        """
        try:
            if not self.text.winfo_ismapped():
                return False
            if self.text.winfo_height() < 20:
                return False
            first, last = self.text.yview()
        except tk.TclError:
            return False
        return (last - first) <= 0.98

    def _cancel_scroll_animation(self) -> None:
        if self._scroll_after is not None:
            try:
                self.after_cancel(self._scroll_after)
            except tk.TclError:
                pass
        self._scroll_after = None
        self._scroll_anim_idx = None
        self._scroll_start_px = None
        self._scroll_last_px = None

    def _scroll_to_active(self, *, animate: bool = True) -> None:
        if not self._animations_enabled:
            animate = False
        if not self._line_ranges or not self._viewport_ready():
            return
        target_idx = 0 if self._active_index is None else self._active_index
        if target_idx < 0 or target_idx >= len(self._line_ranges):
            return
        try:
            metrics = self._center_metrics_for(target_idx)
            if metrics is None:
                return
            target_px, total = metrics
            target = target_px / total
            first_vis, _last_vis = self.text.yview()
            if not animate:
                self._cancel_scroll_animation()
                self.text.yview_moveto(target)
                self._scroll_current = target
                self._scroll_target = target
                return
            if abs(target_px - first_vis * total) < 0.75:
                self._cancel_scroll_animation()
                self._scroll_current = target
                self._scroll_target = target
                return
            if self._scroll_after is not None:
                try:
                    self.after_cancel(self._scroll_after)
                except tk.TclError:
                    pass
                self._scroll_after = None
            self._scroll_anim_idx = target_idx
            self._scroll_start_px = None
            self._scroll_last_px = None
            self._scroll_current = first_vis
            self._scroll_target = target
            # Wait one frame so pending layout/fade work settles before
            # measuring the starting point.
            self._scroll_after = self.after(
                self._SCROLL_FRAME_MS, self._step_scroll
            )
        except tk.TclError:
            self._scroll_after = None

    @staticmethod
    def _ease_scroll(t: float) -> float:
        """Smooth ease-in-out curve: zero velocity at both ends."""
        t = max(0.0, min(1.0, t))
        return t * t * (3.0 - 2.0 * t)

    def _step_scroll(self) -> None:
        self._scroll_after = None
        idx = self._scroll_anim_idx
        if idx is None:
            idx = self._active_index
        if idx is None:
            idx = 0
        if not self._viewport_ready():
            return
        try:
            metrics = self._center_metrics_for(idx)
            if metrics is None:
                return
            target_px, total = metrics
            first_vis, _last_vis = self.text.yview()
            current_px = first_vis * total
            now = time.monotonic()
            if self._scroll_start_px is None:
                self._scroll_start_px = current_px
                self._scroll_start_time = now
                distance = abs(target_px - current_px)
                self._scroll_duration = max(
                    self._SCROLL_MIN_DURATION,
                    min(self._SCROLL_MAX_DURATION,
                        0.10 + distance / 1100.0),
                )
            elapsed = now - self._scroll_start_time
            t = min(1.0, elapsed / max(0.001, self._scroll_duration))
            if t >= 1.0 or abs(target_px - current_px) < 0.75:
                self.text.yview_moveto(target_px / total)
                self._scroll_current = target_px / total
                self._scroll_target = target_px / total
                self._scroll_anim_idx = None
                self._scroll_start_px = None
                self._scroll_last_px = None
                return
            eased = self._ease_scroll(t)
            desired_px = (
                self._scroll_start_px
                + (target_px - self._scroll_start_px) * eased
            )
            # Keep the motion monotonic even if a fade tick nudges the
            # measured target by a pixel.
            if self._scroll_last_px is not None:
                if target_px >= self._scroll_start_px:
                    desired_px = max(self._scroll_last_px, desired_px)
                else:
                    desired_px = min(self._scroll_last_px, desired_px)
            self._scroll_last_px = desired_px
            self._scroll_current = desired_px / total
            self._scroll_target = target_px / total
            self.text.yview_moveto(self._scroll_current)
            self._scroll_after = self.after(
                self._SCROLL_FRAME_MS, self._step_scroll
            )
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
        self._scroll_to_active(animate=False)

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
        self._cancel_scroll_animation()
        try:
            self.text.yview_scroll(delta * 2, "units")
        except tk.TclError:
            pass
        return "break"

    def _on_destroy(self, event: tk.Event) -> None:
        if event.widget is not self:
            return
        for after_id in (self._scroll_after, self._resize_after,
                         self._trans_after, self._recenter_after):
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._scroll_after = None
        self._resize_after = None
        self._trans_after = None
        self._recenter_after = None
