"""Read and write M3U/M3U8 playlists."""

from __future__ import annotations

import os
import urllib.parse
from pathlib import Path
from typing import Any, Iterable


def _read_text(path: str | os.PathLike[str]) -> str:
    data = Path(path).read_bytes()
    for encoding in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _normalise_entry(raw: str, base: Path) -> str:
    entry = raw.strip().strip('"').strip()
    if entry.lower().startswith("file://"):
        parsed = urllib.parse.urlparse(entry)
        entry = urllib.parse.unquote(parsed.path)
        if os.name == "nt" and len(entry) >= 3 and entry[0] == "/" and entry[2] == ":":
            entry = entry[1:]
    elif "://" in entry:
        return ""
    if not entry:
        return ""
    if not os.path.isabs(entry):
        entry = os.path.join(str(base), entry)
    return os.path.normpath(os.path.abspath(os.path.expanduser(entry)))


def parse_m3u(path: str | os.PathLike[str]) -> list[str]:
    """Return absolute file paths referenced by an M3U/M3U8 playlist."""
    source = Path(path)
    base = source.parent
    paths: list[str] = []
    seen: set[str] = set()
    for line in _read_text(source).splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        entry = _normalise_entry(stripped, base)
        if not entry:
            continue
        key = os.path.normcase(entry)
        if key in seen:
            continue
        seen.add(key)
        paths.append(entry)
    return paths


def _line_text(track: dict[str, Any]) -> str:
    artist = str(track.get("artist") or "").strip()
    title = str(track.get("title") or "").strip() or Path(
        str(track.get("path") or "")
    ).stem
    if artist and artist != "Unknown Artist":
        return f"{artist} - {title}".replace("\r", " ").replace("\n", " ")
    return title.replace("\r", " ").replace("\n", " ")


def write_m3u(path: str | os.PathLike[str], tracks: Iterable[dict[str, Any]]) -> int:
    """Write tracks to an extended M3U file; returns the number written."""
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    base = target.parent
    lines = ["#EXTM3U"]
    written = 0
    for track in tracks:
        source = str(track.get("path") or "")
        if not source:
            continue
        try:
            relative = os.path.relpath(source, base)
        except ValueError:
            relative = source
        if os.path.isabs(relative):
            relative = source
        relative = relative.replace("\\", "/")
        try:
            duration = max(0, int(round(float(track.get("duration") or 0))))
        except (TypeError, ValueError):
            duration = 0
        lines.append(f"#EXTINF:{duration},{_line_text(track)}")
        lines.append(relative)
        written += 1
    target.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return written
