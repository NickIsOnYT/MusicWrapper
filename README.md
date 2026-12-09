# MusicWrapper

A small desktop music player and year-in-review for Windows, built with Python,
Tkinter and VLC.

## Features

- Scan one or more folders (including subfolders) for audio files.
- Read title, artist, album, genre, duration and embedded cover art from your files.
- Edit tags and embedded cover art from the library context menu or `F2`.
- Sort the library by artist, title, album, genre, year, date added or length.
- Play through VLC with previous/next, seek, shuffle, repeat and volume controls.
- Track listening history automatically and build a year-in-review window.
- Export the year-in-review as a flat PNG poster.
- Open Settings and Wrapped in their own windows.
- Set a recurring counting window for each Wrapped year.
- Show a popup when a Wrapped is ready.
- Switch between light and dark themes from the Settings window.
- Inspect live Python logs in an in-app debug window (`Ctrl+Shift+L`).
- Run without a console window using `run.bat` or `pythonw main.pyw`.

## Requirements

- Python 3.10 or newer
- [VLC media player](https://www.videolan.org/vlc/) installed (64-bit recommended)
- Python packages from `requirements.txt`

```powershell
python -m pip install -r requirements.txt
```

## Run

For normal use, double-click `run.bat` or start the windowless entry point:

```powershell
pythonw main.pyw
```

For development, run with a console so tracebacks and log messages are visible:

```powershell
python main.py
```

The app stores its database, artwork cache and log in
`%LOCALAPPDATA%\MusicWrapper`. Set `MUSICWRAPPER_DATA_DIR` to use a different
folder. Use **View > Debug log** (or `Ctrl+Shift+L`) to open a live log window
inside the app.

## Wrapped schedule

Open **View > Settings...** (or press `Ctrl+3`) and choose the **Wrapped** tab.
Settings are saved automatically. Open the year-in-review itself from
**View > Wrapped...** or `Ctrl+2`; it opens in its own window.

- **Counting window** sets a recurring start and stop date/time for each
  Wrapped year. Disable either half to fall back to the calendar year.
- Click a date to choose it from a calendar, or click a time to use the time
  slider. The fields can still be typed directly.
- **Ready notification** shows a popup during the week after a Wrapped is
  ready. The popup can open that year in a new Wrapped window.
- Dates use `MM-DD` and times use 24-hour `HH:MM` in local time. A window such
  as `12-01` to `11-30` counts December with the following Wrapped year.

## Project layout

| Path | Purpose |
| --- | --- |
| `main.py` | Entry point and startup error handling |
| `main.pyw` | Console-less Windows launcher |
| `musicwrapper/app.py` | Main window, menus, scans and player wiring |
| `musicwrapper/windows.py` | Separate Settings and Wrapped top-level windows |
| `musicwrapper/log_window.py` | In-app debug log viewer and logging bus |
| `musicwrapper/db.py` | SQLite library, folders, settings and play history |
| `musicwrapper/wrapped_config.py` | Recurring Wrapped counting windows and notification timing |
| `musicwrapper/metadata.py` | Tag reading/writing, cover art and folder scanning |
| `musicwrapper/player.py` | VLC playback and listening tracking |
| `musicwrapper/theme.py` | Light/dark palettes and ttk styles |
| `musicwrapper/icons.py` | Line-art interface icons drawn with Pillow |
| `musicwrapper/ui_controls.py` | Rounded buttons, scroll area and toast |
| `musicwrapper/ui_metadata.py` | Metadata-editing dialog |
| `musicwrapper/ui_pickers.py` | Calendar and time-slider popups for Wrapped settings |
| `musicwrapper/ui_menu.py` | Theme-aware in-window menu bar |
| `musicwrapper/views/` | Library, sidebar, player bar, Settings and Wrapped content |
| `musicwrapper/wrapped.py` | PNG poster export |
| `Assets/` | User-supplied application logo and icon |
