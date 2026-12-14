import asyncio
import json
import os
import struct
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, Mock, patch
from provstod import gui, stage
h=gui["las_upp"]


class LokalRost(unittest.IsolatedAsyncioTestCase):
    async def test_privat_text_kommer_aldrig_till_edge(self):
        with patch.object(h.Pipersvar,"skriv",new=AsyncMock(side_effect=RuntimeError())),patch.object(h,"edge_tal",new_callable=AsyncMock) as edge:
            async with h.rostsession() as session:
                session.tillat_edge=False
                with self.assertRaises(RuntimeError):
                    await h.syntetisera("Privat prov.",Path("prov.mp3"))
            edge.assert_not_awaited()


class Markering(unittest.TestCase):
    def test_native_till_kallmeny_och_tillbaka(self):
        # Den öppna mutexen håller provet isolerat även när widgeten är stängd.
        import ctypes
        from ctypes import wintypes
        kernel=ctypes.WinDLL("kernel32",use_last_error=True)
        kernel.CreateMutexW.restype=wintypes.HANDLE
        mutex=kernel.CreateMutexW(None,False,"ClaudeLasUppGui")
        self.addCleanup(kernel.CloseHandle,wintypes.HANDLE(mutex))
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            msg={"text":"En påhittad markering.","titel":"En kort titel","sofie":False}
            body=json.dumps(msg).encode()
            host=stage/"webb"/"LasMarkering.exe"
            p=subprocess.run([str(host)],input=struct.pack("<I",len(body))+body,capture_output=True,env={**os.environ,"LOCALAPPDATA":d},check=True)
            self.assertTrue(json.loads(p.stdout[4:])["ok"])
            ko=root/"Claude-uppläsning"/"webbko"
            k=gui["Kontroll"].__new__(gui["Kontroll"])
            k._claudespelare=k.spelare=gui["Spelare"]()
            k._claudespelare._lage,k._claudespelare._kalla="spelar","claude"
            k._webbkallor={}; k._webbtexter={}; k._webbspelare={}
            k.vald="claude"; k.kallorna={"claude":gui["Kalla"]("Terminal",root/"prov",1)}
            k.hamta_kallor=lambda:k.kallorna.update(k._webbkallor)
            k.starta_upplasning=Mock()
            k.nollstall_autoplay=k.uppdatera_automatik=k.spara=k.rita_om=Mock()
            with patch.dict(gui,WEBBKO=ko):
                k.ta_emot_webb()
            self.assertFalse(list(ko.glob("*.json")))
            self.assertTrue(k.vald.startswith("webb-lokal:"))
            self.assertEqual(k.kallorna[k.vald].namn,msg["titel"])
            self.assertEqual(k.starta_upplasning.call_args.args[0].text,msg["text"])
            self.assertEqual(k._claudespelare.status(),("paus","claude"))
            k.byt_kalla("claude")
            self.assertIs(k.spelare,k._claudespelare)
            self.assertEqual(k.spelare.status(),("paus","claude"))
