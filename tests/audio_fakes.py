import asyncio
import threading
import time
from pathlib import Path
from test_support import gui

hook = gui['reader_hook']
audio_request = gui['AudioRequest']

def wait_until(condition, pump=lambda: None, seconds=6):
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        pump()
        if condition():
            return
        time.sleep(.015)
    raise AssertionError("Timed out waiting for the expected change.")


class FakeAudio:
    def __init__(self):
        self.concurrent = self.max_concurrent = 0
        self.parts = []
        self.played = []
        self.current_item = None
        self.state = "stopped"
        self.confirmed = False
        self.allow_finish = threading.Event()
        self.network_error = False

    async def synthesis(self, text, file):
        self.parts.append(text)
        self.concurrent += 1
        self.max_concurrent = max(self.max_concurrent, self.concurrent)
        try:
            await asyncio.sleep(.035 if len(text)%2 else .075)
            if self.network_error:
                from edge_tts.exceptions import ConnectionClosedBeforeAudio
                raise ConnectionClosedBeforeAudio("Simulated network failure")
            file.write_bytes(text.encode("utf-8") + b"\0")
        finally:
            self.concurrent -= 1

    def mci(self, row):
        command, _, _ = row.partition(" ")
        if command == "open":
            assert self.current_item is None, "Two files were opened simultaneously."
            self.current_item = Path(row.split('"')[1])
        elif command == "play":
            self.played.append((self.current_item, self.current_item.read_bytes()))
            self.state = "playing"
            self.confirmed = False
        elif command == "pause":
            self.state = "paused"
        elif command == "resume":
            self.state = "playing"
        elif command == "status":
            if self.state == "playing" and self.allow_finish.is_set() and self.confirmed:
                self.state = "stopped"
            self.confirmed |= self.state == "playing"
            return self.state
        elif command == "close":
            self.current_item = None
            self.state = "stopped"
        return ""
