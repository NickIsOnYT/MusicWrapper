"""VLC-backed playback with a queue, shuffle, repeat and listening tracking."""
from __future__ import annotations

import os
import random
import sys
import time
from pathlib import Path
from typing import Any, Callable

from . import config


class PlaybackUnavailable(RuntimeError):
    pass


_vlc = None


def _vlc_library_name() -> str:
    if os.name == "nt":
        return "libvlc.dll"
    if sys.platform == "darwin":
        return "libvlc.dylib"
    return "libvlc.so"


def _find_vlc_dir() -> Path | None:
    candidates: list[Path] = []
    env_home = os.environ.get("VLC_HOME") or os.environ.get("VLC_PATH")
    if env_home:
        candidates.append(Path(env_home))
    env_lib = os.environ.get("PYTHON_VLC_LIB_PATH")
    if env_lib:
        candidates.append(Path(env_lib).expanduser().parent)
    if os.name == "nt":
        for variable in ("PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432"):
            base = os.environ.get(variable)
            if base:
                candidates.append(Path(base) / "VideoLAN" / "VLC")
        try:
            import winreg

            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\VideoLAN\VLC") as key:
                install_dir, _ = winreg.QueryValueEx(key, "InstallDir")
                candidates.append(Path(install_dir))
        except Exception:
            pass
        for letter in ("C", "D", "E"):
            candidates.append(Path(f"{letter}:/Program Files/VideoLAN/VLC"))
    elif sys.platform == "darwin":
        app_libs = [
            Path("/Applications/VLC.app/Contents/MacOS/lib"),
            Path("/Applications/VLC.app/Contents/MacOS"),
            Path.home() / "Applications/VLC.app/Contents/MacOS/lib",
            Path.home() / "Applications/VLC.app/Contents/MacOS",
            Path("/opt/homebrew/lib"),
            Path("/usr/local/lib"),
        ]
        candidates.extend(app_libs)
        # Homebrew installs versioned Cellar directories; check any installed
        # VLC keg's lib folder as a fallback.
        for root in (Path("/opt/homebrew/Cellar/vlc"), Path("/usr/local/Cellar/vlc")):
            try:
                if root.is_dir():
                    for keg in sorted(root.iterdir(), reverse=True):
                        candidates.append(keg / "lib")
            except OSError:
                pass
    else:
        candidates.extend([Path("/usr/lib/vlc"), Path("/usr/local/lib/vlc")])

    library = _vlc_library_name()
    for directory in candidates:
        try:
            if (directory / library).exists():
                return directory
        except OSError:
            continue
    return None


def load_vlc():
    global _vlc
    if _vlc is not None:
        return _vlc
    directory = _find_vlc_dir()
    library = _vlc_library_name()
    if directory is not None:
        if os.name == "nt":
            try:
                os.add_dll_directory(str(directory))  # type: ignore[attr-defined]
            except Exception:
                pass
        elif sys.platform == "darwin":
            # Help dlopen resolve sibling VLC libraries; libvlc itself is
            # loaded by absolute path through PYTHON_VLC_LIB_PATH.
            current = os.environ.get("DYLD_LIBRARY_PATH", "")
            if str(directory) not in current.split(os.pathsep):
                os.environ["DYLD_LIBRARY_PATH"] = (
                    str(directory) + (os.pathsep + current if current else "")
                )
            plugins = directory.parent / "plugins"
            if plugins.is_dir() and "VLC_PLUGIN_PATH" not in os.environ:
                os.environ["VLC_PLUGIN_PATH"] = str(plugins)
        os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
        dll = directory / library
        if dll.exists():
            os.environ["PYTHON_VLC_LIB_PATH"] = str(dll)
    try:
        import vlc as module
    except Exception as exc:  # pragma: no cover
        raise PlaybackUnavailable(
            "VLC could not be loaded. Install VLC from https://www.videolan.org/vlc/ "
            "and restart MusicWrapper."
        ) from exc
    _vlc = module
    return module


