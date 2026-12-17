import asyncio
import subprocess
import tempfile
import unittest
import wave
from array import array
from contextlib import aclosing
from pathlib import Path
from unittest.mock import patch

from test_support import gui


class TempoAudio(unittest.IsolatedAsyncioTestCase):
    async def test_real_audio_keeps_pitch_at_every_speed_and_after_seeking(self):
        # Use the same MP3 format as the local voices, with a known pitch.
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test tone.mp3"
            subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                            "sine=frequency=440:sample_rate=24000:duration=4", "-b:a", "48k",
                            "-write_xing", "0", "-id3v2_version", "0", str(path)],
                           check=True, creationflags=subprocess.CREATE_NO_WINDOW)
            for speed in gui["SPEEDS"]:
                with self.subTest(speed=speed):
                    audio = gui["tempo_audio"]
                    samples = array("h")
                    async for block in audio.pcm_blocks(path, 1000, speed):
                        samples.frombytes(block)
                    self.assertAlmostEqual(len(samples) / 24000, 3 / speed, delta=.11)
                    middle = samples[6000:-6000]
                    cycles = sum(a < 0 <= b for a, b in zip(middle, middle[1:]))
                    self.assertAlmostEqual(cycles * 24000 / len(middle), 440, delta=3)

    async def test_stopping_a_long_recording_terminates_the_decoder(self):
        audio = gui["tempo_audio"]
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "long.wav"
            with wave.open(str(path), "wb") as file:
                file.setparams((1, 2, 24000, 0, "NONE", ""))
                file.writeframes(bytes(24000 * 2 * 60))
            launch = asyncio.create_subprocess_exec
            processes = []

            async def capture(*args, **kwargs):
                proc = await launch(*args, **kwargs)
                processes.append(proc)
                return proc

            with patch.object(asyncio, "create_subprocess_exec", capture):
                async with asyncio.timeout(5), aclosing(audio.pcm_blocks(path, 0, .75)) as blocks:
                    self.assertTrue(await anext(blocks))
                    self.assertIsNone(processes[0].returncode)
                    await asyncio.sleep(.1)
            self.assertIsNotNone(processes[0].returncode)
