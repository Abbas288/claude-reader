import asyncio
import threading
import time
from pathlib import Path
from provstod import gui

hook = gui['las_upp']
ljudbegaran = gui['Ljudbegaran']

def vanta(villkor, pump=lambda: None, sek=6):
    slut = time.monotonic()+sek
    while time.monotonic() < slut:
        pump()
        if villkor():
            return
        time.sleep(.015)
    raise AssertionError("Förväntad ändring uteblev.")


class Ljudprov:
    def __init__(self):
        self.parallella = self.maxparallella = 0
        self.delar = []
        self.spelade = []
        self.aktuell = None
        self.lage = "stopped"
        self.bekraftad = False
        self.fa_sluta = threading.Event()
        self.natfel = False

    async def syntes(self, text, fil):
        self.delar.append(text)
        self.parallella += 1
        self.maxparallella = max(self.maxparallella, self.parallella)
        try:
            await asyncio.sleep(.035 if len(text)%2 else .075)
            if self.natfel:
                from edge_tts.exceptions import ConnectionClosedBeforeAudio
                raise ConnectionClosedBeforeAudio("Påhittat nätfel")
            fil.write_bytes(text.encode("utf-8") + b"\0")
        finally:
            self.parallella -= 1

    def mci(self, rad):
        kommando, _, _ = rad.partition(" ")
        if kommando == "open":
            assert self.aktuell is None, "Två filer öppnades samtidigt."
            self.aktuell = Path(rad.split('"')[1])
        elif kommando == "play":
            self.spelade.append((self.aktuell, self.aktuell.read_bytes()))
            self.lage = "playing"
            self.bekraftad = False
        elif kommando == "pause":
            self.lage = "paused"
        elif kommando == "resume":
            self.lage = "playing"
        elif kommando == "status":
            if self.lage == "playing" and self.fa_sluta.is_set() and self.bekraftad:
                self.lage = "stopped"
            self.bekraftad |= self.lage == "playing"
            return self.lage
        elif kommando == "close":
            self.aktuell = None
            self.lage = "stopped"
        return ""
