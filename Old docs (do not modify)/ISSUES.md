# Known Issues

All 26 large-library performance issues and 22 correctness bugs listed below have been fixed. Findings are grouped by large-library performance and correctness, with a short resolution note for each.

## Large-library performance

1. **Queue rebuilds on every track change** — `views/player_screen.py:379-419,930-985`, `app.py:1613-1619,2499-2508`
   Every track change deletes and re-inserts every queue row, even when the player screen is hidden.
   **Fixed:** Queue rows are reconciled incrementally, updates are deferred while the screen is hidden, and removals/truncation are handled in place.

2. **Details+ canvas renders every row at once** — `views/library.py:1367-1465`
   The details canvas creates all row items and measures all text for the whole library, then redraws everything on selection, track change, resize, and column drag.
   **Fixed:** The details canvas is virtualized and renders only the visible row window; selection/now-playing changes update only affected visible rows.

3. **Details+ photos bypass the cache limit** — `views/library.py:133,1339-1344,1528-1584`
   Every row loads and stores a `PhotoImage` in `_tree_photos`, keeping all images alive beyond the 64 MB cache cap.
   **Fixed:** Row photo references now live in the bounded view cache and are released for off-screen rows, with only visible rows materialized.

4. **Grid layout is rebuilt constantly** — `views/library.py:796-815,837-895,981-1004,1053-1055`
   Mouse movement and grid redraws rebuild the full row layout over every visible track (sometimes twice per event).
   **Fixed:** Grid layout and row rendering are cached and invalidated only by data/column/size changes; hover updates no longer rebuild layout.

5. **Tree rebuilds all rows on every filter/search/sort** — `views/library.py:1221-1248,1528-1584`
   All rows are deleted and re-inserted on every apply, and column display lists are recomputed per row.
   **Fixed:** Tree rows are reconciled by ID/key, preserving unchanged rows and updating only changed cells; display formatting is reused.

6. **Selection scans all visible tracks** — `views/library.py:1802-1843,1856-1886,1912-1954,1969-2000,2199-2203,2303-2306,2336,2460-2468`
   Clicks build full ID sets and linearly scan the track list repeatedly; select-all makes per-row Tcl calls.
   **Fixed:** Visible ID/index caches and range helpers handle selection without repeated full scans, and select-all/range operations update rows in bulk.

7. **Context menu does per-track queries and copies** — `views/library.py:2368-2374,2410-2443`
   It queries favorites once per selected track and copies the whole visible library once per playlist while building the menu.
   **Fixed:** The menu uses bulk favorite state and the current selection/visible index instead of per-track queries and full-library copies.

8. **Filtering/sorting repeats full-list work** — `views/library.py:1110-1219,1587,1641`
   Multiple full passes, repeated casefolding, reloading playlist tracks, and recalculating stats/duration every apply.
   **Fixed:** Filtering, sorting, and stats use single-pass helpers with cached normalized search/sort keys and cached playlist membership.

9. **Filter changes reload the whole library from SQLite** — `views/library.py:1058-1061`, `app.py:1502-1555`
   Sidebar filters reload, convert, and re-sort every track even though only the filter changed.
   **Fixed:** Filter changes call `refresh_view()` and re-apply in-memory tracks; full DB loads only occur after library data changes.

10. **Bulk actions commit once per track on the UI thread** — `app.py:1473-1491,1709-1735,1848-1854,1952-2001,2082-2094,2151-2160`
    Favorites, playlist adds, removals, and restores each perform per-track queries/commits, freezing on large selections.
    **Fixed:** Favorites, playlist additions/removals, hiding, removal, restore, and missing-track cleanup use bulk transactional DB methods.

11. **Playlist add is slow per track** — `db.py:857-887`
    Each add runs multiple queries, an insert, an update, and a commit.
    **Fixed:** `add_tracks_to_playlist()` validates, deduplicates, and appends all requested IDs in one transaction with one playlist update.

