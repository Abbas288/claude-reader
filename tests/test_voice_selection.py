import asyncio
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from test_support import gui

h = gui["reader_hook"]


class WarmVoices(unittest.IsolatedAsyncioTestCase):
    async def test_each_waiting_source_gets_a_first_clip_before_long_tails(self):
        player = gui["Player"]()
        slots = gui["SynthesisSlots"](player._selected_audio_key)
        player._prefetch = {key: gui["AudioRequest"](key, 1, f"{key}1 {key}2 {key}3") for key in "ABCD"}
        order = []

        async def synthesize(text, path):
            order.append(text)
            await asyncio.sleep(0)
            path.write_bytes(b"sample")

        with tempfile.TemporaryDirectory() as root, patch.multiple(h, split_text=str.split, synthesize=synthesize):
            jobs = []
            for key, request in player._prefetch.items():
                folder = Path(root) / key
                folder.mkdir()
                jobs.append(player._build_audio(request.audio_key, folder, slots, {}, asyncio.Event()))
            await asyncio.gather(*jobs)
        self.assertEqual(order[:4], ["A1", "B1", "C1", "D1"])
        self.assertEqual(len(order), 12)

    async def test_prefetch_bounds_live_voices_and_yields_to_play(self):
        player = gui["Player"]()
        slots = gui["SynthesisSlots"](player._selected_audio_key)
        requests = {str(i): gui["AudioRequest"](str(i), 1, f"clip{i} end{i}") for i in range(8)}
        player._prefetch = requests
        processes, order = [], []
        peak = 0
        first = asyncio.Event()
        promoted = asyncio.Event()
        release = asyncio.Event()
        background = asyncio.Event()

        async def write(session, text, file):
            nonlocal peak
            if session.process is None:
                session.process = Mock(returncode=None, wait=AsyncMock())
                processes.append(session.process)
            peak = max(peak, sum(not p.kill.called for p in processes))
            order.append(text)
            if len(order) == 2:
                first.set()
            if text == "clip6":
                promoted.set()
            await (background if text in ("clip0", "clip1") else release).wait()
            await asyncio.sleep(0)
            file.write_bytes(b"sample")

        with tempfile.TemporaryDirectory() as root, patch.object(h, "split_text", str.split), patch.object(
                h.PiperSession, "write_clip", write):
            tasks = []
            for key, request in requests.items():
                folder = Path(root) / key
                folder.mkdir()
                tasks.append(asyncio.create_task(player._build_audio(
                    request.audio_key, folder, slots, {}, asyncio.Event())))
            try:
                await asyncio.wait_for(first.wait(), 2)
                self.assertEqual(order, ["clip0", "clip1"])
                player._request = requests["7"]
                slots.allocate()
                for _ in range(10):
                    await asyncio.sleep(0)
                self.assertEqual(order[-1], "clip7")
                player._request = requests["6"]
                slots.allocate()
                release.set()
                await asyncio.wait_for(promoted.wait(), 2)
                self.assertEqual(order[3], "clip6")
                background.set()
                await asyncio.wait_for(asyncio.gather(*tasks), 4)
                self.assertEqual(len(order), 16)
                self.assertLessEqual(peak, 3)
            finally:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                await player._standby.close()

    async def test_reuse_is_exclusive_and_expires(self):
        standby = h.VoiceStandby(seconds=.05)
        self.addAsyncCleanup(standby.close)
        process = Mock(returncode=None, wait=AsyncMock())
        async with h.voice_session("sv", standby) as session:
            session.process = process
        async with h.voice_session("sv", standby) as second:
            self.assertIs(second.process, process)
            async with h.voice_session("sv", standby) as simultaneous:
                self.assertIsNone(simultaneous.process)
            await asyncio.sleep(.08)
            process.kill.assert_not_called()
        async with asyncio.timeout(2):
            while not process.wait.await_count:
                await asyncio.sleep(.01)
        process.kill.assert_called_once()
        async with h.voice_session("sv", standby) as fresh:
            self.assertIsNone(fresh.process)

    async def test_never_reuse_failed_cancelled_or_different_voices(self):
        standby = h.VoiceStandby()
        self.addAsyncCleanup(standby.close)
        for failure in (RuntimeError, asyncio.CancelledError):
            process = Mock(returncode=None, wait=AsyncMock())
            with self.assertRaises(failure):
                async with h.voice_session("en", standby) as session:
                    session.process = process
                    raise failure()
            process.kill.assert_called_once()
        local = Mock(returncode=None, wait=AsyncMock())
        async with h.voice_session("en", standby) as session:
            session.process = local
        async with h.voice_session("sv", standby) as other:
            self.assertIsNone(other.process)
        await standby.close()
        local.kill.assert_called_once()

    async def test_only_the_claude_player_keeps_a_voice_between_requests(self):
        for web in (True, False):
            processes = []
            async def write(session, text, file):
                if session.process is None:
                    session.process = Mock(returncode=None, wait=AsyncMock())
                    processes.append(session.process)
                file.write_bytes(b"sample")

            with tempfile.TemporaryDirectory() as root, patch.object(h.PiperSession, "write_clip", write):
                player = gui["Player"](web=web)
                source = "web-local:demo" if web else "A"
                for i in range(2):
                    request = gui["AudioRequest"](source, i, f"Hello world {i}")
                    player._request = request
                    await player._build_audio(request.audio_key, Path(root),
                        gui["SynthesisSlots"](player._selected_audio_key), {}, asyncio.Event())
                self.assertEqual(len(processes), 2 if web else 1)
                if not web:
                    await player._standby.close()
                for process in processes:
                    process.kill.assert_called_once()


