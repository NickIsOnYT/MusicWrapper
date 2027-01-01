"""SQLite storage for the music library, folders, settings and listening history."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
import uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import config, wrapped_config

SCHEMA = """
CREATE TABLE IF NOT EXISTS tracks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    path          TEXT NOT NULL UNIQUE,
    title         TEXT NOT NULL DEFAULT '',
    artist        TEXT NOT NULL DEFAULT '',
    album         TEXT NOT NULL DEFAULT '',
    genre         TEXT NOT NULL DEFAULT '',
    duration      REAL NOT NULL DEFAULT 0,
    track_number  INTEGER,
    disc_number   INTEGER,
    year          INTEGER,
    art_key       TEXT,
    size          INTEGER,
    mtime         REAL,
    missing       INTEGER NOT NULL DEFAULT 0,
    added_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_tracks_album  ON tracks(album COLLATE NOCASE);

CREATE TABLE IF NOT EXISTS hidden_tracks (
    path       TEXT PRIMARY KEY,
    track_id   INTEGER,
    title      TEXT NOT NULL DEFAULT '',
    artist     TEXT NOT NULL DEFAULT '',
    size       INTEGER,
    mtime      REAL,
    hidden_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS plays (
    id                INTEGER PRIMARY KEY AUTOINCREMENT,
    track_id          INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    started_at        REAL NOT NULL,
    listened_seconds  REAL NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS idx_plays_started ON plays(started_at);
CREATE INDEX IF NOT EXISTS idx_plays_track   ON plays(track_id);

CREATE TABLE IF NOT EXISTS folders (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    path      TEXT NOT NULL UNIQUE,
    added_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key    TEXT PRIMARY KEY,
    value  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS favorites (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    kind        TEXT NOT NULL,
    value       TEXT NOT NULL,
    created_at  REAL NOT NULL,
    UNIQUE(kind, value)
);

CREATE TABLE IF NOT EXISTS playlists (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    created_at  REAL NOT NULL,
    updated_at  REAL NOT NULL,
    cover       BLOB
);

CREATE TABLE IF NOT EXISTS playlist_tracks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    playlist_id  INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    track_id     INTEGER NOT NULL REFERENCES tracks(id) ON DELETE CASCADE,
    position     INTEGER NOT NULL DEFAULT 0,
    added_at     REAL NOT NULL,
    UNIQUE(playlist_id, track_id)
);
CREATE INDEX IF NOT EXISTS idx_playlist_tracks_order
    ON playlist_tracks(playlist_id, position);

CREATE TABLE IF NOT EXISTS album_splits (
    album       TEXT PRIMARY KEY,
    mode        TEXT NOT NULL,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS album_covers (
    album_key   TEXT PRIMARY KEY,
    album       TEXT NOT NULL DEFAULT '',
    cover       BLOB,
    art_key     TEXT,
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS album_artists (
    album_key   TEXT PRIMARY KEY,
    album       TEXT NOT NULL DEFAULT '',
    artist      TEXT NOT NULL DEFAULT '',
    updated_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS album_groups (
    group_id    TEXT PRIMARY KEY,
    album       TEXT NOT NULL DEFAULT '',
    album_key   TEXT NOT NULL,
    label       TEXT NOT NULL DEFAULT '',
    created_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_album_groups_album
    ON album_groups(album_key);

CREATE TABLE IF NOT EXISTS album_group_tracks (
    track_id    INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    group_id    TEXT NOT NULL REFERENCES album_groups(group_id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_album_group_tracks_group
    ON album_group_tracks(group_id);

CREATE TABLE IF NOT EXISTS track_lyrics (
    track_id    INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    track_path  TEXT NOT NULL DEFAULT '',
    lines_json  TEXT NOT NULL DEFAULT '[]',
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_track_lyrics_path
    ON track_lyrics(track_path);

CREATE TABLE IF NOT EXISTS track_notes (
    track_id    INTEGER PRIMARY KEY REFERENCES tracks(id) ON DELETE CASCADE,
    track_path  TEXT NOT NULL DEFAULT '',
    note_text   TEXT NOT NULL DEFAULT '',
    updated_at  REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_track_notes_path
    ON track_notes(track_path);
"""


def _norm(path: str | os.PathLike[str]) -> str:
    return os.path.normpath(os.path.abspath(os.path.expanduser(str(path))))


def _normcase(path: str) -> str:
    return os.path.normcase(path)


_PATH_NOCASE = os.path.normcase("A") == "a"


_UNKNOWN_ALBUM = "Unknown Album"
_UNKNOWN_ARTIST = "Unknown Artist"
_UNKNOWN_GENRE = "Unknown Genre"

# Album rows are normally grouped by name.  A split stores a suffix in the
# album identity so same-named releases can be shown as separate rows.
_ALBUM_KEY_SEP = "\x1f"

# Keep the write-ahead log small so committed data is folded into the main
# database regularly instead of accumulating in a very large -wal file.
_WAL_AUTOCHECKPOINT_PAGES = 256


def _group_text(value: Any, unknown: str) -> str:
    """Return trimmed text, folding blanks and placeholder names together."""
    text = str(value or "").strip()
    if not text or text.casefold() == unknown.casefold():
        return unknown
    return text


def album_identity_key(album: Any, artist: Any, path: Any,
                       splits: dict[str, str] | None = None,
                       group_id: str | None = None) -> str:
    """Return the grouping key used for one track's album row.

    Without a split this is just the casefolded album name, preserving the
    previous behaviour.  A split by artist or folder appends a discriminator so
    releases that share a name become separate rows.  Explicit per-track groups
    are chosen from selected songs and take precedence over album-wide splits.
    """
    name = _group_text(album, _UNKNOWN_ALBUM)
    key = name.casefold()
    if group_id:
        return f"{key}{_ALBUM_KEY_SEP}group{_ALBUM_KEY_SEP}{group_id}"
    mode = (splits or {}).get(key, "")
    if mode == "artist":
        value = _group_text(artist, _UNKNOWN_ARTIST).casefold()
        return f"{key}{_ALBUM_KEY_SEP}artist{_ALBUM_KEY_SEP}{value}"
    if mode == "folder":
        folder = os.path.dirname(os.path.normpath(str(path or "")))
        return f"{key}{_ALBUM_KEY_SEP}folder{_ALBUM_KEY_SEP}{folder.casefold()}"
    return key


def _play_threshold_clause(
    settings: wrapped_config.WrappedSettings,
) -> tuple[str, tuple[float, ...]] | None:
    """SQL condition matching the configured Wrapped play threshold."""
    if settings.play_threshold_mode == "percent":
        percent = max(0.0, min(100.0, float(
            settings.play_threshold_percent
        )))
        if percent <= 0.0:
            return None
        return (
            "((t.duration > 0 AND p.listened_seconds >= t.duration * ? / 100.0)"
            " OR (t.duration <= 0 AND p.listened_seconds > 0))",
            (percent,),
        )
    seconds = max(0.0, float(settings.play_threshold_seconds))
    if seconds <= 0.0:
        return None
    return ("p.listened_seconds >= ?", (seconds,))


def summarise_tracks(tracks: Iterable[dict[str, Any]],
                     splits: dict[str, str] | None = None,
                     album_groups: dict[str, Any] | None = None
                     ) -> dict[str, Any]:
    """Group effective track metadata for the sidebar.

    Unlike the SQL helpers on :class:`Database`, this works on the tracks after
    sidecar overrides have been applied, so WAV/unsupported-format edits are
    reflected in the sidebar as well as the library list.
    """
    group_tracks = (album_groups or {}).get("tracks", {}) or {}
    group_info = (album_groups or {}).get("groups", {}) or {}
    albums: dict[str, dict[str, Any]] = {}
    artists: dict[str, dict[str, Any]] = {}
    genres: dict[str, dict[str, Any]] = {}
    years: dict[int, int] = {}
    track_count = 0
    total_seconds = 0.0

    for track in tracks:
        track_count += 1
        try:
            total_seconds += float(track.get("duration") or 0)
        except (TypeError, ValueError):
            pass

        album = _group_text(track.get("album"), _UNKNOWN_ALBUM)
        artist = _group_text(track.get("artist"), _UNKNOWN_ARTIST)
        genre = _group_text(track.get("genre"), _UNKNOWN_GENRE)
        art_key = track.get("art_key")

        path = str(track.get("path") or "")
        try:
            track_id = int(track.get("id"))
        except (TypeError, ValueError):
            track_id = None
        group_id = group_tracks.get(track_id) if track_id is not None else None
        if group_id is not None:
            group_id = str(group_id)
        album_key = album_identity_key(
            album, artist, path, splits, group_id
        )
        folder = os.path.dirname(os.path.normpath(path)) if path else ""
        entry = albums.get(album_key)
        if entry is None:
            entry = albums[album_key] = {
                "album": album, "album_key": album_key, "artist": artist,
                "folder": folder, "track_count": 0, "art_key": None,
                "group_id": group_id, "group_label": "",
            }
            if group_id is not None:
                details = group_info.get(group_id) or {}
                entry["group_label"] = str(details.get("label") or "")
        else:
            if album < entry["album"]:
                entry["album"] = album
            if (folder.casefold(), folder) < (
                entry["folder"].casefold(), entry["folder"]
            ):
                entry["folder"] = folder
        entry["track_count"] += 1
        if (not entry["artist"]
                or (artist.casefold(), artist)
                < (entry["artist"].casefold(), entry["artist"])):
            entry["artist"] = artist
        if art_key and (not entry["art_key"] or str(art_key) > str(entry["art_key"])):
            entry["art_key"] = art_key

        artist_key = artist.casefold()
        entry = artists.get(artist_key)
        if entry is None:
            entry = artists[artist_key] = {
                "name": artist, "track_count": 0, "albums": set(),
                "art_key": None,
            }
        elif artist < entry["name"]:
            entry["name"] = artist
        entry["track_count"] += 1
        entry["albums"].add(album_key)
        if art_key and (not entry["art_key"] or str(art_key) > str(entry["art_key"])):
            entry["art_key"] = art_key

        genre_key = genre.casefold()
        entry = genres.get(genre_key)
        if entry is None:
            entry = genres[genre_key] = {
                "name": genre, "track_count": 0,
            }
        elif genre < entry["name"]:
            entry["name"] = genre
        entry["track_count"] += 1

        try:
            year = int(track.get("year") or 0)
        except (TypeError, ValueError):
            year = 0
        if year > 0:
            years[year] = years.get(year, 0) + 1

    return {
        "albums": sorted(
            albums.values(),
            key=lambda item: (
                item["album"].casefold(),
                str(item.get("group_label") or "").casefold(),
                item["album_key"],
            ),
        ),
        "artists": sorted(
            (
                {
                    "name": entry["name"],
                    "track_count": entry["track_count"],
                    "albums": len(entry["albums"]),
                    "art_key": entry["art_key"],
                }
                for entry in artists.values()
            ),
            key=lambda item: item["name"].casefold(),
        ),
        "genres": sorted(genres.values(), key=lambda item: item["name"].casefold()),
        "years": [
            {"year": year, "track_count": count}
            for year, count in sorted(years.items(), reverse=True)
        ],
        "stats": {
            "tracks": track_count,
            "seconds": total_seconds,
            "artists": len(artists),
            "albums": len(albums),
        },
    }


class _CasefoldMin:
    """SQL aggregate returning the value with the smallest casefold key."""

    __slots__ = ("_best_key", "_value")

    def __init__(self) -> None:
        self._best_key: tuple[str, str] | None = None
        self._value: Any = None

    def step(self, value: Any) -> None:
        if value is None:
            return
        key = (str(value).casefold(), str(value))
        if (self._best_key is None
                or key < self._best_key):
            self._best_key = key
            self._value = value

    def finalize(self) -> Any:
        return self._value


class Database:
    """Thread-safe little wrapper around SQLite.

    Metadata extraction happens on a worker thread during scans, so the
    connection is opened with ``check_same_thread=False`` and every method is
    serialised through a re-entrant lock.
    """

    def __init__(self, path: str | os.PathLike[str] | None = None):
        self.path = Path(path) if path else config.DB_PATH
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._revisions = {
            "tracks": 0,
            "folders": 0,
            "playlists": 0,
            "favorites": 0,
            "albums": 0,
            "album_splits": 0,
            "album_groups": 0,
        }
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
        self._conn.create_function(
            "casefold", 1, lambda value: str(value or "").casefold()
        )
        self._conn.create_function(
            "mw_dirname", 1,
            lambda value: os.path.dirname(os.path.normpath(str(value or ""))),
        )
        self._conn.create_aggregate("casefold_min", 1, _CasefoldMin)
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            f"PRAGMA wal_autocheckpoint={_WAL_AUTOCHECKPOINT_PAGES}"
        )
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._migrate()
        self._conn.commit()
        # Fold in any WAL left behind by a previous run or crash.
        self.checkpoint()

    def revision(self, scope: str) -> int:
        """Return a monotonically increasing revision for a data category."""
        with self._lock:
            return int(self._revisions.get(str(scope), 0))

    def _bump_revision(self, *scopes: str) -> None:
        """Invalidate cached views for the given data categories."""
        for scope in scopes:
            self._revisions[scope] = int(self._revisions.get(scope, 0)) + 1

    def checkpoint(self, mode: str = "TRUNCATE") -> bool:
        """Copy committed WAL pages into the main database file.

        ``TRUNCATE`` also empties the WAL so its on-disk size cannot stay
        larger than necessary.  Returns False if another connection prevented
        a complete checkpoint.
        """
        mode = str(mode or "TRUNCATE").upper()
        if mode not in {"PASSIVE", "FULL", "RESTART", "TRUNCATE"}:
            mode = "TRUNCATE"
        with self._lock:
            try:
                self._conn.commit()
                previous_timeout = self._conn.execute(
                    "PRAGMA busy_timeout"
                ).fetchone()[0]
                self._conn.execute("PRAGMA busy_timeout=250")
                try:
                    row = self._conn.execute(
                        f"PRAGMA wal_checkpoint({mode})"
                    ).fetchone()
                finally:
                    self._conn.execute(
                        f"PRAGMA busy_timeout={int(previous_timeout)}"
                    )
            except (sqlite3.Error, TypeError, ValueError):
                return False
        if row is None:
            return False
        try:
            return int(row[0]) == 0
        except (TypeError, ValueError, IndexError):
            return False

    def wal_size(self) -> int:
        """Return the current size of the write-ahead log in bytes."""
        try:
            return os.path.getsize(str(self.path) + "-wal")
        except OSError:
            return 0

    def trim_wal(self, min_bytes: int = 256 * 1024) -> bool:
        """Truncate an oversized WAL during normal operation."""
        try:
            main_size = self.path.stat().st_size
        except OSError:
            main_size = 0
        if self.wal_size() <= max(int(min_bytes), main_size):
            return False
        return self.checkpoint("TRUNCATE")

    def _migrate(self) -> None:
        playlist_columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(playlists)")
        }
        if "cover" not in playlist_columns:
            self._conn.execute("ALTER TABLE playlists ADD COLUMN cover BLOB")
        track_columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(tracks)")
        }
        if "disc_number" not in track_columns:
            self._conn.execute("ALTER TABLE tracks ADD COLUMN disc_number INTEGER")
        if "missing" not in track_columns:
            self._conn.execute(
                "ALTER TABLE tracks ADD COLUMN missing INTEGER NOT NULL DEFAULT 0"
            )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_tracks_missing ON tracks(missing)"
        )
        hidden_columns = {
            row["name"]
            for row in self._conn.execute("PRAGMA table_info(hidden_tracks)")
        }
        if "track_id" not in hidden_columns:
            # Keep the removed track's sidecar metadata attached while hidden
            # so restoring the file can move it onto the new library row.
            self._conn.execute(
                "ALTER TABLE hidden_tracks ADD COLUMN track_id INTEGER"
            )

    # ------------------------------------------------------------------ library
    def _upsert_one(self, meta: dict[str, Any], *, commit: bool) -> tuple[int, bool, bool]:
        path = _norm(meta["path"])
        now = time.time()
        values = (
            str(meta.get("title") or "").strip(),
            str(meta.get("artist") or "").strip(),
            str(meta.get("album") or "").strip(),
            str(meta.get("genre") or "").strip(),
            float(meta.get("duration") or 0),
            meta.get("track_number"),
            meta.get("disc_number"),
            meta.get("year"),
            meta.get("art_key"),
            meta.get("size"),
            meta.get("mtime"),
        )
        match = "path = ? COLLATE NOCASE" if _PATH_NOCASE else "path = ?"
        row = self._conn.execute(
            f"SELECT id, mtime, missing, album FROM tracks WHERE {match}", (path,)
        ).fetchone()
        if row:
            incoming_mtime = meta.get("mtime")
            stored_mtime = row["mtime"]
            # A scan may have read tags just before an edit and reach the
            # database after the editor's newer row update. Ignore that
            # stale snapshot instead of restoring the old tags.  Equal
            # timestamps are not treated as stale: filesystems with coarse
            # resolution can change metadata without changing mtime.
            if incoming_mtime is not None and stored_mtime is not None:
                try:
                    if float(incoming_mtime) < float(stored_mtime):
                        if row["missing"]:
                            self._conn.execute(
                                "UPDATE tracks SET missing=0 WHERE id=?",
                                (row["id"],),
                            )
                            if commit:
                                self._conn.commit()
                        return int(row["id"]), False, False
                except (TypeError, ValueError):
                    pass
            album_changed = (
                _group_text(row["album"], _UNKNOWN_ALBUM).casefold()
                != _group_text(meta.get("album"), _UNKNOWN_ALBUM).casefold()
            )
            self._conn.execute(
                """UPDATE tracks SET path=?, title=?, artist=?, album=?, genre=?,
                       duration=?, track_number=?, disc_number=?, year=?, art_key=?,
                       size=?, mtime=?, missing=0 WHERE id=?""",
                (path, *values, row["id"]),
            )
            groups_changed = False
            if album_changed:
                cur = self._conn.execute(
                    "DELETE FROM album_group_tracks WHERE track_id=?",
                    (int(row["id"]),),
                )
                pruned = self._prune_album_groups_locked()
                groups_changed = bool(cur.rowcount) or pruned
            if commit:
                self._conn.commit()
            return int(row["id"]), False, groups_changed
        cur = self._conn.execute(
            """INSERT INTO tracks
               (path, title, artist, album, genre, duration, track_number,
                disc_number, year, art_key, size, mtime, added_at)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            (path, *values, now),
        )
        if commit:
            self._conn.commit()
        return int(cur.lastrowid), True, False

    def upsert_track(self, meta: dict[str, Any]) -> int:
        with self._lock:
            track_id, _new, groups_changed = self._upsert_one(meta, commit=True)
            self._bump_revision("tracks", "playlists")
            if groups_changed:
                self._bump_revision("album_groups", "albums")
            return track_id

    def upsert_tracks(
        self, metas: Iterable[dict[str, Any]]
    ) -> tuple[list[int], int, int]:
        """Upsert several tracks in one transaction; returns (ids, added, updated)."""
        ids: list[int] = []
        added = 0
        updated = 0
        groups_changed = False
        with self._lock:
            try:
                for meta in metas:
                    track_id, is_new, track_groups_changed = self._upsert_one(
                        meta, commit=False
                    )
                    ids.append(track_id)
                    if is_new:
                        added += 1
                    else:
                        updated += 1
                    groups_changed = groups_changed or track_groups_changed
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            if ids:
                self._bump_revision("tracks", "playlists")
            if groups_changed:
                self._bump_revision("album_groups", "albums")
        return ids, added, updated

    def mark_tracks_present(self, track_ids: Iterable[int]) -> int:
        ids = [
            int(value) for value in track_ids
            if value is not None
        ]
        if not ids:
            return 0
        changed = 0
        with self._lock:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                cur = self._conn.execute(
                    f"UPDATE tracks SET missing=0 WHERE missing=1 AND id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                )
                changed += int(cur.rowcount or 0)
            self._conn.commit()
            if changed:
                self._bump_revision("tracks", "playlists", "favorites")
        return changed

    def track_signatures(self) -> dict[str, tuple[int, Any, Any, bool]]:
        """Map normcased paths to (id, size, mtime, missing) for fast scans."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, path, size, mtime, missing FROM tracks"
            ).fetchall()
        return {
            _normcase(r["path"]): (
                int(r["id"]), r["size"], r["mtime"], bool(r["missing"])
            )
            for r in rows
        }

    def track_ids(self, include_missing: bool = False) -> set[int]:
        where = "" if include_missing else "WHERE missing=0"
        with self._lock:
            rows = self._conn.execute(f"SELECT id FROM tracks {where}").fetchall()
        return {int(r["id"]) for r in rows}

    def track_ids_by_path(self, include_missing: bool = False) -> dict[str, int]:
        where = "" if include_missing else "WHERE missing=0"
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id, path FROM tracks {where}"
            ).fetchall()
        return {_normcase(r["path"]): int(r["id"]) for r in rows}

    def tracks_by_ids(self, track_ids: Iterable[int]) -> dict[int, dict[str, Any]]:
        ids = []
        for value in track_ids:
            try:
                ids.append(int(value))
            except (TypeError, ValueError):
                continue
        result: dict[int, dict[str, Any]] = {}
        if not ids:
            return result
        with self._lock:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                rows = self._conn.execute(
                    f"SELECT * FROM tracks WHERE id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                ).fetchall()
                for row in rows:
                    result[int(row["id"])] = dict(row)
        return result

    @staticmethod
    def _under_clause() -> tuple[str, bool]:
        if _PATH_NOCASE:
            return "casefold(substr(path, 1, ?)) = ?", True
        return "substr(path, 1, ?) = ?", False

    def track_ids_under(self, root: str) -> list[int]:
        root = _norm(root)
        prefix = root if root.endswith(os.sep) else root + os.sep
        clause, fold = self._under_clause()
        param = prefix.casefold() if fold else prefix
        with self._lock:
            rows = self._conn.execute(
                f"SELECT id FROM tracks WHERE {clause}", (len(prefix), param)
            ).fetchall()
        return [int(row["id"]) for row in rows]

    def update_track_metadata(self, track_id: int, meta: dict[str, Any]) -> int:
        """Update a track row in place, preserving its play-history identity."""
        path = _norm(meta["path"])
        values = (
            path,
            str(meta.get("title") or "").strip(),
            str(meta.get("artist") or "").strip(),
            str(meta.get("album") or "").strip(),
            str(meta.get("genre") or "").strip(),
            float(meta.get("duration") or 0),
            meta.get("track_number"),
            meta.get("disc_number"),
            meta.get("year"),
            meta.get("art_key"),
            meta.get("size"),
            meta.get("mtime"),
            int(track_id),
        )
        with self._lock:
            row = self._conn.execute(
                "SELECT album FROM tracks WHERE id=?", (int(track_id),)
            ).fetchone()
            if row is None:
                raise KeyError(f"Track {track_id} no longer exists.")
            album_changed = (
                _group_text(row["album"], _UNKNOWN_ALBUM).casefold()
                != _group_text(meta.get("album"), _UNKNOWN_ALBUM).casefold()
            )
            cur = self._conn.execute(
                """UPDATE tracks SET path=?, title=?, artist=?, album=?, genre=?,
                       duration=?, track_number=?, disc_number=?, year=?, art_key=?,
                       size=?, mtime=?, missing=0 WHERE id=?""",
                values,
            )
            if cur.rowcount == 0:
                raise KeyError(f"Track {track_id} no longer exists.")
            groups_changed = False
            if album_changed:
                cur = self._conn.execute(
                    "DELETE FROM album_group_tracks WHERE track_id=?",
                    (int(track_id),),
                )
                pruned = self._prune_album_groups_locked()
                groups_changed = bool(cur.rowcount) or pruned
            self._conn.commit()
            self._bump_revision("tracks")
            if groups_changed:
                self._bump_revision("album_groups", "albums")
        return int(track_id)

    def all_tracks(self, include_missing: bool = False) -> list[dict[str, Any]]:
        where = "" if include_missing else "WHERE missing=0"
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT * FROM tracks {where}
                    ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE,
                             COALESCE(disc_number, 0), COALESCE(track_number, 0),
                             title COLLATE NOCASE"""
            ).fetchall()
        return [dict(r) for r in rows]

    def get_track(self, track_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM tracks WHERE id=? AND missing=0", (track_id,)
            ).fetchone()
        return dict(row) if row else None

    def favorites(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT f.kind, f.value, f.created_at,
                          t.id AS track_id, t.title, t.artist, t.album, t.path,
                          t.art_key AS song_art_key
                   FROM favorites f
                   LEFT JOIN tracks t
                     ON f.kind='song' AND t.id=CAST(f.value AS INTEGER)
                    AND t.missing=0
                   ORDER BY f.created_at, f.id"""
            ).fetchall()
            result = [
                dict(row) for row in rows
                if row["kind"] != "song" or row["track_id"] is not None
            ]
            album_art: dict[str, str] = {}
            folder_art: dict[str, str] = {}
            for item in result:
                if item["kind"] == "album":
                    key = str(item["value"]).casefold()
                    if key in album_art:
                        item["album_art_key"] = album_art[key]
                        continue
                    row = self._conn.execute(
                        """SELECT art_key FROM tracks
                           WHERE album = ? COLLATE NOCASE AND missing=0
                             AND art_key IS NOT NULL AND art_key!=''
                           ORDER BY id LIMIT 1""",
                        (item["value"],),
                    ).fetchone()
                    art_key = row["art_key"] if row else None
                    album_art[key] = art_key
                    item["album_art_key"] = art_key
                elif item["kind"] == "folder":
                    folder = _norm(item["value"])
                    if folder in folder_art:
                        item["folder_art_key"] = folder_art[folder]
                        continue
                    prefix = folder if folder.endswith(os.sep) else folder + os.sep
                    upper = prefix[:-1] + chr(ord(prefix[-1]) + 1) if prefix else prefix
                    row = self._conn.execute(
                        """SELECT art_key FROM tracks
                           WHERE missing=0 AND art_key IS NOT NULL AND art_key!=''
                             AND (path = ? OR (path >= ? AND path < ?))
                           ORDER BY id LIMIT 1""",
                        (folder, prefix, upper),
                    ).fetchone()
                    art_key = row["art_key"] if row else None
                    folder_art[folder] = art_key
                    item["folder_art_key"] = art_key
                else:
                    item["album_art_key"] = None
                    item["folder_art_key"] = None
        return result

    def favorite_values(self, kind: str) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT value FROM favorites WHERE kind=?", (str(kind),)
            ).fetchall()
        return {str(row["value"]) for row in rows}

    def set_tracks_favorite(self, track_ids: Iterable[int], favorite: bool) -> int:
        ids: list[int] = []
        for value in track_ids:
            try:
                ids.append(int(value))
            except (TypeError, ValueError):
                continue
        if not ids:
            return 0
        changed = 0
        now = time.time()
        with self._lock:
            try:
                if favorite:
                    for track_id in ids:
                        cur = self._conn.execute(
                            "INSERT OR IGNORE INTO favorites "
                            "(kind, value, created_at) VALUES ('song', ?, ?)",
                            (str(track_id), now),
                        )
                        changed += int(cur.rowcount or 0)
                else:
                    for i in range(0, len(ids), 500):
                        chunk = [str(v) for v in ids[i:i + 500]]
                        cur = self._conn.execute(
                            f"DELETE FROM favorites WHERE kind='song' AND value IN "
                            f"({','.join('?' * len(chunk))})",
                            chunk,
                        )
                        changed += int(cur.rowcount or 0)
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            if changed:
                self._bump_revision("favorites")
        return changed

    def is_favorite(self, kind: str, value: Any) -> bool:
        with self._lock:
            return self._conn.execute(
                "SELECT 1 FROM favorites WHERE kind=? AND value=?",
                (str(kind), str(value)),
            ).fetchone() is not None

    def add_favorite(self, kind: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT OR IGNORE INTO favorites (kind, value, created_at) VALUES (?, ?, ?)",
                (str(kind), str(value), time.time()),
            )
            self._conn.commit()
            self._bump_revision("favorites")

    def remove_favorite(self, kind: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM favorites WHERE kind=? AND value=?",
                (str(kind), str(value)),
            )
            self._conn.commit()
            self._bump_revision("favorites")

    def _prune_album_groups_locked(self) -> bool:
        """Drop explicit groups whose songs were all removed.

        Must be called while holding ``self._lock``.  Returns True when at
        least one empty group (and its cover/artist overrides, if any) was
        removed.
        """
        rows = self._conn.execute(
            "SELECT ag.group_id, ag.album_key FROM album_groups ag "
            "WHERE NOT EXISTS (SELECT 1 FROM album_group_tracks g "
            "WHERE g.group_id = ag.group_id)"
        ).fetchall()
        if not rows:
            return False
        for row in rows:
            group_id = str(row["group_id"])
            album_key = str(row["album_key"] or "")
            identity = (
                f"{album_key}{_ALBUM_KEY_SEP}group{_ALBUM_KEY_SEP}{group_id}"
            )
            self._conn.execute(
                "DELETE FROM album_covers WHERE album_key=?", (identity,)
            )
            self._conn.execute(
                "DELETE FROM album_artists WHERE album_key=?", (identity,)
            )
            self._conn.execute(
                "DELETE FROM album_groups WHERE group_id=?", (group_id,)
            )
        return True

    def remove_track(self, track_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM tracks WHERE id=?", (track_id,))
            self._conn.execute(
                "DELETE FROM favorites WHERE kind='song' AND value=?",
                (str(int(track_id)),),
            )
            pruned = self._prune_album_groups_locked()
            self._conn.commit()
            self._bump_revision(
                "tracks", "playlists", "favorites", "album_groups"
            )
            if pruned:
                self._bump_revision("albums")

    def remove_tracks_bulk(self, track_ids: Iterable[int]) -> int:
        ids: list[int] = []
        for value in track_ids:
            try:
                ids.append(int(value))
            except (TypeError, ValueError):
                continue
        if not ids:
            return 0
        removed = 0
        pruned = False
        with self._lock:
            try:
                for i in range(0, len(ids), 500):
                    chunk = ids[i:i + 500]
                    cur = self._conn.execute(
                        f"DELETE FROM tracks WHERE id IN "
                        f"({','.join('?' * len(chunk))})",
                        chunk,
                    )
                    removed += int(cur.rowcount or 0)
                    values = [str(v) for v in chunk]
                    self._conn.execute(
                        f"DELETE FROM favorites WHERE kind='song' AND value IN "
                        f"({','.join('?' * len(values))})",
                        values,
                    )
                pruned = self._prune_album_groups_locked()
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
            if removed:
                self._bump_revision(
                    "tracks", "playlists", "favorites", "album_groups"
                )
            if pruned:
                self._bump_revision("albums")
        return removed

    def mark_tracks_missing(self, track_ids: Iterable[int]) -> int:
        """Hide several tracks from the library, keeping their play history.

        Returns the number of tracks that were active and became missing.
        Rows stay in the database so Wrapped can optionally include or exclude
        them based on the "files are no longer on disk" setting.
        """
        ids = []
        for value in track_ids:
            try:
                ids.append(int(value))
            except (TypeError, ValueError):
                continue
        if not ids:
            return 0
        changed = 0
        with self._lock:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                cur = self._conn.execute(
                    f"UPDATE tracks SET missing=1 WHERE missing=0 AND id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                )
                changed += int(cur.rowcount or 0)
            self._conn.commit()
            if changed:
                self._bump_revision("tracks", "playlists", "favorites")
        return changed

    def missing_tracks(self) -> list[dict[str, Any]]:
        """Return tracks hidden because their files are no longer on disk."""
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM tracks
                   WHERE missing=1
                   ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE,
                            title COLLATE NOCASE, path COLLATE NOCASE"""
            ).fetchall()
        return [dict(r) for r in rows]

    def remove_missing_tracks(self, track_ids: Iterable[int]) -> int:
        """Permanently delete specific missing tracks and their play history."""
        ids = []
        for value in track_ids:
            try:
                ids.append(int(value))
            except (TypeError, ValueError):
                continue
        if not ids:
            return 0
        removed = 0
        with self._lock:
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                cur = self._conn.execute(
                    f"DELETE FROM tracks WHERE missing=1 AND id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                )
                removed += int(cur.rowcount or 0)
            pruned = self._prune_album_groups_locked()
            self._conn.commit()
            if removed:
                self._bump_revision(
                    "tracks", "playlists", "favorites", "album_groups"
                )
            if pruned:
                self._bump_revision("albums")
        return removed

    def clear_missing_tracks(self) -> int:
        """Permanently delete every missing track and its play history."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM tracks WHERE missing=1")
            removed = int(cur.rowcount or 0)
            pruned = self._prune_album_groups_locked()
            self._conn.commit()
            if removed:
                self._bump_revision(
                    "tracks", "playlists", "favorites", "album_groups"
                )
            if pruned:
                self._bump_revision("albums")
        return removed

    def remove_tracks_under(self, root: str) -> int:
        root = _norm(root)
        prefix = root if root.endswith(os.sep) else root + os.sep
        clause, fold = self._under_clause()
        param = prefix.casefold() if fold else prefix
        with self._lock:
            cur = self._conn.execute(
                f"DELETE FROM tracks WHERE {clause}", (len(prefix), param)
            )
            removed = int(cur.rowcount or 0)
            pruned = self._prune_album_groups_locked()
            self._conn.commit()
            if removed:
                self._bump_revision(
                    "tracks", "playlists", "favorites", "album_groups"
                )
            if pruned:
                self._bump_revision("albums")
        return removed

    # ------------------------------------------------------------------ hidden tracks
    def hide_track(self, path: str, title: str = "", artist: str = "",
                   size: int | None = None, mtime: float | None = None,
                   *, track_id: int | None = None) -> None:
        """Remember a removed file so a later folder scan leaves it alone.

        The size and modification time are stored too: if the file is later
        replaced with a different one at the same path, a scan treats it as a
        new addition instead of staying hidden forever.
        """
        norm = _norm(path)
        try:
            stored_track_id = int(track_id) if track_id is not None else None
        except (TypeError, ValueError):
            stored_track_id = None
        with self._lock:
            if _PATH_NOCASE:
                self._conn.execute(
                    "DELETE FROM hidden_tracks WHERE path = ? COLLATE NOCASE",
                    (norm,),
                )
            self._conn.execute(
                """INSERT INTO hidden_tracks
                       (path, track_id, title, artist, size, mtime, hidden_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(path) DO UPDATE SET
                       track_id=excluded.track_id,
                       title=excluded.title,
                       artist=excluded.artist,
                       size=excluded.size,
                       mtime=excluded.mtime,
                       hidden_at=excluded.hidden_at""",
                (norm, stored_track_id, str(title or ""), str(artist or ""),
                 size, mtime, time.time()),
            )
            self._conn.commit()

    def hide_tracks(
        self, entries: Iterable[tuple[Any, ...]]
    ) -> None:
        """Record several removed files in one transaction.

        Entries may be ``(path, title, artist, size, mtime)`` or include the
        removed track's ID as a sixth item.
        """
        now = time.time()
        with self._lock:
            try:
                for entry in entries:
                    values = tuple(entry)
                    path, title, artist, size, mtime = values[:5]
                    raw_track_id = values[5] if len(values) > 5 else None
                    try:
                        track_id = (
                            int(raw_track_id)
                            if raw_track_id is not None else None
                        )
                    except (TypeError, ValueError):
                        track_id = None
                    norm = _norm(path)
                    if _PATH_NOCASE:
                        self._conn.execute(
                            "DELETE FROM hidden_tracks WHERE path = ? COLLATE NOCASE",
                            (norm,),
                        )
                    self._conn.execute(
                        """INSERT INTO hidden_tracks
                               (path, track_id, title, artist, size, mtime,
                                hidden_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)
                           ON CONFLICT(path) DO UPDATE SET
                               track_id=excluded.track_id,
                               title=excluded.title,
                               artist=excluded.artist,
                               size=excluded.size,
                               mtime=excluded.mtime,
                               hidden_at=excluded.hidden_at""",
                        (norm, track_id, str(title or ""),
                         str(artist or ""), size, mtime, now),
                    )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise

    def hidden_track_count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS count FROM hidden_tracks"
            ).fetchone()
        return int(row["count"] or 0)

    def missing_track_count(self) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS count FROM tracks WHERE missing=1"
            ).fetchone()
        return int(row["count"] or 0)

    def hidden_tracks(self) -> list[dict[str, Any]]:
        """Return removed tracks that scans currently skip, newest first."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM hidden_tracks ORDER BY hidden_at DESC, path"
            ).fetchall()
        return [dict(r) for r in rows]

    def hidden_signatures(self) -> dict[str, tuple[int | None, float | None]]:
        """Map normalised hidden paths to their stored (size, mtime)."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT path, size, mtime FROM hidden_tracks"
            ).fetchall()
        return {
            _normcase(r["path"]): (r["size"], r["mtime"]) for r in rows
        }

    def hidden_track_ids_by_path(self) -> dict[str, int]:
        """Map normalised hidden paths to the removed library track IDs."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT path, track_id FROM hidden_tracks "
                "WHERE track_id IS NOT NULL"
            ).fetchall()
        result: dict[str, int] = {}
        for row in rows:
            try:
                track_id = int(row["track_id"])
            except (TypeError, ValueError):
                continue
            result[_normcase(_norm(row["path"]))] = track_id
        return result

    def hidden_track_ids(self) -> set[int]:
        """Return the library track IDs that are currently hidden."""
        return set(self.hidden_track_ids_by_path().values())

    def unhide_tracks(self, paths: Iterable[str] | None = None) -> int:
        """Stop hiding *paths* (or every removed track when *paths* is None)."""
        with self._lock:
            if paths is None:
                cur = self._conn.execute("DELETE FROM hidden_tracks")
            else:
                normalized = [_norm(path) for path in paths]
                removed = 0
                for i in range(0, len(normalized), 500):
                    chunk = normalized[i:i + 500]
                    column = "path COLLATE NOCASE" if _PATH_NOCASE else "path"
                    cur = self._conn.execute(
                        f"DELETE FROM hidden_tracks WHERE {column} IN "
                        f"({','.join('?' * len(chunk))})",
                        chunk,
                    )
                    removed += int(cur.rowcount or 0)
                self._conn.commit()
                return removed
            self._conn.commit()
        return int(cur.rowcount or 0)

    @staticmethod
    def _sidebar_aggregate_queries(use_overrides: bool) -> dict[str, str]:
        if use_overrides:
            album_expr = "CASE WHEN w.album IS NULL THEN t.album ELSE w.album END"
            artist_expr = "CASE WHEN w.artist IS NULL THEN t.artist ELSE w.artist END"
            genre_expr = "CASE WHEN w.genre IS NULL THEN t.genre ELSE w.genre END"
            year_expr = (
                "CASE WHEN w.year IS NULL THEN t.year "
                "WHEN w.year = -1 THEN NULL ELSE w.year END"
            )
            art_expr = (
                "CASE WHEN w.art_key IS NULL THEN t.art_key "
                "WHEN w.art_key = '' THEN NULL ELSE w.art_key END"
            )
        else:
            album_expr = "t.album"
            artist_expr = "t.artist"
            genre_expr = "t.genre"
            year_expr = "t.year"
            art_expr = "t.art_key"

        def normalise(expr: str, unknown: str) -> str:
            return (
                f"CASE WHEN TRIM(COALESCE({expr}, ''))='' "
                f"OR casefold(TRIM({expr}))=casefold('{unknown}') "
                f"THEN '{unknown}' ELSE TRIM({expr}) END"
            )

        album = normalise(album_expr, _UNKNOWN_ALBUM)
        artist = normalise(artist_expr, _UNKNOWN_ARTIST)
        genre = normalise(genre_expr, _UNKNOWN_GENRE)
        artist_key = f"casefold({artist})"
        genre_key = f"casefold({genre})"
        year_value = f"CAST({year_expr} AS INTEGER)"
        art_key = f"NULLIF({art_expr}, '')"

        source = "tracks t"
        if use_overrides:
            source += (
                " LEFT JOIN temp._mw_sidebar_overrides w"
                " ON w.track_id = t.id"
            )
        source += f" LEFT JOIN album_splits s ON s.album = casefold({album})"
        source += " LEFT JOIN album_group_tracks g ON g.track_id = t.id"
        source += " LEFT JOIN album_groups ag ON ag.group_id = g.group_id"
        album_key = (
            f"CASE WHEN g.group_id IS NOT NULL THEN casefold({album})"
            f" || char(31) || 'group' || char(31) || g.group_id"
            f" WHEN s.mode='artist' THEN casefold({album})"
            f" || char(31) || 'artist' || char(31) || casefold({artist})"
            f" WHEN s.mode='folder' THEN casefold({album})"
            f" || char(31) || 'folder' || char(31)"
            f" || casefold(mw_dirname(t.path))"
            f" ELSE casefold({album}) END"
        )

        return {
            "albums": f"""
                SELECT MIN({album}) AS album,
                       casefold_min({artist}) AS artist,
                       casefold_min(mw_dirname(t.path)) AS folder,
                       COUNT(*) AS track_count,
                       MAX({art_key}) AS art_key,
                       {album_key} AS album_key,
                       MAX(g.group_id) AS group_id,
                       COALESCE(MAX(ag.label), '') AS group_label
                FROM {source}
                WHERE t.missing=0
                GROUP BY {album_key}
                ORDER BY casefold(MIN({album})),
                         casefold(COALESCE(MAX(ag.label), '')),
                         {album_key}
            """,
            "artists": f"""
                SELECT MIN({artist}) AS name,
                       COUNT(*) AS track_count,
                       COUNT(DISTINCT {album_key}) AS albums,
                       MAX({art_key}) AS art_key
                FROM {source}
                WHERE t.missing=0
                GROUP BY {artist_key}
                ORDER BY {artist_key}
            """,
            "genres": f"""
                SELECT MIN({genre}) AS name,
                       COUNT(*) AS track_count
                FROM {source}
                WHERE t.missing=0
                GROUP BY {genre_key}
                ORDER BY {genre_key}
            """,
            "years": f"""
                SELECT {year_value} AS year,
                       COUNT(*) AS track_count
                FROM {source}
                WHERE t.missing=0
                  AND {year_expr} IS NOT NULL
                  AND {year_value} > 0
                GROUP BY {year_value}
                ORDER BY {year_value} DESC
            """,
            "stats": f"""
                SELECT COUNT(*) AS tracks,
                       COALESCE(SUM(CAST(COALESCE(t.duration, 0) AS REAL)), 0)
                           AS seconds,
                       COUNT(DISTINCT {artist_key}) AS artists,
                       COUNT(DISTINCT {album_key}) AS albums
                FROM {source}
                WHERE t.missing=0
            """,
        }

    def _fetch_sidebar_aggregate(self, query: str) -> Any:
        rows = self._conn.execute(query).fetchall()
        return [dict(row) for row in rows]

    def library_stats(self) -> dict[str, Any]:
        query = self._sidebar_aggregate_queries(False)["stats"]
        with self._lock:
            row = self._conn.execute(query).fetchone()
        return dict(row)

    def sidebar_aggregates(
        self, overrides: dict[int, dict[str, Any]] | None = None
    ) -> dict[str, Any]:
        """Compute every sidebar aggregate in one locked pass.

        *overrides* contains sidecar metadata rows keyed by track ID.  They are
        copied into a tiny temporary table so SQLite can apply them while
        grouping instead of loading the entire library into Python.
        """
        with self._lock:
            if not overrides:
                queries = self._sidebar_aggregate_queries(False)
                return {
                    "albums": self._fetch_sidebar_aggregate(queries["albums"]),
                    "artists": self._fetch_sidebar_aggregate(queries["artists"]),
                    "genres": self._fetch_sidebar_aggregate(queries["genres"]),
                    "years": self._fetch_sidebar_aggregate(queries["years"]),
                    "stats": dict(
                        self._conn.execute(queries["stats"]).fetchone()
                    ),
                }
            try:
                self._conn.execute(
                    "DROP TABLE IF EXISTS temp._mw_sidebar_overrides"
                )
                self._conn.execute(
                    """CREATE TEMP TABLE _mw_sidebar_overrides (
                           track_id INTEGER PRIMARY KEY,
                           artist TEXT,
                           album TEXT,
                           genre TEXT,
                           year,
                           art_key TEXT
                       )"""
                )
                rows = []
                for raw_id, override in overrides.items():
                    try:
                        track_id = int(raw_id)
                    except (TypeError, ValueError):
                        continue
                    rows.append((
                        track_id,
                        override.get("artist"),
                        override.get("album"),
                        override.get("genre"),
                        override.get("year"),
                        override.get("art_key"),
                    ))
                if rows:
                    self._conn.executemany(
                        """INSERT OR REPLACE INTO _mw_sidebar_overrides
                               (track_id, artist, album, genre, year, art_key)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        rows,
                    )
                queries = self._sidebar_aggregate_queries(True)
                return {
                    "albums": self._fetch_sidebar_aggregate(queries["albums"]),
                    "artists": self._fetch_sidebar_aggregate(queries["artists"]),
                    "genres": self._fetch_sidebar_aggregate(queries["genres"]),
                    "years": self._fetch_sidebar_aggregate(queries["years"]),
                    "stats": dict(
                        self._conn.execute(queries["stats"]).fetchone()
                    ),
                }
            finally:
                try:
                    self._conn.execute(
                        "DROP TABLE IF EXISTS temp._mw_sidebar_overrides"
                    )
                except sqlite3.Error:
                    pass

    # ------------------------------------------------------------------ folders
    def add_folder(self, path: str | os.PathLike[str]) -> bool:
        path = _norm(path)
        match = "path = ? COLLATE NOCASE" if _PATH_NOCASE else "path = ?"
        with self._lock:
            exists = self._conn.execute(
                f"SELECT 1 FROM folders WHERE {match}", (path,)
            ).fetchone()
            if exists:
                return False
            self._conn.execute(
                "INSERT INTO folders (path, added_at) VALUES (?, ?)", (path, time.time())
            )
            self._conn.commit()
            self._bump_revision("folders")
        return True

    def folders(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM folders ORDER BY path COLLATE NOCASE"
            ).fetchall()
        return [dict(r) for r in rows]

    def remove_folder(self, path: str) -> None:
        match = "path = ? COLLATE NOCASE" if _PATH_NOCASE else "path = ?"
        with self._lock:
            cur = self._conn.execute(
                f"DELETE FROM folders WHERE {match}", (_norm(path),)
            )
            self._conn.commit()
            if cur.rowcount:
                self._bump_revision("folders")

    # ------------------------------------------------------------------ albums
    def album_splits(self) -> dict[str, str]:
        """Return casefolded album names mapped to their split mode."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT album, mode FROM album_splits"
            ).fetchall()
        return {
            str(row["album"]).casefold(): str(row["mode"])
            for row in rows
        }

    def set_album_split(self, album: str, mode: str) -> None:
        """Separate or merge same-named albums.

        ``mode`` is ``"artist"``, ``"folder"`` or ``""`` to merge again.
        Changing the grouping discards cover overrides for the old identities
        because they no longer point at a visible row.
        """
        name = _group_text(album, _UNKNOWN_ALBUM)
        key = name.casefold()
        mode = mode if mode in {"artist", "folder"} else ""
        with self._lock:
            if mode:
                self._conn.execute(
                    "INSERT INTO album_splits (album, mode, updated_at) "
                    "VALUES (?, ?, ?) ON CONFLICT(album) DO UPDATE SET "
                    "mode=excluded.mode, updated_at=excluded.updated_at",
                    (key, mode, time.time()),
                )
            else:
                self._conn.execute(
                    "DELETE FROM album_splits WHERE album=?", (key,)
                )
            self._conn.execute(
                "DELETE FROM album_group_tracks WHERE group_id IN "
                "(SELECT group_id FROM album_groups WHERE album_key=?)",
                (key,),
            )
            self._conn.execute(
                "DELETE FROM album_groups WHERE album_key=?", (key,)
            )
            prefix = key + _ALBUM_KEY_SEP
            self._conn.execute(
                "DELETE FROM album_covers "
                "WHERE album_key=? OR substr(album_key, 1, ?)=?",
                (key, len(prefix), prefix),
            )
            self._conn.execute(
                "DELETE FROM album_artists "
                "WHERE album_key=? OR substr(album_key, 1, ?)=?",
                (key, len(prefix), prefix),
            )
            self._conn.commit()
            self._bump_revision("albums", "album_splits", "album_groups")

    def album_groups(self) -> dict[str, Any]:
        """Return explicit same-name album groups and track assignments."""
        with self._lock:
            group_rows = self._conn.execute(
                "SELECT group_id, album, album_key, label, created_at "
                "FROM album_groups ORDER BY created_at, group_id"
            ).fetchall()
            track_rows = self._conn.execute(
                "SELECT track_id, group_id FROM album_group_tracks"
            ).fetchall()
        groups = {
            str(row["group_id"]): {
                "group_id": str(row["group_id"]),
                "album": str(row["album"] or ""),
                "album_key": str(row["album_key"] or ""),
                "label": str(row["label"] or ""),
                "created_at": float(row["created_at"] or 0),
            }
            for row in group_rows
        }
        tracks = {
            int(row["track_id"]): str(row["group_id"])
            for row in track_rows
            if str(row["group_id"]) in groups
        }
        return {"groups": groups, "tracks": tracks}

    def set_album_group(self, album: str, label: str,
                        track_ids: Iterable[int]) -> str | None:
        """Move selected songs into their own explicitly named album row.

        The songs keep the same album metadata, but receive a distinct album
        identity so they appear as a separate sidebar row and filter target.
        Existing group assignments for the selected tracks are replaced.
        """
        name = _group_text(album, _UNKNOWN_ALBUM)
        key = name.casefold()
        display = str(label or "").strip() or name
        ids: list[int] = []
        seen_ids: set[int] = set()
        for value in track_ids:
            try:
                track_id = int(value)
            except (TypeError, ValueError):
                continue
            if track_id not in seen_ids:
                seen_ids.add(track_id)
                ids.append(track_id)
        if not ids:
            return None
        with self._lock:
            existing: list[int] = []
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                rows = self._conn.execute(
                    f"SELECT id FROM tracks WHERE id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                ).fetchall()
                existing.extend(int(row["id"]) for row in rows)
            if not existing:
                return None
            group_id = uuid.uuid4().hex
            now = time.time()
            self._conn.execute(
                "INSERT INTO album_groups "
                "(group_id, album, album_key, label, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (group_id, name, key, display, now),
            )
            self._conn.executemany(
                "INSERT INTO album_group_tracks (track_id, group_id) "
                "VALUES (?, ?) ON CONFLICT(track_id) DO UPDATE SET "
                "group_id=excluded.group_id",
                [(track_id, group_id) for track_id in existing],
            )
            self._prune_album_groups_locked()
            self._conn.commit()
            self._bump_revision("album_groups", "albums")
        return group_id

    def add_tracks_to_album_group(
        self, group_id: str, track_ids: Iterable[int]
    ) -> int:
        """Assign existing library tracks to an explicit album group.

        The group must already exist. Existing assignments on the selected
        tracks are replaced. Returns the number of tracks assigned.
        """
        gid = str(group_id or "")
        if not gid:
            return 0
        ids: list[int] = []
        seen_ids: set[int] = set()
        for value in track_ids:
            try:
                track_id = int(value)
            except (TypeError, ValueError):
                continue
            if track_id not in seen_ids:
                seen_ids.add(track_id)
                ids.append(track_id)
        if not ids:
            return 0
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM album_groups WHERE group_id=?", (gid,)
            ).fetchone()
            if row is None:
                return 0
            existing: list[int] = []
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                rows = self._conn.execute(
                    f"SELECT id FROM tracks WHERE id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                ).fetchall()
                existing.extend(int(item["id"]) for item in rows)
            if not existing:
                return 0
            self._conn.executemany(
                "INSERT INTO album_group_tracks (track_id, group_id) "
                "VALUES (?, ?) ON CONFLICT(track_id) DO UPDATE SET "
                "group_id=excluded.group_id",
                [(track_id, gid) for track_id in existing],
            )
            self._prune_album_groups_locked()
            self._conn.commit()
            self._bump_revision("album_groups", "albums")
        return len(existing)

    def clear_album_group_assignments(self, track_ids: Iterable[int]) -> int:
        """Remove explicit album grouping from tracks whose album changed.

        Emptied groups and their covers are pruned. Returns the number of
        track assignments removed.
        """
        ids: list[int] = []
        seen_ids: set[int] = set()
        for value in track_ids:
            try:
                track_id = int(value)
            except (TypeError, ValueError):
                continue
            if track_id not in seen_ids:
                seen_ids.add(track_id)
                ids.append(track_id)
        if not ids:
            return 0
        with self._lock:
            removed = 0
            for start in range(0, len(ids), 500):
                chunk = ids[start:start + 500]
                cur = self._conn.execute(
                    f"DELETE FROM album_group_tracks WHERE track_id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                )
                removed += int(cur.rowcount or 0)
            pruned = self._prune_album_groups_locked()
            self._conn.commit()
            if removed or pruned:
                self._bump_revision("album_groups", "albums")
        return removed

    def remove_album_group(self, group_id: str) -> None:
        """Rejoin one explicit album group with the rest of its album name."""
        gid = str(group_id or "")
        if not gid:
            return
        with self._lock:
            row = self._conn.execute(
                "SELECT album_key FROM album_groups WHERE group_id=?",
                (gid,),
            ).fetchone()
            if row is None:
                return
            album_key = str(row["album_key"] or "")
            self._conn.execute(
                "DELETE FROM album_group_tracks WHERE group_id=?", (gid,)
            )
            self._conn.execute(
                "DELETE FROM album_groups WHERE group_id=?", (gid,)
            )
            identity = (
                f"{album_key}{_ALBUM_KEY_SEP}group{_ALBUM_KEY_SEP}{gid}"
            )
            self._conn.execute(
                "DELETE FROM album_covers WHERE album_key=?", (identity,)
            )
            self._conn.execute(
                "DELETE FROM album_artists WHERE album_key=?", (identity,)
            )
            self._conn.commit()
            self._bump_revision("album_groups", "albums")

    def album_artists(self) -> dict[str, dict[str, Any]]:
        """Return custom album artist labels keyed by album identity."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT album_key, album, artist, updated_at "
                "FROM album_artists"
            ).fetchall()
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            artist = str(row["artist"] or "").strip()
            key = str(row["album_key"] or "")
            if not key:
                continue
            result[key] = {
                "album_key": key,
                "album": str(row["album"] or ""),
                "artist": artist,
                "updated_at": float(row["updated_at"] or 0),
            }
        return result

    def set_album_artist(self, album_key: str, album: str,
                         artist: str | None) -> None:
        """Store, clear (``""``), or reset (``None``) the custom album artist."""
        key = str(album_key or "").strip()
        if not key:
            return
        with self._lock:
            if artist is not None:
                value = str(artist).strip()
                self._conn.execute(
                    "INSERT INTO album_artists "
                    "(album_key, album, artist, updated_at) "
                    "VALUES (?, ?, ?, ?) "
                    "ON CONFLICT(album_key) DO UPDATE SET "
                    "album=excluded.album, artist=excluded.artist, "
                    "updated_at=excluded.updated_at",
                    (key, str(album or ""), value, time.time()),
                )
            else:
                self._conn.execute(
                    "DELETE FROM album_artists WHERE album_key=?", (key,)
                )
            self._conn.commit()
            self._bump_revision("albums")

    def album_covers(self) -> dict[str, dict[str, Any]]:
        """Return cover overrides keyed by album identity."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT album_key, album, cover, art_key, updated_at "
                "FROM album_covers"
            ).fetchall()
        result: dict[str, dict[str, Any]] = {}
        for row in rows:
            data = row["cover"]
            result[str(row["album_key"])] = {
                "album_key": str(row["album_key"]),
                "album": str(row["album"] or ""),
                "cover": bytes(data) if data is not None else None,
                "art_key": row["art_key"],
                "updated_at": float(row["updated_at"] or 0),
            }
        return result

    def set_album_cover(self, album_key: str, album: str, *,
                        data: bytes | None = None,
                        art_key: str | None = None) -> None:
        """Store a custom image or a chosen song art key for one album row."""
        key = str(album_key or "")
        if not key:
            return
        with self._lock:
            if data is None and not art_key:
                self._conn.execute(
                    "DELETE FROM album_covers WHERE album_key=?", (key,)
                )
            else:
                self._conn.execute(
                    "INSERT INTO album_covers "
                    "(album_key, album, cover, art_key, updated_at) "
                    "VALUES (?, ?, ?, ?, ?) "
                    "ON CONFLICT(album_key) DO UPDATE SET "
                    "album=excluded.album, cover=excluded.cover, "
                    "art_key=excluded.art_key, updated_at=excluded.updated_at",
                    (key, str(album or ""), data, art_key, time.time()),
                )
            self._conn.commit()
            self._bump_revision("albums")

    def album_tracks_for_cover(self, album: str, album_key: str,
                               splits: dict[str, str] | None = None,
                               overrides: dict[int, dict[str, Any]] | None = None,
                               groups: dict[Any, Any] | None = None
                               ) -> list[dict[str, Any]]:
        """Return tracks in one album row, including split/group identities.

        When *overrides* is supplied (WAV sidecar metadata), tracks are grouped
        by their effective metadata just like the sidebar aggregates.
        """
        name = _group_text(album, _UNKNOWN_ALBUM)
        name_key = name.casefold()
        group_map: dict[Any, Any] = {}
        if isinstance(groups, dict):
            nested = groups.get("tracks")
            group_map = nested if isinstance(nested, dict) else groups
        with self._lock:
            rows = self._conn.execute(
                """SELECT id, title, artist, album, path, art_key,
                          track_number, disc_number
                   FROM tracks
                   WHERE missing=0 AND (
                       casefold(TRIM(COALESCE(album, ''))) = ?
                       OR (? = ? AND TRIM(COALESCE(album, '')) = '')
                   )
                   ORDER BY COALESCE(disc_number, 0),
                            COALESCE(track_number, 0), title COLLATE NOCASE""",
                (name_key, name_key, _UNKNOWN_ALBUM.casefold()),
            ).fetchall()
        by_id = {int(row["id"]): dict(row) for row in rows}
        if overrides:
            # A sidecar edit can move a track into this album or change its
            # artist, so include override rows whose album now matches.
            extra_ids: list[int] = []
            for raw_id, override in overrides.items():
                album_value = override.get("album")
                if album_value is None:
                    continue
                if (_group_text(album_value, _UNKNOWN_ALBUM).casefold()
                        != name_key):
                    continue
                try:
                    track_id = int(raw_id)
                except (TypeError, ValueError):
                    continue
                if track_id not in by_id:
                    extra_ids.append(track_id)
            if extra_ids:
                for track_id, track in self.tracks_by_ids(extra_ids).items():
                    if not track.get("missing"):
                        by_id[track_id] = track
        result: list[dict[str, Any]] = []
        for track in by_id.values():
            if overrides:
                override = overrides.get(int(track["id"]))
                if override:
                    if override.get("album") is not None:
                        track["album"] = override["album"]
                    if override.get("artist") is not None:
                        track["artist"] = override["artist"]
            try:
                group_id = group_map.get(int(track["id"]))
            except (TypeError, ValueError, KeyError):
                group_id = None
            if (album_identity_key(track.get("album"), track.get("artist"),
                                   track.get("path"), splits, group_id)
                    != album_key):
                continue
            result.append(track)
        result.sort(key=lambda item: (
            int(item.get("disc_number") or 0),
            int(item.get("track_number") or 0),
            str(item.get("title") or "").casefold(),
        ))
        return result

    def albums(self) -> list[dict[str, Any]]:
        query = self._sidebar_aggregate_queries(False)["albums"]
        with self._lock:
            return self._fetch_sidebar_aggregate(query)

    def artists(self) -> list[dict[str, Any]]:
        query = self._sidebar_aggregate_queries(False)["artists"]
        with self._lock:
            return self._fetch_sidebar_aggregate(query)

    def genres(self) -> list[dict[str, Any]]:
        query = self._sidebar_aggregate_queries(False)["genres"]
        with self._lock:
            return self._fetch_sidebar_aggregate(query)

    def years(self) -> list[dict[str, Any]]:
        query = self._sidebar_aggregate_queries(False)["years"]
        with self._lock:
            return self._fetch_sidebar_aggregate(query)

    # ------------------------------------------------------------------ settings
    def get_setting(self, key: str, default: str | None = None) -> str | None:
        with self._lock:
            row = self._conn.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO settings (key, value) VALUES (?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, str(value)),
            )
            self._conn.commit()

    def delete_setting(self, key: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM settings WHERE key=?", (key,))
            self._conn.commit()

    # ------------------------------------------------------------------ playlists
    def playlists(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT p.id, p.name, p.created_at, p.updated_at,
                          p.cover IS NOT NULL AS has_cover,
                          (SELECT COUNT(*) FROM playlist_tracks pt
                            JOIN tracks t ON t.id = pt.track_id
                            WHERE pt.playlist_id = p.id AND t.missing=0)
                              AS track_count
                   FROM playlists p
                   ORDER BY p.name COLLATE NOCASE, p.id"""
            ).fetchall()
        return [dict(r) for r in rows]

    def get_playlist(self, playlist_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                """SELECT p.id, p.name, p.created_at, p.updated_at,
                          p.cover IS NOT NULL AS has_cover,
                          (SELECT COUNT(*) FROM playlist_tracks pt
                            JOIN tracks t ON t.id = pt.track_id
                            WHERE pt.playlist_id = p.id AND t.missing=0)
                              AS track_count
                   FROM playlists p WHERE p.id=?""",
                (int(playlist_id),),
            ).fetchone()
        return dict(row) if row else None

    def create_playlist(self, name: str) -> int:
        name = str(name or "").strip() or "New playlist"
        now = time.time()
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO playlists (name, created_at, updated_at) VALUES (?, ?, ?)",
                (name, now, now),
            )
            self._conn.commit()
            self._bump_revision("playlists")
            return int(cur.lastrowid)

    def rename_playlist(self, playlist_id: int, name: str) -> bool:
        name = str(name or "").strip()
        if not name:
            return False
        with self._lock:
            cur = self._conn.execute(
                "UPDATE playlists SET name=?, updated_at=? WHERE id=?",
                (name, time.time(), int(playlist_id)),
            )
            self._conn.commit()
            if cur.rowcount > 0:
                self._bump_revision("playlists")
            return cur.rowcount > 0

    def delete_playlist(self, playlist_id: int) -> None:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM playlists WHERE id=?", (int(playlist_id),)
            )
            self._conn.commit()
            if cur.rowcount:
                self._bump_revision("playlists")

    def set_playlist_cover(self, playlist_id: int, data: bytes | None) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE playlists SET cover=?, updated_at=? WHERE id=?",
                (data, time.time(), int(playlist_id)),
            )
            self._conn.commit()
            if cur.rowcount > 0:
                self._bump_revision("playlists")
            return cur.rowcount > 0

    def playlist_cover(self, playlist_id: int) -> bytes | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT cover FROM playlists WHERE id=?", (int(playlist_id),)
            ).fetchone()
        if not row or row["cover"] is None:
            return None
        return bytes(row["cover"])

    def playlist_cover_keys(self, playlist_id: int,
                            limit: int = 4) -> list[str | None]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT t.art_key
                   FROM playlist_tracks pt JOIN tracks t ON t.id = pt.track_id
                   WHERE pt.playlist_id = ? AND t.missing=0
                   ORDER BY pt.position, pt.id
                   LIMIT ?""",
                (int(playlist_id), max(1, int(limit))),
            ).fetchall()
        return [row["art_key"] for row in rows]

    def playlist_tracks(self, playlist_id: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT t.*
                   FROM playlist_tracks pt JOIN tracks t ON t.id = pt.track_id
                   WHERE pt.playlist_id = ? AND t.missing=0
                   ORDER BY pt.position, pt.id""",
                (int(playlist_id),),
            ).fetchall()
        return [dict(r) for r in rows]

    def playlist_track_ids(self, playlist_id: int) -> set[int]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT pt.track_id
                   FROM playlist_tracks pt JOIN tracks t ON t.id = pt.track_id
                   WHERE pt.playlist_id = ? AND t.missing=0""",
                (int(playlist_id),),
            ).fetchall()
        return {int(row["track_id"]) for row in rows}

    def add_to_playlist(self, playlist_id: int, track_id: int) -> bool:
        """Append a track once; returns False if it is already there."""
        return self.add_tracks_to_playlist(playlist_id, [track_id]) > 0

    def add_tracks_to_playlist(
        self, playlist_id: int, track_ids: Iterable[int]
    ) -> int:
        """Append several tracks once each in a single transaction."""
        pid = int(playlist_id)
        wanted: list[int] = []
        seen: set[int] = set()
        for value in track_ids:
            try:
                track_id = int(value)
            except (TypeError, ValueError):
                continue
            if track_id not in seen:
                seen.add(track_id)
                wanted.append(track_id)
        if not wanted:
            return 0
        with self._lock:
            exists = self._conn.execute(
                "SELECT 1 FROM playlists WHERE id=?", (pid,)
            ).fetchone()
            if not exists:
                return 0
            try:
                valid: set[int] = set()
                for i in range(0, len(wanted), 500):
                    chunk = wanted[i:i + 500]
                    rows = self._conn.execute(
                        f"SELECT id FROM tracks WHERE id IN "
                        f"({','.join('?' * len(chunk))})",
                        chunk,
                    ).fetchall()
                    valid.update(int(row["id"]) for row in rows)
                existing_rows = self._conn.execute(
                    "SELECT track_id FROM playlist_tracks WHERE playlist_id=?",
                    (pid,),
                ).fetchall()
                existing = {int(row["track_id"]) for row in existing_rows}
                row = self._conn.execute(
                    "SELECT COALESCE(MAX(position), -1) AS last "
                    "FROM playlist_tracks WHERE playlist_id=?",
                    (pid,),
                ).fetchone()
                position = int(row["last"] if row else -1) + 1
                now = time.time()
                added = 0
                for track_id in wanted:
                    if track_id in existing or track_id not in valid:
                        continue
                    self._conn.execute(
                        """INSERT INTO playlist_tracks
                           (playlist_id, track_id, position, added_at)
                           VALUES (?, ?, ?, ?)""",
                        (pid, track_id, position, now),
                    )
                    existing.add(track_id)
                    position += 1
                    added += 1
                if added:
                    self._conn.execute(
                        "UPDATE playlists SET updated_at=? WHERE id=?",
                        (now, pid),
                    )
                self._conn.commit()
                if added:
                    self._bump_revision("playlists")
                return added
            except Exception:
                self._conn.rollback()
                raise

    def remove_from_playlist(self, playlist_id: int, track_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM playlist_tracks WHERE playlist_id=? AND track_id=?",
                (int(playlist_id), int(track_id)),
            )
            if cur.rowcount:
                self._conn.execute(
                    "UPDATE playlists SET updated_at=? WHERE id=?",
                    (time.time(), int(playlist_id)),
                )
            self._conn.commit()
            if cur.rowcount:
                self._bump_revision("playlists")
            return cur.rowcount > 0

    def move_playlist_track(self, playlist_id: int, track_id: int,
                            direction: int) -> bool:
        """Move a track up (-1) or down (+1) inside its playlist."""
        if not direction:
            return False
        step = -1 if direction < 0 else 1
        pid = int(playlist_id)
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id, position FROM playlist_tracks "
                "WHERE playlist_id=? ORDER BY position, id",
                (pid,),
            ).fetchall()
            ids = [int(r["track_id"]) for r in rows]
            try:
                index = ids.index(int(track_id))
            except ValueError:
                return False
            target = index + step
            if target < 0 or target >= len(ids):
                return False
            first_id, first_pos = ids[index], int(rows[index]["position"])
            second_id, second_pos = ids[target], int(rows[target]["position"])
            self._conn.execute(
                "UPDATE playlist_tracks SET position=? "
                "WHERE playlist_id=? AND track_id=?",
                (second_pos, pid, first_id),
            )
            self._conn.execute(
                "UPDATE playlist_tracks SET position=? "
                "WHERE playlist_id=? AND track_id=?",
                (first_pos, pid, second_id),
            )
            self._conn.execute(
                "UPDATE playlists SET updated_at=? WHERE id=?",
                (time.time(), pid),
            )
            self._conn.commit()
            self._bump_revision("playlists")
        return True

    def _normalise_playlist(self, playlist_id: int) -> None:
        rows = self._conn.execute(
            "SELECT track_id FROM playlist_tracks WHERE playlist_id=? "
            "ORDER BY position, id",
            (int(playlist_id),),
        ).fetchall()
        self._conn.executemany(
            "UPDATE playlist_tracks SET position=? "
            "WHERE playlist_id=? AND track_id=?",
            [
                (position, int(playlist_id), int(row["track_id"]))
                for position, row in enumerate(rows)
            ],
        )

    # ------------------------------------------------------------------ history
    def add_play(self, track_id: int, started_at: float | None = None) -> int:
        with self._lock:
            cur = self._conn.execute(
                "INSERT INTO plays (track_id, started_at, listened_seconds) VALUES (?, ?, 0)",
                (track_id, time.time() if started_at is None else started_at),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def add_listened(self, play_id: int, seconds: float) -> None:
        if seconds <= 0:
            return
        with self._lock:
            self._conn.execute(
                "UPDATE plays SET listened_seconds = listened_seconds + ? WHERE id=?",
                (seconds, play_id),
            )
            self._conn.commit()

    def delete_play(self, play_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM plays WHERE id=?", (play_id,))
            self._conn.commit()

    def wrapped_plays(self, year: int | str | None = None) -> list[dict[str, Any]]:
        """Return raw listening-history rows, optionally inside a Wrapped year."""
        clauses: list[str] = []
        params: list[Any] = []
        if year is not None and year != "all":
            settings = wrapped_config.load(self)
            start, stop = wrapped_config.bounds(int(year), settings)
            clauses.append("p.started_at >= ? AND p.started_at < ?")
            params.extend((start.timestamp(), stop.timestamp()))
        where = " AND ".join(clauses) if clauses else "1=1"
        with self._lock:
            rows = self._conn.execute(
                f"""SELECT p.id, p.track_id, p.started_at, p.listened_seconds,
                           t.path, t.title, t.artist, t.album
                    FROM plays p JOIN tracks t ON t.id = p.track_id
                    WHERE {where}
                    ORDER BY p.started_at DESC, p.id DESC""",
                tuple(params),
            ).fetchall()
        return [dict(row) for row in rows]

    def all_settings(self) -> dict[str, str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT key, value FROM settings ORDER BY key"
            ).fetchall()
        return {str(row["key"]): str(row["value"]) for row in rows}

    def sidecar_metadata(self) -> dict[str, list[dict[str, Any]]]:
        """Export database-backed metadata sidecars with stable file paths."""
        with self._lock:
            lyrics = self._conn.execute(
                "SELECT track_id, track_path, lines_json, updated_at "
                "FROM track_lyrics ORDER BY track_id"
            ).fetchall()
            notes = self._conn.execute(
                "SELECT track_id, track_path, note_text, updated_at "
                "FROM track_notes ORDER BY track_id"
            ).fetchall()
        return {
            "lyrics": [dict(row) for row in lyrics],
            "notes": [dict(row) for row in notes],
        }

    def play_years(self) -> list[int]:
        settings = wrapped_config.load(self)
        with self._lock:
            rows = self._conn.execute(
                """SELECT p.started_at, p.listened_seconds, t.path, t.duration
                   FROM plays p JOIN tracks t ON t.id = p.track_id"""
            ).fetchall()
        years = set()
        exists_cache: dict[str, bool] = {}
        for row in rows:
            if not wrapped_config.play_qualifies(
                settings,
                float(row["listened_seconds"] or 0),
                float(row["duration"] or 0),
            ):
                continue
            if settings.ignore_missing:
                path = str(row["path"] or "")
                if not path:
                    continue
                present = exists_cache.get(path)
                if present is None:
                    present = os.path.exists(path)
                    exists_cache[path] = present
                if not present:
                    continue
            stamp = float(row["started_at"])
            if wrapped_config.is_excluded(stamp, settings):
                continue
            year = wrapped_config.year_for(stamp, settings)
            if year is not None:
                years.add(year)
        return sorted(years, reverse=True)

    def wrapped_stats(
        self, year: int | str,
        metadata_overrides: dict[int, dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        settings = wrapped_config.load(self)
        all_time = year == "all"
        clauses: list[str] = []
        params_list: list[float] = []

        if not all_time:
            year_int = int(year)
            start_dt, stop_dt = wrapped_config.bounds(year_int, settings)
            clauses.append("p.started_at >= ? AND p.started_at < ?")
            params_list.extend((start_dt.timestamp(), stop_dt.timestamp()))
            for excluded_start, excluded_stop in wrapped_config.exclusion_intervals(
                year_int, settings
            ):
                clauses.append("NOT (p.started_at >= ? AND p.started_at < ?)")
                params_list.extend(
                    (excluded_start.timestamp(), excluded_stop.timestamp())
                )

        with self._lock:
            c = self._conn
            c.execute(
                "CREATE TEMP TABLE IF NOT EXISTS _wrapped_meta "
                "(track_id INTEGER PRIMARY KEY, title TEXT, artist TEXT, "
                "album TEXT, genre TEXT, art_key TEXT)"
            )
            c.execute("DELETE FROM _wrapped_meta")
            if metadata_overrides:
                c.executemany(
                    "INSERT INTO _wrapped_meta "
                    "(track_id, title, artist, album, genre, art_key) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    [
                        (int(track_id), meta.get("title"), meta.get("artist"),
                         meta.get("album"), meta.get("genre"),
                         meta.get("art_key"))
                        for track_id, meta in metadata_overrides.items()
                    ],
                )
            title_expr = "COALESCE(wm.title, t.title)"
            artist_expr = "COALESCE(wm.artist, t.artist)"
            album_expr = "COALESCE(wm.album, t.album)"
            genre_expr = "COALESCE(wm.genre, t.genre)"
            # Sidecar art_key: NULL = no override, '' = art removed, else key.
            art_key_expr = (
                "CASE WHEN wm.art_key IS NULL THEN t.art_key "
                "WHEN wm.art_key = '' THEN NULL ELSE wm.art_key END"
            )
            if all_time and settings.pause_enabled:
                span = c.execute(
                    "SELECT MIN(started_at) AS min_ts, MAX(started_at) AS max_ts FROM plays"
                ).fetchone()
                if span and span["min_ts"] is not None and span["max_ts"] is not None:
                    min_yr = datetime.fromtimestamp(float(span["min_ts"])).year
                    max_yr = datetime.fromtimestamp(float(span["max_ts"])).year
                    for pause_year in range(min_yr - 1, max_yr + 2):
                        p_start, p_stop = wrapped_config.pause_bounds(
                            pause_year, settings
                        )
                        clauses.append("NOT (p.started_at >= ? AND p.started_at < ?)")
                        params_list.extend(
                            (p_start.timestamp(), p_stop.timestamp())
                        )
            if settings.ignore_missing:
                # SQLite cannot inspect the filesystem, so keep the set of
                # playable tracks in a small temporary table for the joins.
                c.execute(
                    "CREATE TEMP TABLE IF NOT EXISTS _wrapped_keep "
                    "(id INTEGER PRIMARY KEY)"
                )
                c.execute("DELETE FROM _wrapped_keep")
                rows = c.execute("SELECT id, path FROM tracks").fetchall()
                keep = [
                    (int(row["id"]),)
                    for row in rows
                    if row["path"] and os.path.exists(str(row["path"]))
                ]
                c.executemany(
                    "INSERT INTO _wrapped_keep(id) VALUES (?)", keep
                )
                clauses.append(
                    "p.track_id IN (SELECT id FROM _wrapped_keep)"
                )
            threshold = _play_threshold_clause(settings)
            if threshold is not None:
                clauses.append(threshold[0])
                params_list.extend(threshold[1])
            where = " AND ".join(clauses) if clauses else "1=1"
            params = tuple(params_list)

            # Materialise the filtered play list once; every aggregate below
            # reads this much smaller temporary table instead of re-scanning
            # the full history with the same filters.
            c.execute(
                "CREATE TEMP TABLE IF NOT EXISTS _wrapped_plays "
                "(track_id INTEGER, started_at REAL, listened_seconds REAL)"
            )
            c.execute("DELETE FROM _wrapped_plays")
            c.execute(
                f"""INSERT INTO _wrapped_plays
                        (track_id, started_at, listened_seconds)
                    SELECT p.track_id, p.started_at, p.listened_seconds
                    FROM plays p JOIN tracks t ON t.id = p.track_id
                    WHERE {where}""",
                params,
            )

            totals = c.execute(
                f"""SELECT COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          COUNT(DISTINCT p.track_id) AS tracks,
                          COUNT(DISTINCT {artist_expr}) AS artists,
                          COUNT(DISTINCT CASE
                              WHEN {album_expr} NOT IN ('', 'Unknown Album') THEN {album_expr}
                          END) AS albums
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id"""
            ).fetchone()
            top_artists = c.execute(
                f"""SELECT {artist_expr} AS name, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          COUNT(DISTINCT t.id) AS tracks
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   GROUP BY {artist_expr} COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC, name COLLATE NOCASE
                   LIMIT 10"""
            ).fetchall()
            top_tracks = c.execute(
                f"""SELECT t.id, {title_expr} AS title, {artist_expr} AS artist,
                          {album_expr} AS album, {genre_expr} AS genre, t.duration,
                          {art_key_expr} AS art_key, t.path, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   GROUP BY p.track_id
                   ORDER BY plays DESC, seconds DESC, title COLLATE NOCASE
                   LIMIT 10"""
            ).fetchall()
            # Per-track aggregates; albums are merged in Python below using
            # album_identity_key so entries follow the same grouping rules
            # (artist/folder splits, manual groups) as the library sidebar.
            album_track_rows = c.execute(
                f"""SELECT p.track_id AS track_id,
                          {artist_expr} AS artist, {album_expr} AS album,
                          {art_key_expr} AS art_key, t.path AS path,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {album_expr} NOT IN ('', 'Unknown Album')
                   GROUP BY p.track_id
                   ORDER BY plays DESC, seconds DESC"""
            ).fetchall()
            # Every library track's effective album/art, so merged Wrapped
            # albums can show the same cover art the sidebar picks (the
            # lexicographically largest art_key across all album tracks,
            # including ones that were never played).
            album_art_rows = c.execute(
                f"""SELECT t.id AS track_id, {artist_expr} AS artist,
                          {album_expr} AS album, {art_key_expr} AS art_key,
                          t.path AS path
                   FROM tracks t
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id"""
            ).fetchall()
            top_genres = c.execute(
                f"""SELECT {genre_expr} AS name, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {genre_expr} NOT IN ('', 'Unknown Genre')
                   GROUP BY {genre_expr} COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC
                   LIMIT 8"""
            ).fetchall()
            monthly = c.execute(
                """SELECT CAST(strftime('%m', p.started_at, 'unixepoch', 'localtime') AS INTEGER) AS m,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM _wrapped_plays p
                   GROUP BY m"""
            ).fetchall()
            hourly = c.execute(
                """SELECT CAST(strftime('%H', p.started_at, 'unixepoch', 'localtime') AS INTEGER) AS h,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM _wrapped_plays p
                   GROUP BY h"""
            ).fetchall()
            days = c.execute(
                """SELECT date(p.started_at, 'unixepoch', 'localtime') AS d,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM _wrapped_plays p
                   GROUP BY d ORDER BY d"""
            ).fetchall()
            top_day_track = c.execute(
                f"""SELECT date(p.started_at, 'unixepoch', 'localtime') AS d,
                          {title_expr} AS title, {artist_expr} AS artist,
                          COUNT(*) AS plays
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   GROUP BY d, p.track_id
                   ORDER BY plays DESC, p.track_id
                   LIMIT 1"""
            ).fetchone()
            first_play = c.execute(
                f"""SELECT p.started_at, {title_expr} AS title,
                          {artist_expr} AS artist
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   ORDER BY p.started_at ASC LIMIT 1"""
            ).fetchone()
            last_play = c.execute(
                f"""SELECT p.started_at, {title_expr} AS title,
                          {artist_expr} AS artist
                   FROM _wrapped_plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   ORDER BY p.started_at DESC LIMIT 1"""
            ).fetchone()

        month_plays = [0] * 12
        month_seconds = [0.0] * 12
        for row in monthly:
            idx = int(row["m"]) - 1
            month_plays[idx] = int(row["plays"])
            month_seconds[idx] = float(row["seconds"] or 0)
        hour_plays = [0] * 24
        hour_seconds = [0.0] * 24
        for row in hourly:
            idx = int(row["h"]) % 24
            hour_plays[idx] = int(row["plays"])
            hour_seconds[idx] = float(row["seconds"] or 0)

        day_rows = [dict(r) for r in days]
        busiest_day = max(day_rows, key=lambda r: (r["plays"], r["seconds"]), default=None)
        dates = [r["d"] for r in day_rows]
        longest_streak = _longest_streak(dates)
        peak_hour = max(range(24), key=lambda h: (hour_plays[h], hour_seconds[h]), default=0)
        peak_month = max(range(12), key=lambda m: (month_plays[m], month_seconds[m]), default=0)

        # Merge per-track album rows into album entries using the same
        # identity rules as the library sidebar, so an album shared by
        # several artist strings becomes a single entry.
        try:
            album_splits = self.album_splits()
        except Exception:
            album_splits = {}
        try:
            album_groups = self.album_groups()
        except Exception:
            album_groups = {}
        group_tracks = (album_groups or {}).get("tracks") or {}

        # Canonical cover art per album identity, mirroring the sidebar's
        # "largest art_key wins" rule across every track in the album.
        canonical_art: dict[str, str] = {}
        for row in album_art_rows:
            try:
                track_id = int(row["track_id"])
            except (TypeError, ValueError):
                continue
            art_key = row["art_key"]
            if not art_key:
                continue
            key = album_identity_key(
                row["album"], row["artist"], row["path"],
                album_splits, group_tracks.get(track_id),
            )
            if key not in canonical_art or str(art_key) > str(canonical_art[key]):
                canonical_art[key] = art_key

        merged_albums: dict[str, dict[str, Any]] = {}
        for row in album_track_rows:
            try:
                track_id = int(row["track_id"])
            except (TypeError, ValueError):
                continue
            plays = int(row["plays"] or 0)
            seconds = float(row["seconds"] or 0)
            key = album_identity_key(
                row["album"], row["artist"], row["path"],
                album_splits, group_tracks.get(track_id),
            )
            entry = merged_albums.get(key)
            if entry is None:
                entry = merged_albums[key] = {
                    "album": str(row["album"] or ""),
                    "artist_plays": {},
                    "plays": 0, "seconds": 0.0,
                    "art_key": None, "rep_track_id": track_id,
                    "rep_plays": -1,
                }
            entry["plays"] += plays
            entry["seconds"] += seconds
            # Artist tags can list collaborations ("A, B"); count each
            # name separately so the subtitle doesn't repeat shared names.
            for part in str(row["artist"] or "").replace(";", ",").split(","):
                name = part.strip()
                if name:
                    entry["artist_plays"][name] = (
                        entry["artist_plays"].get(name, 0) + plays
                    )
            if plays > entry["rep_plays"]:
                entry["rep_plays"] = plays
                entry["rep_track_id"] = track_id
            # The album's canonical art (all tracks, like the sidebar)
            # includes every played track, so it is always the best pick.
            entry["art_key"] = canonical_art.get(key)

        top_albums = []
        for entry in merged_albums.values():
            artists = sorted(
                entry["artist_plays"].items(),
                key=lambda kv: (-kv[1], kv[0].casefold(), kv[0]),
            )
            names = [name for name, _ in artists]
            subtitle = ", ".join(names[:3])
            if len(names) > 3:
                subtitle += ", …"
            top_albums.append({
                "album": entry["album"],
                "artist": subtitle,
                "plays": entry["plays"],
                "seconds": entry["seconds"],
                "art_key": entry["art_key"],
                "rep_track_id": entry["rep_track_id"],
            })
        top_albums.sort(
            key=lambda r: (-int(r["plays"]), -float(r["seconds"]),
                           str(r["album"]).casefold())
        )
        top_albums = top_albums[:10]

        track_items = [dict(r) for r in top_tracks]
        album_items = [dict(r) for r in top_albums]
        self._apply_wrapped_album_covers(track_items, album_items)

        stats = {
            "year": year,
            "plays": int(totals["plays"] or 0),
            "seconds": float(totals["seconds"] or 0),
            "tracks": int(totals["tracks"] or 0),
            "artists": int(totals["artists"] or 0),
            "albums": int(totals["albums"] or 0),
            "top_artists": [dict(r) for r in top_artists],
            "top_tracks": track_items,
            "top_albums": album_items,
            "top_genres": [dict(r) for r in top_genres],
            "month_plays": month_plays,
            "month_seconds": month_seconds,
            "hour_plays": hour_plays,
            "hour_seconds": hour_seconds,
            "listening_days": len(dates),
            "longest_streak": longest_streak,
            "busiest_day": busiest_day,
            "top_day_track": dict(top_day_track) if top_day_track else None,
            "first_play": dict(first_play) if first_play else None,
            "last_play": dict(last_play) if last_play else None,
            "peak_hour": peak_hour if any(hour_plays) else None,
            "peak_month": peak_month if any(month_plays) else None,
            "top_genre": top_genres[0]["name"] if top_genres else "",
            "has_data": int(totals["plays"] or 0) > 0,
        }
        return stats

    def _apply_wrapped_album_covers(
        self,
        tracks: list[dict[str, Any]],
        albums: list[dict[str, Any]],
    ) -> None:
        """Attach custom album cover overrides to Wrapped top lists.

        Mirrors the sidebar: a cover row either supplies image bytes
        (``cover``) or a chosen song ``art_key`` that replaces the default.
        """
        try:
            covers = self.album_covers()
        except Exception:
            return
        if not covers:
            return
        try:
            splits = self.album_splits()
        except Exception:
            splits = {}
        try:
            groups = self.album_groups()
        except Exception:
            groups = {}
        group_tracks = groups.get("tracks") if isinstance(groups, dict) else None
        group_tracks = group_tracks or {}

        rep_ids: list[int] = []
        for row in albums:
            try:
                rep_ids.append(int(row.get("rep_track_id")))
            except (TypeError, ValueError):
                pass
        rep_paths: dict[int, Any] = {}
        if rep_ids:
            marks = ",".join("?" for _ in rep_ids)
            with self._lock:
                for r in self._conn.execute(
                    f"SELECT id, path FROM tracks WHERE id IN ({marks})",
                    tuple(rep_ids),
                ):
                    rep_paths[int(r["id"])] = r["path"]

        def apply(row: dict[str, Any], key: str | None) -> None:
            if not key:
                return
            cover = covers.get(key)
            if not cover:
                return
            if cover.get("cover"):
                row["cover"] = cover["cover"]
            if cover.get("art_key"):
                row["art_key"] = cover["art_key"]

        for row in tracks:
            try:
                track_id = int(row.get("id"))
            except (TypeError, ValueError):
                track_id = None
            apply(row, album_identity_key(
                row.get("album"), row.get("artist"), row.get("path"),
                splits,
                group_tracks.get(track_id) if track_id is not None else None,
            ))
        for row in albums:
            try:
                track_id = int(row.get("rep_track_id"))
            except (TypeError, ValueError):
                track_id = None
            if track_id is None:
                continue
            apply(row, album_identity_key(
                row.get("album"), row.get("artist"), rep_paths.get(track_id),
                splits, group_tracks.get(track_id),
            ))
        for row in tracks + albums:
            row.pop("rep_track_id", None)
            row.pop("path", None)

    def album_art_key(self, album: str, artist: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                """SELECT art_key FROM tracks
                   WHERE album=? AND artist=? AND missing=0
                     AND art_key IS NOT NULL LIMIT 1""",
                (album, artist),
            ).fetchone()
        return row["art_key"] if row else None

    # ------------------------------------------------------------------ lyrics
    def get_track_lyrics(self, track_id: int | None = None,
                         track_path: str | None = None) -> str | None:
        """Return stored lyrics JSON for a track by ID or normalized path."""
        with self._lock:
            row = None
            if track_id is not None:
                try:
                    row = self._conn.execute(
                        "SELECT lines_json FROM track_lyrics WHERE track_id=?",
                        (int(track_id),),
                    ).fetchone()
                except (TypeError, ValueError):
                    row = None
            if row is None and track_path:
                norm = _norm(track_path)
                row = self._conn.execute(
                    "SELECT lines_json FROM track_lyrics WHERE track_path=? LIMIT 1",
                    (norm,),
                ).fetchone()
                if row is None and _PATH_NOCASE:
                    row = self._conn.execute(
                        "SELECT lines_json FROM track_lyrics WHERE track_path=? COLLATE NOCASE LIMIT 1",
                        (norm,),
                    ).fetchone()
        return str(row["lines_json"]) if row is not None else None

    def set_track_lyrics(self, track_id: int, track_path: str,
                         lines_json: str) -> None:
        """Persist lyrics JSON for a track, or delete when empty."""
        norm = _norm(track_path) if track_path else ""
        now = time.time()
        with self._lock:
            if not lines_json or lines_json == "[]":
                self._conn.execute(
                    "DELETE FROM track_lyrics WHERE track_id=?",
                    (int(track_id),),
                )
            else:
                self._conn.execute(
                    """INSERT INTO track_lyrics (track_id, track_path, lines_json, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(track_id) DO UPDATE SET
                           track_path=excluded.track_path,
                           lines_json=excluded.lines_json,
                           updated_at=excluded.updated_at""",
                    (int(track_id), norm, str(lines_json), now),
                )
            self._conn.commit()
            self._bump_revision("lyrics")

    def delete_track_lyrics(self, track_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM track_lyrics WHERE track_id=?",
                (int(track_id),),
            )
            self._conn.commit()
            self._bump_revision("lyrics")

    def tracks_with_lyrics(self) -> set[int]:
        """Return track IDs that currently have saved lyrics."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id FROM track_lyrics WHERE lines_json != '[]'"
            ).fetchall()
        return {int(row["track_id"]) for row in rows}

    # ------------------------------------------------------------------ notes
    def get_track_note(self, track_id: int | None = None,
                       track_path: str | None = None) -> str:
        """Return the saved note for a track by ID or normalized path."""
        with self._lock:
            row = None
            if track_id is not None:
                try:
                    row = self._conn.execute(
                        "SELECT note_text FROM track_notes WHERE track_id=?",
                        (int(track_id),),
                    ).fetchone()
                except (TypeError, ValueError):
                    row = None
            if row is None and track_path:
                norm = _norm(track_path)
                row = self._conn.execute(
                    "SELECT note_text FROM track_notes WHERE track_path=? LIMIT 1",
                    (norm,),
                ).fetchone()
                if row is None and _PATH_NOCASE:
                    row = self._conn.execute(
                        "SELECT note_text FROM track_notes WHERE track_path=? COLLATE NOCASE LIMIT 1",
                        (norm,),
                    ).fetchone()
        return str(row["note_text"]) if row is not None else ""

    def set_track_note(self, track_id: int, track_path: str,
                       note_text: str) -> None:
        """Persist a note for a track, or delete it when empty."""
        norm = _norm(track_path) if track_path else ""
        text = str(note_text or "")
        now = time.time()
        with self._lock:
            if not text.strip():
                self._conn.execute(
                    "DELETE FROM track_notes WHERE track_id=?",
                    (int(track_id),),
                )
            else:
                self._conn.execute(
                    """INSERT INTO track_notes (track_id, track_path, note_text, updated_at)
                       VALUES (?, ?, ?, ?)
                       ON CONFLICT(track_id) DO UPDATE SET
                           track_path=excluded.track_path,
                           note_text=excluded.note_text,
                           updated_at=excluded.updated_at""",
                    (int(track_id), norm, text, now),
                )
            self._conn.commit()
            self._bump_revision("notes")

    # ------------------------------------------------------------------ data management
    def clear_wrapped_year(self, year: int) -> int:
        """Delete every play inside one Wrapped year's counting window."""
        settings = wrapped_config.load(self)
        start, stop = wrapped_config.bounds(int(year), settings)
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM plays WHERE started_at >= ? AND started_at < ?",
                (start.timestamp(), stop.timestamp()),
            )
            self._conn.commit()
        return int(cur.rowcount or 0)

    def clear_all_wrapped(self) -> int:
        with self._lock:
            cur = self._conn.execute("DELETE FROM plays")
            self._conn.commit()
        return int(cur.rowcount or 0)

    def reset_all(self) -> None:
        """Factory reset: remove library, history, playlists, folders and settings."""
        with self._lock:
            for table in (
                "playlist_tracks", "playlists", "plays", "track_lyrics",
                "album_group_tracks", "album_groups", "tracks", "folders",
                "favorites", "hidden_tracks",
                "album_artists", "album_splits", "album_covers",
                "settings",
            ):
                self._conn.execute(f"DELETE FROM {table}")
            try:
                self._conn.execute("DELETE FROM sqlite_sequence")
            except sqlite3.Error:
                pass
            for temp_table in ("_wrapped_keep", "_wrapped_meta", "_wrapped_plays"):
                try:
                    self._conn.execute(f"DROP TABLE IF EXISTS {temp_table}")
                except sqlite3.Error:
                    pass
            self._conn.commit()
            self._bump_revision(
                "tracks", "folders", "playlists", "favorites",
                "albums", "album_splits", "album_groups",
            )

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.commit()
                self.checkpoint()
                self._conn.close()
            except sqlite3.Error:
                pass


def _longest_streak(dates: Iterable[str]) -> int:
    best = run = 0
    previous: date | None = None
    for raw in sorted(dates):
        try:
            current = date.fromisoformat(raw)
        except ValueError:
            continue
        if previous is not None and (current - previous).days == 1:
            run += 1
        else:
            run = 1
        best = max(best, run)
        previous = current
    return best
