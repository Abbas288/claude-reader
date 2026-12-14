import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from provstod import gui

class Spelmeny(unittest.TestCase):
    def test_hogerknapp_pa_spela_valjer_spelmenyn(self):
        k=Mock(meny=None)
        k.knapp_vid.return_value="spela"
        gui["Kontroll"].visa_meny(k,SimpleNamespace(x=20,y=10,x_root=80,y_root=65))
        k.oppna_spelmeny.assert_called_once()
        k.oppna_meny.assert_not_called()

    def test_fart_och_hopp_med_dold_meny(self):
        k=gui["Kontroll"].__new__(gui["Kontroll"])
        k.rot=tk.Tk()
        k.rot.withdraw()
        self.addCleanup(k.rot.destroy)
        k.meny=None
        k.s=1
        k.textfont="TkDefaultFont"
        k.spelare=gui["Spelare"]()
        k.spelare._lage="spelar"
        k.spara=Mock()
        k.satt_hover=Mock()
        k.har_svar=lambda:True
        with patch.object(tk.Toplevel,"deiconify"), patch.object(tk.Misc,"focus_force"):
            k.oppna_spelmeny()
            meny=k.meny
            def barn(w):
                for b in w.winfo_children():
                    yield b
                    yield from barn(b)
            knappar={w.cget("text"):w for w in barn(meny) if isinstance(w,tk.Button)}
            knappar["+"].invoke()
            self.assertEqual(k.spelare.fart,1.25)
            k.spara.assert_called_once()
            self.assertIs(k.meny,meny)
            knappar["−10 s"].invoke()
            self.assertEqual(k.spelare._hopp,-10000)
            k.spelare.stoppa()
            k._uppdatera_meny(False)
            self.assertEqual(str(knappar["+10 s"].cget("state")),"disabled")
