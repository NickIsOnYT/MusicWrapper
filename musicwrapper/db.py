"""SQLite storage for the music library, folders, settings and listening history."""
from __future__ import annotations

import os
import sqlite3
import threading
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

from . import config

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
    year          INTEGER,
    art_key       TEXT,
    size          INTEGER,
    mtime         REAL,
    added_at      REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tracks_artist ON tracks(artist COLLATE NOCASE);
CREATE INDEX IF NOT EXISTS idx_tracks_album  ON tracks(album COLLATE NOCASE);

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
"""


def _norm(path: str | os.PathLike[str]) -> str:
    return os.path.normpath(os.path.abspath(os.path.expanduser(str(path))))


def _normcase(path: str) -> str:
    return os.path.normcase(path)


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
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._conn.executescript(SCHEMA)
        self._conn.commit()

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
            meta.get("year"),
            meta.get("art_key"),
            meta.get("size"),
            meta.get("mtime"),
        )
        with self._lock:
            row = self._conn.execute("SELECT id FROM tracks WHERE path = ?", (path,)).fetchone()
            if row:
                self._conn.execute(
                    """UPDATE tracks SET title=?, artist=?, album=?, genre=?, duration=?,
                           track_number=?, year=?, art_key=?, size=?, mtime=? WHERE id=?""",
                    (*values, row["id"]),
                )
                self._conn.commit()
                return int(row["id"])
            cur = self._conn.execute(
                """INSERT INTO tracks
                   (path, title, artist, album, genre, duration, track_number, year,
                    art_key, size, mtime, added_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                (path, *values, now),
            )
            self._conn.commit()
            return int(cur.lastrowid)

    def all_tracks(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """SELECT * FROM tracks
                   ORDER BY artist COLLATE NOCASE, album COLLATE NOCASE,
                            COALESCE(track_number, 0), title COLLATE NOCASE"""
            ).fetchall()
        return [dict(r) for r in rows]

    def get_track(self, track_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM tracks WHERE id=?", (track_id,)).fetchone()
        return dict(row) if row else None

    def remove_track(self, track_id: int) -> None:
        with self._lock:
            self._conn.execute("DELETE FROM tracks WHERE id=?", (track_id,))
            self._conn.commit()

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

    def library_stats(self) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                """SELECT COUNT(*) AS tracks,
                          COALESCE(SUM(duration), 0) AS seconds,
                          COUNT(DISTINCT artist) AS artists,
                          COUNT(DISTINCT album) AS albums
                   FROM tracks"""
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
        with self._lock:
            rows = self._conn.execute(
                """SELECT DISTINCT CAST(strftime('%Y', started_at, 'unixepoch', 'localtime') AS INTEGER) AS y
                   FROM plays ORDER BY y DESC"""
            ).fetchall()
        return [int(r["y"]) for r in rows if r["y"] is not None]

    def wrapped_stats(self, year: int) -> dict[str, Any]:
        start = datetime(year, 1, 1).timestamp()
        end = datetime(year + 1, 1, 1).timestamp()
        params = (start, end)
        with self._lock:
            c = self._conn
            totals = c.execute(
                """SELECT COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          COUNT(DISTINCT p.track_id) AS tracks,
                          COUNT(DISTINCT t.artist) AS artists,
                          COUNT(DISTINCT CASE
                              WHEN t.album NOT IN ('', 'Unknown Album') THEN t.album
                          END) AS albums
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?""",
                params,
            ).fetchone()
            top_artists = c.execute(
                """SELECT t.artist AS name, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          COUNT(DISTINCT t.id) AS tracks
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?
                   GROUP BY t.artist COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC, name COLLATE NOCASE
                   LIMIT 10""",
                params,
            ).fetchall()
            top_tracks = c.execute(
                """SELECT t.id, t.title, t.artist, t.album, t.genre, t.duration,
                          t.art_key, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?
                   GROUP BY p.track_id
                   ORDER BY plays DESC, seconds DESC, t.title COLLATE NOCASE
                   LIMIT 10""",
                params,
            ).fetchall()
            top_albums = c.execute(
                """SELECT t.album, t.artist, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds,
                          MIN(t.art_key) AS art_key
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?
                     AND t.album NOT IN ('', 'Unknown Album')
                   GROUP BY t.album COLLATE NOCASE, t.artist COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC
                   LIMIT 10""",
                params,
            ).fetchall()
            top_genres = c.execute(
                """SELECT t.genre AS name, COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?
                     AND t.genre NOT IN ('', 'Unknown Genre')
                   GROUP BY t.genre COLLATE NOCASE
                   ORDER BY plays DESC, seconds DESC
                   LIMIT 8""",
                params,
            ).fetchall()
            monthly = c.execute(
                """SELECT CAST(strftime('%m', p.started_at, 'unixepoch', 'localtime') AS INTEGER) AS m,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p
                   WHERE p.started_at >= ? AND p.started_at < ?
                   GROUP BY m""",
                params,
            ).fetchall()
            hourly = c.execute(
                """SELECT CAST(strftime('%H', p.started_at, 'unixepoch', 'localtime') AS INTEGER) AS h,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p
                   WHERE p.started_at >= ? AND p.started_at < ?
                   GROUP BY h""",
                params,
            ).fetchall()
            days = c.execute(
                """SELECT date(p.started_at, 'unixepoch', 'localtime') AS d,
                          COUNT(*) AS plays,
                          COALESCE(SUM(p.listened_seconds), 0) AS seconds
                   FROM plays p
                   WHERE p.started_at >= ? AND p.started_at < ?
                   GROUP BY d ORDER BY d""",
                params,
            ).fetchall()
            top_day_track = c.execute(
                """SELECT date(p.started_at, 'unixepoch', 'localtime') AS d,
                          t.title, t.artist, COUNT(*) AS plays
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?
                   GROUP BY d, p.track_id
                   ORDER BY plays DESC, p.track_id
                   LIMIT 1""",
                params,
            ).fetchone()
            first_play = c.execute(
                """SELECT p.started_at, t.title, t.artist
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?
                   ORDER BY p.started_at ASC LIMIT 1""",
                params,
            ).fetchone()
            last_play = c.execute(
                """SELECT p.started_at, t.title, t.artist
                   FROM plays p JOIN tracks t ON t.id = p.track_id
                   WHERE p.started_at >= ? AND p.started_at < ?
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
                   WHERE album=? AND artist=? AND art_key IS NOT NULL LIMIT 1""",
                (album, artist),
            ).fetchone()
        return row["art_key"] if row else None

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.commit()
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
