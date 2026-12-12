# MusicWrapper

A small desktop music player and year-in-review for Windows, built with Python,
Tkinter and VLC.

## Features

- Scan one or more folders (including subfolders) for audio files. M4A, Opus
  and common video files are supported; video is played as audio only.
- Read title, artist, album, genre, year, track number, disc number, duration
  and embedded cover art from your files.
- Edit tags and embedded cover art from the library context menu or `F2`.
- Sort the library by artist, title, album, genre, year, date added or length.
- Switch the library between **Details**, **Details+** and **Grid** views. Views
  and sorting are remembered between launches.
- Play through VLC with previous/next, seek, shuffle, repeat and volume controls.
- Expand the player bar into a full player screen with large artwork, transport
  controls and the live play queue.
- Switch the sidebar between folders, saved playlists and albums. Playlists
  show cover-art grids or custom images, and can be created, renamed, deleted
  and played from the library or the sidebar. Playlists are saved in the local
  database.
- Import M3U/M3U8 playlists, export a playlist or the current queue to M3U, and
  save the current queue as a library playlist.
- Add a song to the current play queue from the library right-click menu.
- Track listening history automatically and build a year-in-review window.
- Export the year-in-review as a flat PNG poster.
- Open Settings and Wrapped in their own windows.
- Set a recurring counting window for each Wrapped year.
- Show a popup when a Wrapped is ready.
- Close the window to the system tray and reopen it from the tray icon.
- Control previous, play/pause and next from the tray menu or the taskbar
  thumbnail preview.
- Control playback from Bluetooth headset buttons and keyboard media keys,
  even while MusicWrapper is in the tray or another window has focus.
- Choose to always open the main window maximized from Settings.
- Keep MusicWrapper to a single copy: launching it again brings the open window
  to the front instead of starting another instance (on by default).
- Switch between light and dark themes from the Settings window.
- Pick an accent colour with an HSV colour picker, plus a separate fill colour
  for highlighted buttons. Button text automatically switches between white and
  black for contrast.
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

## Library view modes

Use the **view** dropdown in the library toolbar to switch between:

- **Details** — the compact table with number, title, artist, album, genre and
  time columns.
- **Details+** — the same table with cover art beside each title and taller rows.
- **Grid** — large cover art with the title and artist underneath, laid out in a
  responsive grid. Double-click a tile to play it, or right-click for the same
  song actions as the table.

The chosen view is saved in the local database and restored next time.

## Playlists, the queue and the player screen

The dropdown above the sidebar list switches between **Folders**, **Playlists**
and **Albums**. Pick an entry to filter the library; choose **All songs** (or
**All albums**) to clear the filter. Right-click a folder for folder actions,
or right-click a playlist to play it, add the current song, rename it or delete
it.

Folders show a folder icon, while **All songs** uses the library icon. Playlists
show the first four track covers as a 2×2 grid by default. Right-click a
playlist and choose **Change image…** to use your own image, or **Remove image**
to return to the grid.

Create a playlist with the **New** button next to the dropdown while in
Playlists mode, or right-click songs in the library and choose
**Add to playlist > New playlist…**. New playlists and their songs appear under
**Playlists** in the sidebar. Right-click a playlist and choose
**Export as M3U…** to save it as an extended M3U playlist, or use
**File > Import M3U playlist…** to bring one in.

Click the up-arrow at the right of the player bar (or press `Ctrl+4`) to expand
it into the player screen. The left side shows large artwork, seek and volume
sliders, shuffle, repeat and transport buttons. The right side shows the live
play queue: double-click a row (or select it and press `Enter`) to jump to it,
remove a song, save the queue as a playlist, or use **Clear previous** /
**Clear upcoming** to trim the queue around the current track. Use **Back to
library** or `Esc` to collapse it.

The library and queue highlight the playing track with the accent colour. In
Details+ the play badge is drawn over the cover art, so switching songs never
shifts the row text and quiet rows have no empty gutter beside the cover.

Right-click a song in the library and choose **Add to queue** to append it to
the current queue. **Play next** inserts it directly after the current track.

## Accent colour

Open **Settings > Appearance** and click the colour box beside **Accent colour**
to choose a new highlight colour with the HSV picker. The default is
`#EBA9BA`. The choice is saved for the next launch. Accent-filled buttons use a
deeper shade of the same colour so their white labels stay easy to read.

The separate **Button colour** box sets an explicit fill for those buttons. Pick
any colour, or choose **Use accent** to let the fill follow the accent again.
Button labels switch between white and black automatically for the chosen fill.

Each Settings tab scrolls, so shorter windows can still reach every option.

## Close to tray

