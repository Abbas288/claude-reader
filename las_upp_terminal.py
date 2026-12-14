"""Kopplingen mellan levande Terminal-flikar, hooken och widgeten."""

import ctypes
import hashlib
import json
import os
import re
import subprocess
import threading
from pathlib import Path
from ctypes import wintypes as w

BRYGGA = Path(__file__).with_name("las_upp_terminal.exe")
FLIKMINNE = Path(__file__).with_name("las_upp_flikminne.json")
SESSIONER = Path(__file__).with_name("las_upp_fliksessioner")
_FLIKID = re.compile(r"[1-9]\d{0,9}:[1-9]\d{0,19}")


class _Processrad(ctypes.Structure):
    _fields_ = [
        ("storlek", w.DWORD), ("anvandning", w.DWORD), ("pid", w.DWORD), ("heap", ctypes.c_size_t),
        ("modul", w.DWORD), ("tradar", w.DWORD), ("foralder", w.DWORD), ("prioritet", w.LONG),
        ("flaggor", w.DWORD), ("namn", w.WCHAR * 260),
    ]


def kallnyckel(flik):
    return "@t" + hashlib.sha256(flik.encode("ascii")).hexdigest()[:24]


def arbetsfil(mapp, flik):
    return mapp / ("c" + kallnyckel(flik)[2:14] + ".txt")


def sessionsfil(flik):
    return arbetsfil(SESSIONER, flik).with_suffix(".session")


def _flik_fran_minne():
    try:
        minne = json.loads(FLIKMINNE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(minne, dict):
        return None
    klienter = {
        post["Klient"]: (flik, post["Skapad"]) for flik, post in minne.items()
        if _FLIKID.fullmatch(flik) and isinstance(post, dict)
        and type(post.get("Klient")) is int and type(post.get("Skapad")) is int
    }
    if not klienter:
        return None

    k = ctypes.windll.kernel32
    k.CreateToolhelp32Snapshot.argtypes = (w.DWORD, w.DWORD)
    k.CreateToolhelp32Snapshot.restype = w.HANDLE
    k.Process32FirstW.argtypes = k.Process32NextW.argtypes = (w.HANDLE, ctypes.POINTER(_Processrad))
    k.OpenProcess.argtypes = (w.DWORD, w.BOOL, w.DWORD)
    k.OpenProcess.restype = w.HANDLE
    k.GetProcessTimes.argtypes = (w.HANDLE, *((ctypes.POINTER(ctypes.c_int64),) * 4))
    k.CloseHandle.argtypes = (w.HANDLE,)
    bild = k.CreateToolhelp32Snapshot(2, 0)
    if not bild or bild == ctypes.c_void_p(-1).value:
        return None
    tabell = {}
    try:
        rad = _Processrad(storlek=ctypes.sizeof(_Processrad))
        giltig = k.Process32FirstW(bild, ctypes.byref(rad))
        while giltig:
            tabell[rad.pid] = rad.foralder, rad.namn.casefold()
            giltig = k.Process32NextW(bild, ctypes.byref(rad))
    finally:
        k.CloseHandle(bild)

    pid = os.getpid()
    for _ in range(32):
        if pid not in tabell:
            break
        foralder, namn = tabell[pid]
        if namn in ("claude.exe", "node.exe"):
            # Ett annat Claude-anrop kan ligga inuti samma flik. Gissa inte här.
            if pid not in klienter:
                return None
            flik, start = klienter[pid]
            process = k.OpenProcess(0x1000, False, pid)
            if not process:
                return None
            try:
                tider = [ctypes.c_int64() for _ in range(4)]
                if k.GetProcessTimes(process, *(ctypes.byref(tid) for tid in tider)) and tider[0].value == start:
                    return flik
            finally:
                k.CloseHandle(process)
            return None
        pid = foralder
    return None


def befintlig_flik():
    if os.name != "nt" or not BRYGGA.is_file():
        return None
    flik = _flik_fran_minne()
    if flik or not os.environ.get("WT_SESSION"):
        return flik
    try:
        svar = subprocess.run(
            [str(BRYGGA), "--identifiera", str(os.getpid()), str(FLIKMINNE)], stdin=subprocess.DEVNULL,
            capture_output=True, encoding="utf-8-sig", timeout=.8, creationflags=subprocess.CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    flik = svar.stdout.strip()
    return flik if svar.returncode == 0 and _FLIKID.fullmatch(flik) else None


def tolka_flikar(rad):
    data = json.loads(rad)
    if not isinstance(data, dict):
        raise ValueError("Felaktig bild av flikarna")
    return {
        flik: "".join(t for t in namn if t.isprintable()).strip()[:160]
        for flik, namn in data.items() if _FLIKID.fullmatch(flik) and isinstance(namn, str)
    }


class Terminalbevakare:
    """Läser bara flikmetadata från en lokal process, utanför Tk-tråden."""

    def __init__(self, minne):
        self._minne = minne
        self._bild = None
        self._process = None
        self._stopp = threading.Event()
        self._las = threading.Lock()
        self._trad = threading.Thread(target=self._bevaka, name="Terminal-flikar", daemon=True)
        self._trad.start()

    def bild(self):
        with self._las:
            return None if self._bild is None else self._bild.copy()

    def _bevaka(self):
        while not self._stopp.is_set():
            try:
                with self._las:
                    if self._stopp.is_set():
                        return
                    p = subprocess.Popen(
                        [str(BRYGGA), "--bevaka", str(os.getpid()), str(self._minne)],
                        stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                        encoding="utf-8-sig", errors="replace", creationflags=subprocess.CREATE_NO_WINDOW,
                    )
                    self._process = p
                with p.stdout as strom:
                    for rad in strom:
                        try:
                            bild = tolka_flikar(rad)
                        except ValueError:
                            continue
                        with self._las:
                            self._bild = bild
                p.wait()
            except OSError:
                pass
            finally:
                with self._las:
                    self._process = None
                    self._bild = None
            self._stopp.wait(2)

    def stang(self):
        self._stopp.set()
        with self._las:
            if self._process is not None and self._process.poll() is None:
                try:
                    self._process.terminate()
                except OSError:
                    pass
        self._trad.join(timeout=.5)
