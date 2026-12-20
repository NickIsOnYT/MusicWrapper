"""Audio metadata extraction, artwork caching and recursive folder scanning."""
from __future__ import annotations

import base64
from collections import OrderedDict
import hashlib
import io
import os
import re
import shutil
import subprocess
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator

from mutagen import File as MutagenFile
from PIL import Image

from . import config

try:  # pragma: no cover - platform dependent
    from mutagen.flac import Picture as FlacPicture
except Exception:  # pragma: no cover
    FlacPicture = None  # type: ignore[assignment]

try:  # pragma: no cover - optional mutagen internals
    from mutagen.mp4 import MP4, MP4Cover
except Exception:  # pragma: no cover
    MP4 = None  # type: ignore[assignment]
    MP4Cover = None  # type: ignore[assignment]

try:  # pragma: no cover - optional mutagen internals
    from mutagen.oggvorbis import OggVorbis
    from mutagen.oggopus import OggOpus
except Exception:  # pragma: no cover
    OggVorbis = None  # type: ignore[assignment]
    OggOpus = None  # type: ignore[assignment]

try:  # pragma: no cover - optional mutagen internals
    from mutagen.asf import ASF
except Exception:  # pragma: no cover
    ASF = None  # type: ignore[assignment]

try:  # pragma: no cover - optional mutagen internals
    from mutagen.id3 import (
        APIC, ID3, PictureType, TALB, TCON, TDRC, TIT2, TPE1, TPOS, TRCK,
    )
except Exception:  # pragma: no cover
    APIC = ID3 = PictureType = None  # type: ignore[assignment]
    TALB = TCON = TDRC = TIT2 = TPE1 = TPOS = TRCK = None  # type: ignore[assignment]

_COVER_NAMES = ("cover", "folder", "front", "album", "artwork", "albumart", "cover_art")
_COVER_EXTS = (".jpg", ".jpeg", ".png", ".webp", ".bmp")
_sibling_art_lock = threading.RLock()
# folder -> (folder_mtime, cover_path, cover_mtime_ns, art_key)
_sibling_art_cache: OrderedDict[
    str, tuple[float, str | None, int | None, str | None]
] = OrderedDict()
_SIBLING_CACHE_LIMIT = 512


def clear_sibling_art_cache() -> None:
    with _sibling_art_lock:
        _sibling_art_cache.clear()


def clean(value: Any) -> str:
    if value is None:
        return ""
    if isinstance(value, (list, tuple)):
        value = value[0] if value else ""
    text = str(value).replace("\x00", " ")
    return re.sub(r"\s+", " ", text).strip()


def _first(tags: Any, key: str) -> str:
    if not tags:
        return ""
    try:
        return clean(tags.get(key))
    except Exception:
        return ""


def _id3_value(tags: Any, key: str) -> str:
    try:
        frame = tags.get(key)
        if frame is None:
            return ""
        text = getattr(frame, "text", frame)
        return clean(text)
    except Exception:
        return ""


def _raw_tag(audio: Any, keys: tuple[str, ...]) -> str:
    """Read ID3/other raw tag frames when the easy reader has nothing."""
    tags = getattr(audio, "tags", None) if audio is not None else None
    if tags is None:
        return ""
    for key in keys:
        value = _id3_value(tags, key)
        if value:
            return value
    return ""


def art_cache_path(key: str) -> Path:
    return config.ART_CACHE_DIR / f"{key}.img"


def _store_art(data: bytes | None) -> str | None:
    if not data or len(data) < 128:
        return None
    key = hashlib.sha1(data).hexdigest()
    target = art_cache_path(key)
    if not target.exists():
        try:
            target.write_bytes(data)
        except OSError:
            return None
    return key