Enable **Close button hides MusicWrapper to the tray** in
**Settings > Appearance** (requires the `pystray` package). The window then
hides instead of exiting; click the tray icon or its **Open MusicWrapper** item
to bring it back at its previous size and position, or choose **Quit** from the
tray menu to exit completely.

The tray menu also has **Previous**, **Play/Pause** and **Next** entries, so
playback can be controlled while the main window is hidden.

The same tab has **Always open the main window maximized**, which fills the
screen whenever MusicWrapper starts, and **Show previous, play/pause and next
in the taskbar preview**, which adds those buttons to the thumbnail shown when
you hover over MusicWrapper's taskbar button. The taskbar controls can be
turned off there if you prefer a plain preview.

**Only allow one copy of MusicWrapper at a time** is on by default. When it is
enabled, launching MusicWrapper again (including from `run.bat`) brings the
existing window to the front — restoring it from the tray if needed — instead
of starting a second player.

## Headset and media keys

Windows exposes Bluetooth headset transport buttons and keyboard media keys as
standard media keys. MusicWrapper registers play/pause, previous, next and stop
globally, so they keep working while the window is minimised to the tray or
another application has focus. Toggle this with **Control playback with headset
and keyboard media keys** in **Settings > Playback** (on by default).

If another program has already claimed a media key, that key is left to the
other program and the remaining keys still work. Some headsets send vendor
commands that Windows does not expose as media keys; those cannot be used.

## Wrapped schedule

Open **View > Settings...** (or press `Ctrl+3`) and choose the **Wrapped** tab.
Settings are saved automatically. Open the year-in-review itself from
**View > Wrapped...** or `Ctrl+2`; it opens in its own window.

- **Counting window** sets a recurring start and stop date/time for each
  Wrapped year. Disable either half to fall back to the calendar year.
- **No tracking period** ignores plays between two recurring dates, such as a
  holiday or a period you do not want counted. The dates are picked from a
  calendar and repeat every year.
- **Sections** switches any part of Wrapped on or off: the summary, statistics,
  artists, tracks, albums, genres, monthly chart, active-hours chart and
  highlights. The exported poster follows the same choices for the sections
  it includes.
- **Statistics** can exclude tracks whose files are no longer on disk, so
  deleted music stops appearing in Wrapped totals and charts.
- Click a date to choose it from a calendar, or click a time to use the time
  slider. The fields can still be typed directly.
- **Ready notification** shows a popup during the week after a Wrapped is
  ready. The popup can open that year in a new Wrapped window.
- Dates use `MM-DD` and times use 24-hour `HH:MM` in local time. A window such
  as `12-01` to `11-30` counts December with the following Wrapped year.
- The poster matches the current light or dark theme and has no watermark.

## Project layout

| Path | Purpose |
| --- | --- |
| `main.py` | Entry point and startup error handling |
| `main.pyw` | Console-less Windows launcher |
| `musicwrapper/app.py` | Main window, menus, scans and player wiring |
| `musicwrapper/windows.py` | Separate Settings and Wrapped top-level windows |
| `musicwrapper/log_window.py` | In-app debug log viewer and logging bus |
| `musicwrapper/db.py` | SQLite library, folders, settings, playlists and play history |
| `musicwrapper/wrapped_config.py` | Recurring Wrapped counting windows and notification timing |
| `musicwrapper/metadata.py` | Tag reading/writing, cover art and folder scanning |
| `musicwrapper/m3u.py` | M3U/M3U8 playlist import and export |
| `musicwrapper/player.py` | VLC playback and listening tracking |
| `musicwrapper/single_instance.py` | Windows single-instance guard and activation |
| `musicwrapper/media_keys.py` | Global Bluetooth-headset and keyboard media keys |
| `musicwrapper/tray.py` | Optional system-tray icon for close-to-tray |
| `musicwrapper/thumbar.py` | Windows taskbar thumbnail playback buttons |
| `musicwrapper/theme.py` | Light/dark palettes and ttk styles |
| `musicwrapper/icons.py` | Line-art interface icons drawn with Pillow |
| `musicwrapper/ui_controls.py` | Rounded buttons, scroll area and toast |
| `musicwrapper/ui_dialogs.py` | Themed text prompt and confirmation dialogs |
| `musicwrapper/ui_metadata.py` | Metadata-editing dialog |
| `musicwrapper/ui_pickers.py` | Calendar, time-slider and HSV colour picker popups |
| `musicwrapper/ui_menu.py` | Theme-aware in-window menu bar |
| `musicwrapper/views/` | Library, sidebar, player bar, player screen, Settings and Wrapped content |
| `musicwrapper/wrapped.py` | PNG poster export |
| `Assets/` | User-supplied application logo and icon |
