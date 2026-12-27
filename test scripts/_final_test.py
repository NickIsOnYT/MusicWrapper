import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk, time
from musicwrapper.views.lyrics_display import LyricsDisplay
from musicwrapper import theme
from musicwrapper.lyrics import LyricLine

theme.init(tk.Tk()); tk._default_root = None
root = tk.Tk()
d = LyricsDisplay(root); d.pack(fill="both", expand=True)
texts = ["short line", "[D]", "another line", "[D]instrumental break",
         "this is a fairly long lyric line that should definitely wrap onto multiple display lines in this narrow widget",
         "tiny", "[L]row one[L]row two", "back to normal"] * 4
d.set_lyrics([LyricLine(i*2000, t) for i, t in enumerate(texts)])
root.geometry("380x340"); root.update(); root.update()

def settle():
    t0=time.time()
    while time.time()-t0 < 1.0: root.update(); time.sleep(0.03)

# verify [D] note tweens: activate a [D] line, sample tag states
print("--- [D] line activation ---")
d.update_position(2000+100); settle()
# now move to next normal line and back
for pos,label in [(4000,"normal after [D]"),(18200,"mid-song [D] line"),(4000,"back to top")]:
    d.update_position(pos)
    states=set()
    t0=time.time()
    while time.time()-t0 < 0.5:
        root.update(); time.sleep(0.016)
        for n in d.text.tag_names():
            if n.startswith("lyr_"):
                states.add((n, d.text.tag_cget(n,"font"), d.text.tag_cget(n,"foreground")))
    print(label, "distinct states:", len(states))
settle()
# check centering of active
idx=d._active_index
rr=d._line_ranges[idx]; rs=d._line_render[idx][3]
top=d.text.dlineinfo(rs[0]); bot=d.text.dlineinfo(d.text.index(f"{rr[1]}-1c"))
if top and bot:
    cy=(top[1]+bot[1]+bot[3])/2
    print("final active", idx, texts[idx][:20], "center err:", round(cy-d.text.winfo_height()/2,1))
root.destroy()
