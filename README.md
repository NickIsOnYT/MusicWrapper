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
- Choose which detail columns appear by right-clicking the library's column
  headers; the choice is remembered. A small gap after **Time** keeps the
  duration clear of the scrollbar.
- Play through VLC with previous/next, seek, shuffle, repeat and volume controls.
- Expand the player bar into a full player screen with large artwork, transport
  controls and the live play queue.
- Show an optional animated visualizer in the full player screen, with a small
  button to show or hide it.
- Switch the sidebar between folders, artists, genres, years, saved playlists and
  albums. Playlists show cover-art grids or custom images, and can be created,
  renamed, deleted and played from the library or the sidebar. Playlists are
  saved in the local database.
- Import M3U/M3U8 playlists, export a playlist or the current queue to M3U, and
  save the current queue as a library playlist.
- Add a song to the current play queue from the library right-click menu.
- Track listening history automatically and build a year-in-review window. Each
  section notes when that year's tracking began, based on its first recorded
  play.
- Export the year-in-review as a flat 4K PNG poster with track and artist bars,
  top albums and genres, monthly and hourly charts, and highlights.
- Open Settings and Wrapped in their own windows.
- Set a recurring counting window for each Wrapped year.
- Show a popup when a Wrapped is ready.
- Clear one Wrapped year or all Wrapped history from Settings, with confirmation.
- Show the tray icon from launch (on by default), close the window to the system
  tray, and optionally hide it there when minimized.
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
- Remove rounded corners from cover art and buttons separately in Settings.
- Open the data folder or reset every piece of MusicWrapper data from Settings.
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

Right-click any column header to choose extra columns such as **Year**,
**Track**, **Disc**, **Date added** or **Path**. The same menu can reset the
columns to their defaults, and the selection is remembered for both table views.
A narrow space after **Time** keeps the duration clear of the edge.

## Playlists, the queue and the player screen

The dropdown above the sidebar list switches between **Folders**, **Artists**,
**Genres**, **Years**, **Playlists** and **Albums**. Pick an entry to filter the
library; choose **All songs**, **All artists**, **All genres**, **All years** or
**All albums** to clear the filter. Right-click a folder for folder actions, or
right-click a playlist to play it, add the current song, rename it or delete it.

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

Enable the visualizer in **Settings > Appearance**, then use the small
**Visualizer** button below the player screen controls to show or hide it. The
setting and its visibility are both remembered.

The library and queue highlight the playing track with the accent colour. A
selected playing row keeps that accent instead of turning into a normal
selection, and clicking the blank space below the list clears the selection. In
Details+ the play badge sits in a narrow gutter to the left of the cover art, so
switching songs never shifts the row text.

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

The **Shapes** card has separate switches to remove rounded corners from cover
art and from buttons. Both are off by default. The **Visualizer** card enables
the full-player visualizer described above.

Each Settings tab scrolls, so shorter windows can still reach every option.

## Library settings and reset

**Settings > Library** shows the data folder and has **Open data folder** to
reveal it in File Explorer. It also offers **Reset all MusicWrapper data…**,
which removes the library, folders, playlists, listening history and saved
settings after a confirmation, returning the app to its first-run state. Music
files on disk are never touched.

## System tray

**Show the tray icon as soon as MusicWrapper starts** is on by default in
**Settings > Appearance** (requires the `pystray` package), so the tray icon is
available without closing the window first. Turn it off to keep the tray icon
hidden until the window is actually closed to the tray; **Quit** in the tray
menu always exits completely.

Enable **Close button hides MusicWrapper to the tray** in the same tab. The
window then hides instead of exiting; click the tray icon or its **Open
MusicWrapper** item to bring it back at its previous size and position, or
choose **Quit** from the tray menu to exit completely.

**Minimize button hides MusicWrapper to the tray** does the same for the
minimize button. Both options are off by default.

The tray menu also has **Previous**, **Play/Pause** and **Next** entries, so
playback can be controlled while the main window is hidden.

The same tab has **Always open the main window maximized**, which fills the
screen whenever MusicWrapper starts, and **Show previous, play/pause and next
in the taskbar preview**, which adds those buttons to the thumbnail shown when
you hover over MusicWrapper's taskbar button. Turn the taskbar controls off for
a plain preview; the empty button strip is removed with them.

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
- **Wrapped data** can clear the selected year's listening history or every
  year's history. Both actions ask for confirmation and do not change your music
  files or library.
- Each section notes the date tracking began for that year, taken from its first
  recorded play.
- Dates use `MM-DD` and times use 24-hour `HH:MM` in local time. A window such
  as `12-01` to `11-30` counts December with the following Wrapped year.
- The poster matches the current light or dark theme, has no watermark, and is
  exported at 4K (2160 × 3840) with track and artist bars, top albums and
  genres, monthly and hourly charts, and highlights.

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
| `musicwrapper/tray.py` | Optional system-tray icon at launch or on close |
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
