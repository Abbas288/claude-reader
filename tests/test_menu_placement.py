import tkinter as tk
import unittest
from unittest.mock import patch
from test_support import gui

class Placement(unittest.TestCase):
    def test_playback_menu_stays_next_to_widget(self):
        k=gui["Controller"].__new__(gui["Controller"])
        k.root=tk.Tk()
        k.root.withdraw()
        k.root.overrideredirect(True)
        k.root.attributes("-alpha",0)
        self.addCleanup(k.root.destroy)
        k.scale=1
        k.show_remaining=False
        k.selected, k.languages = "sample", {}
        k.text_font="TkDefaultFont"
        k.player=gui["Player"]()
        k.has_response=lambda:True
        k.set_hover=lambda _:None
        k.root.deiconify()
        real=tk.Toplevel
        def hidden(*args,**kwargs):
            m=real(*args,**kwargs)
            m.attributes("-alpha",0)
            return m
        with patch.object(tk,"Toplevel",side_effect=hidden),patch.object(tk.Misc,"focus_force"):
            v,t,h,b=gui['work_area'](k.root)
            for x,y in [(420,320),(v+3,t+2),(h-92,b-30),(v+100,t+100)]:
                k.root.geometry(f"90x28+{x}+{y}")
                k.root.update()
                k.open_playback_menu()
                k.root.update()
                m=k.menu
                v,t,h,b=gui["work_area"](k.root)
                self.assertEqual(m.winfo_rootx(),max(v,min(h-m.winfo_width(),x+(90-m.winfo_width())//2)))
                frame = m.winfo_children()[0]
                play = next(w for row in frame.winfo_children() for w in row.winfo_children()
                            if isinstance(w, tk.Button) and w.cget("text") == "Play")
                anchor = play.winfo_rootx(), play.winfo_rooty()
                gap = y - m.winfo_rooty() - m.winfo_height() if m.winfo_rooty() < y else m.winfo_rooty() - y - 28
                self.assertEqual(gap, 6)
                width = m.winfo_width()
                k.player._state = "playing"
                k.player._duration = 60000
                k.player._paused = True
                k._refresh_menu(False)
                k.root.update()
                self.assertEqual(m.winfo_width(), width)
                self.assertEqual((play.winfo_rootx(), play.winfo_rooty()), anchor)
                self.assertLessEqual(m.winfo_rooty()+m.winfo_height(), b)
                self.assertGreaterEqual(m.winfo_rooty(), t)
                track = next(w for row in frame.winfo_children() for w in row.winfo_children()
                            if isinstance(w, tk.Canvas) and w is not k.speed_wheel)
                k.player._duration = None
                k.player._buffered_ms = 20000
                k._refresh_menu(False)
                k.root.update_idletasks()
                self.assertIn("0:20+", [w.cget("text") for w in track.master.winfo_children()
                                       if isinstance(w, tk.Label)])
                middle = track.winfo_width()//2
                track.event_generate("<ButtonPress-1>", x=middle, y=4)
                k.player._duration = 60000
                k._refresh_menu(False)
                track.event_generate("<ButtonRelease-1>", x=middle, y=4)
                self.assertAlmostEqual(k.player.playback_time()[0], 10000, delta=700)
                k.player.seek_to(0)
                k._refresh_menu(False)
                k.root.update_idletasks()
                items = track.find_all()
                self.assertEqual(len(items), 3)
                with patch.object(tk.Button, "configure", autospec=True) as configure:
                    k._refresh_menu(False)
                    self.assertEqual(track.find_all(), items)
                    configure.assert_not_called()
                before = track.coords(items[-1])
                track.event_generate("<ButtonPress-1>", x=5, y=4)
                track.event_generate("<B1-Motion>", x=track.winfo_width()//2, y=4)
                self.assertEqual(track.find_all(), items)
                self.assertNotEqual(track.coords(items[-1]), before)
                self.assertEqual(k.player.playback_time()[0], 0)
                track.event_generate("<ButtonRelease-1>", x=track.winfo_width()//2, y=4)
                self.assertAlmostEqual(k.player.playback_time()[0], 30000, delta=1200)
                self.assertEqual(k.player.state, "paused")
                track.event_generate("<ButtonPress-1>", x=5, y=4)
                k.player._gen += 1
                k.player._target_ms = None
                k.player._position = 2000
                k._refresh_menu(False)
                track.event_generate("<ButtonRelease-1>", x=5, y=4)
                self.assertEqual(k.player.playback_time()[0], 2000)
                k.player.stop()
                k._refresh_menu(False)
                k.root.update()
                self.assertEqual((play.winfo_rootx(), play.winfo_rooty()), anchor)
                k.close_menu(m)
