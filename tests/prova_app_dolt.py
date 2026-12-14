"""Tysta GUI-prov i isolerad arbetsmapp utan fokus eller hotkeys på skrivbordet."""
import gc
import sys
import threading
import tkinter as tk
import unittest
from pathlib import Path
from unittest.mock import patch
from provstod import gui

class OsynligYta:
    def __init__(self, hwnd):
        pass
    def passa(self, matt, skala):
        self.b = round(matt.bredd * skala)
        self.h = round(28 * skala)
    def textbredd(self, text):
        return 7*len(text)
    def visa(self, visning):
        pass
    def stang(self):
        pass

def stang_av_hotkey(k):
    k._tangenttrad = None
    k._tangentfokus = threading.Event()

def osynlig(init):
    def skapa(fonster, *args, **kwargs):
        init(fonster, *args, **kwargs)
        fonster.attributes("-alpha",0)
    return skapa

with patch.object(tk.Tk,"__init__",osynlig(tk.Tk.__init__)), patch.object(tk.Toplevel,"__init__",osynlig(tk.Toplevel.__init__)), patch.object(tk.Misc,"focus_force"), patch.object(gui["Kontroll"],"starta_kortkommando",stang_av_hotkey), patch.dict(gui,Kontrollyta=OsynligYta,WEBBKO=Path("inga-webbprov")):
    tests = ["test_app", "test_klippbyte", "test_ljudcache", "test_navigering",
             "test_rostval", "test_starttid", "test_stegvis", "test_terminal",
             "test_webbmarkering", "test_kallval", "test_spelmeny", "test_menyplacering",
             "test_tangenter.Tangenter.test_tangentkommandon"]
    suite=unittest.defaultTestLoader.loadTestsFromNames(tests)
    result=unittest.TextTestRunner(verbosity=1).run(suite)
    gc.collect()
    sys.exit(not result.wasSuccessful())