def _embedded_art(audio: Any) -> bytes | None:
    if audio is None:
        return None
    try:
        pictures = getattr(audio, "pictures", None)
        if pictures:
            return pictures[0].data
    except Exception:
        pass
    tags = getattr(audio, "tags", None)
    if tags is None:
        return None

    try:  # MP4 / M4A
        if "covr" in tags:
            covers = tags["covr"]
            if covers:
                return bytes(covers[0])
    except Exception:
        pass

    try:  # ID3 (mp3, wav, aiff, ...)
        if hasattr(tags, "getall"):
            pics = tags.getall("APIC")
            if pics:
                return pics[0].data
    except Exception:
        pass

    try:  # Ogg Vorbis / Opus picture block
        raw = tags.get("metadata_block_picture")
        if raw:
            block = raw[0] if isinstance(raw, list) else raw
            if FlacPicture is not None:
                return FlacPicture(base64.b64decode(block)).data
            return base64.b64decode(block)
    except Exception:
        pass

    try:  # ASF / WMA
        picture = tags.get("WM/Picture")
        if picture:
            item = picture[0] if isinstance(picture, list) else picture
            data = getattr(item, "value", item)
            if isinstance(data, bytes):
                # ASF picture is a small structure; the JPEG/PNG starts after a header.
                for marker in (b"\xff\xd8\xff", b"\x89PNG"):
                    index = data.find(marker)
                    if index >= 0:
                        return data[index:]
    except Exception:
        pass
    return None


def _sibling_art(path: str) -> str | None:
    folder = Path(path).parent
    cache_key = str(folder)
    with _sibling_art_lock:
        try:
            stamp = folder.stat().st_mtime
        except OSError:
            return None
        cached = _sibling_art_cache.get(cache_key)
        if cached and cached[0] == stamp:
            _folder_stamp, cover_path, cover_mtime, art_key = cached
            if cover_path is None:
                _sibling_art_cache.move_to_end(cache_key)
                return None
            try:
                current_mtime = os.stat(cover_path).st_mtime_ns
            except OSError:
                current_mtime = None
            if current_mtime == cover_mtime:
                if art_key:
                    target = art_cache_path(art_key)
                    if target.exists():
                        _sibling_art_cache.move_to_end(cache_key)
                        return art_key
                    # The cached image file was removed (for example by a
                    # factory reset); regenerate it from the cover source.
                    try:
                        art_key = _store_art(Path(cover_path).read_bytes())
                    except OSError:
                        art_key = None
                    _sibling_art_cache[cache_key] = (
                        stamp, cover_path, cover_mtime, art_key
                    )
                    _sibling_art_cache.move_to_end(cache_key)
                    return art_key
        found: str | None = None
        found_path: str | None = None
        found_mtime: int | None = None
        try:
            entries = {p.name.lower(): p for p in folder.iterdir() if p.is_file()}
        except OSError:
            entries = {}
        for name in _COVER_NAMES:
            for ext in _COVER_EXTS:
                candidate = entries.get(name + ext)
                if candidate:
                    try:
                        found_mtime = candidate.stat().st_mtime_ns
                        found = _store_art(candidate.read_bytes())
                        found_path = str(candidate)
                    except OSError:
                        found = None
                        found_path = None
                    if found:
                        break
            if found:
                break
        _sibling_art_cache[cache_key] = (
            stamp, found_path if found else None, found_mtime if found else None,
            found,
        )
        _sibling_art_cache.move_to_end(cache_key)
        while len(_sibling_art_cache) > _SIBLING_CACHE_LIMIT:
            _sibling_art_cache.popitem(last=False)
        return found


