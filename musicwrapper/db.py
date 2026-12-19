"""SQLite storage for the music library, folders, settings and listening history."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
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
"""


def _norm(path: str | os.PathLike[str]) -> str:
    return os.path.normpath(os.path.abspath(os.path.expanduser(str(path))))


def _normcase(path: str) -> str:
    return os.path.normcase(path)


_UNKNOWN_ALBUM = "Unknown Album"
_UNKNOWN_ARTIST = "Unknown Artist"
_UNKNOWN_GENRE = "Unknown Genre"

# Keep the write-ahead log small so committed data is folded into the main
# database regularly instead of accumulating in a very large -wal file.
_WAL_AUTOCHECKPOINT_PAGES = 256


def _group_text(value: Any, unknown: str) -> str:
    """Return trimmed text, folding blanks and placeholder names together."""
    text = str(value or "").strip()
    if not text or text.casefold() == unknown.casefold():
        return unknown
    return text


def summarise_tracks(tracks: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """Group effective track metadata for the sidebar.

    Unlike the SQL helpers on :class:`Database`, this works on the tracks after
    sidecar overrides have been applied, so WAV/unsupported-format edits are
    reflected in the sidebar as well as the library list.
    """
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

        album_key = album.casefold()
        entry = albums.get(album_key)
        if entry is None:
            entry = albums[album_key] = {
                "album": album, "artist": artist, "track_count": 0,
                "art_key": None,
            }
        entry["track_count"] += 1
        if not entry["artist"] or artist.casefold() < entry["artist"].casefold():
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
        entry["track_count"] += 1

        try:
            year = int(track.get("year") or 0)
        except (TypeError, ValueError):
            year = 0
        if year > 0:
            years[year] = years.get(year, 0) + 1

    return {
        "albums": sorted(albums.values(), key=lambda item: item["album"].casefold()),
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
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False, timeout=30)
        self._conn.row_factory = sqlite3.Row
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

    # ------------------------------------------------------------------ library
    def upsert_track(self, meta: dict[str, Any]) -> int:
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
        with self._lock:
            row = self._conn.execute(
                "SELECT id, mtime, missing FROM tracks WHERE path = ?", (path,)
            ).fetchone()
            if row:
                incoming_mtime = meta.get("mtime")
                stored_mtime = row["mtime"]
                # A scan may have read tags just before an edit and reach the
                # database after the editor's newer row update. Ignore that
                # stale snapshot instead of restoring the old tags.
                if incoming_mtime is not None and stored_mtime is not None:
                    try:
                        if float(incoming_mtime) <= float(stored_mtime):
                            if row["missing"]:
                                self._conn.execute(
                                    "UPDATE tracks SET missing=0 WHERE id=?",
                                    (row["id"],),
                                )
                                self._conn.commit()
                            return int(row["id"])
                    except (TypeError, ValueError):
                        pass
                self._conn.execute(
                    """UPDATE tracks SET title=?, artist=?, album=?, genre=?, duration=?,
                           track_number=?, disc_number=?, year=?, art_key=?, size=?,
                           mtime=?, missing=0 WHERE id=?""",
                    (*values, row["id"]),
                )
                self._conn.commit()
                return int(row["id"])
            cur = self._conn.execute(
                """INSERT INTO tracks
                   (path, title, artist, album, genre, duration, track_number,
                    disc_number, year, art_key, size, mtime, added_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (path, *values, now),
            )
            self._conn.commit()
            return int(cur.lastrowid)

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
            cur = self._conn.execute(
                """UPDATE tracks SET path=?, title=?, artist=?, album=?, genre=?,
                       duration=?, track_number=?, disc_number=?, year=?, art_key=?,
                       size=?, mtime=?, missing=0 WHERE id=?""",
                values,
            )
            if cur.rowcount == 0:
                raise KeyError(f"Track {track_id} no longer exists.")
            self._conn.commit()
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
            self._conn.execute(
                """DELETE FROM favorites
                   WHERE kind='song' AND NOT EXISTS (
                       SELECT 1 FROM tracks t
                       WHERE t.id=CAST(favorites.value AS INTEGER)
                   )"""
            )
            self._conn.commit()
            rows = self._conn.execute(
                """SELECT f.kind, f.value, f.created_at,
                          t.id AS track_id, t.title, t.artist, t.album, t.path,
                          t.art_key AS song_art_key,
                          (SELECT ta.art_key FROM tracks ta
                            WHERE f.kind='album' AND ta.album=f.value
                              AND ta.missing=0
                              AND ta.art_key IS NOT NULL AND ta.art_key!=''
                            ORDER BY ta.id LIMIT 1) AS album_art_key,
                          (SELECT tf.art_key FROM tracks tf
                            WHERE f.kind='folder' AND tf.art_key IS NOT NULL
                              AND tf.art_key!='' AND tf.missing=0 AND (
                                tf.path=f.value OR
                                substr(tf.path, 1, length(f.value)+1)=f.value || ?
                              ) ORDER BY tf.id LIMIT 1) AS folder_art_key
                   FROM favorites f
                   LEFT JOIN tracks t
                     ON f.kind='song' AND t.id=CAST(f.value AS INTEGER)
                    AND t.missing=0
                   ORDER BY f.created_at, f.id""",
                (os.sep,),
            ).fetchall()
        return [dict(row) for row in rows if row["kind"] != "song" or row["track_id"] is not None]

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

    def remove_favorite(self, kind: str, value: Any) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM favorites WHERE kind=? AND value=?",
                (str(kind), str(value)),
            )
            self._conn.commit()

    def remove_track(self, track_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM tracks WHERE id=?", (track_id,))
            self._conn.commit()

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
            self._conn.commit()
        return removed

    def clear_missing_tracks(self) -> int:
        """Permanently delete every missing track and its play history."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM tracks WHERE missing=1")
            self._conn.commit()
        return int(cur.rowcount or 0)

    def remove_tracks_under(self, root: str) -> int:
        root = _norm(root)
        prefix = _normcase(root) + os.sep
        with self._lock:
            rows = self._conn.execute("SELECT id, path FROM tracks").fetchall()
            ids = [r["id"] for r in rows if _normcase(r["path"]).startswith(prefix)]
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                self._conn.execute(
                    f"DELETE FROM tracks WHERE id IN ({','.join('?' * len(chunk))})", chunk
                )
            self._conn.commit()
        return len(ids)

    # ------------------------------------------------------------------ hidden tracks
    def hide_track(self, path: str, title: str = "", artist: str = "",
                   size: int | None = None, mtime: float | None = None) -> None:
        """Remember a removed file so a later folder scan leaves it alone.

        The size and modification time are stored too: if the file is later
        replaced with a different one at the same path, a scan treats it as a
        new addition instead of staying hidden forever.
        """
        norm = _norm(path)
        with self._lock:
            self._conn.execute(
                """INSERT INTO hidden_tracks
                       (path, title, artist, size, mtime, hidden_at)
                   VALUES (?, ?, ?, ?, ?, ?)
                   ON CONFLICT(path) DO UPDATE SET
                       title=excluded.title,
                       artist=excluded.artist,
                       size=excluded.size,
                       mtime=excluded.mtime,
                       hidden_at=excluded.hidden_at""",
                (norm, str(title or ""), str(artist or ""), size, mtime,
                 time.time()),
            )
            self._conn.commit()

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
                    cur = self._conn.execute(
                        f"DELETE FROM hidden_tracks WHERE path IN "
                        f"({','.join('?' * len(chunk))})",
                        chunk,
                    )
                    removed += int(cur.rowcount or 0)
                self._conn.commit()
                return removed
            self._conn.commit()
        return int(cur.rowcount or 0)

    def library_stats(self) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                """SELECT COUNT(*) AS tracks,
                          COALESCE(SUM(duration), 0) AS seconds,
                          COUNT(DISTINCT artist) AS artists,
                          COUNT(DISTINCT album) AS albums
                   FROM tracks WHERE missing=0"""
            ).fetchone()
        return dict(row)

    # ------------------------------------------------------------------ folders
    def add_folder(self, path: str | os.PathLike[str]) -> bool:
        path = _norm(path)
        with self._lock:
            exists = self._conn.execute("SELECT 1 FROM folders WHERE path=?", (path,)).fetchone()
            if exists:
                return False
            self._conn.execute(
                "INSERT INTO folders (path, added_at) VALUES (?, ?)", (path, time.time())
            )
            self._conn.commit()
        return True

    def folders(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM folders ORDER BY path COLLATE NOCASE"
            ).fetchall()
        return [dict(r) for r in rows]

    def remove_folder(self, path: str) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM folders WHERE path=?", (_norm(path),))
            self._conn.commit()

    # ------------------------------------------------------------------ albums
    def albums(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT CASE
                              WHEN TRIM(COALESCE(album, ''))=''
                                OR LOWER(TRIM(album))='unknown album'
                              THEN 'Unknown Album' ELSE TRIM(album)
                          END AS album,
                          MIN(artist) AS artist, COUNT(*) AS track_count,
                          MAX(art_key) AS art_key
                   FROM tracks
                   WHERE missing=0
                   GROUP BY CASE
                                WHEN TRIM(COALESCE(album, ''))=''
                                  OR LOWER(TRIM(album))='unknown album'
                                THEN 'Unknown Album' ELSE TRIM(album)
                            END COLLATE NOCASE
                   ORDER BY album COLLATE NOCASE"""
            ).fetchall()
        return [dict(r) for r in rows]

    def artists(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT CASE
                              WHEN TRIM(COALESCE(artist, ''))=''
                                OR LOWER(TRIM(artist))='unknown artist'
                              THEN 'Unknown Artist' ELSE TRIM(artist)
                          END AS name,
                          COUNT(*) AS track_count,
                          COUNT(DISTINCT album) AS albums,
                          MAX(art_key) AS art_key
                   FROM tracks
                   WHERE missing=0
                   GROUP BY CASE
                                WHEN TRIM(COALESCE(artist, ''))=''
                                  OR LOWER(TRIM(artist))='unknown artist'
                                THEN 'Unknown Artist' ELSE TRIM(artist)
                            END COLLATE NOCASE
                   ORDER BY name COLLATE NOCASE"""
            ).fetchall()
        return [dict(r) for r in rows]

    def genres(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT CASE
                              WHEN TRIM(COALESCE(genre, ''))=''
                                OR LOWER(TRIM(genre))='unknown genre'
                              THEN 'Unknown Genre' ELSE TRIM(genre)
                          END AS name,
                          COUNT(*) AS track_count
                   FROM tracks
                   WHERE missing=0
                   GROUP BY CASE
                                WHEN TRIM(COALESCE(genre, ''))=''
                                  OR LOWER(TRIM(genre))='unknown genre'
                                THEN 'Unknown Genre' ELSE TRIM(genre)
                            END COLLATE NOCASE
                   ORDER BY name COLLATE NOCASE"""
            ).fetchall()
        return [dict(r) for r in rows]

    def years(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT year, COUNT(*) AS track_count
                   FROM tracks
                   WHERE missing=0 AND year IS NOT NULL AND year > 0
                   GROUP BY year
                   ORDER BY year DESC"""
            ).fetchall()
        return [dict(r) for r in rows]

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
            return cur.rowcount > 0

    def delete_playlist(self, playlist_id: int) -> None:
        with self._lock:
            self._conn.execute(
                "DELETE FROM playlists WHERE id=?", (int(playlist_id),)
            )
            self._conn.commit()

    def set_playlist_cover(self, playlist_id: int, data: bytes | None) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "UPDATE playlists SET cover=?, updated_at=? WHERE id=?",
                (data, time.time(), int(playlist_id)),
            )
            self._conn.commit()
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

    def add_to_playlist(self, playlist_id: int, track_id: int) -> bool:
        """Append a track once; returns False if it is already there."""
        with self._lock:
            exists = self._conn.execute(
                "SELECT 1 FROM playlists WHERE id=?", (int(playlist_id),)
            ).fetchone()
            if not exists:
                return False
            duplicate = self._conn.execute(
                "SELECT 1 FROM playlist_tracks WHERE playlist_id=? AND track_id=?",
                (int(playlist_id), int(track_id)),
            ).fetchone()
            if duplicate:
                return False
            row = self._conn.execute(
                "SELECT COALESCE(MAX(position), -1) AS last FROM playlist_tracks "
                "WHERE playlist_id=?",
                (int(playlist_id),),
            ).fetchone()
            position = int(row["last"] if row else -1) + 1
            self._conn.execute(
                """INSERT INTO playlist_tracks
                   (playlist_id, track_id, position, added_at) VALUES (?, ?, ?, ?)""",
                (int(playlist_id), int(track_id), position, time.time()),
            )
            self._conn.execute(
                "UPDATE playlists SET updated_at=? WHERE id=?",
                (time.time(), int(playlist_id)),
            )
            self._conn.commit()
        return True

    def remove_from_playlist(self, playlist_id: int, track_id: int) -> bool:
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM playlist_tracks WHERE playlist_id=? AND track_id=?",
                (int(playlist_id), int(track_id)),
            )
            if cur.rowcount:
                self._normalise_playlist(int(playlist_id))
                self._conn.execute(
                    "UPDATE playlists SET updated_at=? WHERE id=?",
                    (time.time(), int(playlist_id)),
                )
            self._conn.commit()
            return cur.rowcount > 0

    def move_playlist_track(self, playlist_id: int, track_id: int,
                            direction: int) -> bool:
        """Move a track up (-1) or down (+1) inside its playlist."""
        if not direction:
            return False
        step = -1 if direction < 0 else 1
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id FROM playlist_tracks WHERE playlist_id=? "
                "ORDER BY position, id",
                (int(playlist_id),),
            ).fetchall()
            ids = [int(r["track_id"]) for r in rows]
            try:
                index = ids.index(int(track_id))
            except ValueError:
                return False
            target = index + step
            if target < 0 or target >= len(ids):
                return False
            ids[index], ids[target] = ids[target], ids[index]
            for position, value in enumerate(ids):
                self._conn.execute(
                    "UPDATE playlist_tracks SET position=? "
                    "WHERE playlist_id=? AND track_id=?",
                    (position, int(playlist_id), value),
                )
            self._conn.execute(
                "UPDATE playlists SET updated_at=? WHERE id=?",
                (time.time(), int(playlist_id)),
            )
            self._conn.commit()
        return True

    def _normalise_playlist(self, playlist_id: int) -> None:
        rows = self._conn.execute(
            "SELECT track_id FROM playlist_tracks WHERE playlist_id=? "
            "ORDER BY position, id",
            (int(playlist_id),),
        ).fetchall()
        for position, row in enumerate(rows):
            self._conn.execute(
                "UPDATE playlist_tracks SET position=? "
                "WHERE playlist_id=? AND track_id=?",
                (position, int(playlist_id), int(row["track_id"])),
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

    def play_years(self) -> list[int]:
        settings = wrapped_config.load(self)
        with self._lock:
            rows = self._conn.execute(
                """SELECT p.started_at, t.path
                   FROM plays p JOIN tracks t ON t.id = p.track_id"""
            ).fetchall()
        years = set()
        for row in rows:
            if settings.ignore_missing:
                path = str(row["path"] or "")
                if not path or not os.path.exists(path):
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
                "album TEXT, genre TEXT)"
            )
            c.execute("DELETE FROM _wrapped_meta")
            if metadata_overrides:
                c.executemany(
                    "INSERT INTO _wrapped_meta "
                    "(track_id, title, artist, album, genre) VALUES (?, ?, ?, ?, ?)",
                    [
                        (int(track_id), meta.get("title"), meta.get("artist"),
                         meta.get("album"), meta.get("genre"))
                        for track_id, meta in metadata_overrides.items()
                    ],
                )
            title_expr = "COALESCE(wm.title, t.title)"
            artist_expr = "COALESCE(wm.artist, t.artist)"
            album_expr = "COALESCE(wm.album, t.album)"
            genre_expr = "COALESCE(wm.genre, t.genre)"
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
            where = " AND ".join(clauses) if clauses else "1=1"
            params = tuple(params_list)

            totals = c.execute(
                f"""SELECT COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          COUNT(DISTINCT p.track_id) AS tracks,
                          COUNT(DISTINCT {artist_expr}) AS artists,
                          COUNT(DISTINCT CASE
                              WHEN {album_expr} NOT IN ('', 'Unknown Album') THEN {album_expr}
                          END) AS albums
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}""",
                params,
            ).fetchone()
            top_artists = c.execute(
                f"""SELECT {artist_expr} AS name, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          COUNT(DISTINCT t.id) AS tracks
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}
                   GROUP BY {artist_expr} COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC, name COLLATE NOCASE
                   LIMIT 10""",
                params,
            ).fetchall()
            top_tracks = c.execute(
                f"""SELECT t.id, {title_expr} AS title, {artist_expr} AS artist,
                          {album_expr} AS album, {genre_expr} AS genre, t.duration,
                          t.art_key, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}
                   GROUP BY p.track_id
                   ORDER BY plays DESC, seconds DESC, title COLLATE NOCASE
                   LIMIT 10""",
                params,
            ).fetchall()
            top_albums = c.execute(
                f"""SELECT {album_expr} AS album, {artist_expr} AS artist, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          MIN(t.art_key) AS art_key
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}
                     AND {album_expr} NOT IN ('', 'Unknown Album')
                   GROUP BY {album_expr} COLLATE NOCASE, {artist_expr} COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC
                   LIMIT 10""",
                params,
            ).fetchall()
            top_genres = c.execute(
                f"""SELECT {genre_expr} AS name, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}
                     AND {genre_expr} NOT IN ('', 'Unknown Genre')
                   GROUP BY {genre_expr} COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC
                   LIMIT 8""",
                params,
            ).fetchall()
            monthly = c.execute(
                f"""SELECT CAST(strftime('%m', p.started_at, 'unixepoch', 'localtime') AS INTEGER) AS m,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p
                   WHERE {where}
                   GROUP BY m""",
                params,
            ).fetchall()
            hourly = c.execute(
                f"""SELECT CAST(strftime('%H', p.started_at, 'unixepoch', 'localtime') AS INTEGER) AS h,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p
                   WHERE {where}
                   GROUP BY h""",
                params,
            ).fetchall()
            days = c.execute(
                f"""SELECT date(p.started_at, 'unixepoch', 'localtime') AS d,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p
                   WHERE {where}
                   GROUP BY d ORDER BY d""",
                params,
            ).fetchall()
            top_day_track = c.execute(
                f"""SELECT date(p.started_at, 'unixepoch', 'localtime') AS d,
                          {title_expr} AS title, {artist_expr} AS artist,
                          COUNT(*) AS plays
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}
                   GROUP BY d, p.track_id
                   ORDER BY plays DESC, p.track_id
                   LIMIT 1""",
                params,
            ).fetchone()
            first_play = c.execute(
                f"""SELECT p.started_at, {title_expr} AS title,
                          {artist_expr} AS artist
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}
                   ORDER BY p.started_at ASC LIMIT 1""",
                params,
            ).fetchone()
            last_play = c.execute(
                f"""SELECT p.started_at, {title_expr} AS title,
                          {artist_expr} AS artist
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   LEFT JOIN _wrapped_meta wm ON wm.track_id = t.id
                   WHERE {where}
                   ORDER BY p.started_at DESC LIMIT 1""",
                params,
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

        stats = {
            "year": year,
            "plays": int(totals["plays"] or 0),
            "seconds": float(totals["seconds"] or 0),
            "tracks": int(totals["tracks"] or 0),
            "artists": int(totals["artists"] or 0),
            "albums": int(totals["albums"] or 0),
            "top_artists": [dict(r) for r in top_artists],
            "top_tracks": [dict(r) for r in top_tracks],
            "top_albums": [dict(r) for r in top_albums],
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

    def album_art_key(self, album: str, artist: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                """SELECT art_key FROM tracks
                   WHERE album=? AND artist=? AND missing=0
                     AND art_key IS NOT NULL LIMIT 1""",
                (album, artist),
            ).fetchone()
        return row["art_key"] if row else None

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
                "playlist_tracks", "playlists", "plays", "tracks", "folders",
                "favorites", "hidden_tracks",
                "settings",
            ):
                self._conn.execute(f"DELETE FROM {table}")
            try:
                self._conn.execute("DELETE FROM sqlite_sequence")
            except sqlite3.Error:
                pass
            try:
                self._conn.execute("DROP TABLE IF EXISTS _wrapped_keep")
            except sqlite3.Error:
                pass
            self._conn.commit()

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