12. **Playlist move/remove rewrites every position** — `db.py:889-949`
    Moving or removing one track updates every row in the playlist.
    **Fixed:** Moves swap positions for only the affected pair, and removals delete only the requested row instead of rewriting every position.

13. **Folder removal loads all paths into Python** — `db.py:546-557`
    It selects every track row just to filter paths with `startswith()`.
    **Fixed:** Track IDs under a folder are queried with a SQL prefix predicate, and deletion occurs directly in SQL.

14. **Sidebar rebuilds all rows and images** — `views/sidebar.py:156-189,450,463-550`
    Every refresh/mode switch re-inserts every row and fetches photos; playlist cover keys are queried before the cache check, and `_row_images` holds all photos.
    **Fixed:** Sidebar rendering is signature-guarded, photos are loaded only for the visible range from a memory-bounded LRU cache, and playlist cover keys are cached by playlist update revision.

15. **Sidebar selection sync scans everything** — `views/sidebar.py:209-293`
    Every sync linearly scans values and normalizes paths instead of using a lookup map.
    **Fixed:** The sidebar maintains a mode-specific lookup map rebuilt with the list, so selection sync is O(1).

16. **Sidebar refresh recomputes all aggregates** — `app.py:1313-1356`, `db.py:625-734`
    Small changes rerun every full-table grouped query; if any WAV override exists, it instead reloads and re-summarizes all tracks in Python.
    **Fixed:** Sidebar data and aggregates are cached by DB/sidecar revision, and SQLite computes effective sidecar overrides in a temporary table without loading all tracks into Python.

17. **Favorites read does a write and slow subqueries** — `db.py:415-447`
    `favorites()` commits a delete on every read, and album/folder cover lookups cannot use indexes well.
    **Fixed:** Favorites reads are read-only, cover keys are resolved in cached bulk lookups with path/range predicates, and pruning is handled on mutations.

18. **Wrapped checks disk repeatedly and rescans plays** — `db.py:976-995,1056-1198`
    It calls `os.path.exists()` per play/library row and reruns the same filtered join for 11+ aggregates.
    **Fixed:** The filtered play set is materialized once in `_wrapped_plays`, existence checks are cached, and missing-file filtering uses one temporary set table.

19. **Full sorted track loads used just for IDs** — `app.py:1804-1807,2049-2052,2061-2065,2120-2124,2163-2167,2353-2357,2463-2468`
    Several paths load and sort every row just to collect track IDs.
    **Fixed:** ID-only operations use targeted SQL ID queries (`track_ids`, `track_ids_by_path`, `track_ids_under`) and set-based bulk APIs instead of loading track dicts.

20. **Single edits/removals reload everything** — `app.py:974-976,1947-1948,1998-1999`
    Editing or removing one track reloads the whole library and recomputes the sidebar.
    **Fixed:** Edit/remove paths update the library view incrementally in memory and refresh sidebar data from revision-keyed caches.

21. **Scanning re-reads unchanged files and commits per track** — `metadata.py:205-220,250-257,309-310,601-672`, `db.py:311-365`, `app.py:2395-2414`
    Rescans parse every file (Mutagen opened twice, art re-extracted), run `ffprobe` sequentially with a 12s timeout, commit once per track, and load all tracks per folder for missing-file checks.
    **Fixed:** Scans skip unchanged size/mtime signatures before parsing, read changed files in a worker pool, batch upserts transactionally, and derive missing tracks from indexed signatures.

22. **Artwork decoding thrashes on the UI thread** — `artwork.py:59-78,167-181`
    Covers are decoded/resized separately per size synchronously, the cache evicts frequently while scrolling, and view caches are not cleared with module caches.
    **Fixed:** Decoded source images are cached and reused across sizes under byte/entry budgets, cache keys validate file changes, and a cache generation counter invalidates widget caches.

