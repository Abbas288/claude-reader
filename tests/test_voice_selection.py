import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch
from test_support import gui

h = gui["reader_hook"]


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
