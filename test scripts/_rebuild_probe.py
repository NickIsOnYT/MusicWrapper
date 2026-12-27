import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk
from musicwrapper import theme
import musicwrapper.lyric_editor as le

theme.init(tk.Tk()); tk._default_root = None
app = le.LyricEditorApp()
root = app.root
root.update()

with app.db._lock:
    row = app.db._conn.execute("SELECT * FROM tracks LIMIT 1").fetchone()
track = dict(row)
app.open_track_editor(track)
root.update()

def tag_btn_count():
    # count RoundButtons in the tag bar area: find tag_bar via children of editor_frame
    count = 0
    def walk(w):
        nonlocal count
        for ch in w.winfo_children():
            if ch.winfo_class() == "Canvas" and getattr(ch, "_text", "").startswith("["):
                count += 1
            walk(ch)
    walk(app.editor_frame)
    return count

print("view:", app._view_mode, "tag-ish buttons:", tag_btn_count())
for i in range(5):
    app._rebuild_ui()
    root.update()
    print(f"after rebuild {i}: tag-ish buttons: {tag_btn_count()}, view={app._view_mode}")
root.destroy()
