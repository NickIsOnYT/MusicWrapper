import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk, time
from musicwrapper.views.lyrics_display import LyricsDisplay
from musicwrapper import theme
from musicwrapper.lyrics import LyricLine

theme.init(tk.Tk()); tk._default_root = None
root = tk.Tk()
root.update()
d = LyricsDisplay(root)
texts = ["short line", "another short one", "[L]row one[L]row two[L]row three",
    "this is a fairly long lyric line that should definitely wrap onto multiple display lines in this narrow widget"] * 3
d.set_lyrics([LyricLine(i*2000, t) for i, t in enumerate(texts)])
d.configure(height=320, width=360); root.update(); root.update()
d.update_position(6100)
t0=time.time()
while time.time()-t0 < 1.0: root.update(); time.sleep(0.03)
print("active:", d._active_index, "yview:", d.text.yview())
idx = d._active_index
rr = d._line_ranges[idx]; rs = d._line_render[idx][3]
print("range", rr, "row_starts", rs)
for s in rs:
    print(" dlineinfo", s, "->", d.text.dlineinfo(s))
print("bot", d.text.index(f"{rr[1]}-1c"), "->", d.text.dlineinfo(d.text.index(f"{rr[1]}-1c")))
root.destroy()
