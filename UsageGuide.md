# Using MusicWrapper

This guide covers everyday features, navigation, customization, and Wrapped scheduling in **MusicWrapper**.

- **[Readme](README.md)**
- **[Technical Documentation](Documentation.md)**

## Library & Views

Use the **View** dropdown in the library toolbar to switch between three layouts:
- **Details:** A compact table showing track number, title, artist, album, genre, and duration.
- **Details+:** The table view enhanced with cover art thumbnails and taller rows.
- **Grid:** Large cover art tiles with titles and artists underneath. Double-click a tile to play or right-click for track actions.

Right-click any column header in the table views to show or hide extra columns (**Year**, **Track**, **Disc**, **Date added**, or **Path**). Your layout, visible columns, and sorting preferences are saved automatically. You can also select any track and press `F2` (or use the right-click menu) to edit its metadata tags and embedded cover art.

Select multiple tracks with **Ctrl+Click** on Windows/Linux or **Cmd+Click** on macOS (toggle individual tracks), **Shift+Click** (select a range from the last clicked track), **Ctrl+Shift+Click** / **Cmd+Shift+Click** (add a range), or **Ctrl+A** / **Cmd+A** (select all shown tracks). The same modifiers work with arrow keys and in all three library views. Right-click a multiple selection to play, queue, add to a playlist or favourites, or remove the selected tracks together.

## Sidebar, Playlists & Queue

- **Filtering:** Use the dropdown at the top of the sidebar to browse by **Folders**, **Artists**, **Genres**, **Years**, **Playlists**, or **Albums**.
- **Playlists:** Click **New** in Playlists mode (or right-click any song and choose **Add to playlist > New playlist.**) to create a playlist. Playlists automatically display a 2x2 grid of their first four album covers, or you can right-click a playlist and choose **Change image.** to set a custom cover. You can also import and export `.m3u` / `.m3u8` files via the **File** menu or playlist context menu.
- **Queue Management:** Right-click any song in your library to **Play next** or **Add to queue**.
- **Expanded Player:** Click the up-arrow on the right side of the player bar (or press `Ctrl+4` on Windows/Linux, `Cmd+4` on macOS) to open the full player screen. From here, you can view large artwork, toggle the animated visualizer, reorder the queue, trim past or upcoming tracks, or save the current queue as a new playlist. Press `Esc` or click **Back to library** to return.

## Wrapped (Year-in-Review)

Open your year-in-review anytime via **View > Wrapped...** (`Ctrl+2` on Windows/Linux, `Cmd+2` on macOS), and customize how it works under **View > Settings... > Wrapped** (`Ctrl+3` / `Cmd+3`):
- **Custom Counting Windows:** Set recurring start and end dates/times (e.g., `12-01` to `11-30`) so your Wrapped follows your preferred schedule rather than just the calendar year.
- **No-Tracking Periods:** Exclude specific recurring date ranges (such as holidays or travel) from your stats.
- **Section & File Controls:** Toggle individual sections on or off for both the Wrapped window and 4K poster export, and optionally exclude tracks that have been deleted from your drive.
- **Ready Notifications:** Receive a popup notification when a new Wrapped period finishes, or clear history for a single year or all years from Settings.

## Customization & System Integration

- **Appearance (`Settings > Appearance`):** Toggle light/dark themes, pick a custom accent color (`#EBA9BA` by default) and button color, toggle rounded corners on artwork and buttons, and enable the full-screen visualizer.
- **System Tray & Window Behavior:** On Windows, keep the tray icon visible on launch, set the close or minimize buttons to hide the app to the tray, and toggle playback controls in the taskbar hover preview. These tray/taskbar options are disabled on macOS. On both platforms you can start the window maximized, and a single running instance is enforced per data folder.
- **Media Keys (`Settings > Playback`):** On Windows, global support for play/pause, next, previous, and stop via keyboard media keys and Bluetooth headsets is enabled by default. On macOS media-key control is not available.
- **Visualizer:** Live audio spectrum capture uses Windows loopback; on macOS the visualizer settings are available but the bars stay at rest.
- **Data & Reset (`Settings > Library`):** Quickly open your local data folder (`Show in File Explorer` on Windows, `Show in Finder` on macOS) or reset all MusicWrapper data (library index, playlists, history, and settings) without touching your actual music files on disk.
