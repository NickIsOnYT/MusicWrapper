# Technical Documentation

This document covers the architecture, development workflow, storage layout, and technical implementation details of **MusicWrapper**.

- **[Readme](README.md)**
- **[Usage Guide](UsageGuide.md)**

## Development & Debugging

### Running with Console Output

For development and debugging, launch the application via `main.py` so tracebacks and standard output remain visible in your terminal:

```
python main.py
```

### In-App Debug Log

MusicWrapper includes a live logging bus and viewer. Open **View > Debug log** or press `Ctrl+Shift+L` at any time to inspect live Python logs inside the application.

## Data Storage & Configuration

By default, MusicWrapper stores its SQLite database, cached cover artwork, and log files in:

```
%LOCALAPPDATA%\MusicWrapper
```

### Environment Variables

* `MUSICWRAPPER_DATA_DIR`: Override the default `%LOCALAPPDATA%\MusicWrapper` directory with a custom file path.

### Resetting Application Data

Triggering **Reset all MusicWrapper data…** in **Settings > Library** wipes the local SQLite database (indexed library, folder paths, playlists, listening history, and preferences) and returns the app to its first-run state. Source audio files on disk are never modified or deleted by a reset.

## Platform & System Integration Details

* **Audio Backend:** Powered by `python-vlc`, requiring a local 64-bit installation of VLC media player. Video containers are handled by stripping video output and playing the audio stream only.

* **Single-Instance Guard (`single_instance.py`):** Uses a Windows OS-level guard to prevent duplicate processes. Launching `main.pyw` or `run.bat` while an instance is already running signals the existing process to restore and focus its window (including from the system tray).

* **Global Media Keys (`media_keys.py`):** Registers global hotkeys with Windows for `Play/Pause`, `Previous`, `Next`, and `Stop` so Bluetooth headset buttons and keyboard media keys function while unfocused or minimized. If another application has already claimed a specific media key, MusicWrapper yields that key while keeping the remaining bindings active. Vendor-specific headset commands not mapped to standard Windows media keys are ignored.

* **System Tray & Taskbar Thumbnails (`tray.py`, `thumbar.py`):**

  * Uses `pystray` to render the system tray icon and context menu.

  * Uses Windows COM taskbar interfaces (`ITaskbarList3`) to inject `Previous`, `Play/Pause`, and `Next` buttons directly into the taskbar hover thumbnail preview. When disabled, the thumbnail toolbar strip is removed completely.

* **Wrapped Scheduling & Export (`wrapped_config.py`, `wrapped.py`):**

  * Recurring counting windows and exclusion periods are stored as `MM-DD` dates and 24-hour `HH:MM` local times.

  * Each Wrapped section calculates its tracking start date dynamically from the earliest recorded play within that window.

  * Poster exports render a flat, watermark-free `2160 × 3840` (4K) PNG using Pillow, inheriting the active light/dark theme and section visibility settings.

## Project Layout

| Path | Purpose | 
| ----- | ----- | 
| `main.py` | Main entry point with console output and startup error handling | 
| `main.pyw` | Console-less Windows launcher | 
| `run.bat` | Convenience batch launcher for Windows | 
| `musicwrapper/app.py` | Main window lifecycle, menus, folder scanning, and player wiring | 
| `musicwrapper/windows.py` | Top-level window managers for Settings and Wrapped | 
| `musicwrapper/log_window.py` | In-app debug log viewer and logging bus | 
| `musicwrapper/db.py` | SQLite persistence for library tracks, folders, settings, playlists, and play history | 
| `musicwrapper/wrapped_config.py` | Recurring Wrapped counting windows, exclusions, and notification timing | 
| `musicwrapper/metadata.py` | Audio tag reading/writing, embedded cover art extraction, and folder scanning | 
| `musicwrapper/m3u.py` | Extended M3U/M3U8 playlist import and export | 
| `musicwrapper/player.py` | VLC playback wrapper and listening history tracking | 
| `musicwrapper/single_instance.py` | Windows single-instance lock and window activation IPC | 
| `musicwrapper/media_keys.py` | Global Windows media key registration for headsets and keyboards | 
| `musicwrapper/tray.py` | `pystray` system-tray icon and menu integration | 
| `musicwrapper/thumbar.py` | Windows taskbar thumbnail toolbar playback buttons | 
| `musicwrapper/theme.py` | Light/dark color palettes, contrast calculations, and `ttk` styling | 
| `musicwrapper/icons.py` | Line-art UI icons generated programmatically with Pillow | 
| `musicwrapper/ui_controls.py` | Custom rounded buttons, scrollable frames, and toast notifications | 
| `musicwrapper/ui_dialogs.py` | Theme-aware text input and confirmation dialogs | 
| `musicwrapper/ui_metadata.py` | Track metadata and cover art editor dialog | 
| `musicwrapper/ui_pickers.py` | Calendar, time-slider, and HSV color picker popups | 
| `musicwrapper/ui_menu.py` | Custom theme-aware in-window menu bar | 
| `musicwrapper/views/` | UI views for the library, sidebar, player bar, full player screen, Settings, and Wrapped | 
| `musicwrapper/wrapped.py` | 4K PNG poster generator for Wrapped exports | 
| `Assets/` | Application logo and icon assets | 