class SpeechStartup(unittest.IsolatedAsyncioTestCase):
    async def test_local_voices_keep_short_sentence_breaks_without_speeding_up(self):
        for language in ("sv", "en"):
            session = h.PiperSession(language)
            with self.subTest(language=language), patch.object(
                    h.asyncio, "create_subprocess_exec", side_effect=OSError("test stop")) as spawn:
                with self.assertRaises(OSError):
                    await session.write_clip("Sample.", Path("sample.mp3"))
                args = spawn.await_args.args
                self.assertIn("--sentence_silence", args)
                silence = float(args[args.index("--sentence_silence") + 1])
                self.assertTrue(0 < silence <= .1)
                self.assertNotIn("--length_scale", args)

    async def test_local_playback_does_not_load_network_libraries(self):
        async def local_clip(text, file):
            file.write_bytes(b"local")

        with tempfile.TemporaryDirectory() as root, patch.dict(sys.modules, {
                "aiohttp": None, "edge_tts": None, "edge_tts.exceptions": None
        }), patch.object(h.PiperSession, "write_clip", new=AsyncMock(side_effect=local_clip)):
            path = Path(root) / "clip.mp3"
            async with h.voice_session() as session:
                session.allow_edge = False
                self.assertEqual(await gui["Player"]()._synthesize("Hi.", path), [path])
            self.assertEqual(path.read_bytes(), b"local")

    async def test_partial_audio_is_discarded_before_retrying_and_splitting(self):
        first, second = "A" * 49, "B" * 50
        text = f"{first} {second}"
        attempts = []

        async def synthesize(chunk, file):
            self.assertFalse(file.exists())
            attempts.append(chunk)
            if chunk == text:
                file.write_bytes(b"partial")
                raise h.TransientSpeechError("Interrupted")
            file.write_bytes(chunk.encode())

        with tempfile.TemporaryDirectory() as root, patch.object(h, "synthesize", synthesize), patch(
                "asyncio.sleep", new_callable=AsyncMock):
            path = Path(root) / "clip.mp3"
            files = await gui["Player"]()._synthesize(text, path)
            self.assertEqual(attempts, [text] * 3 + [first, second])
            self.assertFalse(path.exists())
            self.assertEqual([file.read_bytes() for file in files], [first.encode(), second.encode()])

    async def test_cloud_retries_temporary_failures_only(self):
        from aiohttp import ClientResponseError
        from edge_tts.exceptions import NoAudioReceived

        with tempfile.TemporaryDirectory() as root, patch("edge_tts.Communicate") as client, patch(
                "asyncio.sleep", new_callable=AsyncMock):
            path = Path(root) / "clip.mp3"
            player = gui["Player"]()
            async with h.voice_session() as session:
                session.fallback = True
                for status, attempts in [(403, 1), (429, 3), (503, 3)]:
                    error = ClientResponseError(None, (), status=status)
                    save = client.return_value.save = AsyncMock(side_effect=error)
                    with self.assertRaises(RuntimeError if attempts == 3 else ClientResponseError):
                        await player._synthesize("Hi.", path)
                    self.assertEqual(save.await_count, attempts)
                save = client.return_value.save = AsyncMock(side_effect=[NoAudioReceived("Empty"), None, None])
                with self.assertRaises(RuntimeError):
                    await player._synthesize("Hi.", path)
                self.assertEqual(save.await_count, 3)


class VoiceSelection(unittest.IsolatedAsyncioTestCase):
    async def test_fallback_from_failed_clip_and_return_to_local_for_next_response(self):
        with patch.object(h,"PiperSession") as kind, patch.object(h,"edge_speech",new_callable=AsyncMock) as edge:
            session=kind.return_value
            session.fallback=False
            session.write_clip=AsyncMock(side_effect=[None,RuntimeError("test_error"),None])
            session.close=AsyncMock()
            for response in (["one","two","three"],["four"]):
                session.fallback=False
                async with h.voice_session():
                    for bit in response:
                        await h.synthesize(bit,Path("sample.mp3"))
            self.assertEqual([x.args[0] for x in edge.await_args_list],["two","three"])
            self.assertEqual([x.args[0] for x in session.write_clip.await_args_list],["one","two","four"])
            self.assertEqual(kind.call_count,2)