23. **Shuffle operations are expensive on huge queues** — `player.py:171-181,186-187,344-345,484-546`
    Enqueueing many tracks is O(n²), and advancing/removing rebuilds or scans the shuffle bag.
    **Fixed:** Tracks enqueue in bulk, shuffle membership uses a set alongside the bag, and queue index changes update the bag without repeated full scans.

24. **Non-shuffle history grows forever** — `player.py:200-204,330`
    Every next-track appends history even when shuffle is off, and queue edits rebuild the list.
    **Fixed:** History is recorded and bounded only for shuffle navigation, and queue edits adjust surviving history positions compactly.

25. **Volume/speed sliders commit on every event** — `player.py:361-387`
    Dragging a slider performs many synchronous SQLite commits.
    **Fixed:** Volume/speed/settings changes mark dirty state and flush at a throttled interval (and on shutdown) instead of committing per event.

26. **Settings count checks load full tables** — `views/settings.py:1459-1489`
    Counting hidden/missing tracks loads and converts every row into a dict.
    **Fixed:** Settings uses `COUNT(*)` helper methods for hidden and missing track totals.

## Correctness bugs

1. **Factory reset leaves old WAV sidecar data** — `app.py:2229-2293`, `wav_meta.py:303-309`, `db.py:1277-1294`
   Sidecar rows and art survive while track IDs restart at 1, so new tracks inherit old overrides.
   **Fixed:** Factory reset purges all sidecar metadata and artwork before resetting the library DB.

2. **Factory reset doesn't stop a running scan or clear sibling-art cache** — `app.py:2229-2266,2419-2423`, `metadata.py:56-57,173-202`
   The scan thread can repopulate the reset library, and cached sibling art can point to deleted `.img` files.
   **Fixed:** Reset signals and joins any active scan, cancels its UI callback, and clears both sibling-art and artwork caches.

3. **`reset_settings()` is incomplete and writes a setting back** — `app.py:2176-2227`, `player.py:379-387`
   It omits `volume`, `shuffle`, and `repeat`, then `set_speed(100.0)` re-saves `playback_speed`.
   **Fixed:** All settings keys are removed, player preferences reset in-place without re-saving, and defaults are applied through `reset_preferences()`.

4. **Removing tracks leaves stale queue/current entries** — `app.py:1932-1945,1981-1997,2112-2118,2346-2350`, `player.py:297-306`
   Removed songs stay in the queue and a removed current track stays displayed.
   **Fixed:** Removal prunes missing/removed tracks from the queue, clears stale current state, and refreshes queue views.

5. **Shuffle + repeat off never stops at queue end** — `player.py:319-332,500-513`
   When the shuffle bag empties it always starts a new cycle instead of stopping.
   **Fixed:** Automatic advance allows a new shuffle cycle only when repeat mode permits it; otherwise playback finishes at the end of the bag.

6. **Shuffle `previous()` can desync the bag** — `player.py:342-350`
   With empty history it wraps without updating the shuffle bag, so the current track can replay early.
   **Fixed:** Previous updates the shuffle bag and set consistently, including wrap-around and history paths.

7. **Unplayable tracks halt auto-advance** — `player.py:469-470,556-559,630-642`
   A missing/failed track stops playback instead of skipping to the next queue item.
   **Fixed:** Next/auto-advance retries subsequent queue entries after a failed start before giving up.

8. **Sidebar right-click changes the filter and shows Library** — `views/sidebar.py:560-615,653-678`
   Selecting the row for the context menu fires `_on_select()`, applying the filter and switching views.
   **Fixed:** Programmatic/context-menu selection uses an ignore guard cleared on idle, preventing `_on_select()` from applying the context target.

9. **Details+ canvas not repainted after column auto-fit** — `views/library.py:541-544,559-625,1383-1465`
   Auto-fit changes Treeview widths after the canvas was drawn with the old widths.
   **Fixed:** Column width/layout changes invalidate and reschedule the details canvas render after auto-fit completes.

10. **`set_search_text()` applies the search twice** — `views/library.py:1075-1086,2316-2320`
    The variable trace schedules a delayed apply after the immediate apply, causing a second full refresh.
    **Fixed:** `set_search_text()` cancels pending search timers and suppresses the variable trace while applying once.

