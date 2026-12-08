# MusicWrapper

A small desktop music player and year-in-review for Windows, built with Python,
Tkinter and VLC.

## Features

- Scan one or more folders (including subfolders) for audio files.
- Read title, artist, album, genre, duration and embedded cover art from your files.
- Play through VLC with previous/next, seek, shuffle, repeat and volume controls.
- Track listening history automatically and build a year-in-review screen.
- Export the year-in-review as a flat PNG poster.

## Requirements

- Python 3.10 or newer
- [VLC media player](https://www.videolan.org/vlc/) installed (64-bit recommended)
- Python packages from `requirements.txt`

```powershell
python -m pip install -r requirements.txt
```

## Run

```powershell
python main.py
```

The app stores its database, artwork cache and log in
`%LOCALAPPDATA%\MusicWrapper`. Set `MUSICWRAPPER_DATA_DIR` to use a different
folder.

## Project layout

| Path | Purpose |
| --- | --- |
| `main.py` | Entry point and startup error handling |
| `musicwrapper/app.py` | Main window, menus, scans and player wiring |
| `musicwrapper/db.py` | SQLite library, folders, settings and play history |
| `musicwrapper/metadata.py` | Audio metadata extraction and artwork cache |
| `musicwrapper/player.py` | VLC playback and listening tracking |
| `musicwrapper/views/` | Library, sidebar, player bar and year-in-review screens |
| `musicwrapper/wrapped.py` | PNG poster export |
| `Assets/` | User-supplied application logo and icon |
