import asyncio
import unittest
from unittest.mock import patch
from pathlib import Path
from provstod import gui

class Navigering(unittest.IsolatedAsyncioTestCase):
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
