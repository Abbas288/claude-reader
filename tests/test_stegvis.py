import asyncio
import gc
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from prova_bakgrund import Ljudprov, gui, hook, ljudbegaran, vanta


class StegvisUppspelning(unittest.TestCase):
    def test_spela_under_forhamtning_och_pausa(self):
        gc.collect()  # Frigör tidigare Tk-fixturer på huvudtråden.
        ljud = Ljudprov()
        sista = threading.Event()
        forsta = threading.Event()
        text = "Första delen. Andra delen. Tredje delen."
        delar = text.split(". ")
        async def syntes(bit, fil):
            if bit == delar[0]:
                forsta.set()
            if bit == delar[1]:
                while not sista.is_set():
                    await asyncio.sleep(.01)
            fil.write_bytes(bit.encode())

        with tempfile.TemporaryDirectory() as rot, patch.multiple(hook, TMP=Path(rot), LOGG=Path(rot)/"prov.log"), patch.dict(gui, LJUDCACHE=Path(rot)/"cache"), patch.multiple(hook, dela_upp=lambda _: delar, syntetisera=syntes, mci=ljud.mci):
            sp = gui["Spelare"]()
            jobb = ljudbegaran("test", 1, text)
            try:
                sp.forbered({"test": jobb}, {"test"})
                self.assertTrue(forsta.wait(10), (Path(rot)/"prov.log").read_bytes() if (Path(rot)/"prov.log").exists() else sp.status())
                sp.starta(text, "test", 1)
                vanta(lambda: len(ljud.spelade) == 1, sek=2)
                sp.vaxla_paus()
                vanta(lambda: ljud.lage == "paused")
                sista.set()
                vanta(lambda: sp.forberedelselage(jobb) == "klar")
                self.assertEqual(len(ljud.spelade), 1)
                sp.vaxla_paus()
                vanta(lambda: ljud.lage == "playing")
                ljud.fa_sluta.set()
                vanta(lambda: sp.lage == "tyst")
                self.assertEqual([data.decode() for _, data in ljud.spelade], delar)
            finally:
                sista.set()
                sp.avsluta()

if __name__ == "__main__":
    unittest.main()
