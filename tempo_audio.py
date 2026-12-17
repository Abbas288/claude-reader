"""Stream pitch-preserving playback from the original recording."""

import asyncio
import subprocess


RATE = 24_000
BLOCK_BYTES = RATE * 2 * 40 // 1000  # 40 ms of signed 16-bit mono audio


class TempoUnavailable(RuntimeError):
    """Regular playback can continue without regenerating the recording."""


async def pcm_blocks(path, start_ms, speed):
    """Seek in source time and adjust tempo before sending PCM to Windows."""
    # Decode a short lead-in to restore the MP3 bit reservoir at a seek.
    seek = max(0, start_ms - 300)
    trim = (start_ms - seek) * RATE // 1000
    filters = f"aresample={RATE},atrim=start_sample={trim},asetpts=PTS-STARTPTS"
    if speed != 1:
        filters += f",atempo={speed:g}"
    try:
        proc = await asyncio.create_subprocess_exec(
            "ffmpeg", "-nostdin", "-v", "error", "-ss", f"{seek / 1000:.3f}", "-i", str(path),
            "-vn", "-af", filters, "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1",
            stdout=asyncio.subprocess.PIPE, stderr=subprocess.DEVNULL,
            limit=BLOCK_BYTES * 6, creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError as error:
        raise TempoUnavailable("FFmpeg could not start") from error
    try:
        while True:
            try:
                block = await asyncio.wait_for(proc.stdout.readexactly(BLOCK_BYTES), timeout=5)
            except asyncio.IncompleteReadError as end:
                if end.partial:
                    yield end.partial
                break
            except TimeoutError as error:
                raise TempoUnavailable("FFmpeg stopped producing audio") from error
            yield block
        if await proc.wait():
            raise TempoUnavailable("FFmpeg could not process the recording")
    finally:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        # A full pipe can block wait() even after the child has exited.
        await proc.stdout.read()
        await proc.wait()
