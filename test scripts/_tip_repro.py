import sys, pathlib
sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent.parent))
import tkinter as tk, time
from tkinter import messagebox
from musicwrapper import theme
from musicwrapper.ui_controls import RoundButton

theme.init(root := tk.Tk(), "atkinson", "", "100")
root.title("repro"); root.geometry("600x300")
frame = tk.Frame(root, bg=theme.BG); frame.pack(pady=40)

tip_win = [None]; tip_after = [None]

def hide():
    if tip_after[0]:
        try: root.after_cancel(tip_after[0])
        except tk.TclError: pass
        tip_after[0] = None
    if tip_win[0] is not None:
        try: tip_win[0].destroy()
        except tk.TclError: pass
        tip_win[0] = None

def show(widget, text):
    tip_after[0] = None
    if tip_win[0] is not None or not widget.winfo_exists(): return
    win = tk.Toplevel(root)
    win.wm_overrideredirect(True)
    win.attributes("-topmost", True)
    tk.Label(win, text=text, bg=theme.SURFACE_3, fg=theme.TEXT, padx=8, pady=4).pack()
    win.update_idletasks()
    x = widget.winfo_rootx() + widget.winfo_width()//2 - win.winfo_width()//2
    y = widget.winfo_rooty() - win.winfo_height() - 4
    if y < 0: y = widget.winfo_rooty() + widget.winfo_height() + 4
    win.geometry(f"+{max(0,x)}+{max(0,y)}")
    tip_win[0] = win

def arm(widget, text):
    hide()
    tip_after[0] = widget.after(500, lambda: show(widget, text))

btn = RoundButton(frame, text="[B]", command=lambda: None, kind="normal", surface=theme.BG, radius=6, pad_x=6, pad_y=3, font=theme.font(8))
btn.pack(side="left", padx=4)
btn.bind("<Enter>", lambda e: arm(btn, "Bold text."))
btn.bind("<Leave>", lambda e: hide())

def on_close():
    if messagebox.askyesno("Unsaved", "Exit without saving?", parent=root, icon="warning"):
        root.destroy()
root.protocol("WM_DELETE_WINDOW", on_close)

root.update()
# simulate hover
btn.event_generate("<Enter>")
end = time.time()+0.8
while time.time() < end:
    root.update(); time.sleep(0.01)
print("tip window exists:", tip_win[0] is not None and tip_win[0].winfo_exists())
if tip_win[0]:
    print("tip geometry:", tip_win[0].geometry(), "topmost:", tip_win[0].attributes("-topmost"))
# now trigger close handler -> messagebox; check stacking while dialog open
import threading
def closer():
    time.sleep(0.5)
    print(">>> calling on_close (simulating X click)")
    on_close()
threading.Thread(target=closer, daemon=True).start()
root.mainloop()
