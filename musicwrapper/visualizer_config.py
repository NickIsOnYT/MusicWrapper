"""Visualizer appearance and audio-reactivity configuration."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

MIN_FREQ_BOUNDS = (20, 2000)
MAX_FREQ_BOUNDS = (500, 20000)
MIN_FREQ_GAP = 200
MAX_HEIGHT_BOUNDS = (10, 100)
FADE_SPEED_BOUNDS = (10, 100)
SENSITIVITY_BOUNDS = (25, 200)
BAR_DENSITY_BOUNDS = (40, 150)

DEFAULT_MIN_FREQ = 42
DEFAULT_MAX_FREQ = 15000
DEFAULT_MAX_HEIGHT = 100
DEFAULT_FADE_SPEED = 50
DEFAULT_SENSITIVITY = 100
DEFAULT_BAR_DENSITY = 100


def _clamp_int(value: Any, lo: int, hi: int, default: int) -> int:
    try:
        parsed = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, parsed))


def _truthy(value: Any, default: bool = True) -> bool:
    if value is None:
        return default
    text = str(value).strip().lower()
    if text in {"1", "true", "yes", "on"}:
        return True
    if text in {"0", "false", "no", "off"}:
        return False
    return default


@dataclass(frozen=True)
class VisualizerConfig:
    """User-configurable settings for the fullscreen player visualizer."""

    min_freq: int = DEFAULT_MIN_FREQ
    max_freq: int = DEFAULT_MAX_FREQ
    max_height: int = DEFAULT_MAX_HEIGHT
    fade_speed: int = DEFAULT_FADE_SPEED
    sensitivity: int = DEFAULT_SENSITIVITY
    bar_density: int = DEFAULT_BAR_DENSITY
    show_bars: bool = True
    show_peaks: bool = True
    show_baseline: bool = True
    two_tone: bool = True
    high_level_highlight: bool = True
    rounded_bars: bool = False

    def normalized(self) -> VisualizerConfig:
        min_f = _clamp_int(self.min_freq, *MIN_FREQ_BOUNDS, DEFAULT_MIN_FREQ)
        max_f = _clamp_int(self.max_freq, *MAX_FREQ_BOUNDS, DEFAULT_MAX_FREQ)
        if max_f < min_f + MIN_FREQ_GAP:
            max_f = min(MAX_FREQ_BOUNDS[1], min_f + MIN_FREQ_GAP)
            if max_f - min_f < MIN_FREQ_GAP:
                min_f = max(MIN_FREQ_BOUNDS[0], max_f - MIN_FREQ_GAP)
        return VisualizerConfig(
            min_freq=min_f,
            max_freq=max_f,
            max_height=_clamp_int(
                self.max_height, *MAX_HEIGHT_BOUNDS, DEFAULT_MAX_HEIGHT
            ),
            fade_speed=_clamp_int(
                self.fade_speed, *FADE_SPEED_BOUNDS, DEFAULT_FADE_SPEED
            ),
            sensitivity=_clamp_int(
                self.sensitivity, *SENSITIVITY_BOUNDS, DEFAULT_SENSITIVITY
            ),
            bar_density=_clamp_int(
                self.bar_density, *BAR_DENSITY_BOUNDS, DEFAULT_BAR_DENSITY
            ),
            show_bars=bool(self.show_bars),
            show_peaks=bool(self.show_peaks),
            show_baseline=bool(self.show_baseline),
            two_tone=bool(self.two_tone),
            high_level_highlight=bool(self.high_level_highlight),
            rounded_bars=bool(self.rounded_bars),
        )


def load(db: Any) -> VisualizerConfig:
    """Load visualizer settings from the database, clamped to valid ranges."""
    return VisualizerConfig(
        min_freq=_clamp_int(
            db.get_setting("viz_min_freq"), *MIN_FREQ_BOUNDS, DEFAULT_MIN_FREQ
        ),
        max_freq=_clamp_int(
            db.get_setting("viz_max_freq"), *MAX_FREQ_BOUNDS, DEFAULT_MAX_FREQ
        ),
        max_height=_clamp_int(
            db.get_setting("viz_max_height"),
            *MAX_HEIGHT_BOUNDS,
            DEFAULT_MAX_HEIGHT,
        ),
        fade_speed=_clamp_int(
            db.get_setting("viz_fade_speed"),
            *FADE_SPEED_BOUNDS,
            DEFAULT_FADE_SPEED,
        ),
        sensitivity=_clamp_int(
            db.get_setting("viz_sensitivity"),
            *SENSITIVITY_BOUNDS,
            DEFAULT_SENSITIVITY,
        ),
        bar_density=_clamp_int(
            db.get_setting("viz_bar_density"),
            *BAR_DENSITY_BOUNDS,
            DEFAULT_BAR_DENSITY,
        ),
        show_bars=_truthy(db.get_setting("viz_show_bars"), True),
        show_peaks=_truthy(db.get_setting("viz_show_peaks"), True),
        show_baseline=_truthy(db.get_setting("viz_show_baseline"), True),
        two_tone=_truthy(db.get_setting("viz_two_tone"), True),
        high_level_highlight=_truthy(
            db.get_setting("viz_high_level_highlight"), True
        ),
        rounded_bars=_truthy(db.get_setting("viz_rounded_bars"), False),
    ).normalized()


def save(db: Any, config: VisualizerConfig) -> VisualizerConfig:
    """Persist normalized visualizer settings to the database."""
    cfg = config.normalized()
    values = {
        "viz_min_freq": str(cfg.min_freq),
        "viz_max_freq": str(cfg.max_freq),
        "viz_max_height": str(cfg.max_height),
        "viz_fade_speed": str(cfg.fade_speed),
        "viz_sensitivity": str(cfg.sensitivity),
        "viz_bar_density": str(cfg.bar_density),
        "viz_show_bars": "1" if cfg.show_bars else "0",
        "viz_show_peaks": "1" if cfg.show_peaks else "0",
        "viz_show_baseline": "1" if cfg.show_baseline else "0",
        "viz_two_tone": "1" if cfg.two_tone else "0",
        "viz_high_level_highlight": "1" if cfg.high_level_highlight else "0",
        "viz_rounded_bars": "1" if cfg.rounded_bars else "0",
    }
    for key, value in values.items():
        db.set_setting(key, value)
    return cfg
