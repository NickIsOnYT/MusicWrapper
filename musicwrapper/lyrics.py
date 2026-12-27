"""Timed lyrics model, tag parser, persistence helpers, and subtitle export/import."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any, Iterable


@dataclass
class LyricLine:
    """One timed lyric entry."""

    time_ms: int
    text: str


# Supported inline tags (case-insensitive):
#   [L]              Line break (moves following text down a row)
#   [B]...[/B]       Bold text
#   [I]...[/I]       Italic text
#   [M]...[/M]       Highlighted / accent-coloured text
#   [S]...[/S]       Small text
#   [H]...[/H]       Large text
#   [FS=NN]...[/FS]  Custom font size (NN percent of the line size)
#   [FF=Name]...[/FF] Custom font family (any installed or imported font)
#   [AL] [AR] [AC]   Align the whole lyric line left / right / center
#   [D]              De-highlight: the line is not highlighted while current
TAG_HELP: tuple[tuple[str, str], ...] = (
    ("[L]", "Line break: moves the text after it down to a new row."),
    ("[B]...[/B]", "Bold: renders text in bold."),
    ("[I]...[/I]", "Italic: renders text in italics."),
    ("[M]...[/M]", "Highlight: renders text in the active accent colour."),
    ("[S]...[/S]", "Small: renders text in a smaller font size."),
    ("[H]...[/H]", "Large: renders text in a bigger font size."),
    ("[FS=NN]...[/FS]", "Font size: renders text at NN percent of the line size."),
    ("[FF=Name]...[/FF]", "Font: renders text in the named font family."),
    ("[AL]", "Align left: aligns the whole lyric line to the left."),
    ("[AR]", "Align right: aligns the whole lyric line to the right."),
    ("[AC]", "Align center: aligns the whole lyric line to the center."),
    ("[D]", "De-highlight: the line is not highlighted while it plays."),
)

_TAG_TOKEN_RE = re.compile(
    r"(\[/?(?:L|B|I|M|S|H|AL|AR|AC|D)\]|\[FS=\d+\]|\[/FS\]|\[FF=[^\]\r\n]+\]|\[/FF\])",
    re.IGNORECASE,
)
_LINE_ALIGN_RE = re.compile(r"\[/?(AL|AR|AC)\]", re.IGNORECASE)
_LINE_DEHILIGHT_RE = re.compile(r"\[/?D\]", re.IGNORECASE)
_ALIGN_VALUES = {"AL": "left", "AR": "right", "AC": "center"}
_LRC_TIME_RE = re.compile(r"\[(\d{1,3}):(\d{1,2})(?:[.:](\d{1,3}))?\]")
_SRT_TIME_RE = re.compile(
    r"(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})\s*-->\s*(\d{1,2}):(\d{2}):(\d{2})[,.](\d{3})"
)
_VTT_TIME_RE = re.compile(
    r"(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})\s*-->\s*(?:(\d{1,2}):)?(\d{2}):(\d{2})[.,](\d{3})"
)


def parse_timestamp_ms(value: str) -> int:
    """Parse a timestamp string into milliseconds.

    Accepts formats such as:
    - ``0:01.200`` or ``0.01.200`` (minutes, seconds, milliseconds)
    - ``01:02:03.450`` (hours, minutes, seconds, milliseconds)
    - ``12.345`` or ``12`` (seconds)
    - ``1:23`` (minutes, seconds)
    Raises ``ValueError`` when *value* cannot be parsed.
    """
    raw = str(value or "").strip()
    if not raw:
        raise ValueError("Empty timestamp")
    # Support M.SS.mmm (e.g. 0.01.200 from concept) as well as M:SS.mmm
    if ":" not in raw and raw.count(".") == 2:
        parts = raw.split(".")
        if all(part.isdigit() for part in parts):
            minutes, seconds, ms = int(parts[0]), int(parts[1]), _pad_ms(parts[2])
            if seconds >= 60:
                raise ValueError(f"Invalid seconds in timestamp: {raw}")
            return (minutes * 60 + seconds) * 1000 + ms

    if ":" in raw:
        main, _, frac = raw.partition(".")
        if "," in main and not frac:
            main, _, frac = raw.partition(",")
        chunks = main.split(":")
        if len(chunks) == 2:
            hours = 0
            minutes_s, seconds_s = chunks
        elif len(chunks) == 3:
            hours = int(chunks[0])
            minutes_s, seconds_s = chunks[1], chunks[2]
        else:
            raise ValueError(f"Invalid timestamp: {raw}")
        minutes = int(minutes_s)
        seconds = int(seconds_s)
        if minutes < 0 or seconds < 0 or seconds >= 60 or hours < 0:
            raise ValueError(f"Invalid timestamp: {raw}")
        ms = _pad_ms(frac) if frac else 0
        return ((hours * 3600) + (minutes * 60) + seconds) * 1000 + ms

    # Plain seconds (e.g. "12.5" or "45")
    if "," in raw:
        raw = raw.replace(",", ".")
    seconds_f = float(raw)
    if seconds_f < 0:
        raise ValueError(f"Negative timestamp: {raw}")
    return int(round(seconds_f * 1000))


def _pad_ms(frac: str) -> int:
    digits = "".join(ch for ch in frac if ch.isdigit())
    if not digits:
        return 0
    if len(digits) == 1:
        return int(digits) * 100
    if len(digits) == 2:
        return int(digits) * 10
    return int(digits[:3])


def format_timestamp_ms(ms: int, *, dot_minutes: bool = False) -> str:
    """Format milliseconds as ``M:SS.mmm`` (or ``M.SS.mmm`` when requested)."""
    total_ms = max(0, int(ms))
    total_seconds, rem_ms = divmod(total_ms, 1000)
    minutes, seconds = divmod(total_seconds, 60)
    sep = "." if dot_minutes else ":"
    return f"{minutes}{sep}{seconds:02d}.{rem_ms:03d}"


def parse_lyric_segments(text: str) -> list[list[tuple[str, frozenset[str]]]]:
    """Parse lyric text with ``[L]``, ``[B]``, ``[I]``, ``[M]``, ``[S]``,
    ``[H]``, ``[FS=NN]`` and ``[AL]``/``[AR]``/``[AC]`` tags.

    Returns a list of visual rows; each row is a list of ``(text, styles)``
    tuples where ``styles`` is a ``frozenset`` containing any of
    ``{"bold", "italic", "accent", "small", "large"}`` plus optional
    ``"fs<percent>"`` (custom font size) and ``"ff:<family>"`` (custom font
    family) entries.  Alignment tags are consumed here; use
    :func:`line_alignment` to read them per line.
    """
    raw = str(text or "").replace("\r\n", "\n").replace("\r", "\n")
    rows: list[list[tuple[str, frozenset[str]]]] = [[]]
    active_styles: set[str] = set()
    tag_map = {"B": "bold", "I": "italic", "M": "accent",
               "S": "small", "H": "large"}
    current_fs: int | None = None
    current_family: str | None = None

    def push_text(chunk: str) -> None:
        if not chunk:
            return
        extra = set()
        if current_fs is not None:
            extra.add(f"fs{current_fs}")
        if current_family:
            extra.add(f"ff:{current_family}")
        for idx, part in enumerate(chunk.split("\n")):
            if idx > 0:
                rows.append([])
            if part:
                rows[-1].append((part, frozenset(active_styles | extra)))

    pos = 0
    for match in _TAG_TOKEN_RE.finditer(raw):
        if match.start() > pos:
            push_text(raw[pos:match.start()])
        token = match.group(1).upper()
        body = token[1:-1]
        if token == "[L]":
            rows.append([])
        elif body.startswith("FS="):
            try:
                current_fs = max(10, min(500, int(body[3:])))
            except ValueError:
                current_fs = None
        elif body == "/FS":
            current_fs = None
        elif body == "/FF":
            current_family = None
        elif body.startswith("FF="):
            # Font names are case-sensitive, so read the family from the raw token.
            inner = match.group(1)[1:-1]
            current_family = inner[3:].strip() if inner[:3].upper() == "FF=" else ""
        elif body.lstrip("/") in _ALIGN_VALUES or body.lstrip("/") == "D":
            # Line-level markers; see line_alignment() / line_dehighlight().
            pass
        elif body.startswith("/"):
            style = tag_map.get(body[1:])
            if style:
                active_styles.discard(style)
        else:
            style = tag_map.get(body)
            if style:
                active_styles.add(style)
        pos = match.end()
    if pos < len(raw):
        push_text(raw[pos:])
    return rows


def line_alignment(text: str) -> str:
    """Return ``"left"``, ``"right"`` or ``"center"`` for a lyric line.

    Determined by the last ``[AL]``, ``[AR]`` or ``[AC]`` tag in *text*;
    defaults to ``"center"``.
    """
    align = "center"
    for match in _LINE_ALIGN_RE.finditer(str(text or "")):
        align = _ALIGN_VALUES[match.group(1).upper()]
    return align


def line_dehighlight(text: str) -> bool:
    """Return True when a lyric line carries a ``[D]`` de-highlight marker."""
    return bool(_LINE_DEHILIGHT_RE.search(str(text or "")))


def plain_text_from_tags(text: str) -> str:
    """Convert tagged lyric text into plain multi-line text (``[L]`` -> newline)."""
    rows = parse_lyric_segments(text)
    return "\n".join("".join(chunk for chunk, _styles in row) for row in rows)


def sort_lines(lines: Iterable[LyricLine]) -> list[LyricLine]:
    """Return a new list of lines sorted by ascending timestamp."""
    return sorted(
        (LyricLine(max(0, int(line.time_ms)), str(line.text)) for line in lines),
        key=lambda item: item.time_ms,
    )


def active_lyric_index(lines: list[LyricLine], position_ms: int) -> int | None:
    """Return the index of the active lyric at *position_ms*, or None."""
    if not lines:
        return None
    pos = max(0, int(position_ms))
    active: int | None = None
    for idx, line in enumerate(lines):
        if line.time_ms <= pos:
            active = idx
        else:
            break
    return active


def serialize_lines(lines: Iterable[LyricLine]) -> str:
    payload = [
        {"time_ms": max(0, int(line.time_ms)), "text": str(line.text)}
        for line in sort_lines(lines)
    ]
    return json.dumps(payload, ensure_ascii=False)


def deserialize_lines(raw: str | None) -> list[LyricLine]:
    if not raw:
        return []
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return []
    if not isinstance(data, list):
        return []
    result: list[LyricLine] = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            time_ms = max(0, int(item.get("time_ms", 0)))
        except (TypeError, ValueError):
            continue
        text = str(item.get("text") or "")
        result.append(LyricLine(time_ms=time_ms, text=text))
    return sort_lines(result)


def load_track_lyrics(db: Any, track: dict[str, Any] | None) -> list[LyricLine]:
    """Load saved lyrics for *track* from *db*."""
    if not track:
        return []
    raw = db.get_track_lyrics(track.get("id"), track.get("path"))
    return deserialize_lines(raw)


def save_track_lyrics(db: Any, track: dict[str, Any],
                      lines: Iterable[LyricLine]) -> list[LyricLine]:
    """Sort and persist *lines* for *track* in *db*."""
    ordered = sort_lines(lines)
    track_id = track.get("id")
    if track_id is None:
        raise ValueError("Track has no library ID")
    db.set_track_lyrics(
        int(track_id),
        str(track.get("path") or ""),
        serialize_lines(ordered),
    )
    return ordered


# ------------------------------------------------------------------ subtitle export / import
def _format_srt_time(ms: int) -> str:
    total_ms = max(0, int(ms))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d},{millis:03d}"


def _format_vtt_time(ms: int) -> str:
    total_ms = max(0, int(ms))
    hours, rem = divmod(total_ms, 3_600_000)
    minutes, rem = divmod(rem, 60_000)
    seconds, millis = divmod(rem, 1000)
    return f"{hours:02d}:{minutes:02d}:{seconds:02d}.{millis:03d}"


def _cue_end_ms(lines: list[LyricLine], index: int, duration_ms: int) -> int:
    start = lines[index].time_ms
    if index + 1 < len(lines):
        nxt = lines[index + 1].time_ms
        return max(start + 200, nxt)
    if duration_ms > start + 200:
        return duration_ms
    return start + 4000


def export_srt(lines: Iterable[LyricLine], duration_ms: int = 0) -> str:
    """Export timed lyrics to SubRip (``.srt``) subtitle format."""
    ordered = [line for line in sort_lines(lines) if line.text.strip()]
    blocks: list[str] = []
    for idx, line in enumerate(ordered, start=1):
        end_ms = _cue_end_ms(ordered, idx - 1, duration_ms)
        body = plain_text_from_tags(line.text)
        blocks.append(
            f"{idx}\n{_format_srt_time(line.time_ms)} --> {_format_srt_time(end_ms)}\n{body}"
        )
    return "\n\n".join(blocks) + ("\n" if blocks else "")


def export_vtt(lines: Iterable[LyricLine], duration_ms: int = 0) -> str:
    """Export timed lyrics to WebVTT (``.vtt``) subtitle format."""
    ordered = [line for line in sort_lines(lines) if line.text.strip()]
    blocks: list[str] = ["WEBVTT"]
    for idx, line in enumerate(ordered):
        end_ms = _cue_end_ms(ordered, idx, duration_ms)
        body = plain_text_from_tags(line.text)
        blocks.append(
            f"{_format_vtt_time(line.time_ms)} --> {_format_vtt_time(end_ms)}\n{body}"
        )
    return "\n\n".join(blocks) + "\n"


def export_lrc(lines: Iterable[LyricLine], *, title: str = "",
               artist: str = "", album: str = "") -> str:
    """Export timed lyrics to standard ``.lrc`` subtitle format."""
    ordered = sort_lines(lines)
    out: list[str] = []
    if title:
        out.append(f"[ti:{title}]")
    if artist:
        out.append(f"[ar:{artist}]")
    if album and album != "Unknown Album":
        out.append(f"[al:{album}]")
    for line in ordered:
        minutes, rem = divmod(line.time_ms, 60_000)
        seconds, millis = divmod(rem, 1000)
        centis = millis // 10
        text = line.text.replace("\r\n", "[L]").replace("\n", "[L]")
        out.append(f"[{minutes:02d}:{seconds:02d}.{centis:02d}]{text}")
    return "\n".join(out) + ("\n" if out else "")


def import_subtitles(content: str, ext: str) -> list[LyricLine]:
    """Import ``.lrc``, ``.srt``, or ``.vtt`` subtitle text into LyricLines."""
    kind = ext.lower().lstrip(".")
    if kind == "lrc":
        return _import_lrc(content)
    if kind == "srt":
        return _import_srt_or_vtt(content, _SRT_TIME_RE)
    if kind == "vtt":
        return _import_srt_or_vtt(content, _VTT_TIME_RE)
    raise ValueError(f"Unsupported subtitle format: .{kind}")


def _import_lrc(content: str) -> list[LyricLine]:
    result: list[LyricLine] = []
    for raw_line in content.splitlines():
        matches = list(_LRC_TIME_RE.finditer(raw_line))
        if not matches:
            continue
        text = raw_line[matches[-1].end():].strip()
        for m in matches:
            minutes = int(m.group(1))
            seconds = int(m.group(2))
            frac = m.group(3) or "0"
            if len(frac) == 2:
                ms = int(frac) * 10
            elif len(frac) == 1:
                ms = int(frac) * 100
            else:
                ms = int(frac[:3])
            result.append(LyricLine((minutes * 60 + seconds) * 1000 + ms, text))
    return sort_lines(result)


def _import_srt_or_vtt(content: str, pattern: re.Pattern[str]) -> list[LyricLine]:
    blocks = re.split(r"\r?\n\s*\r?\n", content.strip())
    result: list[LyricLine] = []
    for block in blocks:
        lines = [line.strip("\r") for line in block.splitlines() if line.strip()]
        if not lines or lines[0].upper().startswith("WEBVTT"):
            continue
        match = None
        body_start = 0
        for idx, line in enumerate(lines[:2]):
            m = pattern.search(line)
            if m:
                match = m
                body_start = idx + 1
                break
        if match is None:
            continue
        groups = match.groups()
        if len(groups) == 8:
            hours = int(groups[0] or 0)
            minutes = int(groups[1])
            seconds = int(groups[2])
            ms = int(groups[3])
        else:
            continue
        start_ms = ((hours * 3600) + (minutes * 60) + seconds) * 1000 + ms
        body = "[L]".join(line.strip() for line in lines[body_start:] if line.strip())
        result.append(LyricLine(start_ms, body))
    return sort_lines(result)
