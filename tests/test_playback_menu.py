import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from test_support import gui
import widget_surface as surface


class ProgressRing(unittest.TestCase):
    def test_clockwise_progress_stays_around_play(self):
        for layout in (surface.MINI, surface.NORMAL):
            for scale in (1, 1.25, 1.75, 2):
                width, height = round(layout.width * scale), round(surface.HEIGHT * scale)
                center = layout.centers[1] * scale
                mask = surface._ring_mask(width, height, scale, center)
                self.assertTrue(mask)
                for i, alpha, percent in mask:
                    x = i // 4 % width + .5
                    y = i // 4 // width + .5
                    self.assertTrue(layout.source_right * scale < x < layout.play_right * scale)
                    self.assertTrue(0 < y < height)
                    self.assertTrue(0 < alpha <= 1)
                    if percent < 25:
                        self.assertGreaterEqual(x, center)
                        self.assertLess(y, height / 2)
                    if percent >= 75:
                        self.assertLess(x, center)
                        self.assertLessEqual(y, height / 2)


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
        k.show_remaining=False
        k.selected, k.languages = "sample", {}
        k.text_font="TkDefaultFont"
        k.player=gui["Player"]()
        k.player._state="playing"
        k.play_pause = Mock(side_effect=k.player.toggle_pause)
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
            pause = buttons["Pause"]
            playing_icon = pause.cget("image")
            self.assertTrue(playing_icon)
            pause.invoke()
            self.assertEqual(k.player.state, "paused")
            self.assertEqual(pause.cget("text"), "Play")
            self.assertNotEqual(pause.cget("image"), playing_icon)
            pause.invoke()
            self.assertEqual(k.player.state, "playing")
            self.assertEqual(pause.cget("text"), "Pause")
            width = menu.winfo_reqwidth()
            buttons["+"].invoke()
            self.assertEqual(k.player.speed,1.25)
            k.save.assert_called_once()
            menu.update_idletasks()
            self.assertEqual(menu.winfo_reqwidth(), width)
            reset = buttons["1×"]
            self.assertEqual(reset.cget("text"), "1.25×")
            reset.invoke()
            self.assertEqual(k.player.speed, 1)
            self.assertEqual(reset.cget("text"), "1×")
            for label, speeds in (("−", (.75,)), ("+", (1, 1.25, 1.5, 1.75, 2))):
                for speed in speeds:
                    buttons[label].invoke()
                    self.assertEqual(k.player.speed, speed)
                    self.assertEqual(reset.cget("text"), f"{speed:g}×")
                self.assertEqual(str(buttons[label].cget("state")), "disabled")
            reset.invoke()
            self.assertEqual(k.player.speed, 1)
            self.assertIs(k.menu,menu)
            buttons["−10 s"].invoke()
            self.assertEqual(k.player._jump_ms,-10000)
            buttons["+10 s"].invoke()
            self.assertEqual(k.player._jump_ms, 0)
            k.player.stop()
            k.has_response = lambda: False
            k._refresh_menu(False)
            self.assertEqual(str(buttons["+10 s"].cget("state")),"disabled")
            self.assertEqual(str(pause.cget("state")), "disabled")
            self.assertEqual(str(pause.cget("cursor")), "arrow")
            k.has_response = lambda: True
            k._refresh_menu(False)
            self.assertEqual(str(pause.cget("state")), "normal")
            self.assertEqual(str(pause.cget("cursor")), "hand2")
