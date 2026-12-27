import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk, time
from musicwrapper.views.lyrics_display import LyricsDisplay
from musicwrapper import theme
from musicwrapper.lyrics import LyricLine

theme.init(tk.Tk()); tk._default_root=None
root=tk.Tk()
d=LyricsDisplay(root); d.pack(fill="both",expand=True)
texts=["short line","[D]","another line","[D]instrumental break",
 "this is a fairly long lyric line that should definitely wrap onto multiple display lines in this narrow widget",
 "tiny","[L]row one[L]row two","back to normal"]*4
d.set_lyrics([LyricLine(i*2000,t) for i,t in enumerate(texts)])
root.geometry("380x340"); root.update(); root.update()
def settle():
    t0=time.time()
    while time.time()-t0<1.0: root.update(); time.sleep(0.03)
def err(idx):
    rr=d._line_ranges[idx]; rs=d._line_render[idx][3]
    top=d.text.dlineinfo(rs[0]); bot=d.text.dlineinfo(d.text.index(f"{rr[1]}-1c"))
    if not top or not bot: return "offscreen"
    return round(((top[1]+bot[1]+bot[3])/2)-d.text.winfo_height()/2,1)
for pos,idx in [(18200,9),(20200,10),(22200,11),(40000,20),(90000,31)]:
    d.update_position(pos); settle()
    print(f"pos={pos} active={d._active_index} expect~{idx} '{texts[idx][:22]}' err={err(d._active_index)}")
root.destroy()
