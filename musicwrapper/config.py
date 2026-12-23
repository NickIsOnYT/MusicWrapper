"""Application-wide paths and constants."""
from __future__ import annotations

import os
import sys
from pathlib import Path

APP_NAME = "MusicWrapper"
VERSION = "1.0.0"

PROJECT_ROOT = Path(__file__).resolve().parent.parent
ASSETS_DIR = PROJECT_ROOT / "Assets"
LOGO_PNG = ASSETS_DIR / "Logov1.png"
LOGO_ICO = ASSETS_DIR / "Logov1.ico"
LYRICS_LOGO_PNG = ASSETS_DIR / "Logov1-lyrics.png"
LYRICS_LOGO_ICO = ASSETS_DIR / "Logov1-lyrics.ico"
UNKNOWN_ART_PNG = ASSETS_DIR / "Unknown.png"


def _data_dir() -> Path:
    override = os.environ.get("MUSICWRAPPER_DATA_DIR")
    if override:
        path = Path(override).expanduser()
    elif os.name == "nt":
        path = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local")) / APP_NAME
    elif sys.platform == "darwin":
        path = Path.home() / "Library" / "Application Support" / APP_NAME
    else:
        path = Path(os.environ.get("XDG_DATA_HOME", Path.home() / ".local" / "share")) / APP_NAME
    path.mkdir(parents=True, exist_ok=True)
    return path


DATA_DIR = _data_dir()
DB_PATH = DATA_DIR / "musicwrapper.db"
ART_CACHE_DIR = DATA_DIR / "artwork"
ART_CACHE_DIR.mkdir(parents=True, exist_ok=True)
CUSTOM_FONT_DIR = DATA_DIR / "fonts"
CUSTOM_FONT_DIR.mkdir(parents=True, exist_ok=True)
LOG_PATH = DATA_DIR / "musicwrapper.log"

AUDIO_EXTENSIONS = {
    ".mp3", ".mp2", ".flac", ".m4a", ".mp4", ".m4v", ".aac", ".ogg", ".oga",
    ".opus", ".wav", ".wave", ".aiff", ".aif", ".aifc", ".wma", ".asf",
    ".ape", ".wv", ".mka", ".webm", ".mpc", ".alac", ".tta", ".spx",
    # Video containers are played as audio only (VLC is started with --no-video).
    ".mkv", ".avi", ".mov", ".mpg", ".mpeg", ".flv", ".wmv", ".ts", ".m2ts",
    ".ogv", ".3gp",
}

SKIP_DIRS = {
    "$RECYCLE.BIN", "System Volume Information", "@eaDir",
    "__pycache__", "node_modules",
}
