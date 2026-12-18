# MusicWrapper

A lightweight desktop music player and personalized year-in-review for **Windows** and **macOS**.

## Highlights

- **Local Music Library:** Scan folders for music, edit tags and cover art, and switch between **Details**, **Details+**, and **Grid** views.
- **Year-in-Review ("Wrapped"):** Automatically tracks your listening history, view top artists, tracks, albums, genres, and listening charts and export them as a poster.
- **Playlists & Live Queue:** Browse by folders, artists, genres, years, or albums; import/export M3U playlists, and manage your live queue in an expanded full-screen player with an optional visualizer.
- **Platform Integration & Themes:** Minimize or close to the system tray on Windows, control playback via media keys/Bluetooth headsets on Windows, use single-instance startup on Windows and macOS, and customize light/dark modes with any accent color.

---

## Getting Started

### Prerequisites
- **Windows** or **macOS** with **Python 3.10** or newer
- **[VLC media player](https://www.videolan.org/vlc/)** installed (64-bit recommended on Windows)

### Installation
1. Clone or download this repository.
2. Install the required Python packages:
   ```powershell
   python -m pip install -r requirements.txt
   ```
   On macOS:
   ```bash
   python3 -m pip install -r requirements.txt
   ```
   On macOS you can install VLC with `brew install --cask vlc`, or download `VLC.app` from the VLC website and place it in `/Applications`.
3. Install VLC if it is not already present. MusicWrapper automatically finds VLC in the standard Windows locations or in `/Applications/VLC.app/Contents/MacOS/lib` (Homebrew paths are also checked on macOS).

### Running the App
- **Windows (no console window):** Double-click `run.bat` or run:
  ```powershell
  pythonw main.pyw
  ```
- **macOS:** Double-click `run.command` or run:
  ```bash
  ./run.command
  ```
  You can also run `python3 main.py` directly from a terminal.

### Building a Standalone App
- **Windows:** Run `compile.bat` or `pyinstaller --add-data "Assets;Assets" main.pyw`.
- **macOS:** Run `./compile_macos.sh` to build `dist/MusicWrapper.app`.

### macOS Notes
- Single-instance startup works on macOS using a local lock and socket.
- The taskbar hover controls, global media-key hook, and system tray icon are Windows-only; those settings are disabled on macOS.
- Live spectrum capture for the visualizer currently uses Windows WASAPI loopback; on macOS the visualizer stays at rest.
- Keyboard shortcuts use **Cmd** instead of **Ctrl** on macOS, and library multi-selection uses **Cmd+Click**.

---

## Documentation

- **[Usage Guide](UsageGuide.md):** Learn how to navigate views, build playlists, customize Wrapped schedules, and configure settings.
- **[Technical Documentation](Documentation.md):** Explore the codebase layout, development workflow, environment variables, and platform integration details.
