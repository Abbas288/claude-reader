import json
import os
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from provstod import gui, stage
h = gui["las_upp"]
t = gui["terminal"]
riktig_starta = gui["Spelare"].starta


class Flikbild:
    def __init__(self):
        self.flikar = {"100:1000": "Annat", "200:1000": "demo"}

    def bild(self):
        return self.flikar.copy()

    def stang(self):
        pass


class Kontrollprov(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(dir=stage)
        self.addCleanup(temp.cleanup)
        m = self.mapp = Path(temp.name)
        self.flikar = Flikbild()
        self.annan = t.kallnyckel("100:1000")
        self.demo = t.kallnyckel("200:1000")
        self.lage = m/"lage.json"
        self.skriv_lage(self.annan)
        for flik in self.flikar.bild():
            t.arbetsfil(m, flik).write_text(f"Påhittat svar från {self.flikar.flikar[flik]}.", encoding="utf-8")
        globaler = patch.dict(gui, LAGE=self.lage, LJUDCACHE=m/"cache")
        globaler.start()
        self.addCleanup(globaler.stop)
        for objekt, varden in ((h, {"TEXTMAPP": m, "KOMMANDO": m/"cmd", "LOGG": m/"logg", "TMP": m/"ljud"}),
                               (t, {"SESSIONER": m/"sessioner"})):
            test = patch.multiple(objekt, **varden)
            test.start()
            self.addCleanup(test.stop)
        # Även en mutation som kringgår förhämtningsvalet ska stanna i testmiljön.
        ljud = patch.multiple(gui["Spelare"], forbered=Mock(), starta=Mock())
        ljud.start()
        self.addCleanup(ljud.stop)
    def skriv_lage(self, vald, **lage):
        self.lage.write_text(json.dumps({"vald": vald, "pos": [170, 140], **lage}), "utf-8")

    def starta_kontroll(self, bevakare):
        self.k = gui["Kontroll"](bevakare)
        self.addCleanup(self.k.avsluta)
        self.fel = []
        self.k.rot.report_callback_exception = lambda typ, fel, tb: self.fel.append(fel)


class Kallval(Kontrollprov):
    def setUp(self):
        super().setUp()
        self.starta_kontroll(self.flikar)
        self.k.oppna_meny(170, 170)
        self.k.rot.update()

    def rader(self):
        ram = self.k.meny.winfo_children()[0]
        tabell = ram.winfo_children()[0]
        yta = next(w for w in tabell.winfo_children() if isinstance(w, tk.Canvas))
        return {w.cget("text"): w for w in yta.winfo_children()[0].winfo_children()}

    def knapp(self, text):
        return self.rader()[text]

    def tryck(self, knapp):
        knapp.event_generate("<Enter>", x=8, y=8)
        knapp.event_generate("<ButtonPress-1>", x=8, y=8)
        self.k.rot.update()

    def slapp(self, knapp):
        knapp.event_generate("<ButtonRelease-1>", x=8, y=8)
        self.k.rot.update()

    def kontrollera_byte(self):
        self.assertEqual(self.k.vald, self.demo)
        self.assertEqual(json.loads(self.lage.read_text(encoding="utf-8"))["vald"], self.demo)
        self.assertFalse(self.fel)

    def test_vanligt_klick(self):
        knapp = self.knapp("demo")
        self.tryck(knapp)
        self.slapp(knapp)
        self.kontrollera_byte()
        knapp.event_generate("<Leave>")
        self.assertEqual(knapp.cget("bg"), "#292929")
        self.assertEqual(self.knapp("Annat").cget("bg"), "#0d0d0d")
        with patch.object(self.k, "starta_upplasning") as starta:
            self.k.spela_pausa()
        starta.assert_called_once()
        begaran = starta.call_args.args[0]
        self.assertEqual(begaran.kalla, self.demo)
        self.assertEqual(begaran.text.strip(), "Påhittat svar från demo.")

    def test_klick_medan_annan_terminalflik_byter_namn(self):
        knapp = self.knapp("demo")
        self.tryck(knapp)
        self.flikar.flikar["100:1000"] = "ZZ ändrat"
        self.k._uppdatera_meny(self.k.hamta_kallor())
        self.k.rot.update()
        self.assertIs(self.knapp("demo"), knapp)
        self.slapp(knapp)
        self.kontrollera_byte()
        self.assertEqual(self.knapp("ZZ ändrat").cget("text"), "ZZ ändrat")

    def test_klick_med_kortvarigt_fokusbyte(self):
        knapp = self.knapp("demo")
        self.tryck(knapp)
        meny = self.k.meny
        with patch.object(meny, "focus_displayof", return_value=None):
            meny.event_generate("<FocusOut>")
            self.k.rot.update()
        self.assertIs(self.k.meny, meny)
        self.slapp(knapp)
        self.kontrollera_byte()

    def test_flik_som_stangs_under_klick_valjs_inte(self):
        knapp = self.knapp("demo")
        self.tryck(knapp)
        del self.flikar.flikar["200:1000"]
        self.slapp(knapp)
        self.assertEqual(self.k.vald, self.annan)
        self.assertFalse(knapp.winfo_exists())
        self.assertFalse(self.fel)

    def test_menyn_visar_nytt_namn_aven_nar_stopp_hann_lasa_flikarna(self):
        self.flikar.flikar["200:1000"] = "ZZ ändrat"
        h.KOMMANDO.write_bytes(b"stopp")
        self.k.rot.after_cancel(self.k._uppdateringstid)
        self.k.uppdatera()
        self.assertIn("ZZ ändrat", self.rader())
        self.assertNotIn("demo", self.rader())
        self.assertFalse(self.fel)

    def test_menuppdatering_som_vantar_pa_slapp_visas_aven_utan_nytt_flikevent(self):
        knapp = self.knapp("demo")
        self.tryck(knapp)
        self.flikar.flikar["100:1000"] = "ZZ ändrat"
        self.k.stoppa_upplasning()
        self.k._uppdatera_meny(False)
        # Att släppa utanför raden ska slutföra uppdateringen utan att välja källan.
        knapp.event_generate("<Leave>")
        self.slapp(knapp)
        self.assertEqual(self.k.vald, self.annan)
        self.assertIn("ZZ ändrat", self.rader())
        self.assertFalse(self.fel)


class Autoplay(Kontrollprov):
    def setUp(self):
        super().setUp()
        self.skriv_lage(self.demo, autoplay=True)
        lage = patch.object(gui["Spelare"], "forberedelselage", return_value="laddar")
        lage.start()
        self.addCleanup(lage.stop)

    def lasa_om(self):
        self.k.hamta_kallor()
        self.k.uppdatera_automatik()

    def skriv_svar(self, text, tid):
        kalla = self.k.kallorna[self.demo]
        kalla.fil.write_text(text, encoding="utf-8")
        os.utime(kalla.fil, (tid, tid))

    def nytt_svar(self, text):
        self.skriv_svar(text, self.k.kallorna[self.demo].andringstid + 10)
        self.lasa_om()

    def starta_med_sen_flikbild(self):
        with patch.object(t.threading, "Thread"):
            bevakare = t.Terminalbevakare(self.mapp/"flikminne.json")
        self.starta_kontroll(bevakare)
        return bevakare

    def visa_flikbild(self, bevakare, bild):
        with bevakare._las:
            bevakare._bild = bild
        self.lasa_om()

    def test_forsta_flikbilden_laser_inte_gammalt_svar(self):
        bevakare = self.starta_med_sen_flikbild()
        self.assertIsNone(self.k.vald)
        self.visa_flikbild(bevakare, self.flikar.bild())
        self.assertEqual(self.k.vald, self.demo)
        self.assertIsNone(self.k._auto_ko)
        self.assertEqual(self.k.spelare.forbered.call_args.args[0], {})
        self.nytt_svar("Nytt svar efter start.")
        self.k.spelare.forberedelselage.return_value = "klar"
        self.k.uppdatera_automatik()
        self.k.spelare.starta.assert_called_once_with("Nytt svar efter start.", self.demo, self.k.kallorna[self.demo].andringstid)

    def test_tom_flikbild_ar_ocksa_en_giltig_forsta_bild(self):
        bevakare = self.starta_med_sen_flikbild()
        self.visa_flikbild(bevakare, {})
        self.visa_flikbild(bevakare, {"200:1000": "demo"})
        self.assertIsNotNone(self.k._auto_ko)

    def test_stopp_avbryter_autoplay_hamtning(self):
        self.starta_kontroll(self.flikar)
        self.nytt_svar("Nytt svar.")
        self.assertIsNotNone(self.k._auto_ko)
        self.assertIn(self.demo, self.k.spelare.forbered.call_args.args[0])
        self.k.spelare.forbered.reset_mock()
        self.k.stoppa_upplasning()
        self.k.spelare.forbered.assert_called_once_with({}, set())
        self.assertIsNone(self.k._auto_ko)

    def test_stopp_bibehaller_uttryckligen_vald_forhamtning(self):
        self.skriv_lage(self.demo, autoplay=True, forbered_fonster=[self.demo])
        self.starta_kontroll(self.flikar)
        self.nytt_svar("Nytt svar.")
        with patch.object(self.k, "las_ljudbegaran", return_value=None) as las_ljudbegaran:
            self.k.stoppa_upplasning()
            self.k.uppdatera_automatik()
        las_ljudbegaran.assert_not_called()
        self.assertIn(self.demo, self.k.spelare.forbered.call_args.args[0])
        self.assertIsNone(self.k._auto_ko)

    def test_slutligt_syntesfel_stanger_autoplay_kon(self):
        self.starta_kontroll(self.flikar)
        self.nytt_svar("Nytt svar.")
        self.assertIsNotNone(self.k._auto_ko)
        self.k.spelare.forberedelselage.return_value = "fel"
        self.k.uppdatera_automatik()
        self.assertIsNone(self.k._auto_ko)
        self.k.spelare.starta.assert_not_called()
        self.assertIn("försöka igen", self.k.tipstext("spela"))
        self.k.spelare.forberedelselage.return_value = "laddar"
        self.nytt_svar("Svaret efter felet.")
        self.k.spelare.forberedelselage.return_value = "klar"
        self.k.uppdatera_automatik()
        self.k.spelare.starta.assert_called_once_with("Svaret efter felet.", self.demo, self.k.kallorna[self.demo].andringstid)

    def test_visar_syntesfel_pa_spelaikonen(self):
        self.starta_kontroll(self.flikar)
        self.nytt_svar("Nytt svar.")
        self.k.spelare.forberedelselage.return_value = "fel"
        self.k.uppdatera_automatik()
        with patch.object(self.k.yta, "visa") as visa:
            self.k.rita_om()
        self.assertEqual(visa.call_args.args[0].lage, "fel")

    def test_autoplay_vantar_pa_ratt_version_om_texten_ersatts_under_lasning(self):
        self.starta_kontroll(self.flikar)
        tid = self.k.kallorna[self.demo].andringstid + 10
        self.skriv_svar("Första versionen.", tid)
        self.k.hamta_kallor()
        self.skriv_svar("Senaste versionen.", tid + 10)
        self.k.spelare.forberedelselage.return_value = "klar"
        self.k.uppdatera_automatik()
        self.k.spelare.starta.assert_not_called()
        self.lasa_om()
        self.k.spelare.starta.assert_called_once_with("Senaste versionen.", self.demo, self.k.kallorna[self.demo].andringstid)


class Paus(Kontrollprov):
    def test_byta_till_annan_claudeflik_och_fortsatta(self):
        sp = self.k.spelare
        sp._bestallning = self.k.las_ljudbegaran(self.annan, self.k.kallorna[self.annan])
        sp._position = 14300
        self.k.byt_kalla(self.demo)
        self.k.byt_kalla(self.annan)
        self.assertIn("0:14", self.k.tipstext("spela"))
        with patch.object(sp, "_starta_motor"), patch.object(sp, "starta", riktig_starta.__get__(sp)):
            self.k.spela_pausa()
        self.assertEqual(sp.speltid()[0], 14300)

    def setUp(self):
        super().setUp()
        self.starta_kontroll(self.flikar)
        spelare = self.k.spelare
        spelare._lage, spelare._kalla, spelare._paus = "spelar", self.annan, True
        self.fil = self.k.kallorna[self.annan].fil

    def test_spela_fortsatter_samma_svar_trots_ny_text(self):
        self.fil.write_text("Nytt svar medan läsningen är pausad.", encoding="utf-8")
        with patch.object(self.k, "starta_upplasning") as starta:
            self.k.spela_pausa()
        starta.assert_not_called()
        self.assertEqual(self.k.spelare.status(), ("spelar", self.annan))

    def test_spela_fortsatter_aven_utan_kvarvarande_textfil(self):
        self.fil.unlink()
        self.k.hamta_kallor()
        with patch.object(self.k.yta, "visa") as visa:
            self.k.rita_om()
        self.assertEqual(visa.call_args.args[0].lage, "paus")
        self.assertTrue(visa.call_args.args[0].kan_spela)
        with patch.object(self.k, "starta_upplasning") as starta:
            self.k.spela_pausa()
        starta.assert_not_called()
        self.assertEqual(self.k.spelare.status(), ("spelar", self.annan))

    def test_las_fran_borjan_ar_ett_uttryckligt_val(self):
        with patch.object(self.k, "starta_upplasning") as starta:
            self.k.spela_pausa(fran_borjan=True)
        starta.assert_called_once()
        self.assertEqual(starta.call_args.args[0].kalla, self.annan)


if __name__ == "__main__":
    unittest.main()
