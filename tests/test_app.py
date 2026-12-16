import gc
import tempfile
import threading
import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch, Mock

from audio_fakes import gui, hook, wait_until


class AppTest(unittest.TestCase):
    def setUp(self):
        gc.collect()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        self.enterContext(patch.dict(gui, AUDIO_CACHE=self.cache))
        self.enterContext(patch.multiple(hook, TMP=self.root / "tmp", LOG_FILE=self.root / "log"))

    def test_browser_preserves_claude_audio(self):
        file = gui["AudioCache"](self.cache)._file(gui["AudioRequest"]("course", 1, "sample").audio_key)
        file.parent.mkdir(parents=True)
        file.write_bytes(b"audio")
        engine = gui["Player"](web=True)
        self.addCleanup(engine.shutdown)
        engine.prefetch({})
        self.assertIsNone(engine._thread)
        self.assertTrue(file.exists())

    def test_first_clip_can_trigger_autoplay(self):
        sp = gui["Player"]()
        self.addCleanup(sp.shutdown)
        second = threading.Event()
        async def create(text, file):
            if text == "two":
                second.set()
                await asyncio.sleep(30)
            file.write_bytes(b"audio")
        job = gui["AudioRequest"]("course", 1, "one two")
        with patch.multiple(hook, synthesize=create, split_text=str.split):
            sp.prefetch({"course":job})
            self.assertTrue(second.wait(6))
            self.assertEqual(sp.prefetch_state(job), "playable")
            k = gui["Controller"].__new__(gui["Controller"])
            k.player = k._claude_player = sp
            k._web_players, k._web_sources = {}, {}
            k.selected, k.autoplay, k.prefetch_sources = "course", True, set()
            k._pending_autoplay = gui["Source"]("course", self.root/"sample", 1)
            k._last_seen = "course", k._pending_autoplay
            k.sources = {"course":k._pending_autoplay}
            k._audio_requests = {"course":job}
            k.play_request = Mock()
            k.update_automation()
            k.play_request.assert_called_once_with(job)

    def test_removing_old_selection_releases_audio(self):
        k = gui["Controller"].__new__(gui["Controller"])
        k._claude_player = gui["Player"]()
        k.player = gui["Player"]()
        web = k.player
        k.selected = "web-local:1"
        k.languages = {}
        k._web_players = {k.selected:web}
        k._web_sources = {k.selected:gui["Source"]("Page",self.root/"b",2)}
        k.sources = {**k._web_sources,"course":gui["Source"]("Course",self.root/"a",1)}
        k._web_requests = {k.selected:"sample"}
        k.prefetch_sources, k.listened, k._audio_requests = set(), {}, {}
        k.save = k.redraw = k.update_automation = Mock()
        k.remove_web_source(k.selected)
        self.assertTrue(web._closed)
        self.assertEqual(k.selected,"course")
        self.assertIs(k.player,k._claude_player)
        self.assertFalse(k._web_requests)
