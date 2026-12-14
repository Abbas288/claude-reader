import asyncio
import gc
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch

from prova_bakgrund import Ljudprov, gui, hook, vanta


class Klippbyte(unittest.TestCase):
    def setUp(self):
        gc.collect()
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        rot = Path(temp.name)
        self.ljud = Ljudprov()
        self.ljud.fa_sluta.set()
        self.vantar = threading.Event()
        self.slappt = threading.Event()
        self.avbruten = threading.Event()
        async def syntes(text, fil):
            if text == "två":
                self.vantar.set()
                try:
                    while not self.slappt.is_set():
                        await asyncio.sleep(.01)
                except asyncio.CancelledError:
                    self.avbruten.set()
                    raise
            fil.write_bytes(text.encode())
        self.enterContext(patch.multiple(hook, TMP=rot, LOGG=rot/"logg",
            syntetisera=syntes, mci=self.ljud.mci, dela_upp=str.split))
        self.enterContext(patch.dict(gui, LJUDCACHE=rot/"cache"))
        self.sp = gui["Spelare"]()
        self.addCleanup(self.sp.avsluta)
        self.sp.starta("ett två tre", "A", 1)
        vanta(lambda: self.vantar.is_set() and len(self.ljud.spelade)==1, sek=10)
        vanta(lambda: self.ljud.aktuell is None)

    def test_paus_mellan_klipp(self):
        self.sp.vaxla_paus()
        self.slappt.set()
        vanta(lambda: self.ljud.aktuell is not None)
        self.assertEqual(self.sp.lage,"paus")
        self.assertEqual(len(self.ljud.spelade),1)
        self.sp.vaxla_paus()
        vanta(lambda:self.sp.lage=="tyst")
        self.assertEqual([b.decode() for _,b in self.ljud.spelade],["ett","två","tre"])

    def test_byta_till_ny_kalla_under_vantan(self):
        self.sp.starta("ny", "B", 2)
        vanta(lambda:self.sp.lage=="tyst")
        self.assertTrue(self.avbruten.wait(2))
        self.assertEqual([b.decode() for _,b in self.ljud.spelade],["ett","ny"])

    def test_stopp_under_vantan(self):
        self.sp.stoppa()
        self.assertTrue(self.avbruten.wait(2))
        self.assertEqual(self.sp.status(),("tyst",None))
        self.assertEqual(len(self.ljud.spelade),1)

if __name__=="__main__":
    unittest.main()
