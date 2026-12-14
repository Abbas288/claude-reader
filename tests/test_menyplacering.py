import tkinter as tk
import unittest
from unittest.mock import patch
from provstod import gui

class Placering(unittest.TestCase):
    def test_spelmenyn_ligger_vid_widgeten(self):
        k=gui["Kontroll"].__new__(gui["Kontroll"])
        k.rot=tk.Tk()
        k.rot.withdraw()
        k.rot.overrideredirect(True)
        k.rot.attributes("-alpha",0)
        self.addCleanup(k.rot.destroy)
        k.s=1
        k.textfont="TkDefaultFont"
        k.spelare=gui["Spelare"]()
        k.satt_hover=lambda _:None
        k.rot.deiconify()
        real=tk.Toplevel
        def osynlig(*args,**kwargs):
            m=real(*args,**kwargs)
            m.attributes("-alpha",0)
            return m
        with patch.object(tk,"Toplevel",side_effect=osynlig),patch.object(tk.Misc,"focus_force"):
            v,t,h,b=gui['arbetsyta'](k.rot)
            for x,y in [(420,320),(v+3,t+2),(h-92,b-30)]:
                k.rot.geometry(f"90x28+{x}+{y}")
                k.rot.update()
                k.oppna_spelmeny()
                k.rot.update()
                m=k.meny
                v,t,h,b=gui["arbetsyta"](k.rot)
                self.assertEqual(m.winfo_rootx(),max(v,min(h-m.winfo_width(),x+(90-m.winfo_width())//2)))
                ovan=y-6-m.winfo_height()
                self.assertEqual(m.winfo_rooty(),ovan if ovan>=t else y+28+6)
                k.stang_meny(m)
