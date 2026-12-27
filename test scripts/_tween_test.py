import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk
from musicwrapper.views.lyrics_display import LyricsDisplay
from musicwrapper import theme

theme.init(tk.Tk()); tk._default_root = None
root = tk.Tk()
root.withdraw()
d = LyricsDisplay(root)
from musicwrapper.lyrics import LyricLine
d.set_lyrics([LyricLine(i*1000, f"line {i} words here to wrap around nicely") for i in range(30)])
root.update()
d.configure(height=300); root.update()

print("activate line 10")
d.update_position(10_500)
seen = set()
for _ in range(40):
    root.update(); root.after(20)
    for t in d.text.tag_names():
        if t.startswith("lyr_"):
            seen.add((t, d.text.tag_cget(t, "font"), d.text.tag_cget(t, "foreground")))
print("distinct tag states during tween:", len(seen))
for s in sorted(seen)[:10]: print("  ", s)
root.update(); root.after(300)
tags = set()
for n in d.text.tag_names():
    if n.startswith("lyr_"): tags.add((n, d.text.tag_cget(n,"font"), d.text.tag_cget(n,"foreground")))
print("final:", tags)
root.destroy()