11. **Malformed numeric metadata can crash library filtering/sorting** — `views/library.py:1150,1171-1203`
    `int()`/`float()` conversions are unguarded in filter and sort keys.
    **Fixed:** Numeric conversions in filtering, sorting, duration totals, and display helpers are guarded via `_to_int`/`_to_float`.

12. **Track sort merges all disc-less albums into one section** — `views/library.py:818-835,1189-1218`
    `_disc_group()` returns the same `("no-disc",)` key for every album, and album/artist key handling is inconsistent.
    **Fixed:** Disc grouping keys include normalized album and artist, and disc-less tracks stay grouped separately per album/artist.

13. **Folder filter fails for drive roots; whitespace search treated as active** — `views/library.py:1152-1154,1638-1639,1718`
    `C:\` gets a doubled separator, and whitespace-only searches still count as active.
    **Fixed:** Folder prefix matching handles existing trailing separators/drive roots, and search activity checks the stripped query.

14. **Duplicate “All songs” playlist label** — `views/sidebar.py:318-331`
    A playlist named “All songs” duplicates the built-in entry label.
    **Fixed:** Playlist labels are deduplicated with numeric suffixes starting from the reserved “All songs” label.

15. **Favorites selection has no equality guard** — `views/sidebar.py:209-293,576-586`
    Re-selecting an active favorite or processing queued selection events reloads the library and switches views unnecessarily.
    **Fixed:** Selection handling checks current/desired equality first and ignores redundant or programmatic selection events.

16. **Sidebar stats differ between SQL and sidecar paths** — `db.py:118-209,625-734`
    SQL uses raw counts/ASCII `LOWER()`, while Python uses Unicode `casefold()` and folds blanks/Unknown, so counts can change when any WAV override exists.
    **Fixed:** SQL aggregates use the registered Unicode `casefold` helpers and normalized grouping, matching Python summary semantics on both base and sidecar-overridden data.

17. **Windows path matching is case-sensitive in SQLite** — `db.py:93-98,311-330,604-621`, `metadata.py:601-632`
    Different casing can create duplicate track rows, and `unhide_tracks()` uses case-sensitive `IN (...)`.
    **Fixed:** Path lookups/updates use platform-aware `COLLATE NOCASE`, and scan signatures/hidden-track keys use `os.path.normcase`.

18. **Equal-mtime metadata updates are skipped on rescan** — `db.py:332-348`
    `upsert_track()` ignores updates when `incoming_mtime <= stored_mtime`, blocking legitimate equal-timestamp changes.
    **Fixed:** Only strictly older incoming mtimes are treated as stale; equal timestamps update metadata.

19. **Rescan falsely reports unchanged tracks as added** — `metadata.py:633-635`, `app.py:2483-2493`
    `result.tracks` counts every successfully read file, not only new ones.
    **Fixed:** Scan results track added, updated, and unchanged counts separately, and the app reports those categories accurately.

20. **Negative/stale artwork cache entries never invalidate** — `artwork.py:59-78`
    Cached `None` results and decoded images are not refreshed when a file appears or changes.
    **Fixed:** Artwork cache keys include source/file mtime state and missing results are not cached, so appearing or changed images reload.

21. **Cached image copies and discarded alpha on rounding** — `artwork.py:67,78,89,103,142-157`
    Every cache hit copies the image, and `putalpha()` discards existing transparency.
    **Fixed:** Cached images are immutable and returned without copying, and rounded transparency now multiplies against existing alpha instead of replacing it.

22. **Clearing artwork caches leaves view caches stale** — `artwork.py:167-171`, `views/library.py`, `views/sidebar.py`
    Widget-level `PhotoImage` caches keep old images until the views are rebuilt.
    **Fixed:** Clearing artwork caches bumps a generation counter; library and sidebar views detect it, drop stale image references, and refresh visible rows in place.
