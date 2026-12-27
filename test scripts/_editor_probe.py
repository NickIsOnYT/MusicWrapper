import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk
from musicwrapper import theme
from musicwrapper.lyric_editor import LyricEditorApp

theme.init(tk.Tk()); tk._default_root = None
app = LyricEditorApp()
root = app.root
root.update()

def walk(w, depth=0):
    try:
        name = w.winfo_name()
        klass = w.winfo_class()
        top = w.winfo_toplevel()
        vis = w.winfo_ismapped()
        print("  "*depth + f"{klass} {name} mapped={vis} top={top.winfo_name() if top else None}")
        for ch in w.winfo_children():
            walk(ch, depth+1)
    except tk.TclError:
        pass

print("=== toplevels ===")
for w in root.winfo_children():
    if isinstance(w, tk.Toplevel):
        print("TOPLEVEL:", w, w.winfo_name(), "mapped:", w.winfo_ismapped())
print("=== app children ===")
walk(root)
print("tag_tip_win:", app._tag_tip_win, "tip_after:", app._tag_tip_after)
root.destroy()
