import asyncio
import gc
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from audio_fakes import FakeAudio, gui, hook, wait_until


class EngineCache(unittest.TestCase):
    def setUp(self):
        gc.collect()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        root = Path(folder.name)
        self.enterContext(patch.dict(gui, AUDIO_CACHE=root / "cache"))
        self.enterContext(patch.multiple(hook, TMP=root, LOG_FILE=root / "test.log"))
        self.request = gui["AudioRequest"]("A", 1, "one two")
        self.path = gui["AudioCache"](gui["AUDIO_CACHE"])._file(self.request.audio_key)
        self.player = gui["Player"]()
        self.addCleanup(self.player.shutdown)

    def test_cache_hit_skips_synthesis_and_disk_rewrite(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"already prepared")
        audio = FakeAudio()
        with patch.object(hook, "synthesize") as synthesize, patch.object(
                gui["AudioCache"], "save") as save, patch.object(hook, "mci", audio.mci):
            self.player.prefetch({"A": self.request}, {"A"})
            wait_until(lambda: self.player.prefetch_state(self.request) == "ready")
            self.player.start_playback(self.request.text, "A", 1)
            wait_until(lambda: self.player.state == "playing")
            self.assertEqual(audio.played[0][1], b"already prepared")
            synthesize.assert_not_called()
            save.assert_not_called()

    def test_bad_first_clip_is_never_saved_or_replayed(self):
        release = threading.Event()
        calls = []

        async def synthesize(text, path):
            calls.append(text)
            if text == "two":
                while not release.is_set():
                    await asyncio.sleep(.01)
            path.write_bytes(text.encode())

        audio = FakeAudio()
        def mci(command):
            if command.startswith("open ") and not release.is_set():
                raise RuntimeError("MCI open failed")
            return audio.mci(command)

        with patch.multiple(hook, synthesize=synthesize, split_text=str.split, mci=mci):
            self.player.prefetch({"A": self.request}, {"A"})
            wait_until(lambda: self.player.prefetch_state(self.request) == "playable")
            self.player.start_playback(self.request.text, "A", 1)
            wait_until(lambda: self.player.state == "error")
            release.set()
            wait_until(lambda: self.player.prefetch_state(self.request) in ("ready", "error"))
            self.assertEqual(self.player.prefetch_state(self.request), "error")
            self.assertFalse(self.path.exists())
            self.player.start_playback(self.request.text, "A", 1)
            wait_until(lambda: self.player.state == "playing" and self.path.exists())
            self.assertEqual(calls.count("one"), 2)
            self.assertEqual(self.path.read_bytes(), b"onetwo")



class CacheTests(unittest.TestCase):
    def test_recordings_with_old_sentence_pauses_are_not_reused(self):
        cache = gui["AudioCache"](Path("test"))
        for lang in ("sv", "en"):
            key = ("A", "Sample.", lang)
            prefix = gui["reader_paths"].CACHE_PREFIX if lang == "sv" else hook.MODELS[lang] + ":"
            previous = cache._hash(prefix + hook.EDGE_VOICES[lang] + "\0" + key[1])
            self.assertNotEqual(cache._file(key).stem, previous)

    def test_unreadable_cache_does_not_stop_widget(self):
        cache = Mock()
        cache.is_dir.return_value = True
        cache.iterdir.side_effect = PermissionError("Simulated access error")
        player = gui["Player"]()
        with patch.dict(gui, AUDIO_CACHE=cache), patch.object(gui["reader_hook"], "log"):
            player.prefetch({}, ())
        self.assertEqual(player.status(), ("idle", None))

    def test_clean_stale_disk_cache_without_active_jobs(self):
        cache = Mock()
        cache.is_dir.return_value = True
        cache.iterdir.return_value = iter(["mock-cache"])
        player = gui["Player"]()
        with patch.dict(gui, AUDIO_CACHE=cache), patch.object(player, "_start_engine") as start_playback:
            player.prefetch({}, ())
        start_playback.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
