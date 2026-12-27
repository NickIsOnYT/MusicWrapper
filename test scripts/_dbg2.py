import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk, time
from musicwrapper.views.lyrics_display import LyricsDisplay
from musicwrapper import theme
from musicwrapper.lyrics import LyricLine

theme.init(tk.Tk()); tk._default_root = None
root = tk.Tk()
d = LyricsDisplay(root)
texts = ["short line", "another short one", "[L]row one[L]row two[L]row three",
    "this is a fairly long lyric line that should definitely wrap onto multiple display lines in this narrow widget"] * 3
d.set_lyrics([LyricLine(i*2000, t) for i, t in enumerate(texts)])
d.pack(fill="both", expand=True)
root.geometry("400x400"); root.update(); root.update()
print("text wh:", d.text.winfo_width(), d.text.winfo_height())
print("lines:", d.text.index("end-1c"), "display lines:", d.text.count("1.0","end","displaylines"))
print("yview:", d.text.yview())
d.update_position(6100)
t0=time.time()
while time.time()-t0 < 1.0: root.update(); time.sleep(0.03)
print("after: yview", d.text.yview(), "active", d._active_index)
idx=d._active_index; rs=d._line_render[idx][3]
for s in rs: print(" dlineinfo", s, "->", d.text.dlineinfo(s))
root.destroy()
