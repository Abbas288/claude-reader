import asyncio
import gc
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from audio_fakes import FakeAudio, gui, hook, wait_until


class Playlist(unittest.IsolatedAsyncioTestCase):
    async def test_retry_resumes_at_the_last_finished_clip(self):
        player = gui["Player"]()
        request = gui["AudioRequest"]("A", 8, "Two paragraphs.")
        result = asyncio.get_running_loop().create_future()
        result.set_exception(RuntimeError("Second clip failed"))
        with patch.object(player, "_start_engine"), patch.object(hook, "log"), patch.dict(
                gui, mp3_duration=lambda _: 8000), patch.object(player, "_play_clip", return_value=True):
            player.start_playback(request.text, "A", 8)
            await player._run_playback(player._gen, request, result, {0: ["first"]}, asyncio.Event())
            self.assertEqual(player.state, "error")
            self.assertEqual(player.saved_position("A", 8), 8000)
            player.start_playback(request.text, "A", 8)
            self.assertEqual(player.playback_time()[0], 8000)
            player.leave_source()
            player.start_playback("New response.", "A", 9)
            self.assertEqual(player.playback_time()[0], 0)

    async def test_ready_clips_survive_later_failure(self):
        for already_failed in (False, True):
            with self.subTest(already_failed=already_failed):
                result = asyncio.get_running_loop().create_future()
                clips = {0: ["first"], 1: ["second-a", "second-b"]}
                queue = gui["Player"]()._playlist(result, clips, asyncio.Event())
                played = []
                if not already_failed:
                    played.append(await anext(queue))
                result.set_exception(RuntimeError("Third clip failed"))
                with self.assertRaisesRegex(RuntimeError, "Third clip failed"):
                    async for clip in queue:
                        played.append(clip)
                self.assertEqual(played, ["first", "second-a", "second-b"])

    async def test_cancelled_playlist_does_not_play_buffered_audio(self):
        result = asyncio.get_running_loop().create_future()
        queue = gui["Player"]()._playlist(result, {0: ["first"], 1: ["second"]}, asyncio.Event())
        self.assertEqual(await anext(queue), "first")
        result.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await anext(queue)


class ClipTransition(unittest.TestCase):
    def setUp(self):
        gc.collect()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.audio = FakeAudio()
        self.audio.allow_finish.set()
        self.waiting = threading.Event()
        self.released = threading.Event()
        self.cancelled = threading.Event()
        async def synthesis(text, file):
            if text == "two":
                self.waiting.set()
                try:
                    while not self.released.is_set():
                        await asyncio.sleep(.01)
                except asyncio.CancelledError:
                    self.cancelled.set()
                    raise
            file.write_bytes(text.encode())
        self.enterContext(patch.multiple(hook, TMP=root, LOG_FILE=root/"log",
            synthesize=synthesis, mci=self.audio.mci, split_text=str.split))
        self.enterContext(patch.dict(gui, AUDIO_CACHE=root/"cache"))
        self.sp = gui["Player"]()
        self.addCleanup(self.sp.shutdown)
        self.sp.start_playback("one two three", "A", 1)
        wait_until(lambda: self.waiting.is_set() and len(self.audio.played)==1, seconds=10)
        wait_until(lambda: self.audio.current_item is None)

    def test_pause_between_clips(self):
        self.sp.toggle_pause()
        self.released.set()
        wait_until(lambda: self.audio.current_item is not None)
        self.assertEqual(self.sp.state,"paused")
        self.assertEqual(len(self.audio.played),1)
        self.sp.toggle_pause()
        wait_until(lambda:self.sp.state=="idle")
        self.assertEqual([b.decode() for _,b in self.audio.played],["one","two","three"])

    def test_switch_source_while_waiting(self):
        self.sp.start_playback("new", "B", 2)
        wait_until(lambda:self.sp.state=="idle")
        self.assertTrue(self.cancelled.wait(2))
        self.assertEqual([b.decode() for _,b in self.audio.played],["one","new"])

    def test_stop_while_waiting(self):
        self.sp.stop()
        self.assertTrue(self.cancelled.wait(2))
        self.assertEqual(self.sp.status(),("idle",None))
        self.assertEqual(len(self.audio.played),1)

if __name__=="__main__":
    unittest.main()
