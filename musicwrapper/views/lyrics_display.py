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
    ) -> None:
        super().__init__(master, style="Card.TFrame")
        self._surface = surface or theme.PANEL
        self._on_seek_ms = on_seek_ms
        self._empty_text = empty_text
        self._lines: list[lyrics.LyricLine] = []
        self._active_index: int | None = None
        self._line_ranges: list[tuple[str, str]] = []
        self._line_render: list[tuple[list, str, bool, list[str]]] = []
        self._fine_center_idx: int | None = None
        self._transitions: dict[int, dict] = {}
        self._trans_after: str | None = None
        self._scroll_after: str | None = None
        self._scroll_target: float = 0.0
        self._scroll_current: float = 0.0
        self._resize_after: str | None = None
        self._resize_fine_after: str | None = None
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
        self._scroll_to_active(animate=True)

    def refresh_theme(self, surface: str | None = None) -> None:
        if surface is not None:
            self._surface = surface
        self.text.configure(bg=self._surface, fg=theme.MUTED)
        self._configure_tags()
        self._render()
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

    def _ensure_tag(self, name: str, *, state: str, align: str, pt: int,
                    style: str, accent: bool,
                    family: str | None = None, tight: bool = False,
                    fg: str | None = None) -> None:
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
            spacing = (4, 4) if display else (2, 2)
        else:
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
        fg_part = f"_{fg[1:]}" if fg else ""
        name = (f"lyr_{state}_{align[0]}_{pt}_{style}{fam_part}"
                f"{'_t' if tight else ''}{'_acc' if accent else ''}{fg_part}")
        self._ensure_tag(name, state=state, align=align, pt=pt,
                         style=style, accent=accent, family=family,
                         tight=tight, fg=fg)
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
                row_starts.append(self.text.index("end"))
                self._line_render.append((rows, align, dehl, row_starts))
                self.text.insert("end", "♪", (note_tag,))
            else:
                for r_idx, row in enumerate(rows):
                    if r_idx > 0:
                        self.text.insert("end", "\n", (base_tag,))
                    row_starts.append(self.text.index("end"))
                    if not row:
                        self.text.insert("end", " ", (base_tag,))
                        continue
                    for chunk, styles in row:
                        tags = (self._chunk_tag(state, align, styles, base_pt,
                                                tight=tight),)
                        self.text.insert("end", chunk, tags)
                self._line_render.append((rows, align, dehl, row_starts))
            self.text.insert("end", "\n", (base_tag,))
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
                           size_pt: int | None = None,
                           note_pt: int | None = None,
                           fg: str | None = None,
                           note_fg: str | None = None) -> None:
        """Re-insert one lyric line's text with active/muted styling.

        Only the two lines whose state changed are rewritten, so the scroll
        position and surrounding lines are left completely untouched. The
        optional size/colour overrides drive the highlight transition tween.
        """
        if idx < 0 or idx >= len(self._line_ranges) or idx >= len(self._line_render):
            return
        rows, align, dehl, _row_starts = self._line_render[idx]
        start, end = self._line_ranges[idx]
        wants_active = state == "active"
        if wants_active and dehl:
            state = "muted"
        base_pt = (size_pt if size_pt is not None
                   else (self._base_active_pt if state == "active"
                         else self._base_muted_pt))
        tight = len(rows) > 1
        base_tag = self._chunk_tag(state, align, frozenset(), base_pt,
                                   tight=tight, fg=fg)

        # The stored range covers the whole display line including its
        # terminating newline, so the newline must be re-inserted as well.
        # "_rpos" tracks the insertion point (right gravity keeps it after
        # each inserted chunk).
        self.text.configure(state="normal")
        self.text.delete(start, end)
        self.text.mark_set("_rpos", start)
        if not any(rows):
            note_state = "active" if wants_active else "muted"
            note_pt = (note_pt if note_pt is not None
                       else (self._base_active_pt if wants_active
                             else self._base_muted_pt))
            note_tag = self._chunk_tag(note_state, align, frozenset(),
                                       note_pt, fg=note_fg)
            self.text.insert("_rpos", "♪", (note_tag,))
        else:
            for r_idx, row in enumerate(rows):
                if r_idx > 0:
                    self.text.insert("_rpos", "\n", (base_tag,))
                if not row:
                    self.text.insert("_rpos", " ", (base_tag,))
                    continue
                for chunk, styles in row:
                    tag = self._chunk_tag(state, align, styles, base_pt,
                                          tight=tight, fg=fg)
                    self.text.insert("_rpos", chunk, (tag,))
        self.text.insert("_rpos", "\n", (base_tag,))
        pos = self.text.index("_rpos")
        self.text.mark_unset("_rpos")
        self._line_ranges[idx] = (start, pos)
        self.text.configure(state="disabled")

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
        """Animate one line's highlight state over _TRANSITION_MS.

        ``state`` is the requested visual state ("active"/"muted"); a
        de-highlighted line keeps muted text but its ♪ note still tweens to
        the active look, matching the final rendered result.
        """
        active_pt, muted_pt = self._base_active_pt, self._base_muted_pt
        wants_active = state == "active"
        final_text = "muted" if (wants_active and dehl) else state
        # ``state`` is the target: "muted" means this line was just
        # deactivated (it looked active), "active" means it was muted.
        was_active = state == "muted"
        if dehl:
            # De-highlighted text never takes the active look; only the
            # ♪ note does.
            from_text = (muted_pt, theme.MUTED)
            to_text = (muted_pt, theme.MUTED)
        else:
            from_text = ((active_pt, theme.TEXT) if was_active
                         else (muted_pt, theme.MUTED))
            to_text = ((active_pt, theme.TEXT) if final_text == "active"
                       else (muted_pt, theme.MUTED))
        from_note = ((active_pt, theme.TEXT) if was_active
                     else (muted_pt, theme.MUTED))
        to_note = ((active_pt, theme.TEXT) if wants_active
                   else (muted_pt, theme.MUTED))
        # If a tween is already running on this line, continue from its
        # current visual values instead of snapping back to an endpoint.
        prev = self._transitions.get(idx)
        if prev is not None:
            (from_text_pt, from_note_pt) = prev["cur"]
            (from_fg, from_note_fg) = prev["cur_fg"]
            from_text = (from_text_pt, from_fg)
            from_note = (from_note_pt, from_note_fg)
        self._transitions[idx] = {
            "state": state,
            "t0": time.monotonic(),
            "text": (from_text[0], to_text[0]),
            "note": (from_note[0], to_note[0]),
            "fg": (from_text[1], to_text[1]),
            "note_fg": (from_note[1], to_note[1]),
            "cur": (from_text[0], from_note[0]),
            "cur_fg": (from_text[1], from_note[1]),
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
            size_pt = round(tr["text"][0] + (tr["text"][1] - tr["text"][0]) * e)
            note_pt = round(tr["note"][0] + (tr["note"][1] - tr["note"][0]) * e)
            fg = self._lerp_color(tr["fg"][0], tr["fg"][1], e)
            note_fg = self._lerp_color(tr["note_fg"][0], tr["note_fg"][1], e)
            tr["cur"] = (size_pt, note_pt)
            tr["cur_fg"] = (fg, note_fg)
            if t >= 1.0:
                finished.append(idx)
            else:
                self._render_lyric_line(
                    idx, tr["state"], size_pt=size_pt, note_pt=note_pt,
                    fg=fg, note_fg=note_fg,
                )
        for idx in finished:
            tr = self._transitions.pop(idx)
            self._render_lyric_line(idx, tr["state"])
        if self._transitions:
            self._trans_after = self.after(16, self._trans_tick)
        else:
            self._prune_tween_tags()

    def _prune_tween_tags(self) -> None:
        """Drop the per-frame tags created while tweening — they all carry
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
    def _center_fraction_for(self, idx: int) -> float | None:
        """Exact yview fraction that centers lyric *idx*, or None if the
        line is not currently visible (``dlineinfo`` only reports on-screen
        display lines)."""
        if idx >= len(self._line_ranges):
            return None
        start, end = self._line_ranges[idx]
        row_starts = (self._line_render[idx][3]
                      if idx < len(self._line_render) else [])
        top_idx = row_starts[0] if row_starts else start
        # The lyric's last display line ends just before its trailing
        # newline, i.e. one char before ``end`` (the next line's start).
        try:
            bot_idx = self.text.index(f"{end}-1c")
        except tk.TclError:
            bot_idx = row_starts[-1] if row_starts else end
        try:
            d_top = self.text.dlineinfo(top_idx)
            d_bot = self.text.dlineinfo(bot_idx)
        except tk.TclError:
            return None
        mid_row = (row_starts[len(row_starts) // 2]
                   if row_starts else start)
        if d_top is not None and d_bot is not None:
            # Centre the whole block: midpoint between the top edge of the
            # first display line and the bottom edge of the last one. This
            # stays correct for [L] rows and lines that wrap.
            block_cy = (d_top[1] + d_bot[1] + d_bot[3]) / 2.0
        else:
            try:
                dline = self.text.dlineinfo(mid_row)
            except tk.TclError:
                dline = None
            if dline is None:
                dline = d_top if d_top is not None else d_bot
            if dline is None:
                return None
            block_cy = dline[1] + dline[3] / 2.0
        view_h = max(1, self.text.winfo_height())
        dy = block_cy - view_h / 2.0
        first, last = self.text.yview()
        vis_span = max(0.0001, last - first)
        # yview fractions are pixel-based: vis_span == view_h / scrollable,
        # so one pixel of content movement equals vis_span / view_h fraction.
        df = dy * vis_span / view_h
        max_first = max(0.0, 1.0 - vis_span)
        return max(0.0, min(max_first, first + df))

    def _fine_center_active(self) -> None:
        """Nudge the scroll so the active line is exactly centered, using
        real pixel positions once the line is on screen."""
        idx = self._active_index
        if idx is None:
            return
        target = self._center_fraction_for(idx)
        if target is None:
            return
        try:
            first, _last = self.text.yview()
        except tk.TclError:
            return
        if abs(target - first) < 0.0005:
            return
        self._scroll_current = first
        self._scroll_target = target
        self._start_scroll_animation()

    def _scroll_to_active(self, *, animate: bool = True) -> None:
        if not self._line_ranges:
            return
        target_idx = 0 if self._active_index is None else self._active_index
        if target_idx < 0 or target_idx >= len(self._line_ranges):
            return
        start, end = self._line_ranges[target_idx]
        try:
            self.text.update_idletasks()
            # Exact pixel centering when the target line is already visible;
            # otherwise fall back to a line-count estimate and refine once
            # the animated scroll has brought the line on screen.
            target = self._center_fraction_for(target_idx)
            if target is None:
                total_lines = int(self.text.index("end-1c").split(".")[0])
                if total_lines <= 1:
                    return
                start_line = int(start.split(".")[0])
                end_line = int(end.split(".")[0])
                mid_line = (start_line + end_line) / 2.0
                frac = max(0.0, min(1.0,
                                    (mid_line - 1.0) / max(1.0, total_lines - 1.0)))
                first_vis, last_vis = self.text.yview()
                vis_span = max(0.05, last_vis - first_vis)
                target = max(0.0, min(max(0.0, 1.0 - vis_span),
                                      frac - vis_span * 0.5))
            first_vis, _last_vis = self.text.yview()
            if not animate:
                if self._scroll_after is not None:
                    try:
                        self.after_cancel(self._scroll_after)
                    except tk.TclError:
                        pass
                    self._scroll_after = None
                self._fine_center_idx = None
                self.text.yview_moveto(target)
                self._scroll_current = target
                self._fine_center_active()
                return
            self._scroll_target = target
            self._scroll_current = first_vis
            self._fine_center_idx = target_idx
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
            pending = self._fine_center_idx
            self._fine_center_idx = None
            if pending is not None:
                self._fine_center_active()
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
        self._scroll_to_active(animate=False)
        # Text relayout can still be settling right after a resize; re-check
        # the centering once it has had a moment to finish.
        if self._resize_fine_after is not None:
            try:
                self.after_cancel(self._resize_fine_after)
            except tk.TclError:
                pass
        self._resize_fine_after = self.after(150, self._fine_center_settled)

    def _fine_center_settled(self) -> None:
        self._resize_fine_after = None
        self._fine_center_active()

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
        for after_id in (self._scroll_after, self._resize_after,
                         self._resize_fine_after, self._trans_after):
            if after_id is not None:
                try:
                    self.after_cancel(after_id)
                except tk.TclError:
                    pass
        self._scroll_after = None
        self._resize_after = None
        self._resize_fine_after = None
        self._trans_after = None
