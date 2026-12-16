import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from test_support import gui

class Keyboard(unittest.TestCase):
    def test_keyboard_commands(self):
        k=gui["Controller"].__new__(gui["Controller"])
        k.player=Mock(speed=1.0)
        k.play_pause=Mock()
        k.stop_playback=Mock()
        k.choose_speed=Mock()
        k.choose_language=Mock()
        k.open_menu=Mock()
        k._refresh_menu=k.menu=None
        k.root=Mock()
        bindings={}
        k.root.bind=bindings.__setitem__
        k.bind_playback_keys(k.root)
        for key in ("space","Left","Right","Home","End","plus","minus","Key-0","KP_0","Down","Shift-F10","e","s","a"):
            self.assertEqual(bindings[f"<{key}>"](SimpleNamespace(keysym=key.split("-")[-1],widget=k.root)),"break")
        k.play_pause.assert_called_once()
        k.stop_playback.assert_called_once()
        k.player.seek_to.assert_called_once_with(0)
        self.assertEqual([x.args[0] for x in k.choose_language.call_args_list],["en","sv","auto"])
        self.assertEqual([x.args[0] for x in k.player.jump_by.call_args_list],[-10,10])
        self.assertEqual([x.args[0] for x in k.choose_speed.call_args_list],[1.25,0.75,1,1])
        self.assertEqual([x.kwargs["actions"] for x in k.open_menu.call_args_list],[False,True])

    def test_windows_message_wakes_widget(self):
        k=gui["Controller"].__new__(gui["Controller"])
        k.root=Mock()
        u=gui["user32"]
        with patch.dict(gui,window_handle=lambda _:0),patch.object(u,"SetForegroundWindow"):
            k.register_hotkey()
            try:
                for _ in range(100):
                    if k._hotkey_thread: break
                    time.sleep(.01)
                self.assertIsNotNone(k._hotkey_thread)
                self.assertTrue(u.PostThreadMessageW(k._hotkey_thread,0x0312,1,0))
                self.assertTrue(k._hotkey_focus.wait(1))
            finally:
                if k._hotkey_thread: u.PostThreadMessageW(k._hotkey_thread,0x0012,0,0)
