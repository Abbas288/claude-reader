import gc
import tempfile
import threading
import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch, Mock

from audio_fakes import FakeAudio, gui, hook, wait_until


class AppTest(unittest.TestCase):
    def test_replay_selection_reuses_audio_until_leaving(self):
        player = gui["Player"](web=True)
        audio = FakeAudio()
        audio.allow_finish.set()
        with patch.multiple(hook, mci=audio.mci, synthesize=audio.synthesis):
            try:
                for count in (1, 2):
                    player.start_playback("Sample text.", "web-local:x", 1)
                    wait_until(lambda: player.state == "idle" and len(audio.played) == count)
                self.assertEqual(audio.parts, ["Sample text."])
                file = audio.played[0][0]
                self.assertEqual(audio.played, [(file, b"Sample text.")] * 2)
                self.assertTrue(file.exists())
                player.leave_source()
                wait_until(lambda: not file.exists())
                self.assertFalse(self.cache.exists())
            finally:
                player.shutdown()

    def test_leaving_a_web_selection_cancels_audio_and_removes_files(self):
        player = gui["Player"](web=True)
        started = threading.Event()
        cancelled = threading.Event()
        paths = []

        async def hold(text, path):
            path.write_bytes(b"partial")
            paths.append(path)
            started.set()
            try:
                await asyncio.sleep(30)
            finally:
                cancelled.set()

        with patch.object(hook, "synthesize", hold):
            try:
                player.start_playback("Sample text.", "web-local:x", 1)
                self.assertTrue(started.wait(5))
                player.leave_source()
                self.assertTrue(cancelled.wait(5))
                wait_until(lambda: not paths[0].parent.exists())
                self.assertFalse(self.cache.exists())
            finally:
                player.shutdown()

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
            k._web_player, k._web_sources = None, {}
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
        k.desktop_reader = Mock()
        k.player = gui["Player"]()
        web = k.player
        k.selected = "web-local:1"
        k.languages = {}
        k._web_player = web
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
