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
                bredd = m.winfo_width()
                k.spelare._lage = "spelar"
                k.spelare._langd = 60000
                k.spelare._paus = True
                k._uppdatera_meny(False)
                k.rot.update()
                self.assertEqual(m.winfo_width(), bredd)
                self.assertLessEqual(m.winfo_rooty()+m.winfo_height(), b)
                self.assertGreaterEqual(m.winfo_rooty(), t)
                ram = m.winfo_children()[0]
                spar = next(w for rad in ram.winfo_children() for w in rad.winfo_children()
                            if isinstance(w, tk.Canvas))
                spar.event_generate("<ButtonPress-1>", x=5, y=4)
                spar.event_generate("<B1-Motion>", x=spar.winfo_width()//2, y=4)
                self.assertEqual(k.spelare.speltid()[0], 0)
                spar.event_generate("<ButtonRelease-1>", x=spar.winfo_width()//2, y=4)
                self.assertAlmostEqual(k.spelare.speltid()[0], 30000, delta=1200)
                self.assertEqual(k.spelare.lage, "paus")
                k.spelare.stoppa()
                k.stang_meny(m)
