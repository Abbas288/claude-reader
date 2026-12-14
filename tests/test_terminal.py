import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from provstod import gui
hook = gui["las_upp"]


class Terminalprov(unittest.TestCase):
    def setUp(self):
        test = tempfile.TemporaryDirectory(dir=Path(__file__).parent)
        self.addCleanup(test.cleanup)
        patcher = patch.object(hook, "TEXTMAPP", Path(test.name))
        patcher.start()
        self.addCleanup(patcher.stop)
        patcher = patch.object(hook.terminal,"SESSIONER",Path(test.name)/"sessioner")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_endast_oppna_flikar_inklusive_de_som_vantar_pa_forsta_svaret(self):
        (hook.TEXTMAPP/"stangd.txt").write_text("Gammalt svar.", encoding="utf-8")
        k = gui["kallor"]({"192:300": "Claude A", "370:500": "Claude B"})
        self.assertEqual({f.namn for f in k.values()}, {"Claude A", "Claude B"})
        self.assertTrue(all(f.andringstid == 0 for f in k.values()))
        self.assertFalse(gui["kallor"]({}))

    def test_omdopning_behaller_fil_och_kallnyckel(self):
        [nyckel] = gui["kallor"]({"192:300": "En flik"})
        fil = gui["kallor"]({"192:300": "En flik"})[nyckel].fil
        self.assertRegex(fil.name, r"^c[a-f0-9]{12}\.txt$")
        fil.write_text("Test.", encoding="utf-8")
        nya = gui["kallor"]({"192:300": "ABC"})
        self.assertEqual(list(nya), [nyckel])
        self.assertEqual(nya[nyckel].namn, "ABC")
        self.assertEqual(nya[nyckel].fil, fil)

    def test_lika_fliknamn_ger_tva_filer_och_tva_kallor(self):
        k = gui["kallor"]({"192:300": "ABC", "370:500": "ABC"})
        self.assertEqual(len(k), 2)
        self.assertEqual(len({f.fil for f in k.values()}), 2)

    def test_hook_ansluter_befintligt_svar_till_ratt_flik(self):
        slot = "192:300"
        gamla = hook.kallfil({"session_id":"syntetisk", "cwd":str(hook.TEXTMAPP)})
        gamla.write_text("Gammalt svar.", encoding="utf-8")
        payload = {"session_id":"syntetisk", "cwd":str(hook.TEXTMAPP)}
        new = hook.spara_svar(payload, "Test.", slot)
        self.assertTrue(gamla.exists())
        self.assertEqual(new.read_text(encoding="utf-8"), "Test.\n")
        [visad] = gui["kallor"]({slot: "ABC"}).values()
        self.assertEqual(visad.fil, new)
        self.assertEqual(visad.namn, "ABC")

    def test_senaste_reservsvar_visas_pa_redan_kopplad_flik(self):
        slot = "192:300"
        payload = {"session_id": "syntetisk", "cwd": str(hook.TEXTMAPP)}
        ordinarie = hook.spara_svar(payload, "Gammalt svar.", slot)
        nyare = hook.spara_svar(payload, "Nytt svar.", None)
        os.utime(ordinarie, (1000, 1000))
        os.utime(nyare, (1010, 1010))
        nyckel = hook.terminal.kallnyckel(slot)
        bild = gui["kallor"]({slot: "ABC"})
        self.assertEqual(list(bild), [nyckel])
        kalla = bild[nyckel]
        self.assertEqual(kalla.namn, "ABC")
        self.assertEqual(kalla.fil.read_text(encoding="utf-8"), "Nytt svar.\n")
        self.assertEqual(kalla.andringstid, 1010)
        os.utime(ordinarie, (1020, 1020))
        self.assertEqual(gui["kallor"]({slot: "ABC"})[nyckel].fil, ordinarie)

    def test_reservsvar_delar_inte_innehall_mellan_flikar(self):
        payload = {"session_id": "syntetisk", "cwd": str(hook.TEXTMAPP)}
        a = hook.spara_svar(payload, "Eget svar A.", "192:300")
        b = hook.spara_svar(payload, "Eget svar B.", "370:500")
        nyare = hook.spara_svar(payload, "Kan inte knytas till en flik.", None)
        annan = hook.spara_svar({**payload, "session_id": "annan"}, "Annan session.", None)
        for fil, tid in ((a, 1000), (b, 1010), (nyare, 1020), (annan, 1030)):
            os.utime(fil, (tid, tid))
        [kalla] = gui["kallor"]({"192:300": "ABC"}).values()
        self.assertEqual(kalla.fil, nyare)
        kallor = gui["kallor"]({"192:300": "ABC", "370:500": "DEF"})
        self.assertEqual({k.fil for k in kallor.values()}, {a, b})

    def test_varje_session_far_sitt_eget_reservsvar(self):
        flikar = {"192:300": "ABC", "370:500": "DEF"}
        for flik in flikar:
            payload = {"session_id": flik, "cwd": str(hook.TEXTMAPP)}
            ordinarie = hook.spara_svar(payload, "Gammalt svar.", flik)
            nyare = hook.spara_svar(payload, f"Nytt svar till {flikar[flik]}.", None)
            os.utime(ordinarie, (1000, 1000))
            os.utime(nyare, (1010, 1010))
        kallor = gui["kallor"](flikar)
        for flik, namn in flikar.items():
            with self.subTest(namn=namn):
                kalla = kallor[hook.terminal.kallnyckel(flik)]
                self.assertEqual(kalla.fil.read_text(encoding="utf-8"), f"Nytt svar till {namn}.\n")

    def test_omdopning_tappar_inte_ko_for_autoplay(self):
        from types import SimpleNamespace
        from unittest.mock import Mock

        fil = hook.TEXTMAPP/"test.txt"
        tidigare = gui["Kalla"]("Före", fil, 5)
        aktuell = gui["Kalla"]("ABC", fil, 5)
        k = SimpleNamespace(vald="@test", kallorna={"@test":aktuell}, _senast_sedd=("@test",tidigare),
                            _auto_ko=tidigare, _spelad_version=None, _ljudbegaranden={}, autoplay=True,
                            forbered_fonster=set(), spelare=Mock(), las_ljudbegaran=Mock(return_value=None))
        k._claudespelare = k.spelare
        k._webbkallor, k._webbspelare = {}, {}
        gui["Kontroll"].uppdatera_automatik(k)
        self.assertEqual(k._auto_ko, aktuell)


if __name__ == "__main__":
    unittest.main()