class Player:
    MIN_SPEED_PERCENT = 30.0
    MAX_SPEED_PERCENT = 200.0

    def __init__(
        self,
        db: Any,
        on_track_changed: Callable[[dict[str, Any] | None], None] | None = None,
        on_state_changed: Callable[[bool], None] | None = None,
        on_error: Callable[[str], None] | None = None,
    ):
        self.db = db
        self.on_track_changed = on_track_changed or (lambda _track: None)
        self.on_state_changed = on_state_changed or (lambda _playing: None)
        self.on_error = on_error or (lambda _message: None)

        self.queue: list[dict[str, Any]] = []
        self.index: int | None = None
        self.current: dict[str, Any] | None = None
        self.playing = False

        try:
            self.volume = max(0, min(100, int(db.get_setting("volume", "80") or 80)))
        except ValueError:
            self.volume = 80
        self._last_volume = self.volume or 80
        self.shuffle = db.get_setting("shuffle", "0") == "1"
        repeat = db.get_setting("repeat", "off") or "off"
        self.repeat = repeat if repeat in {"off", "all", "one"} else "off"
        try:
            self.speed_percent = max(
                self.MIN_SPEED_PERCENT,
                min(self.MAX_SPEED_PERCENT,
                    float(db.get_setting("playback_speed", "100") or 100))
            )
        except (TypeError, ValueError):
            self.speed_percent = 100.0
        self.vlc = load_vlc()
        self.instance = self.vlc.Instance(
            "--no-video", "--no-osd", "--quiet", "--no-video-title-show"
        )
        if self.instance is None:
            raise PlaybackUnavailable("VLC could not create a playback instance.")
        self.media_player = self.instance.media_player_new()
        self._volume_reapply = 0
        self._apply_volume()
        self._play_id: int | None = None
        self._pending = 0.0
        self._last_tick = time.monotonic()
        self._session_active = False
        self._end_handled = False
        self._history: list[int] = []
        # Upcoming indices for the current shuffle cycle.  A shuffled bag
        # plays every queued track once before any track can repeat, instead
        # of picking independently and often replaying the same song.
        self._shuffle_bag: list[int] = []
        self._last_persist = time.monotonic()
        self._volume_muted = False
        self._rate_pending = False
        self._rate_retry_count = 0

    # ------------------------------------------------------------------ public
    def play_queue(self, tracks: list[dict[str, Any]], index: int = 0) -> bool:
        if not tracks:
            return False
        self.queue = list(tracks)
        self._history.clear()
        self.index = max(0, min(index, len(self.queue) - 1))
        self._seed_shuffle_bag()
        return self._start(self.queue[self.index])

    def play_track(self, track: dict[str, Any], queue: list[dict[str, Any]] | None = None,
                   index: int = 0) -> bool:
        if queue is None:
            queue = [track]
            index = 0
        return self.play_queue(queue, index)

    def play_next(self, track: dict[str, Any]) -> None:
        if self.current is None or not self.queue or self.index is None:
            self.play_queue([track], 0)
            return
        insert_at = min(len(self.queue), self.index + 1)
        self.queue.insert(insert_at, track)
        self._adjust_shuffle_bag_for_insert(insert_at)

    def enqueue(self, track: dict[str, Any]) -> bool:
        """Append one track to the current queue, or start playing it."""
        if self.current is None or not self.queue:
            return self.play_queue([track], 0)
        self.queue.append(track)
        self._add_to_shuffle_bag(len(self.queue) - 1)
        return True

    def enqueue_many(self, tracks: list[dict[str, Any]]) -> int:
        if not tracks:
            return 0
        if self.current is None or not self.queue:
            self.play_queue(tracks, 0)
            return len(tracks)
        start = len(self.queue)
        self.queue.extend(tracks)
        for index in range(start, len(self.queue)):
            self._add_to_shuffle_bag(index)
        return len(tracks)

    def play_index(self, index: int) -> bool:
        if not self.queue or index < 0 or index >= len(self.queue):
            return False
        if self._shuffle_bag and index in self._shuffle_bag:
            self._shuffle_bag.remove(index)
        self.index = index
        return self._start(self.queue[index])

    def remove_from_queue(self, index: int) -> bool:
        """Remove a queued track by position; the playing track is kept."""
        if not self.queue or index < 0 or index >= len(self.queue):
            return False
        if self.index is not None and index == self.index:
            return False
        self.queue.pop(index)
        if self.index is not None and index < self.index:
            self.index -= 1
        if self._history:
            self._history = [
                position - 1 if position > index else position
                for position in self._history if position != index
            ]
        self._remove_from_shuffle_bag(index)
        return True

    def clear_upcoming(self) -> int:
        """Drop every queued track after the one currently playing."""
        if self.index is None:
            return 0
        removed = max(0, len(self.queue) - self.index - 1)
        if removed:
            self.queue = self.queue[: self.index + 1]
            self._shuffle_bag = [
                position for position in self._shuffle_bag
                if position <= self.index
            ]
        return removed

    def clear_queue(self) -> int:
        """Stop playback and remove the current and all queued tracks."""
        removed = len(self.queue)
        self.stop()
        self.queue.clear()
        self.index = None
        self.current = None
        self._history.clear()
        self._shuffle_bag.clear()
        self.on_track_changed(None)
        return removed

    def clear_previous(self) -> int:
        """Drop every queued track before the one currently playing."""
        if self.index is None:
            return 0
        removed = max(0, self.index)
        if removed:
            self.queue = self.queue[self.index:]
            self.index = 0
            self._history.clear()
            self._shuffle_bag.clear()
        return removed

    def toggle(self) -> bool:
        if self.current is None:
            if self.queue:
                return self._start(self.queue[max(0, self.index or 0)])
            return False
        if self.playing:
            self.tick()
            try:
                self.media_player.set_pause(1)
            except Exception:
                try:
                    self.media_player.pause()
                except Exception:
                    pass
            self.playing = False
            self._persist()
            self.on_state_changed(False)
            return True
        if not self._session_active:
            return self._start(self.current)
        try:
            state = self.media_player.get_state()
            if state == self.vlc.State.Paused:
                self.media_player.set_pause(0)
                # Some VLC backends update the paused state asynchronously;
                # retry briefly before falling back to restarting the track.
                for _ in range(5):
                    if self.media_player.get_state() != self.vlc.State.Paused:
                        break
                    time.sleep(0.01)
                    self.media_player.set_pause(0)
            elif state in (self.vlc.State.Ended, self.vlc.State.Error):
                return self._start(self.current)
            else:
                self.media_player.play()
            state = self.media_player.get_state()
            if state == self.vlc.State.Paused:
                # Keep the song position if the backend refuses to unpause.
                position, _length = self.get_position()
                resumed = self._start(self.current)
                if resumed and position > 500:
                    self.seek(position / 1000.0)
                return resumed
            self.playing = True
            self._end_handled = False
            self._last_tick = time.monotonic()
            self.on_state_changed(True)
            return True
        except Exception as exc:
            self.on_error(f"Could not resume playback: {exc}")
            return False

    def stop(self) -> None:
        self._persist()
        self._finish_session()
        try:
            self.media_player.stop()
        except Exception:
            pass
        self.playing = False
        self._last_tick = time.monotonic()
        self.on_state_changed(False)

    def next(self, auto: bool = False) -> bool:
        if not self.queue:
            return False
        if self.index is None:
            self.index = 0
        if auto and self.repeat == "one":
            return self._start(
                self.queue[self.index],
                count_as_play=self._loop_counts_as_play(),
            )

        if self.shuffle and len(self.queue) > 1:
            new_index = self._next_shuffle_index()
        else:
            new_index = self.index + 1
            if new_index >= len(self.queue):
                if auto and self.repeat != "all":
                    self._finish_session()
                    self.playing = False
                    self.on_state_changed(False)
                    return False
                new_index = 0
        self._history.append(self.index)
        self.index = new_index
        return self._start(self.queue[new_index])

    def previous(self) -> bool:
        if not self.queue or self.index is None:
            return False
        position, _ = self.get_position()
        if position > 3000:
            self.seek(0)
            return True
        old_index = self.index
        if self.shuffle and self._history:
            new_index = self._history.pop()
            if new_index in self._shuffle_bag:
                self._shuffle_bag.remove(new_index)
            self.index = new_index
            self._add_to_shuffle_bag(old_index)
        else:
            new_index = (old_index - 1) % len(self.queue)
            self.index = new_index
        return self._start(self.queue[self.index])

    def seek(self, seconds: float) -> None:
        try:
            length = self.get_position()[1]
            ms = int(max(0, min(seconds * 1000, max(0, length - 250))))
            self.media_player.set_time(ms)
        except Exception:
            pass

    def set_volume(self, volume: int) -> None:
        self.volume = max(0, min(100, int(volume)))
        if self.volume > 0:
            self._last_volume = self.volume
            self._volume_muted = False
        self._apply_volume()
        # VLC creates its audio output asynchronously; the first call directly
        # after play() is often ignored, so retry from the next few ticks.
        if self._session_active:
            self._volume_reapply = 3
        self.db.set_setting("volume", str(self.volume))

    def _apply_volume(self) -> None:
        try:
            self.media_player.audio_set_volume(self.volume)
        except Exception:
            pass

    def set_speed(self, speed_percent: float) -> None:
        self.speed_percent = max(
            self.MIN_SPEED_PERCENT,
            min(self.MAX_SPEED_PERCENT, float(speed_percent)),
        )
        self._rate_retry_count = 0
        self._rate_pending = self.current is not None
        self._apply_speed_rate()
        self.db.set_setting("playback_speed", str(self.speed_percent))

    def toggle_mute(self) -> None:
        if self.volume > 0:
            self._last_volume = self.volume
            self._volume_muted = True
            self.set_volume(0)
        else:
            self._volume_muted = False
            self.set_volume(self._last_volume or 60)

    def toggle_shuffle(self) -> bool:
        self.shuffle = not self.shuffle
        self._seed_shuffle_bag()
        self.db.set_setting("shuffle", "1" if self.shuffle else "0")
        return self.shuffle

    def cycle_repeat(self) -> str:
        self.repeat = {"off": "all", "all": "one", "one": "off"}[self.repeat]
        self.db.set_setting("repeat", self.repeat)
        return self.repeat

    def get_position(self) -> tuple[int, int]:
        position = 0
        length = 0
        try:
            position = max(0, int(self.media_player.get_time()))
        except Exception:
            position = 0
        try:
            length = max(0, int(self.media_player.get_length()))
        except Exception:
            length = 0
        if length <= 0 and self.current:
            length = int((self.current.get("duration") or 0) * 1000)
        return position, length

    # ------------------------------------------------------------------ ticking
    def tick(self) -> None:
        now = time.monotonic()
        if self._volume_reapply > 0 and self._session_active:
            self._volume_reapply -= 1
            self._apply_volume()
        if self._rate_pending and self.current is not None:
            self._apply_speed_rate()
        if self._play_id is not None and not self._tracking_enabled():
            self._pending = 0.0
            self._play_id = None
        try:
            if self._session_active and self.playing and self.media_player.is_playing():
                delta = now - self._last_tick
                if 0 < delta < 5:
                    self._pending += delta
        except Exception:
            pass
        self._last_tick = now

        if self._play_id is not None and now - self._last_persist > 12:
            self._persist()

        if not self._session_active:
            return
        try:
            state = self.media_player.get_state()
        except Exception:
            return

        if state == self.vlc.State.Error:
            self._finish_session()
            self.playing = False
            self.on_state_changed(False)
            self.on_error("VLC could not play this file.")
            return
        if state == self.vlc.State.Ended and not self._end_handled:
            self._end_handled = True
            if self.repeat == "one" and not self._loop_counts_as_play():
                if not self.next(auto=True):
                    self.on_state_changed(False)
                return
            self._persist()
            self._finish_session()
            self.playing = False
            if not self.next(auto=True):
                self.on_state_changed(False)

    def _seed_shuffle_bag(self) -> None:
        """Start a fresh shuffle cycle, with the current track already played."""
        self._shuffle_bag = []
        if (not self.shuffle or self.index is None
                or len(self.queue) <= 1):
            return
        self._shuffle_bag = [
            position for position in range(len(self.queue))
            if position != self.index
        ]
        random.shuffle(self._shuffle_bag)

    def _next_shuffle_index(self) -> int:
        """Play each queued track once per shuffle cycle, then shuffle again."""
        current = self.index
        count = len(self.queue)
        cleaned: list[int] = []
        seen: set[int] = set()
        for position in self._shuffle_bag:
            if 0 <= position < count and position not in seen:
                seen.add(position)
                cleaned.append(position)
        # Queue edits can shift the current track's index to the front of
        # the bag; defer it so it never replays immediately.
        deferred: int | None = None
        if count > 1 and cleaned and cleaned[0] == current:
            deferred = cleaned.pop(0)
        self._shuffle_bag = cleaned
        if not self._shuffle_bag:
            # A fresh cycle contains every track exactly once.  Keep the
            # track that just finished away from the start of the new cycle
            # so a cycle boundary never immediately replays it.
            others = [position for position in range(count) if position != current]
            random.shuffle(others)
            if current is None:
                self._shuffle_bag = others
            else:
                earliest = max(1, count // 2)
                position = random.randrange(earliest, count)
                self._shuffle_bag = (
                    others[:position] + [current] + others[position:]
                )
        chosen = self._shuffle_bag.pop(0)
        if deferred is not None:
            position = random.randrange(
                max(1, len(self._shuffle_bag)), len(self._shuffle_bag) + 1
            ) if self._shuffle_bag else 0
            self._shuffle_bag.insert(position, deferred)
        return chosen

    def _add_to_shuffle_bag(self, index: int) -> None:
        if not self.shuffle or index < 0:
            return
        if index == self.index or index in self._shuffle_bag:
            return
        if self._shuffle_bag:
            self._shuffle_bag.insert(
                random.randrange(len(self._shuffle_bag) + 1), index
            )

    def _remove_from_shuffle_bag(self, index: int) -> None:
        if self._shuffle_bag:
            self._shuffle_bag = [
                position - 1 if position > index else position
                for position in self._shuffle_bag if position != index
            ]

    def _adjust_shuffle_bag_for_insert(self, index: int) -> None:
        if not self._shuffle_bag:
            return
        self._shuffle_bag = [
            position + 1 if position >= index else position
            for position in self._shuffle_bag
        ]
        self._add_to_shuffle_bag(index)

    # ------------------------------------------------------------------ internal
    def _start(
        self, track: dict[str, Any], *, count_as_play: bool = True
    ) -> bool:
        self._persist()
        if count_as_play:
            self._finish_session()
        path = str(track.get("path") or "")
        if not os.path.isfile(path):
            self._failed_start()
            self.on_error(f"File not found: {Path(path).name}")
            return False
        try:
            try:
                self.media_player.stop()
            except Exception:
                pass
            media = self.instance.media_new_path(path)
            self.media_player.set_media(media)
            self._apply_volume()
            self.media_player.play()
            self._apply_volume()
            self._volume_reapply = 3
            self._rate_retry_count = 0
            self._rate_pending = True
            self._apply_speed_rate()
        except Exception as exc:
            self._failed_start()
            self.on_error(f"Could not play {Path(path).name}: {exc}")
            return False

        self.current = track
        self.playing = True
        self._session_active = True
        self._end_handled = False
        self._pending = 0.0
        self._last_tick = time.monotonic()
        self._last_persist = time.monotonic()
        if count_as_play and self._tracking_enabled():
            try:
                self._play_id = self.db.add_play(int(track["id"]))
            except Exception:
                self._play_id = None
        self.on_track_changed(track)
        self.on_state_changed(True)
        return True

    def _loop_counts_as_play(self) -> bool:
        try:
            return (
                self.db.get_setting("wrapped_loop_counts_as_play", "1") or "1"
            ) == "1"
        except Exception:
            return True

    def _tracking_enabled(self) -> bool:
        try:
            value = self.db.get_setting("wrapped_tracking_enabled", "1")
            return str(value or "1").strip().lower() in {"1", "true", "yes", "on"}
        except Exception:
            return True

    def sync_tracking(self) -> None:
        """Drop any in-flight play record when tracking is turned off."""
        if not self._tracking_enabled():
            self._pending = 0.0
            self._play_id = None

    def _apply_speed_rate(self) -> bool:
        try:
            result = self.media_player.set_rate(self.speed_percent / 100.0)
        except Exception:
            result = -1
        if result == 0:
            self._rate_pending = False
            self._rate_retry_count = 0
            return True
        self._rate_retry_count += 1
        # Retry while this track is active; decoders may take several seconds.
        self._rate_pending = True
        return False

    def _failed_start(self) -> None:
        """Stop stale audio and clear the previous track after a failed start."""
        try:
            self.media_player.stop()
        except Exception:
            pass
        self.current = None
        self.playing = False
        self._session_active = False
        self._play_id = None
        self._pending = 0.0
        self.on_track_changed(None)
        self.on_state_changed(False)

    def _persist(self) -> None:
        if not self._tracking_enabled():
            self._pending = 0.0
            self._play_id = None
            self._last_persist = time.monotonic()
            return
        if self._play_id is not None and self._pending > 0.05:
            try:
                self.db.add_listened(self._play_id, self._pending)
            except Exception:
                pass
            self._pending = 0.0
        self._last_persist = time.monotonic()

    def _finish_session(self) -> None:
        self._persist()
        self._session_active = False
        self._play_id = None

    def shutdown(self) -> None:
        self._persist()
        self._finish_session()
        try:
            self.media_player.stop()
            self.media_player.release()
        except Exception:
            pass
        try:
            self.instance.release()
        except Exception:
            pass
