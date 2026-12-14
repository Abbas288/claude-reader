import asyncio
import gc
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from prova_bakgrund import Ljudprov, gui, hook, ljudbegaran, vanta


class StegvisUppspelning(unittest.TestCase):
    def test_fardigt_ljud_ateranvands_vid_flikbyte(self):
        gc.collect()
        ljud = Ljudprov()
        delar, hopp = [], []
        async def syntes(text, fil):
            delar.append(text)
            fil.write_bytes(bytes(60000))
        def mci(rad):
            if rad.endswith(" length"): return "10000"
            if rad.endswith(" position"): return "3700"
            if rad.startswith("seek "): hopp.append(rad)
            return ljud.mci(rad)
        with tempfile.TemporaryDirectory() as rot, patch.dict(gui, LJUDCACHE=Path(rot)/"cache"), patch.multiple(
                hook, TMP=Path(rot), LOGG=Path(rot)/"prov.log", syntetisera=syntes, mci=mci):
            sp = gui["Spelare"]()
            try:
                for kalla in ("A", "B"):
                    sp.starta(kalla, kalla, 1)
                    vanta(lambda: sp.speltid() == (3700, 10000) and sp.lage == "spelar")
                    sp.lamna_kalla()
                sp.starta("A", "A", 1)
                vanta(lambda: sp.lage == "spelar")
                self.assertEqual(delar, ["A", "B"])
                self.assertTrue(hopp[-1].endswith(" to 3700"))
            finally:
                sp.avsluta()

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