_FFPROBE = shutil.which("ffprobe")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def _ffprobe_duration(path: str) -> float:
    if not _FFPROBE:
        return 0.0
    try:
        result = subprocess.run(
            [_FFPROBE, "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, timeout=12, creationflags=_NO_WINDOW,
        )
        return max(0.0, float(result.stdout.strip() or 0))
    except Exception:
        return 0.0


_TRACK_NUMBER_RE = re.compile(r"^\s*(\d{1,3})\s*[-._ ]+\s*(.+)$")


def _filename_parts(path: str) -> tuple[str, str, int | None]:
    stem = re.sub(r"_+", " ", Path(path).stem).strip()
    track_no: int | None = None
    match = _TRACK_NUMBER_RE.match(stem)
    if match:
        track_no = int(match.group(1))
        stem = match.group(2).strip()
    artist = ""
    title = stem
    if " - " in stem:
        left, right = stem.split(" - ", 1)
        if left.strip() and right.strip():
            artist, title = left.strip(), right.strip()
    return artist, (title or stem), track_no


def read_track(path: str | os.PathLike[str], *,
               use_filename_fallback: bool = True) -> dict[str, Any]:
    """Read tags and artwork for one file. Never raises for bad metadata."""
    path = os.path.normpath(os.path.abspath(str(path)))
    filename_artist, filename_title, filename_track = _filename_parts(path)

    audio = None
    easy = None
    try:
        audio = MutagenFile(path)
    except Exception:
        audio = None
    try:
        easy = MutagenFile(path, easy=True)
    except Exception:
        easy = None

    title = _first(easy.tags if easy is not None else None, "title")
    artist = _first(easy.tags if easy is not None else None, "artist")
    album = _first(easy.tags if easy is not None else None, "album")
    genre = _first(easy.tags if easy is not None else None, "genre")
    date_tag = _first(easy.tags if easy is not None else None, "date")
    if not date_tag:
        date_tag = _first(easy.tags if easy is not None else None, "year")
    track_tag = _first(easy.tags if easy is not None else None, "tracknumber")
    disc_tag = _first(easy.tags if easy is not None else None, "discnumber")

    # WAV/AIFF tags are often raw ID3 frames that the easy reader does not expose.
    title = title or _raw_tag(audio, ("TIT2", "TT2"))
    artist = artist or _raw_tag(audio, ("TPE1", "TP1"))
    album = album or _raw_tag(audio, ("TALB", "TAL"))
    genre = genre or _raw_tag(audio, ("TCON", "TCO"))
    date_tag = date_tag or _raw_tag(audio, ("TDRC", "TYER", "TDRL"))
    track_tag = track_tag or _raw_tag(audio, ("TRCK", "TRK"))
    disc_tag = disc_tag or _raw_tag(audio, ("TPOS", "TPA"))

    if use_filename_fallback and not title:
        title = filename_title
    if use_filename_fallback and not artist:
        artist = filename_artist

    year: int | None = None
    year_match = re.search(r"(\d{4})", date_tag)
    if year_match:
        try:
            year = int(year_match.group(1))
        except ValueError:
            year = None

    track_number: int | None = None
    track_match = re.search(r"\d+", track_tag)
    if track_match:
        track_number = int(track_match.group(0))
    elif filename_track and use_filename_fallback:
        track_number = filename_track

    disc_number: int | None = None
    disc_match = re.search(r"\d+", disc_tag)
    if disc_match:
        disc_number = int(disc_match.group(0))

    duration = 0.0
    try:
        if audio is not None and getattr(audio, "info", None) is not None:
            duration = float(getattr(audio.info, "length", 0) or 0)
    except Exception:
        duration = 0.0
    if duration <= 0:
        duration = _ffprobe_duration(path)

    art_key = _store_art(_embedded_art(audio))
    if not art_key:
        art_key = _sibling_art(path)

    try:
        stat = os.stat(path)
        size, mtime = int(stat.st_size), float(stat.st_mtime)
    except OSError:
        size, mtime = None, None

    return {
        "path": path,
        "title": clean(title) or (Path(path).stem if use_filename_fallback else ""),
        "artist": clean(artist) or ("Unknown Artist" if use_filename_fallback else ""),
        "album": clean(album) or ("Unknown Album" if use_filename_fallback else ""),
        "genre": clean(genre) or ("Unknown Genre" if use_filename_fallback else ""),
        "duration": round(duration, 3),
        "track_number": track_number,
        "disc_number": disc_number,
        "year": year,
        "art_key": art_key,
        "size": size,
        "mtime": mtime,
    }


_IMAGE_MIME = {
    "jpeg": "image/jpeg",
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "bmp": "image/bmp",
}

_ID3_FIELDS = {
    "title": ("TIT2", TIT2),
    "artist": ("TPE1", TPE1),
    "album": ("TALB", TALB),
    "genre": ("TCON", TCON),
    "year": ("TDRC", TDRC),
    "track_number": ("TRCK", TRCK),
    "disc_number": ("TPOS", TPOS),
}

_EASY_FIELDS = {
    "title": ("title",),
    "artist": ("artist",),
    "album": ("album",),
    "genre": ("genre",),
    "year": ("date", "year"),
    "track_number": ("tracknumber",),
    "disc_number": ("discnumber",),
}


def image_mime(data: bytes) -> tuple[str, str]:
    """Return the MIME type and short Pillow format name for image bytes."""
    try:
        with Image.open(io.BytesIO(data)) as image:
            fmt = str(image.format or "").lower()
    except Exception as exc:
        raise ValueError("That file is not a readable image.") from exc
    mime = _IMAGE_MIME.get(fmt)
    if not mime:
        raise ValueError("Choose a JPEG, PNG, WEBP, GIF or BMP image.")
    return mime, fmt


def _cover_for_embedding(data: bytes) -> tuple[bytes, str]:
    """Normalise artwork to JPEG/PNG, the formats players reliably support."""
    mime, fmt = image_mime(data)
    if fmt in {"jpeg", "jpg", "png"}:
        return data, mime
    with Image.open(io.BytesIO(data)) as source:
        image = source.convert("RGB")
    out = io.BytesIO()
    image.save(out, format="JPEG", quality=90)
    return out.getvalue(), "image/jpeg"


def _write_cover(path: str, data: bytes | None) -> None:
    """Replace or remove embedded cover art for the common tag formats."""
    audio = MutagenFile(path)
    if audio is None:
        raise ValueError("This file type does not support editing cover art.")

    if FlacPicture is not None and hasattr(audio, "add_picture"):
        audio.clear_pictures()
        if data is not None:
            cover, mime = _cover_for_embedding(data)
            picture = FlacPicture()
            picture.data = cover
            picture.mime = mime
            picture.type = 3
            picture.desc = "Cover"
            audio.add_picture(picture)
        audio.save()
        return

    if MP4 is not None and isinstance(audio, MP4):
        if data is None:
            audio.pop("covr", None)
        else:
            cover, mime = _cover_for_embedding(data)
            image_format = (
                MP4Cover.FORMAT_PNG if mime == "image/png" else MP4Cover.FORMAT_JPEG
            )
            audio["covr"] = [MP4Cover(cover, imageformat=image_format)]
        audio.save()
        return

    ogg_types = tuple(t for t in (OggVorbis, OggOpus) if t is not None)
    if ogg_types and isinstance(audio, ogg_types):
        if data is None:
            audio.pop("metadata_block_picture", None)
        else:
            if FlacPicture is None:
                raise ValueError("Cover art is not supported for this file type.")
            cover, mime = _cover_for_embedding(data)
            picture = FlacPicture()
            picture.data = cover
            picture.mime = mime
            picture.type = 3
            picture.desc = "Cover"
            audio["metadata_block_picture"] = [
                base64.b64encode(picture.write()).decode("ascii")
            ]
        audio.save()
        return

    if ASF is not None and isinstance(audio, ASF):
        if data is None:
            audio.pop("WM/Picture", None)
            audio.save()
            return
        raise ValueError("Adding cover art is not supported for WMA files.")

    tags = getattr(audio, "tags", None)
    if tags is None:
        try:
            audio.add_tags()
        except Exception as exc:
            raise ValueError("This file type does not support editing tags.") from exc
        tags = getattr(audio, "tags", None)
    if tags is None or not hasattr(tags, "delall"):
        raise ValueError("Cover art is not supported for this file type.")

    tags.delall("APIC")
    if data is not None:
        if APIC is None or PictureType is None:
            raise ValueError("Cover art is not supported for this file type.")
        cover, mime = _cover_for_embedding(data)
        tags.add(
            APIC(
                encoding=3, mime=mime, type=PictureType.COVER_FRONT,
                desc="Cover", data=cover,
            )
        )
    audio.save()


def write_track(path: str | os.PathLike[str], values: dict[str, Any],
                art_data: bytes | None = None,
                remove_art: bool = False) -> dict[str, Any]:
    """Write editable tags to a file and return its refreshed metadata.

    Text tags are written through mutagen's easy interface where available and
    through raw ID3 frames for WAV/AIFF files.  Cover art is replaced or removed
    only when requested.
    """
    path = os.path.normpath(os.path.abspath(str(path)))
    if not os.path.isfile(path):
        raise FileNotFoundError(path)

    if art_data is not None or remove_art:
        _write_cover(path, None if remove_art else art_data)

    audio = MutagenFile(path, easy=True)
    if audio is None:
        raise ValueError("This file type does not support editing tags.")
    if audio.tags is None:
        try:
            audio.add_tags()
        except Exception as exc:
            raise ValueError("This file type does not support editing tags.") from exc
    tags = getattr(audio, "tags", None)
    if tags is None:
        raise ValueError("This file type does not support editing tags.")

    raw_id3 = ID3 is not None and isinstance(tags, ID3)
    for field, keys in _EASY_FIELDS.items():
        raw = str(values.get(field) or "").strip()
        if raw_id3:
            frame_id, frame_class = _ID3_FIELDS[field]
            tags.delall(frame_id)
            if field == "year":
                tags.delall("TYER")
            elif field == "track_number":
                # Remove the ID3v2.2 alias as well as the current frame name.
                tags.delall("TRK")
            elif field == "disc_number":
                tags.delall("TPA")
            if raw and frame_class is not None:
                tags.add(frame_class(encoding=3, text=[raw]))
            continue
        if raw:
            try:
                tags[keys[0]] = raw
            except Exception:
                # Some containers expose only a subset of the easy keys.
                continue
        else:
            for key in keys:
                try:
                    tags.pop(key, None)
                except Exception:
                    pass
    audio.save()

    refreshed = read_track(path)
    # A deliberately cleared artist tag must not be repopulated from a
    # "artist - title" filename in the library's cached metadata.
    if not str(values.get("artist") or "").strip():
        refreshed["artist"] = "Unknown Artist"
    if not str(values.get("album") or "").strip():
        refreshed["album"] = "Unknown Album"
    if not str(values.get("genre") or "").strip():
        refreshed["genre"] = "Unknown Genre"
    if "track_number" in values and values.get("track_number") is None:
        refreshed["track_number"] = None
    if "disc_number" in values and values.get("disc_number") is None:
        refreshed["disc_number"] = None
    return refreshed


def supports_tag_writing(path: str | os.PathLike[str]) -> bool:
    """Return whether Mutagen can expose writable tags for this audio file."""
    try:
        audio = MutagenFile(str(path), easy=True)
        if audio is None or not callable(getattr(audio, "save", None)):
            return False
        if getattr(audio, "tags", None) is None:
            add_tags = getattr(audio, "add_tags", None)
            if not callable(add_tags):
                return False
            add_tags()
        return getattr(audio, "tags", None) is not None
    except Exception:
        return False


def iter_audio_files(root: str | os.PathLike[str]) -> Iterator[str]:
    root = os.path.normpath(os.path.abspath(str(root)))
    for dirpath, dirnames, filenames in os.walk(root, onerror=lambda _e: None):
        dirnames[:] = sorted(
            d for d in dirnames
            if d not in config.SKIP_DIRS and not d.startswith(".")
        )
        for name in sorted(filenames):
            if Path(name).suffix.lower() in config.AUDIO_EXTENSIONS:
                yield os.path.join(dirpath, name)


@dataclass
class ScanResult:
    added: int = 0
    updated: int = 0
    unchanged: int = 0
    errors: int = 0
    removed: int = 0
    cancelled: bool = False


def _read_track_safe(path: str) -> dict[str, Any] | None:
    try:
        return read_track(path)
    except Exception:
        return None


def _same_file_signature(
    stat: os.stat_result | None, old_size: Any, old_mtime: Any,
) -> bool:
    if stat is None:
        return False
    if old_size is None and old_mtime is None:
        return True
    size_ok = old_size is None or int(stat.st_size) == int(old_size)
    try:
        mtime_ok = (
            old_mtime is None
            or abs(float(stat.st_mtime) - float(old_mtime)) < 1e-6
        )
    except (TypeError, ValueError):
        mtime_ok = False
    return size_ok and mtime_ok


def scan_folder(
    root: str,
    db: Any,
    progress: Callable[[int, str, int], None] | None = None,
    cancel: threading.Event | None = None,
) -> ScanResult:
    """Recursively scan a folder and upsert changed audio files into the DB."""
    from concurrent.futures import ThreadPoolExecutor

    result = ScanResult()
    last_report = 0.0
    root_key = os.path.normcase(os.path.normpath(os.path.abspath(root)))
    prefix = root_key if root_key.endswith(os.sep) else root_key + os.sep
    seen_paths: set[str] = set()
    try:
        signatures = db.track_signatures()
    except Exception:
        signatures = {}
    try:
        hidden = db.hidden_signatures()
    except Exception:
        hidden = {}

    chunk_size = 16
    pending: list[str] = []
    unhide_batch: list[str] = []
    present_batch: list[int] = []

    def flush_batch(pool: ThreadPoolExecutor) -> None:
        nonlocal last_report
        if unhide_batch:
            try:
                db.unhide_tracks(list(unhide_batch))
            except Exception:
                pass
            unhide_batch.clear()
        if present_batch:
            try:
                db.mark_tracks_present(list(present_batch))
            except Exception:
                pass
            present_batch.clear()
        if not pending:
            return
        paths = list(pending)
        pending.clear()
        metas: list[dict[str, Any]] = []
        last_path = paths[-1] if paths else ""
        for path, meta in zip(paths, pool.map(_read_track_safe, paths)):
            if meta is None:
                result.errors += 1
            else:
                metas.append(meta)
                last_path = path
        if metas:
            try:
                _ids, added, updated = db.upsert_tracks(metas)
                result.added += added
                result.updated += updated
            except Exception:
                result.errors += len(metas)
        now = time.monotonic()
        if progress and (now - last_report > 0.08 or len(paths) >= chunk_size):
            progress(result.added + result.updated, last_path, result.errors)
            last_report = now

    with ThreadPoolExecutor(max_workers=4, thread_name_prefix="mw-meta") as pool:
        for path in iter_audio_files(root):
            if cancel is not None and cancel.is_set():
                result.cancelled = True
                break
            hidden_key = os.path.normcase(os.path.normpath(os.path.abspath(path)))
            seen_paths.add(hidden_key)
            saved = hidden.get(hidden_key)
            if saved is not None:
                old_size, old_mtime = saved
                try:
                    stat = os.stat(path)
                except OSError:
                    stat = None
                if _same_file_signature(stat, old_size, old_mtime) or stat is None:
                    # The user removed this file from the library and it has
                    # not been replaced since. Leave it hidden until restored.
                    result.unchanged += 1
                    continue
                # A different file now lives at this path. Treat it as new.
                unhide_batch.append(path)
                hidden.pop(hidden_key, None)
            saved_track = signatures.get(hidden_key)
            try:
                stat = os.stat(path)
            except OSError:
                stat = None
            if saved_track is not None and _same_file_signature(
                stat, saved_track[1], saved_track[2]
            ):
                track_id, _size, _mtime, missing = saved_track
                if missing:
                    present_batch.append(track_id)
                result.unchanged += 1
                continue
            pending.append(path)
            if len(pending) >= chunk_size:
                flush_batch(pool)
                if cancel is not None and cancel.is_set():
                    result.cancelled = True
                    break
        if not result.cancelled:
            flush_batch(pool)

    if cancel is not None and cancel.is_set():
        result.cancelled = True
    if not result.cancelled:
        # A rescan is a sync, not just an append. Hide rows whose files were
        # removed or moved away while keeping files that still exist but could
        # not be read during this pass. Missing rows stay in the database so
        # their play history can still follow the Wrapped missing-file option.
        missing_ids: list[int] = []
        for key, (track_id, _size, _mtime, missing) in signatures.items():
            if missing:
                continue
            if not key.startswith(prefix) or key in seen_paths:
                continue
            if os.path.isfile(key):
                continue
            missing_ids.append(track_id)
        if missing_ids:
            try:
                result.removed = int(db.mark_tracks_missing(missing_ids))
            except Exception:
                result.errors += 1
    if progress:
        progress(result.added + result.updated, "", result.errors)
    return result
