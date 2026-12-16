import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from test_support import gui

class PlaybackMenu(unittest.TestCase):
    def test_right_click_play_opens_playback_menu(self):
        k=Mock(menu=None)
        k.button_at.return_value="play"
        gui["Controller"].show_menu(k,SimpleNamespace(x=20,y=10,x_root=80,y_root=65))
        k.open_playback_menu.assert_called_once()
        k.open_menu.assert_not_called()

    def test_speed_and_seek_in_hidden_menu(self):
        k=gui["Controller"].__new__(gui["Controller"])
        k.root=tk.Tk()
        k.root.withdraw()
        self.addCleanup(k.root.destroy)
        k.menu=None
        k.scale=1
        k.selected, k.languages = "sample", {}
        k.text_font="TkDefaultFont"
        k.player=gui["Player"]()
        k.player._state="playing"
        k.save=Mock()
        k.set_hover=Mock()
        k.has_response=lambda:True
        with patch.object(tk.Toplevel,"deiconify"), patch.object(tk.Misc,"focus_force"):
            k.open_playback_menu()
            menu=k.menu
            def children(w):
                for b in w.winfo_children():
                    yield b
                    yield from children(b)
            buttons={w.cget("text"):w for w in children(menu) if isinstance(w,tk.Button)}
            buttons["+"].invoke()
            self.assertEqual(k.player.speed,1.25)
            k.save.assert_called_once()
            self.assertIs(k.menu,menu)
            buttons["−10 s"].invoke()
            self.assertEqual(k.player._jump_ms,-10000)
            k.player.stop()
            k._refresh_menu(False)
            self.assertEqual(str(buttons["+10 s"].cget("state")),"disabled")
