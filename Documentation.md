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

On macOS use `python3 main.py` (or `python main.py` if your Python is installed under that name).

### In-App Debug Log

MusicWrapper includes a live logging bus and viewer. Open **View > Debug log** or press `Ctrl+Shift+L` (`Cmd+Shift+L` on macOS) at any time to inspect live Python logs inside the application.

## Data Storage & Configuration

By default, MusicWrapper stores its SQLite database, cached cover artwork, and log files in:

```
%LOCALAPPDATA%\MusicWrapper                (Windows)
~/Library/Application Support/MusicWrapper (macOS)
```

### Environment Variables

* `MUSICWRAPPER_DATA_DIR`: Override the default data directory with a custom file path.
* `VLC_HOME` / `VLC_PATH`: Point to a custom VLC installation directory.
* `PYTHON_VLC_LIB_PATH`: Point directly to `libvlc.dll` / `libvlc.dylib` / `libvlc.so`.

### Resetting Application Data

Triggering **Reset all MusicWrapper data.** in **Settings > Library** wipes the local SQLite database (indexed library, folder paths, playlists, listening history, and preferences) and returns the app to its first-run state. Source audio files on disk are never modified or deleted by a reset.

## Platform & System Integration Details

* **Audio Backend:** Powered by `python-vlc`, requiring a local 64-bit installation of VLC media player. Video containers are handled by stripping video output and playing the audio stream only. On macOS, MusicWrapper checks `/Applications/VLC.app/Contents/MacOS/lib`, Homebrew library locations, and VLC.app installations under the user's home folder.

* **Single-Instance Guard (`single_instance.py`):** Prevents duplicate processes and asks the running instance to restore and focus its window. Windows uses a per-profile named event; macOS uses a per-profile `flock` lock file plus a Unix domain socket in `/tmp`. Both include the data-folder identity so separate profiles and headless tests using `MUSICWRAPPER_DATA_DIR` do not interfere.

* **Global Media Keys (`media_keys.py`):** On Windows, registers global hotkeys for `Play/Pause`, `Previous`, `Next`, and `Stop` so Bluetooth headset buttons and keyboard media keys function while unfocused or minimized. If another application has already claimed a specific media key, MusicWrapper yields that key while keeping the remaining bindings active. On macOS this integration is unavailable and the setting is disabled.

* **System Tray & Taskbar Thumbnails (`tray.py`, `thumbar.py`):**

  * On Windows, uses `pystray` to render the system tray icon and context menu.
  * On Windows, uses COM taskbar interfaces (`ITaskbarList3`) to inject `Previous`, `Play/Pause`, and `Next` buttons directly into the taskbar hover thumbnail preview. When disabled, the thumbnail toolbar strip is removed completely.
  * On macOS these integrations are unavailable; the tray/taskbar controls in Settings are disabled with an explanation.

* **Platform Support (`platform_support.py`):** Centralises platform flags for Windows vs. macOS, including shortcut labels (**Ctrl** / **Cmd**), multi-select modifier masks, reveal-in-file-manager labels (**Show in File Explorer** / **Show in Finder**), context-menu mouse bindings, and window maximize/restore helpers.

* **Fonts (`theme.py`):** Bundled and user-installed fonts are registered privately for the app process using GDI on Windows and CoreText (`CTFontManagerRegisterFontsForURL` with process scope) on macOS. System fallbacks use Segoe UI/Consolas on Windows and SF Pro/Helvetica Neue/Menlo on macOS.

* **Window Icons & Appearance (`icons.py`, `win_theme.py`):** Windows uses `iconbitmap` with the bundled `.ico`; macOS uses `iconphoto` with the PNG logo because Aqua Tk does not use Windows `.ico` files. `win_theme.py` applies DWM/uxtheme title-bar theming on Windows only and is a no-op elsewhere.

* **Audio Spectrum (`audio_spectrum.py`):** On Windows, captures MusicWrapper's own output via WASAPI process loopback (falling back to default-endpoint loopback). On macOS live capture is unavailable and the visualizer stays at rest.

* **Wrapped Scheduling & Export (`wrapped_config.py`, `wrapped.py`):**

  * Recurring counting windows and exclusion periods are stored as `MM-DD` dates and 24-hour `HH:MM` local times.
  * Each Wrapped section calculates its tracking start date dynamically from the earliest recorded play within that window.
  * Poster exports render a flat, watermark-free `2160 x 3840` (4K) PNG using Pillow, inheriting the active light/dark theme and section visibility settings.

## Project Layout

| Path | Purpose | 
| ----- | ----- | 
| `main.py` | Main entry point with console output and startup error handling | 
| `main.pyw` | Console-less Windows launcher | 
| `run.bat` | Convenience batch launcher for Windows | 
| `run.command` | Convenience launcher for macOS | 
| `compile_macos.sh` | Builds `MusicWrapper.app` with PyInstaller on macOS | 
| `musicwrapper/app.py` | Main window lifecycle, menus, folder scanning, and player wiring | 
| `musicwrapper/platform_support.py` | Cross-platform flags, shortcut labels, selection masks, and window helpers | 
| `musicwrapper/windows.py` | Top-level window managers for Settings and Wrapped | 
| `musicwrapper/log_window.py` | In-app debug log viewer and logging bus | 
| `musicwrapper/db.py` | SQLite persistence for library tracks, folders, settings, playlists, and play history | 
| `musicwrapper/wrapped_config.py` | Recurring Wrapped counting windows, exclusions, and notification timing | 
| `musicwrapper/metadata.py` | Audio tag reading/writing, embedded cover art extraction, and folder scanning | 
| `musicwrapper/m3u.py` | Extended M3U/M3U8 playlist import and export | 
| `musicwrapper/player.py` | VLC discovery/playback wrapper and listening history tracking | 
| `musicwrapper/single_instance.py` | Cross-platform single-instance lock and window activation IPC | 
| `musicwrapper/media_keys.py` | Global Windows media key registration for headsets and keyboards | 
| `musicwrapper/tray.py` | `pystray` Windows system-tray icon and menu integration | 
| `musicwrapper/thumbar.py` | Windows taskbar thumbnail toolbar playback buttons | 
| `musicwrapper/audio_spectrum.py` | WASAPI loopback spectrum capture for the visualizer (Windows) | 
| `musicwrapper/theme.py` | Light/dark palettes, contrast calculations, fonts, and `ttk` styling | 
| `musicwrapper/icons.py` | Line-art UI icons and window icon application | 
| `musicwrapper/ui_controls.py` | Custom rounded buttons, scrollable frames, and toast notifications | 
| `musicwrapper/ui_dialogs.py` | Theme-aware text input and confirmation dialogs | 
| `musicwrapper/ui_metadata.py` | Track metadata and cover art editor dialog | 
| `musicwrapper/ui_pickers.py` | Calendar, time-slider, and HSV color picker popups | 
| `musicwrapper/ui_menu.py` | Custom theme-aware in-window menu bar | 
| `musicwrapper/views/` | UI views for the library, sidebar, player bar, full player screen, Settings, and Wrapped | 
| `musicwrapper/wrapped.py` | 4K PNG poster generator for Wrapped exports | 
| `Assets/` | Application logo and icon assets, including `Logov1.icns` for macOS builds | 
