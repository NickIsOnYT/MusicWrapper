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
    "first line of the song", "second line", "[D]", "after the break",
    "a much longer lyric line that is definitely going to wrap onto multiple display lines because it keeps going",
    "final line",
])]
disp.set_lyrics(lines)
root.update()
def settle(ms=600):
    end = time.time()+ms/1000
    while time.time()<end:
        root.update(); time.sleep(0.01)
def pos():
    f,l = disp.text.yview(); return round(f,3)
settle(400)
# activate the [D] line (index 2)
disp.update_position(4100); settle()
idx = disp._active_index
rs = disp._line_render[idx][3]
d = disp.text.dlineinfo(rs[0])
print("active idx", idx, "dline", d, "vh", disp.text.winfo_height(),
      "err", None if d is None else round(d[1]+d[3]/2 - disp.text.winfo_height()/2,1))
# check tags on the note char: find its position
note_idx = disp._line_ranges[idx][0]
print("tags at note:", disp.text.tag_names(note_idx))
root.destroy()
