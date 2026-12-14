import gc
import tempfile
import threading
import unittest
import asyncio
from pathlib import Path
from unittest.mock import patch, Mock

from prova_bakgrund import gui, hook, vanta


class AppTest(unittest.TestCase):
    def setUp(self):
        gc.collect()
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.cache = self.root / "cache"
        self.enterContext(patch.dict(gui, LJUDCACHE=self.cache))
        self.enterContext(patch.multiple(hook, TMP=self.root / "tmp", LOGG=self.root / "logg"))

    def test_webben_lamnar_claudes_ljud_i_fred(self):
        fil = gui["Ljudcache"](self.cache)._fil(("kurs", "prov"))
        fil.parent.mkdir(parents=True)
        fil.write_bytes(b"ljud")
        motor = gui["Spelare"](webb=True)
        self.addCleanup(motor.avsluta)
        motor.forbered({})
        self.assertIsNone(motor._trad)
        self.assertTrue(fil.exists())

    def test_forsta_klippet_kan_starta_autoplay(self):
        sp = gui["Spelare"]()
        self.addCleanup(sp.avsluta)
        andra = threading.Event()
        async def skapa(text, fil):
            if text == "två":
                andra.set()
                await asyncio.sleep(30)
            fil.write_bytes(b"ljud")
        jobb = gui["Ljudbegaran"]("kurs", 1, "ett två")
        with patch.multiple(hook, syntetisera=skapa, dela_upp=str.split):
            sp.forbered({"kurs":jobb})
            self.assertTrue(andra.wait(6))
            self.assertEqual(sp.forberedelselage(jobb), "spelbar")
            k = gui["Kontroll"].__new__(gui["Kontroll"])
            k.spelare = k._claudespelare = sp
            k._webbspelare, k._webbkallor = {}, {}
            k.vald, k.autoplay, k.forbered_fonster = "kurs", True, set()
            k._auto_ko = gui["Kalla"]("kurs", self.root/"prov", 1)
            k._senast_sedd = "kurs", k._auto_ko
            k.kallorna = {"kurs":k._auto_ko}
            k._ljudbegaranden = {"kurs":jobb}
            k.starta_upplasning = Mock()
            k.uppdatera_automatik()
            k.starta_upplasning.assert_called_once_with(jobb)

    def test_gammal_webbmarkering_stanger_och_frigor_ljudet(self):
        k = gui["Kontroll"].__new__(gui["Kontroll"])
        k._claudespelare = gui["Spelare"]()
        k.spelare = gui["Spelare"]()
        webb = k.spelare
        k.vald = "webb-lokal:1"
        k._webbspelare = {k.vald:webb}
        k._webbkallor = {k.vald:gui["Kalla"]("Sida",self.root/"b",2)}
        k.kallorna = {**k._webbkallor,"kurs":gui["Kalla"]("Kurs",self.root/"a",1)}
        k._webbtexter = {k.vald:"prov"}
        k.forbered_fonster, k.lyssnat, k._ljudbegaranden = set(), {}, {}
        k.spara = k.rita_om = k.uppdatera_automatik = Mock()
        k.ta_bort_webb(k.vald)
        self.assertTrue(webb._stangd)
        self.assertEqual(k.vald,"kurs")
        self.assertIs(k.spelare,k._claudespelare)
        self.assertFalse(k._webbtexter)
