import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk, time
from musicwrapper import lyrics
from musicwrapper.views.lyrics_display import LyricsDisplay

root = tk.Tk()
root.geometry("560x420")
disp = LyricsDisplay(root)
disp.pack(fill="both", expand=True)
lines = [lyrics.LyricLine(i*2000, t) for i, t in enumerate([
    "first line", "second line", "[D]", "after break", "last line",
])]
disp.set_lyrics(lines)
root.update()
def settle(ms=600):
    end = time.time()+ms/1000
    while time.time()<end:
        root.update(); time.sleep(0.01)
def report(tag):
    idx = disp._active_index
    f,l = disp.text.yview()
    # tags used on the active line's first char
    if idx is not None:
        s,e = disp._line_ranges[idx]
        tags = disp.text.tag_names(s)
    else: tags=[]
    print(f"{tag}: active={idx} yview={f:.3f} tags={tags}")
settle(400)
for i in range(5):
    disp.update_position(i*2000+100); settle(500); report(f"line {i} ({lines[i].text!r})")
root.destroy()
