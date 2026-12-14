import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from provstod import gui

class Tangenter(unittest.TestCase):
    def test_tangentkommandon(self):
        k=gui["Kontroll"].__new__(gui["Kontroll"])
        k.spelare=Mock(fart=1.0)
        k.spela_pausa=Mock()
        k.valj_fart=Mock()
        k.oppna_meny=Mock()
        k._uppdatera_meny=k.meny=None
        k.rot=Mock()
        bindings={}
        k.rot.bind=bindings.__setitem__
        k.bind_speltangenter(k.rot)
        for key in ("space","Left","Right","Home","plus","minus","Down","Shift-F10"):
            self.assertEqual(bindings[f"<{key}>"](SimpleNamespace(keysym=key.split("-")[-1],widget=k.rot)),"break")
        k.spela_pausa.assert_called_once()
        k.spelare.sok_till.assert_called_once_with(0)
        self.assertEqual([x.args[0] for x in k.spelare.hoppa.call_args_list],[-10,10])
        self.assertEqual([x.args[0] for x in k.valj_fart.call_args_list],[1.25,0.75])
        self.assertEqual([x.kwargs["atgarder"] for x in k.oppna_meny.call_args_list],[False,True])

    def test_windows_meddelande_vacker_widgeten(self):
        k=gui["Kontroll"].__new__(gui["Kontroll"])
        k.rot=Mock()
        u=gui["user32"]
        with patch.dict(gui,fonsterhandtag=lambda _:0),patch.object(u,"SetForegroundWindow"):
            k.starta_kortkommando()
            try:
                for _ in range(100):
                    if k._tangenttrad: break
                    time.sleep(.01)
                self.assertIsNotNone(k._tangenttrad)
                self.assertTrue(u.PostThreadMessageW(k._tangenttrad,0x0312,1,0))
                self.assertTrue(k._tangentfokus.wait(1))
            finally:
                if k._tangenttrad: u.PostThreadMessageW(k._tangenttrad,0x0012,0,0)
