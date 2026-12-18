import time
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from test_support import gui
from test_source_selection import ControllerTest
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


class SpeedWheel(ControllerTest):
    def setUp(self):
        super().setUp()
        self.start_controller(self.tabs)
        k = self.k
        k.player._state, k.player._source = "playing", self.other
        k.player._position, k.player._duration = 15250, 90000
        self.changes = self.enterContext(patch.object(k, "choose_speed", wraps=k.choose_speed))
        k.open_playback_menu()
        k.root.update()
        self.assertIsNotNone(k.speed_wheel)
        self.wheel = k.speed_wheel
        self.width = self.wheel.winfo_width()
        self.save = self.enterContext(patch.object(k, "save"))

    def send(self, event, x=.5, **kwargs):
        self.wheel.event_generate(event, x=round(x*self.width), y=self.wheel.winfo_height()//2, **kwargs)

    def click(self, x):
        self.send("<ButtonPress-1>", x)
        self.send("<ButtonRelease-1>", x)

    def settle(self):
        time.sleep(.21)
        self.k.root.update()
        self.assertFalse(self.error)

    def hover_speed(self):
        menu = self.k.menu
        after = menu.after

        def schedule(delay, callback):
            self.assertGreater(delay, 0)
            return after(0, callback)

        with patch.object(menu, "after", new=schedule):
            self.send("<Enter>")

    def test_scroll_cues_frame_the_current_speed(self):
        wheel = self.wheel
        cues = wheel.find_withtag("scroll-cue")
        self.assertEqual(len(cues), 2)
        height = wheel.winfo_height()
        top, bottom = sorted((wheel.bbox(cue) for cue in cues), key=lambda box: box[1])
        for left, _, right, _ in (top, bottom):
            self.assertAlmostEqual((left + right) / 2, self.width / 2, delta=1)
        self.assertLessEqual(top[3], height / 3)
        self.assertGreaterEqual(bottom[1], 2 * height / 3)

    def test_hover_explains_scrolling_without_covering_the_speed_control(self):
        menu = self.k.menu
        size = menu.winfo_width(), menu.winfo_height()

        def tips():
            return [w for w in menu.winfo_children() if isinstance(w, tk.Toplevel)]

        self.hover_speed()
        self.assertFalse(tips())
        self.k.root.update()
        self.assertEqual(len(tips()), 1)
        tip = tips()[0]
        self.assertTrue(tip.winfo_ismapped())
        self.assertIn("Scroll to change speed", tip.winfo_children()[0].cget("text"))
        self.assertTrue(tip.winfo_rootx() >= menu.winfo_rootx() + menu.winfo_width()
                        or tip.winfo_rootx() + tip.winfo_width() <= menu.winfo_rootx())
        self.assertEqual((menu.winfo_width(), menu.winfo_height()), size)
        self.send("<MouseWheel>", delta=120)
        self.assertFalse(tips())
        self.settle()
        self.assertEqual(self.k.player.speed, 1.25)
        self.assertEqual(self.k.player._jump_ms, 0)

    def test_speed_hint_is_cancelled_on_leave_press_or_close(self):
        menu = self.k.menu
        show_tip = Mock(wraps=gui["tooltip_window"])
        with patch.dict(gui, tooltip_window=show_tip):
            for event in ("<Leave>", "<ButtonPress-1>"):
                self.hover_speed()
                self.send(event)
                self.k.root.update()
                show_tip.assert_not_called()
            before = set(menu.tk.call("after", "info"))
            self.hover_speed()
            timers = set(menu.tk.call("after", "info")) - before
            self.assertTrue(timers)
            self.k.close_menu(menu)
            self.assertTrue(timers.isdisjoint(self.k.root.tk.call("after", "info")))
            self.k.root.update()
            show_tip.assert_not_called()
        self.assertFalse(self.error)

    def test_scrolling_over_play_still_seeks_instead_of_changing_speed(self):
        k = self.k
        k.close_menu(k.menu)
        with patch.object(k.player, "jump_by") as jump:
            for delta, seconds in ((120, 10), (-120, -10)):
                k.root.event_generate("<MouseWheel>", x=k.width//2, y=k.height//2, delta=delta)
                jump.assert_called_with(seconds)
        self.changes.assert_not_called()

    def test_adjacent_values_and_reset_keep_layout_and_limits(self):
        k = self.k
        size = k.menu.winfo_width(), k.menu.winfo_height()
        self.assertLessEqual(size[0], 150*k.scale)
        self.assertEqual(self.wheel.value, 1)
        self.click(.1)
        self.click(.1)
        self.assertEqual(k.player.speed, .75)
        self.changes.assert_called_once_with(.75)
        self.save.assert_called_once()
        for expected in (1, 1.25, 1.5, 1.75, 2, 2):
            self.click(.85)
            self.assertEqual(k.player.speed, expected)
        self.assertEqual(self.save.call_count, 6)
        self.click(.5)
        self.click(.5)
        self.assertEqual(k.player.speed, 1)
        self.assertEqual(self.save.call_count, 7)
        self.assertEqual(self.changes.call_count, 7)
        self.settle()
        self.assertEqual((k.menu.winfo_width(), k.menu.winfo_height()), size)
        self.assertEqual(k.player.playback_time()[0], 15250)

    def test_wheel_coalesces_fractional_deltas_without_seeking(self):
        k = self.k
        k.player._paused = True
        for _ in range(10):
            self.send("<MouseWheel>", delta=30)
        self.assertEqual(self.wheel.value, 1.5)
        self.assertEqual(k.player.speed, 1)
        self.save.assert_not_called()
        self.settle()
        self.save.assert_called_once()
        self.assertEqual(k.player.speed, 1.5)
        self.assertEqual(k.player._jump_ms, 0)
        self.assertEqual(k.player.state, "paused")
        self.assertEqual(k.player.playback_time()[0], 15250)
        self.send("<MouseWheel>", delta=-240)
        self.settle()
        self.assertEqual(k.player.speed, 1)

    def test_partial_scroll_does_not_consume_a_later_opposite_step(self):
        self.send("<MouseWheel>", delta=60)
        self.settle()
        self.send("<MouseWheel>", delta=-120)
        self.settle()
        self.assertEqual(self.k.player.speed, .75)
        self.save.assert_called_once()

    def test_speed_keys_and_pointer_wheel_stay_local_to_the_control(self):
        k = self.k
        wheel = self.wheel
        self.assertEqual(str(wheel.cget("takefocus")), "1")
        for event in ("<Left>", "<Right>", "<space>", "<Return>", "<MouseWheel>"):
            self.assertTrue(wheel.bind(event))
        menu = k.menu
        def scroll_at(x, y):
            menu.event_generate("<MouseWheel>", x=x-menu.winfo_rootx(), y=y-menu.winfo_rooty(), delta=120)
        x, y = wheel.winfo_rootx()+20, wheel.winfo_rooty()+5
        scroll_at(x, y+wheel.winfo_height())
        self.assertEqual(wheel.value, 1)
        scroll_at(x, y)
        self.assertEqual(wheel.value, 1.25)
        k.step_speed(1)
        self.assertEqual(k.player.speed, 1.5)
        wheel.reset()
        self.settle()
        self.assertEqual(k.player.speed, 1)
        self.assertEqual(k.player._jump_ms, 0)
        self.assertEqual(self.save.call_count, 2)

    def test_labels_roll_and_snap_to_the_center(self):
        wheel = self.wheel
        def visible():
            return {wheel.itemcget(i, "text"): wheel.coords(i)[0] for i in wheel.find_all()
                    if wheel.type(i) == "text" and wheel.itemcget(i, "state") != "hidden"}
        start = visible()
        self.assertEqual(set(start), {"0.75×", "1×", "1.25×"})
        self.assertAlmostEqual(start["1×"], self.width/2, delta=1)
        self.send("<ButtonPress-1>")
        self.send("<B1-Motion>", .30)
        self.assertLess(visible()["1.25×"], start["1.25×"])
        self.assertGreater(visible()["1.25×"], start["1×"])
        self.send("<ButtonRelease-1>", .30)
        self.settle()
        self.assertAlmostEqual(visible()["1.25×"], self.width/2, delta=1)
        self.assertEqual(set(visible()), {"1×", "1.25×", "1.5×"})
        self.assertEqual(self.k.player.speed, 1.25)

    def test_keyboard_reset_cancels_the_drag_and_does_not_seek(self):
        k = self.k
        k.close_menu(k.menu)
        bindings = {}
        bind = tk.Canvas.bind
        def capture(canvas, event, callback, *args, **kwargs):
            bindings[canvas, event] = callback
            return bind(canvas, event, callback, *args, **kwargs)
        with patch.object(tk.Canvas, "bind", capture):
            k.open_playback_menu()
        k.root.update()
        self.wheel = k.speed_wheel
        def press(name):
            self.assertEqual(bindings[self.wheel, f"<{name}>"](None), "break")
        press("Right")
        self.assertEqual(k.player.speed, 1.25)
        press("Left")
        self.assertEqual(k.player.speed, 1)
        press("Right")
        self.send("<ButtonPress-1>")
        self.send("<B1-Motion>", .14)
        press("Return")
        self.send("<ButtonRelease-1>", .14)
        self.assertEqual(k.player.speed, 1)
        press("Left")
        press("space")
        self.assertEqual(k.player.speed, 1)
        self.assertEqual(k.player.state, "playing")
        self.assertEqual(k.player._jump_ms, 0)
        self.assertFalse(self.error)

    def test_drag_previews_then_commits_once_even_outside_the_wheel(self):
        self.send("<ButtonPress-1>")
        for x in (.47, .12, -.18, -2):
            self.send("<B1-Motion>", x)
        self.k._refresh_menu(False)
        self.assertEqual(self.wheel.value, 2)
        self.assertEqual(self.k.player.speed, 1)
        self.save.assert_not_called()
        self.send("<ButtonRelease-1>", -2)
        self.assertEqual(self.k.player.speed, 2)
        self.save.assert_called_once()
        self.send("<ButtonPress-1>")
        self.send("<B1-Motion>", .87)
        self.send("<ButtonRelease-1>", .87)
        self.assertEqual(self.k.player.speed, 1.75)
        self.assertEqual(self.save.call_count, 2)

    def test_close_keeps_wheel_steps_and_cancels_unfinished_drag(self):
        k = self.k
        self.send("<MouseWheel>", delta=120)
        k.close_menu(k.menu)
        self.assertEqual(k.player.speed, 1.25)
        k.open_playback_menu()
        k.root.update()
        self.wheel = k.speed_wheel
        self.send("<ButtonPress-1>")
        self.send("<B1-Motion>", .1)
        k.close_menu(k.menu)
        self.settle()
        self.save.assert_called_once()
        self.assertEqual(k.player.speed, 1.25)

    def test_new_source_inherits_final_wheel_speed_without_late_edits(self):
        k = self.k
        self.send("<MouseWheel>", delta=240)
        k.read_selection(gui["DESKTOP_KEY"], "Selection", "Sample.")
        self.assertEqual(k.player.speed, 1.5)
        k.choose_speed(.75)
        self.settle()
        self.assertEqual(k.player.speed, .75)
        self.assertEqual(self.wheel.value, .75)


class PlaybackMenu(unittest.TestCase):
    def test_only_the_arrow_opens_source_tools(self):
        for target in ("source", "stop", None):
            with self.subTest(target=target):
                k = Mock(menu=None)
                k.button_at.return_value = target
                gui["Controller"].show_menu(k, SimpleNamespace(x=5, y=8, x_root=80, y_root=65))
                if target == "source":
                    k.open_menu.assert_called_once_with(actions=True)
                else:
                    k.open_menu.assert_not_called()
                k.open_playback_menu.assert_not_called()
                k.stop_playback.assert_not_called()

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
            wheel = k.speed_wheel
            wheel.step(1)
            self.assertEqual(k.player.speed,1.25)
            k.save.assert_called_once()
            menu.update_idletasks()
            self.assertEqual(menu.winfo_reqwidth(), width)
            self.assertEqual(wheel.value, 1.25)
            wheel.reset()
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
