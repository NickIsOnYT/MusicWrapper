"""Sidecar metadata store for audio files without reliable tag writing.

Files whose format does not support writable tags (WAV, WebM, MKV, AVI, and
others) store edits here instead of in the audio file itself.  The store lives
in a small SQLite database alongside the main library database.
"""
from __future__ import annotations

import os
import sqlite3
import threading
from pathlib import Path
from typing import Any, Iterable

from . import config

_DB_PATH = config.DATA_DIR / "wav_metadata.db"

_SCHEMA = """
CREATE TABLE IF NOT EXISTS wav_metadata (
    track_id      INTEGER PRIMARY KEY,
    title         TEXT,
    artist        TEXT,
    album         TEXT,
    genre         TEXT,
    year          INTEGER,
    track_number  INTEGER,
    disc_number   INTEGER,
    art_key       TEXT
);

CREATE TABLE IF NOT EXISTS wav_art (
    key   TEXT PRIMARY KEY,
    data  BLOB NOT NULL
);
"""

_WAL_AUTOCHECKPOINT_PAGES = 256

# Fields stored in the sidecar (all are nullable - None means "not overridden").
_FIELDS = ("title", "artist", "album", "genre", "year",
           "track_number", "disc_number", "art_key")


class WavMetaStore:
    """Thread-safe sidecar metadata store keyed by library track ID."""

    def __init__(self, path: str | Path | None = None):
        self._path = Path(path) if path else _DB_PATH
        self._path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._revision = 0
        self._conn = sqlite3.connect(
            str(self._path), check_same_thread=False, timeout=30
        )
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA synchronous=NORMAL")
        self._conn.execute(
            f"PRAGMA wal_autocheckpoint={_WAL_AUTOCHECKPOINT_PAGES}"
        )
        self._conn.executescript(_SCHEMA)
        self._conn.commit()
        self.checkpoint()
        self._restore_art_cache()

    def revision(self) -> int:
        """Return a counter that increments whenever overrides change."""
        with self._lock:
            return int(self._revision)

    def _bump_revision(self) -> None:
        self._revision = int(self._revision) + 1

    def checkpoint(self, mode: str = "TRUNCATE") -> bool:
        """Copy committed WAL pages into the sidecar database file."""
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
        try:
            return os.path.getsize(str(self._path) + "-wal")
        except OSError:
            return 0

    def trim_wal(self, min_bytes: int = 256 * 1024) -> bool:
        try:
            main_size = self._path.stat().st_size
        except OSError:
            main_size = 0
        if self.wal_size() <= max(int(min_bytes), main_size):
            return False
        return self.checkpoint("TRUNCATE")

    def _restore_art_cache(self) -> None:
        """Re-populate the main art cache from wav_art for any missing files."""
        from . import metadata as md
        with self._lock:
            rows = self._conn.execute("SELECT key, data FROM wav_art").fetchall()
        for row in rows:
            key = row["key"]
            data = row["data"]
            cache_file = md.art_cache_path(key)
            if not cache_file.exists():
                try:
                    cache_file.write_bytes(data)
                except OSError:
                    pass

    # ------------------------------------------------------------------ write

    def save(
        self,
        track_id: int,
        values: dict[str, Any],
        art_data: bytes | None = None,
        remove_art: bool = False,
    ) -> str | None:
        """Persist sidecar metadata for one track.

        Returns the art_key that was stored (or None), so the caller can update
        the in-memory track dict.
        """
        from . import metadata as md

        art_key: str | None = values.get("art_key")

        # A NULL sidecar value means "no override". Use empty/sentinel values
        # for explicit clears so they can be distinguished from untouched tags.
        if art_data is None and not remove_art:
            with self._lock:
                row = self._conn.execute(
                    "SELECT art_key FROM wav_metadata WHERE track_id=?",
                    (int(track_id),),
                ).fetchone()
            if row is not None:
                art_key = row["art_key"]

        if remove_art:
            art_key = None
        elif art_data is not None:
            # Store the raw bytes in wav_art and derive the key from them.
            art_key = md._store_art(art_data)
            if art_key is not None:
                with self._lock:
                    self._conn.execute(
                        "INSERT OR REPLACE INTO wav_art (key, data) VALUES (?, ?)",
                        (art_key, art_data),
                    )

        with self._lock:
            self._conn.execute(
                """INSERT INTO wav_metadata
                       (track_id, title, artist, album, genre, year,
                        track_number, disc_number, art_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT(track_id) DO UPDATE SET
                       title=excluded.title,
                       artist=excluded.artist,
                       album=excluded.album,
                       genre=excluded.genre,
                       year=excluded.year,
                       track_number=excluded.track_number,
                       disc_number=excluded.disc_number,
                       art_key=excluded.art_key""",
                (
                    int(track_id),
                    str(values.get("title") or "").strip(),
                    str(values.get("artist") or "").strip(),
                    str(values.get("album") or "").strip(),
                    str(values.get("genre") or "").strip(),
                    -1 if values.get("year") is None else values["year"],
                    -1 if values.get("track_number") is None else values["track_number"],
                    -1 if values.get("disc_number") is None else values["disc_number"],
                    "" if remove_art else art_key,
                ),
            )
            self._conn.commit()
            self._bump_revision()

        return art_key

    def reassign_tracks(self, mapping: dict[int, int]) -> int:
        """Move saved sidecar rows from removed track IDs to restored IDs.

        Used when a hidden track is added back and SQLite gives it a new
        primary key.  Existing destinations are replaced so the restored
        track keeps its previous edits.  Returns the number of rows moved.
        """
        pairs: list[tuple[int, int]] = []
        for raw_old, raw_new in mapping.items():
            try:
                old_id = int(raw_old)
                new_id = int(raw_new)
            except (TypeError, ValueError):
                continue
            if old_id != new_id:
                pairs.append((old_id, new_id))
        if not pairs:
            return 0
        moved_rows: dict[int, dict[str, Any]] = {}
        with self._lock:
            source_ids = sorted({old_id for old_id, _new_id in pairs})
            for old_id in source_ids:
                row = self._conn.execute(
                    "SELECT * FROM wav_metadata WHERE track_id=?", (old_id,)
                ).fetchone()
                if row is not None:
                    moved_rows[old_id] = dict(row)
            if not moved_rows:
                return 0
            target_rows: dict[int, dict[str, Any]] = {}
            for old_id, new_id in pairs:
                row = moved_rows.get(old_id)
                if row is not None:
                    target_rows[new_id] = row
            if not target_rows:
                return 0
            ids = sorted(set(moved_rows) | set(target_rows))
            for i in range(0, len(ids), 500):
                chunk = ids[i:i + 500]
                self._conn.execute(
                    f"DELETE FROM wav_metadata WHERE track_id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                )
            self._conn.executemany(
                """INSERT INTO wav_metadata
                       (track_id, title, artist, album, genre, year,
                        track_number, disc_number, art_key)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                [
                    (
                        new_id, row.get("title"), row.get("artist"),
                        row.get("album"), row.get("genre"), row.get("year"),
                        row.get("track_number"), row.get("disc_number"),
                        row.get("art_key"),
                    )
                    for new_id, row in target_rows.items()
                ],
            )
            self._conn.commit()
            self._bump_revision()
        return len(target_rows)

    # ------------------------------------------------------------------ read

    def load(self, track_id: int) -> dict[str, Any] | None:
        """Return the sidecar row for *track_id*, or None if there is none."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM wav_metadata WHERE track_id=?", (int(track_id),)
            ).fetchone()
        return dict(row) if row else None

    def apply_to_track(self, track: dict[str, Any]) -> dict[str, Any]:
        """Return a copy of *track* with any sidecar overrides applied."""
        track_id = track.get("id")
        if track_id is None:
            return track
        row = self.load(int(track_id))
        if row is None:
            return track
        result = dict(track)
        for field in _FIELDS:
            value = row.get(field)
            if value is not None:
                if field in {"year", "track_number", "disc_number"} and value == -1:
                    result[field] = None
                elif field == "art_key" and value == "":
                    result[field] = None
                else:
                    result[field] = value
        return result

    def apply_to_tracks(self, tracks: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Bulk-apply sidecar overrides for a list of tracks efficiently."""
        if not tracks:
            return tracks
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM wav_metadata"
            ).fetchall()
        overrides: dict[int, dict[str, Any]] = {int(r["track_id"]): dict(r) for r in rows}
        if not overrides:
            return tracks
        result = []
        for track in tracks:
            tid = track.get("id")
            row = overrides.get(int(tid)) if tid is not None else None
            if row is None:
                result.append(track)
            else:
                merged = dict(track)
                for field in _FIELDS:
                    value = row.get(field)
                    if value is not None:
                        if field in {"year", "track_number", "disc_number"} and value == -1:
                            merged[field] = None
                        elif field == "art_key" and value == "":
                            merged[field] = None
                        else:
                            merged[field] = value
                result.append(merged)
        return result

    # ------------------------------------------------------------------ maintenance

    def has_overrides(self) -> bool:
        """Return whether any sidecar metadata row exists."""
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM wav_metadata LIMIT 1"
            ).fetchone()
        return row is not None

    def sidebar_overrides(self) -> dict[int, dict[str, Any]]:
        """Return only override fields that can affect sidebar aggregates."""
        fields = ("artist", "album", "genre", "year", "art_key")
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id, artist, album, genre, year, art_key "
                "FROM wav_metadata"
            ).fetchall()
        result: dict[int, dict[str, Any]] = {}
        for row in rows:
            if all(row[field] is None for field in fields):
                continue
            result[int(row["track_id"])] = {
                field: row[field] for field in fields
            }
        return result

    def track_ids(self) -> list[int]:
        """Return all track IDs that have sidecar entries."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id FROM wav_metadata"
            ).fetchall()
        return [int(r["track_id"]) for r in rows]

    def entries(self) -> list[dict[str, Any]]:
        """Return every sidecar row ordered by track ID."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM wav_metadata ORDER BY track_id"
            ).fetchall()
        return [dict(row) for row in rows]

    def art_entries(self) -> list[dict[str, Any]]:
        """Return stored sidecar artwork as raw bytes for backup export."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT key, data FROM wav_art ORDER BY key"
            ).fetchall()
        return [
            {"key": str(row["key"]), "data": bytes(row["data"])}
            for row in rows
        ]

    def remove(self, track_id: int) -> int:
        """Delete the sidecar entry for one track. Returns rows removed."""
        with self._lock:
            cur = self._conn.execute(
                "DELETE FROM wav_metadata WHERE track_id=?", (int(track_id),)
            )
            self._conn.commit()
            removed = int(cur.rowcount or 0)
            if removed:
                self._bump_revision()
        return removed

    def remove_many(self, track_ids: Iterable[int]) -> int:
        """Delete several sidecar entries in one transaction."""
        ids: list[int] = []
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
                    f"DELETE FROM wav_metadata WHERE track_id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                )
                removed += int(cur.rowcount or 0)
            self._conn.commit()
            if removed:
                self._bump_revision()
        return removed

    def size_bytes(self) -> int:
        """Return the on-disk size of the sidecar database, WAL included."""
        total = 0
        for suffix in ("", "-wal"):
            try:
                total += Path(str(self._path) + suffix).stat().st_size
            except OSError:
                continue
        return total

    def wrapped_overrides(self) -> dict[int, dict[str, Any]]:
        """Return metadata overrides used by Wrapped's SQL aggregations."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT track_id, title, artist, album, genre, art_key "
                "FROM wav_metadata"
            ).fetchall()
        return {int(row["track_id"]): dict(row) for row in rows}

    def purge_all(self) -> int:
        """Delete every sidecar entry. Returns the number of rows removed."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM wav_metadata")
            self._conn.execute("DELETE FROM wav_art")
            self._conn.commit()
            self._bump_revision()
        return cur.rowcount

    def purge_orphans(self, existing_ids: set[int]) -> int:
        """Delete entries whose track_id is no longer in the library.

        Returns the number of rows removed.
        """
        stale = [tid for tid in self.track_ids() if tid not in existing_ids]
        if not stale:
            return 0
        with self._lock:
            for i in range(0, len(stale), 500):
                chunk = stale[i:i + 500]
                self._conn.execute(
                    f"DELETE FROM wav_metadata WHERE track_id IN "
                    f"({','.join('?' * len(chunk))})",
                    chunk,
                )
            self._conn.commit()
            self._bump_revision()
        return len(stale)

    def close(self) -> None:
        with self._lock:
            try:
                self._conn.commit()
                self.checkpoint()
                self._conn.close()
            except Exception:
                pass
