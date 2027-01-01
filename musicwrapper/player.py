"""VLC-backed playback with a queue, shuffle, repeat and listening tracking."""
from __future__ import annotations

import os
import random
import time
from pathlib import Path
from typing import Any, Callable

from . import config


class PlaybackUnavailable(RuntimeError):
    pass


_vlc = None


def _find_vlc_dir() -> Path | None:
    candidates: list[Path] = []
    env_home = os.environ.get("VLC_HOME") or os.environ.get("VLC_PATH")
    if env_home:
        candidates.append(Path(env_home))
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
    else:
        candidates.extend([Path("/usr/lib/vlc"), Path("/usr/local/lib/vlc")])

    for directory in candidates:
        try:
            if (directory / "libvlc.dll").exists() or (directory / "libvlc.so").exists():
                return directory
        except OSError:
            continue
    return None


def load_vlc():
    global _vlc
    if _vlc is not None:
        return _vlc
    directory = _find_vlc_dir()
    if directory is not None:
        try:
            os.add_dll_directory(str(directory))  # type: ignore[attr-defined]
        except Exception:
            pass
        os.environ["PATH"] = str(directory) + os.pathsep + os.environ.get("PATH", "")
        dll = directory / ("libvlc.dll" if os.name == "nt" else "libvlc.so")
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
        self._shuffle_set: set[int] = set()
        self._volume_dirty = False
        self._speed_dirty = False
        self._last_settings_persist = time.monotonic()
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

    def restore_track(self, track: dict[str, Any], position_seconds: float = 0.0) -> bool:
        """Open a track without starting playback or creating a listening-history row."""
        if not track:
            return False
        self.queue = [dict(track)]
        self.index = 0
        self._history.clear()
        self._replace_shuffle_bag(())
        if not self._start(track, count_as_play=False):
            return False
        try:
            position_ms = max(0, int(float(position_seconds) * 1000))
            length = max(0, int(self.media_player.get_length()))
            if length > 0:
                position_ms = min(position_ms, max(0, length - 250))
            self.media_player.set_time(position_ms)
            self.media_player.set_pause(1)
        except Exception:
            try:
                self.media_player.pause()
            except Exception:
                pass
        self.playing = False
        self._pending = 0.0
        self._play_id = None
        self._last_tick = time.monotonic()
        self.on_state_changed(False)
        return True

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
        if self.shuffle:
            new_indices = [
                index for index in range(start, len(self.queue))
                if index != self.index and index not in self._shuffle_set
            ]
            if new_indices and self._shuffle_bag:
                random.shuffle(new_indices)
                self._shuffle_bag.extend(new_indices)
                self._shuffle_set.update(new_indices)
        return len(tracks)

    def play_index(self, index: int) -> bool:
        if not self.queue or index < 0 or index >= len(self.queue):
            return False
        if self._shuffle_bag and index in self._shuffle_set:
            self._shuffle_bag.remove(index)
            self._shuffle_set.discard(index)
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
            self._replace_shuffle_bag(
                position for position in self._shuffle_bag
                if position <= self.index
            )
        return removed

    def clear_queue(self) -> int:
        """Stop playback and remove the current and all queued tracks."""
        removed = len(self.queue)
        self.stop()
        self.queue.clear()
        self.index = None
        self.current = None
        self._history.clear()
        self._replace_shuffle_bag(())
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
            self._replace_shuffle_bag(())
        return removed

    def prune_missing(self, db: Any) -> int:
        """Drop removed tracks from the queue and stop if the current is gone."""
        candidates: set[int] = set()
        if self.current is not None and self.current.get("id") is not None:
            try:
                candidates.add(int(self.current["id"]))
            except (TypeError, ValueError):
                pass
        for track in self.queue:
            if track.get("id") is None:
                continue
            try:
                candidates.add(int(track["id"]))
            except (TypeError, ValueError):
                continue
        removed_ids: set[int] = set()
        for track_id in candidates:
            try:
                if db.get_track(track_id) is None:
                    removed_ids.add(track_id)
            except Exception:
                continue
        if not removed_ids:
            return 0

        old_current_id = None
        if self.current is not None and self.current.get("id") is not None:
            try:
                old_current_id = int(self.current["id"])
            except (TypeError, ValueError):
                old_current_id = None
        if old_current_id in removed_ids:
            self._persist()
            self._finish_session()
            try:
                self.media_player.stop()
            except Exception:
                pass
            self.playing = False
            self.current = None
            self.on_track_changed(None)
            self.on_state_changed(False)

        new_queue: list[dict[str, Any]] = []
        mapping: dict[int, int] = {}
        for old_index, track in enumerate(self.queue):
            track_id = None
            if track.get("id") is not None:
                try:
                    track_id = int(track["id"])
                except (TypeError, ValueError):
                    track_id = None
            if track_id in removed_ids:
                continue
            mapping[old_index] = len(new_queue)
            new_queue.append(track)
        self.queue = new_queue
        if old_current_id in removed_ids:
            self.index = None
        elif self.index is not None:
            self.index = mapping.get(self.index)
        self._history = [
            mapping[position] for position in self._history
            if position in mapping
        ]
        self._replace_shuffle_bag(
            mapping[position] for position in self._shuffle_bag
            if position in mapping
        )
        return len(removed_ids)

    def play(self) -> bool:
        """Start or resume playback without toggling a playing track."""
        if self.playing:
            try:
                state = self.media_player.get_state()
            except Exception:
                state = None
            if state not in (self.vlc.State.Paused, self.vlc.State.Stopped,
                             self.vlc.State.Ended, self.vlc.State.Error):
                return True
            self.playing = False
        return self.toggle()

    def pause(self) -> bool:
        """Pause playback when it is currently playing."""
        if not self.playing:
            return False
        if self.current is None:
            self.playing = False
            self.on_state_changed(False)
            return False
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

    def toggle(self) -> bool:
        if self.current is None:
            if self.queue:
                return self._start(self.queue[max(0, self.index or 0)])
            return False
        if self.playing:
            self.tick()
            try:
                vlc_state = self.media_player.get_state()
            except Exception:
                vlc_state = None
            if vlc_state == self.vlc.State.Paused:
                # The backend is already paused (e.g. an external pause or a
                # missed state sync); resume instead of pausing again.
                self.playing = False
            else:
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
            if state in (self.vlc.State.Ended, self.vlc.State.Error):
                return self._start(self.current)
            # Always send an explicit unpause, even if the backend still
            # reports Playing. A pause requested moments ago may not have
            # settled yet, and play() alone does not cancel it.
            if state not in (self.vlc.State.Stopped, self.vlc.State.NothingSpecial):
                for _ in range(10):
                    try:
                        self.media_player.set_pause(0)
                    except Exception:
                        pass
                    try:
                        self.media_player.play()
                    except Exception:
                        pass
                    time.sleep(0.02)
                    try:
                        current_state = self.media_player.get_state()
                    except Exception:
                        current_state = None
                    if current_state not in (self.vlc.State.Paused,
                                             self.vlc.State.Stopped):
                        break
            else:
                return self._start(self.current)
            state = self.media_player.get_state()
            if state in (self.vlc.State.Paused, self.vlc.State.Stopped,
                         self.vlc.State.Ended, self.vlc.State.Error,
                         self.vlc.State.NothingSpecial):
                # Keep the song position if the backend refuses to unpause.
                position, _length = self.get_position()
                resumed = self._start(self.current)
                if resumed and position > 500:
                    self.seek(position / 1000.0)
                return resumed
            if self._play_id is None and self._tracking_enabled():
                try:
                    self._play_id = self.db.add_play(int(self.current["id"]))
                except Exception:
                    self._play_id = None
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
        self._flush_settings(force=True)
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
            if self._start(
                self.queue[self.index],
                count_as_play=self._loop_counts_as_play(),
            ):
                return True
            self._finish_session()
            self.playing = False
            self.on_state_changed(False)
            return False

        origin = self.index
        cursor = self.index
        attempts = max(1, len(self.queue))
        for _attempt in range(attempts):
            if self.shuffle and len(self.queue) > 1:
                new_index = self._next_shuffle_index(
                    allow_new_cycle=(not auto or self.repeat == "all")
                )
                if new_index is None:
                    self._finish_session()
                    self.playing = False
                    self.on_state_changed(False)
                    return False
            else:
                new_index = cursor + 1
                if new_index >= len(self.queue):
                    if auto and self.repeat != "all":
                        self._finish_session()
                        self.playing = False
                        self.on_state_changed(False)
                        return False
                    new_index = 0
            self.index = new_index
            if self._start(self.queue[new_index]):
                if self.shuffle and len(self.queue) > 1:
                    self._history.append(origin)
                    limit = max(64, len(self.queue) * 2)
                    if len(self._history) > limit:
                        del self._history[:-limit]
                return True
            cursor = new_index
        self._finish_session()
        self.playing = False
        self.on_state_changed(False)
        return False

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
            if self._shuffle_bag and new_index in self._shuffle_set:
                self._shuffle_bag.remove(new_index)
                self._shuffle_set.discard(new_index)
            self.index = new_index
            self._add_to_shuffle_bag(old_index)
        else:
            new_index = (old_index - 1) % len(self.queue)
            if self.shuffle:
                if new_index in self._shuffle_set:
                    self._shuffle_bag.remove(new_index)
                    self._shuffle_set.discard(new_index)
                self.index = new_index
                self._add_to_shuffle_bag(old_index)
            else:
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
        self._volume_dirty = True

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
        self._speed_dirty = True

    def _flush_settings(self, force: bool = False) -> None:
        if not (self._volume_dirty or self._speed_dirty):
            return
        now = time.monotonic()
        if not force and now - self._last_settings_persist < 0.35:
            return
        try:
            if self._volume_dirty:
                self.db.set_setting("volume", str(self.volume))
                self._volume_dirty = False
            if self._speed_dirty:
                self.db.set_setting("playback_speed", str(self.speed_percent))
                self._speed_dirty = False
            self._last_settings_persist = now
        except Exception:
            pass

    def reset_preferences(self) -> None:
        """Reset player preferences to defaults without writing them back."""
        self.volume = 80
        self._last_volume = 80
        self._volume_muted = False
        self.shuffle = False
        self.repeat = "off"
        self.speed_percent = 100.0
        self._volume_dirty = False
        self._speed_dirty = False
        self._apply_volume()
        self._rate_retry_count = 0
        self._rate_pending = self.current is not None
        self._apply_speed_rate()
        self._seed_shuffle_bag()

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
        self._flush_settings()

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
            self.on_error("VLC could not play this file.")
            if not self.next(auto=True):
                self.on_state_changed(False)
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

    def _replace_shuffle_bag(
        self, positions: Any, *, allow_current: bool = False
    ) -> None:
        cleaned: list[int] = []
        seen: set[int] = set()
        for position in positions:
            value = int(position)
            if value < 0 or value in seen:
                continue
            if (not allow_current and self.index is not None
                    and value == self.index):
                continue
            seen.add(value)
            cleaned.append(value)
        self._shuffle_bag = cleaned
        self._shuffle_set = seen

    def _seed_shuffle_bag(self) -> None:
        """Start a fresh shuffle cycle, with the current track already played."""
        self._replace_shuffle_bag(())
        if (not self.shuffle or self.index is None
                or len(self.queue) <= 1):
            return
        bag = [
            position for position in range(len(self.queue))
            if position != self.index
        ]
        random.shuffle(bag)
        self._replace_shuffle_bag(bag)

    def _next_shuffle_index(self, allow_new_cycle: bool = True) -> int | None:
        """Play each queued track once per shuffle cycle, then shuffle again."""
        current = self.index
        count = len(self.queue)
        if (any(position < 0 or position >= count
                for position in self._shuffle_bag)):
            self._replace_shuffle_bag(
                position for position in self._shuffle_bag
                if 0 <= position < count
            )
        while self._shuffle_bag:
            chosen = self._shuffle_bag.pop()
            self._shuffle_set.discard(chosen)
            if count > 1 and chosen == current:
                if self._shuffle_bag:
                    other = self._shuffle_bag.pop()
                    self._shuffle_set.discard(other)
                    self._shuffle_bag.append(chosen)
                    self._shuffle_set.add(chosen)
                    chosen = other
                else:
                    continue
            return chosen
        if not allow_new_cycle:
            return None
        others = [position for position in range(count) if position != current]
        random.shuffle(others)
        if current is None:
            fresh = others
        else:
            earliest = max(1, count // 2)
            position = random.randrange(earliest, count)
            fresh = others[:position] + [current] + others[position:]
        self._replace_shuffle_bag(fresh, allow_current=True)
        if not self._shuffle_bag:
            return None
        chosen = self._shuffle_bag.pop()
        self._shuffle_set.discard(chosen)
        return chosen

    def _add_to_shuffle_bag(self, index: int) -> None:
        if not self.shuffle or index < 0:
            return
        if index == self.index or index in self._shuffle_set:
            return
        if self._shuffle_bag:
            self._shuffle_bag.insert(
                random.randrange(len(self._shuffle_bag) + 1), index
            )
            self._shuffle_set.add(index)

    def _remove_from_shuffle_bag(self, index: int) -> None:
        if self._shuffle_bag:
            self._replace_shuffle_bag(
                position - 1 if position > index else position
                for position in self._shuffle_bag if position != index
            )

    def _adjust_shuffle_bag_for_insert(self, index: int) -> None:
        if not self._shuffle_bag:
            return
        self._replace_shuffle_bag(
            position + 1 if position >= index else position
            for position in self._shuffle_bag
        )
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
        self._flush_settings(force=True)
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
