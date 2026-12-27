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
d.pack(fill="both", expand=True)
# Mix: short lines, [L] multi-row, and long lines that wrap
texts = [
    "short line", "another short one",
    "[L]row one[L]row two[L]row three",
    "this is a fairly long lyric line that should definitely wrap onto multiple display lines in this narrow widget",
    "tiny", "mid length lyric here",
    "[H]big header line[/H]", "back to normal",
] * 5
d.set_lyrics([LyricLine(i*2000, t) for i, t in enumerate(texts)])
root.geometry("380x340"); root.update(); root.update()

def center_err(idx):
    # find active line's block via dlineinfo of first & last display line
    rr = d._line_ranges[idx]; rs = d._line_render[idx][3]
    try:
        top = d.text.dlineinfo(rs[0])
        bot_i = d.text.index(f"{rr[1]}-1c")
        bot = d.text.dlineinfo(bot_i)
    except Exception as e:
        return f"err {e}"
    if top is None or bot is None: return "offscreen"
    cy = (top[1] + bot[1] + bot[3]) / 2
    return round(cy - d.text.winfo_height()/2, 1)

for i in range(0, len(texts), 3):
    d.update_position(i*2000 + 100)
    t0=time.time()
    while time.time()-t0 < 1.2: root.update(); time.sleep(0.03)
    print(f"line {i:2d} '{texts[i][:30]}': err={center_err(i)}")
root.destroy()
