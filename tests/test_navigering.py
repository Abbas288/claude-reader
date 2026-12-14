import asyncio
import unittest
from unittest.mock import patch
from pathlib import Path
from provstod import gui

class Navigering(unittest.IsolatedAsyncioTestCase):
    async def test_nytt_svar_och_omstart_hoppar_inte(self):
        sp = gui["Spelare"]()
        with patch.object(sp, "_starta_motor"):
            for text, tid, omstart in [("Nytt svar", 1, False), ("Prov", 2, False), ("Prov", 1, True)]:
                sp.starta("Prov", "A", 1)
                sp.sok_till(12000)
                sp.lamna_kalla()
                if omstart:
                    sp.glom_position("A")
                sp.starta(text, "A", tid)
                self.assertEqual(sp.speltid(), (0, None))

    async def test_gammal_spelning_tar_inte_nya_svarets_hopp(self):
        sp = gui["Spelare"]()
        vantar = asyncio.Event()
        async def lista(*args):
            vantar.set()
            await asyncio.sleep(5)
            yield Path("prov.mp3")
        sp._spellista = lista
        klart = asyncio.get_running_loop().create_future()
        jobb = asyncio.create_task(sp._kor(0, None, klart, {}, None))
        await vantar.wait()
        with patch.object(sp, "_starta_motor"):
            sp.starta("Nytt svar", "B", 2)
            sp.hoppa(10)
        await asyncio.wait_for(jobb, 1)
        self.assertEqual(sp._hopp, 10000)

    async def test_pausad_tidslinje_over_klippgranser(self):
        import tempfile
        sp = gui["Spelare"]()
        sp._lage, sp._paus, sp._kalla = "spelar", True, "A"
        logg = []
        def mci(rad):
            logg.append(rad)
            if rad.endswith(" length"): return "8000"
            if rad.endswith(" mode"): return "playing"
            if rad.endswith(" position"): return "0"
            return ""
        with tempfile.TemporaryDirectory() as mapp, patch.object(gui["las_upp"], "mci", mci):
            fil = Path(mapp) / "klipp.mp3"
            fil.write_bytes(bytes(48000))
            allt = Path(mapp) / "allt.mp3"
            allt.write_bytes(bytes(144000))
            klart = asyncio.get_running_loop().create_future()
            async def lista(*args):
                for _ in range(3):
                    yield fil
            sp._spellista = lista
            jobb = asyncio.create_task(sp._kor(0, gui["Ljudbegaran"]("A", 1, "Prov"), klart, {}, None))
            try:
                await asyncio.sleep(.08)
                self.assertEqual(sp.speltid(), (0, None))
                klart.set_result(allt)
                await asyncio.sleep(.08)
                self.assertEqual(sp.speltid(), (0, 24000))
                sp.sok_till(18500)
                await asyncio.sleep(.12)
                self.assertIn("seek las0_2 to 2500", logg)
                self.assertEqual(sp.speltid(), (18500, 24000))
                sp.sok_till(3000)
                await asyncio.sleep(.12)
                self.assertIn("seek las0_0 to 3000", logg)
                self.assertFalse(any(c.startswith("open ") and c.endswith("las0_1") for c in logg))
                self.assertFalse(any(c.startswith("play ") for c in logg))
                self.assertEqual(sp.lage, "paus")
            finally:
                sp.stoppa()
                await jobb
            self.assertEqual(sp.speltid(), (0, None))

    async def test_fram_over_grans_och_bakat_fran_nasta_klipp(self):
        sp=gui["Spelare"]()
        sp._lage="spelar"
        def mci(rad):
            if rad.endswith(" position"): return "3500"
            if rad.endswith(" length"): return "8000"
            return ""
        with patch.object(gui["las_upp"],"mci",mci):
            sp.hoppa(10)
            self.assertEqual(await sp._spela(0,Path("1.mp3"),0,None),(1,5500))
            sp.hoppa(-10)
            self.assertEqual(await sp._spela(0,Path("2.mp3"),1,None,5500),(-1,-4500))

    async def test_pausat_hopp_och_fart(self):
        sp=gui["Spelare"]()
        sp._lage="spelar"
        sp.vaxla_paus()
        sp.hoppa(10)
        sp.satt_fart(1.5)
        logg=[]
        def mci(rad):
            logg.append(rad)
            if rad.endswith(" length"): return "20000"
            if rad.endswith(" position"): return "0"
            if rad.endswith(" mode"): return "playing"
            return ""
        with patch.object(gui["las_upp"],"mci",mci):
            jobb=asyncio.create_task(sp._spela(0,Path("1.mp3"),0,None))
            await asyncio.sleep(.08)
            self.assertIn("seek las0_0 to 10000",logg)
            self.assertFalse(any(c.startswith("play ") for c in logg))
            sp.vaxla_paus()
            await asyncio.sleep(.08)
            sp.stoppa()
            await jobb
            self.assertIn("set las0_0 speed 1500",logg)
            self.assertIn("play las0_0",logg)
