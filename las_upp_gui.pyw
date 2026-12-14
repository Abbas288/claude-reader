"""Flytande kontroll för uppläsning av Claude Codes senaste svar."""

import asyncio
import ctypes
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import threading
import time
import tkinter as tk
from collections import Counter
from contextlib import asynccontextmanager
from ctypes import wintypes
from pathlib import Path
from queue import SimpleQueue
from tkinter import font as tkfont
from tkinter import messagebox
from typing import NamedTuple

MAPP = Path(__file__).resolve().parent
sys.path.insert(0, str(MAPP))
import las_upp  # noqa: E402
import las_upp_terminal as terminal
from las_upp_glas import MINI, NORMAL, Kontrollyta, Visning, menyikon_data, runda_popup

if getattr(sys, "frozen", False):
    # Samma användardata som den separata Claude-hooken, även efter uppdatering.
    MAPP = Path.home() / ".claude" / "hooks"
    las_upp.LOGG = MAPP / "las_upp.log"
    las_upp.KOMMANDO = MAPP / "las_upp.kommando"
    terminal.BRYGGA = MAPP / "las_upp_terminal.exe"
    terminal.FLIKMINNE = MAPP / "las_upp_flikminne.json"
    terminal.SESSIONER = MAPP / "las_upp_fliksessioner"

LAGE = MAPP / "las_upp_gui.json"
LJUDCACHE = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Claude-uppläsning" / "ljudcache-nst-v2"


class Ljudbegaran(NamedTuple):
    kalla: str
    andringstid: float | None
    text: str

    @property
    def ljudnyckel(self):
        return self.kalla, self.text


class Ljudcache:
    """En färdig inspelning per fönster med förhämtning."""

    def __init__(self, rot):
        self.rot = rot

    @staticmethod
    def _hash(text):
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    def _fil(self, nyckel):
        kalla, text = nyckel
        return self.rot / self._hash(kalla) / (self._hash("NST-först:" + las_upp.ROST + "\0" + text) + ".mp3")

    def hamta(self, nyckel, mal):
        try:
            fil = self._fil(nyckel)
            if fil.stat().st_size == 0:
                return False
            tmp = mal.with_suffix(".tmp")
            shutil.copyfile(fil, tmp)
            tmp.replace(mal)
            return True
        except FileNotFoundError:
            return False
        except OSError as fel:
            las_upp.logga(f"Kunde inte läsa sparat ljud: {fel!r}")
            return False

    def spara(self, nyckel, ljud):
        fil = self._fil(nyckel)
        tmp = fil.with_suffix(".tmp")
        try:
            fil.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ljud, tmp)
            tmp.replace(fil)
            self._ta_bort_ljud(fil.parent, behall=fil)
        except OSError as fel:
            las_upp.logga(f"Kunde inte spara färdigt ljud: {fel!r}")
        finally:
            try:
                tmp.unlink(missing_ok=True)
            except OSError:
                pass

    def rensa(self, sparfonster):
        behall = {self._hash(kalla) for kalla in sparfonster}
        try:
            for mapp in self.rot.glob("*"):
                if (mapp.name not in behall and re.fullmatch(r"[a-f0-9]{64}", mapp.name)
                        and not mapp.is_symlink() and not mapp.is_junction() and mapp.is_dir()):
                    self._ta_bort_ljud(mapp)
                    mapp.rmdir()
        except OSError as fel:
            las_upp.logga(f"Kunde inte rensa sparat ljud: {fel!r}")

    @staticmethod
    def _ta_bort_ljud(mapp, behall=None):
        for fil in mapp.iterdir():
            if fil != behall and re.fullmatch(r"[a-f0-9]{64}\.(?:mp3|tmp)", fil.name):
                fil.unlink(missing_ok=True)


class Syntesplatser:
    """Manuella uppspelningar går först när en anslutning blir ledig."""

    def __init__(self, aktiv_nyckel, antal=3):
        self._aktiv_nyckel = aktiv_nyckel
        self._lediga = antal
        self._ko = []

    @asynccontextmanager
    async def plats(self, nyckel):
        biljett = asyncio.get_running_loop().create_future()
        post = (nyckel, biljett)
        self._ko.append(post)
        self._fordela()
        try:
            await biljett
            yield
        finally:
            if post in self._ko:
                self._ko.remove(post)
            elif biljett.done() and not biljett.cancelled():
                self._lediga += 1
            self._fordela()

    def _fordela(self):
        while self._lediga and self._ko:
            aktiv = self._aktiv_nyckel()
            i = next((i for i, (nyckel, _) in enumerate(self._ko) if nyckel == aktiv), 0)
            _, biljett = self._ko.pop(i)
            if not biljett.cancelled():
                self._lediga -= 1
                biljett.set_result(None)

WEBBKO = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Claude-uppläsning" / "webbko"
HASTIGHETER = (0.75, 1.0, 1.25, 1.5, 1.75, 2.0)


def mp3_tid(fil):
    # Både Piper-konverteringen och Edge ger 48 kbit/s, alltså sex byte per ms.
    try:
        return fil.stat().st_size // 6
    except OSError:
        return 0


def tidskod(ms):
    minuter, sekunder = divmod(ms // 1000, 60)
    return f"{minuter}:{sekunder:02d}"


class Spelare:
    """Förbereder tal parallellt och spelar färdigt ljud från en bakgrundstråd."""

    def __init__(self, *, webb=False):
        self._diskcache = not webb
        self.aliasprefix = f"webblas{id(self)}x" if webb else "las"
        self._villkor = threading.RLock()
        self._hopp = 0
        self._position = 0
        self._mal = self._langd = None
        self._bokmarken = {}
        self.fart = 1.0
        self._gen = 0
        self._lage, self._kalla = "tyst", None
        self._paus = False
        self._bestallning = None
        self._bakgrund = {}
        self._sparfonster = None
        self._forberedelselagen = {}
        self._vackning = None
        self._trad = None
        self._stangd = False
        self._ogiltiga_ljud = set()
        self.lyssnat = SimpleQueue()

    def status(self):
        with self._villkor:
            return ("paus" if self._paus else self._lage), self._kalla

    @property
    def lage(self):
        return self.status()[0]

    @property
    def kalla(self):
        return self.status()[1]

    def starta(self, text, kalla, andringstid=None):
        with self._villkor:
            if self._stangd:
                return
            marke = self._bokmarken.pop(kalla, None)
            self._mal = self._langd = None
            self._position = 0
            if marke and marke[:2] == (andringstid, Ljudcache._hash(text)):
                self._mal = marke[2]
            self._hopp = 0
            self._gen += 1
            self._paus = False
            self._lage, self._kalla = "laddar", kalla
            self._bestallning = Ljudbegaran(kalla, andringstid, text)
            self._starta_motor()

    def forbered(self, begaranden, sparfonster=()):
        sparfonster = frozenset(sparfonster)
        with self._villkor:
            if self._stangd or (begaranden == self._bakgrund and sparfonster == self._sparfonster):
                return
            andrat_sparval = sparfonster != self._sparfonster
            self._sparfonster = sparfonster
            self._bakgrund = begaranden.copy()
            self._forberedelselagen = {
                jobb.ljudnyckel: self._forberedelselagen.get(jobb.ljudnyckel, "laddar") for jobb in begaranden.values()
            }
            if begaranden:
                self._starta_motor()
            elif self._trad is not None:
                self._vack_motor()
            elif andrat_sparval and self._diskcache:
                try:
                    har_sparat_ljud = LJUDCACHE.is_dir() and any(LJUDCACHE.iterdir())
                except OSError as fel:
                    las_upp.logga(f"Kunde inte kontrollera sparat ljud: {fel!r}")
                else:
                    if har_sparat_ljud:
                        self._starta_motor()

    def forberedelselage(self, begaran):
        with self._villkor:
            return self._forberedelselagen.get(begaran.ljudnyckel) if begaran is not None else None

    def _vald_ljudnyckel(self):
        with self._villkor:
            return self._bestallning.ljudnyckel if self._bestallning is not None else None

    def _starta_motor(self):
        if self._trad is None:
            self._trad = threading.Thread(target=self._arbeta, name="Uppläsning", daemon=True)
            self._trad.start()
        self._vack_motor()

    def _vack_motor(self):
        if self._vackning is not None:
            loop, signal = self._vackning
            loop.call_soon_threadsafe(signal.set)

    def speltid(self):
        with self._villkor:
            tid = self._position if self._mal is None else self._mal
            tid = max(0, tid + self._hopp)
            return (min(tid, self._langd) if self._langd else tid), self._langd

    def sok_till(self, ms):
        with self._villkor:
            if self._lage in ("spelar", "laddar"):
                self._mal = max(0, min(ms, self._langd - 1) if self._langd else ms)
                self._hopp = 0

    def lamna_kalla(self):
        with self._villkor:
            svar = self._bestallning
            tid, langd = self.speltid()
            if svar and tid and (not langd or tid < langd):
                self._bokmarken[svar.kalla] = (svar.andringstid, Ljudcache._hash(svar.text), tid)
            self.stoppa()

    def glom_position(self, kalla):
        with self._villkor:
            if self._bokmarken.pop(kalla, None):
                self._vack_motor()

    def sparad_tid(self, kalla, andringstid):
        with self._villkor:
            marke = self._bokmarken.get(kalla)
            return marke[2] if marke and marke[0] == andringstid else None

    def stoppa(self):
        with self._villkor:
            self._hopp = 0
            self._position = 0
            self._mal = self._langd = None
            self._gen += 1
            self._bestallning = None
            self._paus = False
            self._lage, self._kalla = "tyst", None
            self._vack_motor()

    def avsluta(self):
        with self._villkor:
            self.stoppa()
            self._stangd = True
            trad = self._trad
        if trad is not None:
            trad.join(timeout=1)

    def hoppa(self, sekunder):
        with self._villkor:
            if self._lage in ("spelar", "laddar"):
                self._hopp += sekunder * 1000

    def satt_fart(self, fart):
        with self._villkor:
            if fart in HASTIGHETER:
                self.fart = fart

    def vaxla_paus(self):
        with self._villkor:
            if self._lage in ("laddar", "spelar"):
                self._paus = not self._paus

    def _aktiv(self, gen):
        with self._villkor:
            return gen == self._gen

    def _arbeta(self):
        try:
            las_upp.TMP.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(prefix=f"gui_{os.getpid()}_", dir=las_upp.TMP) as mapp:
                asyncio.run(self._motor(Path(mapp)))
        except Exception as fel:
            las_upp.logga(f"Ljudmotorn stannade: {fel!r}")
            with self._villkor:
                self._lage = "fel"
                self._forberedelselagen = dict.fromkeys((jobb.ljudnyckel for jobb in self._bakgrund.values()), "fel")
                self._bestallning = None
                self._paus = False
        finally:
            with self._villkor:
                self._trad = self._vackning = None

    async def _motor(self, mapp):
        signal = asyncio.Event()
        with self._villkor:
            self._vackning = (asyncio.get_running_loop(), signal)
        platser = Syntesplatser(self._vald_ljudnyckel)
        cache = Ljudcache(LJUDCACHE)
        ljudjobb = {}
        klipp = {}
        fardiga = {}
        sparade = {}
        forra_sparval = senaste_manuell = None
        spelning, spelgeneration = None, None
        try:
            while True:
                signal.clear()
                with self._villkor:
                    gen, stangd = self._gen, self._stangd
                    begaran, bakgrund = self._bestallning, self._bakgrund
                    bokmarken = dict(list(self._bokmarken.items())[-4:])
                    sparfonster = self._sparfonster or frozenset()
                ny_spelning = gen != spelgeneration
                if spelning is not None and (ny_spelning or stangd):
                    spelning.cancel()
                    await asyncio.gather(spelning, return_exceptions=True)
                    spelning = None
                if stangd:
                    return
                vald = begaran.ljudnyckel if begaran is not None else None
                if self._diskcache and sparfonster != forra_sparval:
                    cache.rensa(sparfonster)
                    sparade = {n: jobb for n, jobb in sparade.items() if n in sparfonster}
                    forra_sparval = sparfonster
                if ny_spelning and vald is not None and begaran.kalla not in bakgrund:
                    senaste_manuell = vald
                if senaste_manuell is not None and senaste_manuell != vald:
                    post = ljudjobb.get(senaste_manuell)
                    if post is None or not post[1].done() or post[1].cancelled() or post[1].exception() is not None:
                        senaste_manuell = None
                # Behåll föregående färdiga ljud tills dess ersättning är klar.
                fardiga = {kalla: jobb for kalla, jobb in fardiga.items() if kalla in bakgrund}
                lagen = {}
                for kalla, aktuell in bakgrund.items():
                    jobb = aktuell.ljudnyckel
                    if jobb not in ljudjobb or not ljudjobb[jobb][1].done():
                        lagen[jobb] = "spelbar" if jobb in klipp and 0 in klipp[jobb][0] else "laddar"
                    else:
                        uppgift = ljudjobb[jobb][1]
                        if uppgift.cancelled() or uppgift.exception() is not None:
                            lagen[jobb] = "fel"
                        else:
                            lagen[jobb] = "klar"
                            fardiga[kalla] = jobb
                            if kalla in sparfonster and sparade.get(kalla) != jobb:
                                cache.spara(jobb, uppgift.result())
                                sparade[kalla] = jobb
                behall = {jobb.ljudnyckel for jobb in bakgrund.values()} | set(fardiga.values()) | {vald, senaste_manuell}
                # Återanvänd färdigt ljud utan att starta ny syntes i bakgrunden.
                for jobb, (_, uppgift) in ljudjobb.items():
                    if (jobb[0] in bokmarken and uppgift.done() and not uppgift.cancelled()
                            and uppgift.exception() is None and Ljudcache._hash(jobb[1]) == bokmarken[jobb[0]][1]):
                        behall.add(jobb)
                for jobb, (katalog, uppgift) in list(ljudjobb.items()):
                    nytt_forsok = (jobb == vald and ny_spelning and uppgift.done()
                                   and (uppgift.cancelled() or uppgift.exception() is not None or jobb in self._ogiltiga_ljud))
                    if jobb not in behall or nytt_forsok:
                        self._ogiltiga_ljud.discard(jobb)
                        if sparade.get(jobb[0]) == jobb:
                            sparade.pop(jobb[0])
                        uppgift.cancel()
                        await asyncio.gather(uppgift, return_exceptions=True)
                        shutil.rmtree(katalog, ignore_errors=True)
                        del ljudjobb[jobb]
                        del klipp[jobb]
                        if nytt_forsok and jobb in lagen:
                            lagen[jobb] = "laddar"
                with self._villkor:
                    if (gen != self._gen or begaran != self._bestallning or bakgrund is not self._bakgrund
                            or self._stangd):
                        continue
                    self._forberedelselagen = lagen
                for aktuell in (begaran, *bakgrund.values()):
                    if aktuell is None:
                        continue
                    jobb = aktuell.ljudnyckel
                    if jobb not in ljudjobb:
                        katalog = Path(tempfile.mkdtemp(dir=mapp))
                        klipp[jobb] = ({}, asyncio.Event())
                        delar, klara = klipp[jobb]
                        uppgift = asyncio.create_task(self._bygg_ljud(jobb, katalog, platser, cache, delar, klara))
                        uppgift.add_done_callback(lambda _, signal=klara: signal.set())
                        uppgift.add_done_callback(lambda _: signal.set())
                        ljudjobb[jobb] = (katalog, uppgift)
                if begaran is not None and ny_spelning:
                    uppgift = ljudjobb[vald][1]
                    spelning = asyncio.create_task(self._kor(gen, begaran, uppgift, *klipp[vald]))
                spelgeneration = gen
                await signal.wait()
        finally:
            uppgifter = [uppgift for _, uppgift in ljudjobb.values()]
            if spelning is not None:
                uppgifter.append(spelning)
            for uppgift in uppgifter:
                uppgift.cancel()
            await asyncio.gather(*uppgifter, return_exceptions=True)
            with self._villkor:
                self._vackning = None

    async def _bygg_ljud(self, nyckel, mapp, platser, cache, klipp, klara):
        async def bygg_del(nr, deltext):
            async with platser.plats(nyckel):
                with self._villkor:
                    bakgrund = self._bakgrund.get(kalla)
                    if self._stangd or (nyckel != self._vald_ljudnyckel() and
                                        (bakgrund is None or nyckel != bakgrund.ljudnyckel)):
                        raise asyncio.CancelledError
                filer = await self._syntes(deltext, mapp / f"del-{nr}.mp3")
                klipp[nr] = filer
                if nr == 0:
                    with self._villkor:
                        if nyckel in self._forberedelselagen:
                            self._forberedelselagen[nyckel] = "spelbar"
                klara.set()
                return filer

        kalla, text = nyckel
        ljud = mapp / "svar.mp3"
        with self._villkor:
            far_lasa = kalla in (self._sparfonster or ())
        if far_lasa and cache.hamta(nyckel, ljud):
            return ljud
        try:
            bitar = las_upp.dela_upp(text)
            if not bitar:
                raise ValueError("Ingen text att läsa upp")
            delar = []
            async with las_upp.rostsession() as rost:
                rost.tillat_edge = not kalla.startswith('webb-lokal:')
                for nr, bit in enumerate(bitar):
                    delar.append(await bygg_del(nr, bit))
            tillfallig = ljud.with_suffix(".tmp")
            with tillfallig.open("wb") as ut:
                for delklipp in delar:
                    for fil in delklipp:
                        with fil.open("rb") as kallfil:
                            shutil.copyfileobj(kallfil, ut)
            tillfallig.replace(ljud)
            return ljud
        except Exception as fel:
            orsaker = fel.exceptions if isinstance(fel, ExceptionGroup) else (fel,)
            las_upp.logga(f"Talsyntesen kunde inte förbereda svaret: {orsaker!r}")
            raise

    async def _syntes(self, text, fil, dela_vid_fel=True):
        from aiohttp import ClientConnectionError, ClientResponseError
        from edge_tts.exceptions import ConnectionClosedBeforeAudio, IncompleteAudio, NoAudioReceived, WebSocketError

        for forsok in range(3):
            try:
                await asyncio.wait_for(las_upp.syntetisera(text, fil), timeout=30 + len(text)/12)
                try:
                    storlek = fil.stat().st_size
                except FileNotFoundError:
                    storlek = 0
                if storlek == 0:
                    raise NoAudioReceived("Talsyntesen gav en tom ljudfil")
                return [fil]
            except ClientResponseError as fel:
                senaste_fel = fel
                if not (fel.status == 429 or 500 <= fel.status < 600):
                    raise
            except (ClientConnectionError, ConnectionError, TimeoutError, ConnectionClosedBeforeAudio,
                    IncompleteAudio, NoAudioReceived, WebSocketError) as fel:
                senaste_fel = fel
            fil.unlink(missing_ok=True)
            if forsok == 2:
                if not dela_vid_fel or len(text) < 100:
                    raise RuntimeError(f"Talsyntesen misslyckades efter tre försök ({las_upp.ROST}, {type(senaste_fel).__name__})") from senaste_fel
                filer = []
                for i, deltext in enumerate(las_upp.dela_upp(text, (len(text)+1)//2)):
                    del_fil = fil.with_name(f"{fil.stem}_{i}.mp3")
                    filer.extend(await self._syntes(deltext, del_fil, False))
                return filer
            await asyncio.sleep(0.4 * (2 ** forsok))

    async def _spellista(self, uppgift, klipp, klara):
        if uppgift.done():
            yield uppgift.result()
            return
        nr = 0
        while True:
            if uppgift.done():
                ljud = uppgift.result()
                if not klipp:  # Träff i diskcachen.
                    yield ljud
                    return
                if nr == len(klipp):
                    return
            if nr in klipp:
                for fil in klipp[nr]:
                    yield fil
                nr += 1
            else:
                klara.clear()
                await klara.wait()

    async def _kor(self, gen, begaran, uppgift, klipp, klara):
        lage = "tyst"
        lista = self._spellista(uppgift, klipp, klara)
        nasta = None
        filer = []
        granser = [0]
        nr = start = 0
        def klar(jobb):
            if not jobb.cancelled() and jobb.exception() is None:
                langd = mp3_tid(jobb.result())
                with self._villkor:
                    if self._gen == gen:
                        self._langd = langd or None

        uppgift.add_done_callback(klar)
        try:
            while self._aktiv(gen):
                if nr == len(filer):
                    if nasta is None:
                        nasta = asyncio.create_task(anext(lista, None))
                    if not nasta.done():
                        await asyncio.wait([nasta], timeout=0.05)
                    if not nasta.done():
                        with self._villkor:
                            if self._gen != gen:
                                return
                            if self._mal is not None:
                                start = self._mal - granser[nr]
                                self._mal = None
                            start += self._hopp
                            self._hopp = 0
                            self._position = max(0, granser[nr] + start)
                        if start < 0 and nr:
                            nr -= 1
                        else:
                            start = max(start, 0)
                        continue
                    fil = nasta.result()
                    nasta = None
                    if fil is None:
                        break
                    filer.append(fil)
                    granser.append(granser[-1] + mp3_tid(fil))
                try:
                    with self._villkor:
                        if self._gen != gen:
                            return
                        bas, slut = granser[nr:nr+2]
                        self._position = max(0, (slut if start < 0 else bas) + start)
                        # Passera hela mellanliggande klipp utan att öppna dem i MCI.
                        if self._mal is None and not self._hopp and slut > bas:
                            if start >= slut - bas:
                                start -= slut - bas
                                nr += 1
                                continue
                            if start < bas - slut and nr:
                                start += slut - bas
                                nr -= 1
                                continue
                    resultat = await self._spela(gen, filer[nr], nr, begaran.andringstid, start, bas)
                    if isinstance(resultat, tuple):
                        riktning, start = resultat
                        nr += riktning
                    else:
                        nr += 1
                        start = 0
                except RuntimeError as fel:
                    if "open" in str(fel):
                        self._ogiltiga_ljud.add(begaran.ljudnyckel)
                        Ljudcache(LJUDCACHE)._fil(begaran.ljudnyckel).unlink(missing_ok=True)
                    raise
        except Exception as fel:
            if self._aktiv(gen):
                las_upp.logga(f"Uppspelningen avbröts: {fel!r}")
                lage = "fel"
        finally:
            uppgift.remove_done_callback(klar)
            if nasta is not None:
                nasta.cancel()
                await asyncio.gather(nasta, return_exceptions=True)
            await lista.aclose()
            with self._villkor:
                if self._gen == gen:
                    self._bestallning = None
                    self._position = self._hopp = 0
                    self._mal = self._langd = None
                    self._lage = lage
                    self._paus = False
                    if lage == "tyst":
                        self._kalla = None
                    self._vack_motor()

    async def _spela(self, gen, mp3, nr, andringstid, start=0, bas=0):
        alias = f"{self.aliasprefix}{gen}_{nr}"
        las_upp.mci(f'open "{mp3}" type mpegvideo alias {alias}')
        try:
            startad = hord = False
            satt_fart = 1.0
            vanta_till = 0
            mat_vid = 0
            while True:
                with self._villkor:
                    if self._gen != gen:
                        return False
                    paus, fart, hopp = self._paus, self.fart, self._hopp
                    absolut = self._mal
                    self._mal = None
                    self._hopp = 0
                if hopp or start or absolut is not None:
                    langd = int(las_upp.mci(f"status {alias} length"))
                    if absolut is not None:
                        position = absolut - bas
                    elif start:
                        position = langd + start if start < 0 else start
                    else:
                        position = int(las_upp.mci(f"status {alias} position"))
                    mal = position + hopp
                    with self._villkor:
                        if self._gen != gen:
                            return False
                        self._position = max(0, bas + mal)
                    if mal < 0 and nr:
                        return -1, mal
                    if mal >= langd:
                        return 1, mal - langd
                    las_upp.mci(f"seek {alias} to {max(0, mal)}")
                    start = 0
                    startad = False
                    mat_vid = 0
                if fart != satt_fart:
                    las_upp.mci(f"set {alias} speed {round(fart * 1000)}")
                    satt_fart = fart
                if not startad:
                    if not paus:
                        las_upp.mci(f"play {alias}")
                        startad = True
                        vanta_till = time.monotonic() + 2
                    else:
                        await asyncio.sleep(0.05)
                        continue
                status = las_upp.mci(f"status {alias} mode")
                if status == "playing" and (paus or time.monotonic() >= mat_vid):
                    mat_vid = time.monotonic() + 0.15
                    try:
                        position = int(las_upp.mci(f"status {alias} position"))
                    except (RuntimeError, ValueError):
                        pass  # En missad tidsmätning får inte avbryta ljudet.
                    else:
                        with self._villkor:
                            if self._gen == gen:
                                self._position = bas + position
                # Ett kort klipp kan hinna avslutas innan första statuskontrollen.
                kort_klipp_klart = False
                if status == "stopped" and not hord:
                    try:
                        position = las_upp.mci(f"status {alias} position")
                        langd = las_upp.mci(f"status {alias} length")
                        kort_klipp_klart = int(position) >= int(langd) > 0
                    except (RuntimeError, ValueError):
                        pass
                if (status == "playing" or kort_klipp_klart) and not hord:
                    hord = True
                    with self._villkor:
                        if self._gen == gen:
                            if self._lage == "laddar" and andringstid is not None:
                                self.lyssnat.put((self._kalla, andringstid))
                            self._lage = "spelar"
                if status == "stopped" and hord:
                    return True
                if paus and status == "playing":
                    try:
                        las_upp.mci(f"pause {alias}")
                    except RuntimeError:
                        if las_upp.mci(f"status {alias} mode") == "stopped":
                            return True
                        raise
                elif not paus and status == "paused":
                    las_upp.mci(f"resume {alias}")
                if not hord and time.monotonic() > vanta_till:
                    raise RuntimeError(f"MCI startade aldrig uppspelningen ({status})")
                await asyncio.sleep(0.05)
        finally:
            las_upp.mci(f"close {alias}")


class Kalla(NamedTuple):
    namn: str
    fil: Path
    andringstid: float
    tidigare_nyckel: str | None = None
    filidentitet: int = 0


def kallor(flikar=None):
    if flikar is not None:
        resultat = {}
        for flik, namn in flikar.items():
            fil = terminal.arbetsfil(las_upp.TEXTMAPP, flik)
            try:
                stat = fil.stat()
                tid, identitet = stat.st_mtime, stat.st_ino
            except OSError:
                tid, identitet = 0, 0
            try:
                tidigare = terminal.sessionsfil(flik).read_text(encoding="ascii").strip()
            except (OSError, ValueError):
                tidigare = ""
            nyckel = "@" + tidigare if re.fullmatch(r"[a-f0-9]{24}", tidigare) else None
            resultat[terminal.kallnyckel(flik)] = Kalla(namn or f"Claude {fil.stem}", fil, tid, nyckel, identitet)
        antal = Counter(k.tidigare_nyckel for k in resultat.values() if k.tidigare_nyckel is not None)
        unika = {nyckel for nyckel, n in antal.items() if n == 1}
        if unika:
            reservsvar = filkallor(unika)
            for nyckel, kalla in resultat.items():
                reserv = reservsvar.get(kalla.tidigare_nyckel)
                if reserv is not None and reserv.andringstid > kalla.andringstid:
                    resultat[nyckel] = kalla._replace(fil=reserv.fil, andringstid=reserv.andringstid, filidentitet=reserv.filidentitet)
        return resultat
    resultat = filkallor()
    senaste = {}
    for nyckel, kalla in resultat.items():
        if nyckel.startswith("@"):
            namn = kalla.namn.casefold()
            senaste[namn] = max(kalla.andringstid, senaste.get(namn, 0))
    return {
        nyckel: kalla for nyckel, kalla in resultat.items()
        if nyckel.startswith("@") or senaste.get(kalla.namn.casefold(), -1) < kalla.andringstid
    }


def filkallor(sessioner=None):
    """Hitta den senaste filen per källnyckel, även efter ett namnbyte."""
    resultat = {}
    monster = "*.txt" if sessioner is None else "*--*.txt"
    for fil in las_upp.TEXTMAPP.glob(monster):
        namn = nyckel = fil.stem
        session = re.fullmatch(r"(.+)--([a-f0-9]{24})", namn)
        if session:
            namn, kod = session.groups()
            nyckel = "@" + kod
        if sessioner is not None and nyckel not in sessioner:
            continue
        try:
            stat = fil.stat()
            andringstid = stat.st_mtime
        except OSError:
            continue
        kalla = Kalla(namn, fil, andringstid, filidentitet=stat.st_ino)
        tidigare = resultat.get(nyckel)
        if tidigare is None or (andringstid, fil.name) > (tidigare.andringstid, tidigare.fil.name):
            resultat[nyckel] = kalla
    return resultat


def kallnamn(kallorna):
    antal = Counter(kalla.namn.casefold() for kalla in kallorna.values())
    nummer = Counter()
    etiketter = {}
    for nyckel, kalla in sorted(kallorna.items()):
        grupp = kalla.namn.casefold()
        if antal[grupp] > 1:
            nummer[grupp] += 1
            while f"{grupp} · {nummer[grupp]}" in antal:
                nummer[grupp] += 1
            etiketter[nyckel] = f"{kalla.namn} · {nummer[grupp]}"
        else:
            etiketter[nyckel] = kalla.namn
    return etiketter


def en_instans():
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    skapa = kernel.CreateMutexW
    skapa.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR)
    skapa.restype = wintypes.HANDLE
    handtag = skapa(None, False, "ClaudeLasUppGui")
    return bool(handtag) and ctypes.get_last_error() != 183


class Skarminfo(ctypes.Structure):
    _fields_ = (("storlek", wintypes.DWORD), ("skarm", wintypes.RECT),
                ("arbetsyta", wintypes.RECT), ("flaggor", wintypes.DWORD))


user32 = ctypes.windll.user32
user32.LoadCursorW.argtypes = (wintypes.HINSTANCE, ctypes.c_void_p)
user32.LoadCursorW.restype = wintypes.HANDLE
user32.SetCursor.argtypes = (wintypes.HANDLE,)
user32.SetCursor.restype = wintypes.HANDLE
user32.GetAncestor.argtypes = (wintypes.HWND, wintypes.UINT)
user32.GetAncestor.restype = wintypes.HWND
user32.GetDpiForWindow.argtypes = (wintypes.HWND,)
user32.GetDpiForWindow.restype = wintypes.UINT
user32.MonitorFromWindow.argtypes = (wintypes.HWND, wintypes.DWORD)
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = (wintypes.HMONITOR, ctypes.POINTER(Skarminfo))
user32.SetWindowPos.argtypes = (wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int,
                                ctypes.c_int, ctypes.c_int, wintypes.UINT)
user32.SetProcessDpiAwarenessContext.argtypes = (ctypes.c_void_p,)


def fonsterhandtag(fonster):
    handtag = fonster.winfo_id()
    return user32.GetAncestor(handtag, 2) or handtag  # GA_ROOT


def arbetsyta(fonster):
    skarm = user32.MonitorFromWindow(fonsterhandtag(fonster), 2)  # Närmaste skärm.
    info = Skarminfo(storlek=ctypes.sizeof(Skarminfo))
    if user32.GetMonitorInfoW(skarm, ctypes.byref(info)):
        yta = info.arbetsyta
        return yta.left, yta.top, yta.right, yta.bottom
    return 0, 0, fonster.winfo_screenwidth(), fonster.winfo_screenheight()


def flytta(fonster, x, y):
    user32.SetWindowPos(fonsterhandtag(fonster), None, x, y, 0, 0, 0x0015)


class Kontroll:
    def __init__(self, terminalbevakare=None):
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        self.rot = tk.Tk()
        self._stanger = False
        self._uppdateringstid = self._overst_tid = None
        self.rot.report_callback_exception = self.logga_granssnittsfel
        self.rot.configure(cursor="hand2")
        self.handpekare = user32.LoadCursorW(None, 32649)  # IDC_HAND
        self.rot.title("Claude-uppläsning")
        ikon = Path(__file__).with_name("Claude-upplasning.ico")
        if ikon.is_file():
            self.rot.iconbitmap(default=str(ikon))
        self.rot.overrideredirect(True)
        self.rot.attributes("-topmost", True)
        self.rot.geometry("1x1")
        self.rot.protocol("WM_DELETE_WINDOW", self.avsluta)
        self.spelare = Spelare()
        self._claudespelare = self.spelare
        self._webbspelare = {}
        self._webbkallor = {}
        self._webbtexter = {}
        self.terminalbevakare = terminalbevakare
        self.sparat = self.las_sparat()
        self.spelare.satt_fart(self.sparat.get("hastighet", 1.0))
        self.kompakt = self.sparat.get("kompakt") is not False
        self.autoplay = self.sparat.get("autoplay") is True
        self.lyssnat = self.sparat.get("lyssnat", {})
        self.vald = self.sparat.get("vald")
        kallor_vid_start = self.hamta_fonster_och_filer()
        self._vantar_pa_flikbild = kallor_vid_start is None
        self.kallorna = kallor_vid_start or {}
        valda_fonster = self.sparat.get("forbered_fonster")
        migrera = "forbered_fonster" not in self.sparat and self.sparat.get("forbered_alla_fonster") is True
        self.forbered_fonster = {n for n in valda_fonster if isinstance(n, str)} if isinstance(valda_fonster, list) else set()
        self._sen_migrering = migrera and self._vantar_pa_flikbild
        if migrera:
            self.forbered_fonster.update(self.kallorna)
        self.namnen = kallnamn(self.kallorna)
        self.valj_standard()
        self.tryck = self.hover = self.tips = self._tipstid = self.meny = self._lasfel = None
        self._uppdatera_meny = self._auto_ko = self._spelad_version = None
        self._ljudbegaranden = {}
        self._senast_sedd = self.vald, self.kallorna.get(self.vald)
        self.drar = False
        self.s = 0
        self.matt = None
        self.underlag = tk.Canvas(self.rot, bg="black", highlightthickness=0, bd=0, cursor="hand2")
        self.underlag.pack(fill="both", expand=True)
        self.rot.update_idletasks()
        self.yta = Kontrollyta(fonsterhandtag(self.rot))
        self.skala_om()
        self.placera()
        self.skala_om()
        # Toppnivåns bindtag tar emot händelser både från ramen och från canvas.
        for handelse, funktion in (("<ButtonPress-1>", self.vid_tryck), ("<B1-Motion>", self.vid_drag),
                                   ("<ButtonRelease-1>", self.vid_slapp), ("<Enter>", self.vid_rorelse),
                                   ("<Motion>", self.vid_rorelse), ("<Button-3>", self.visa_meny)):
            self.rot.bind(handelse, funktion)
        self.starta_kortkommando()
        self.bind_speltangenter(self.rot)
        self.rot.bind_all("<F1>", self.visa_hjalp)
        self.rot.bind("<MouseWheel>", self.spelhjul)
        self.rot.bind("<Leave>", lambda e: self.satt_hover(None))
        self.uppdatera()
        self.hall_overst()
        if migrera and not self._sen_migrering:
            self.spara()

    def las_sparat(self):
        try:
            data = json.loads(LAGE.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(data, dict):
            return {}
        lyssnat = data.get("lyssnat")
        data["lyssnat"] = {k: v for k, v in lyssnat.items() if isinstance(v, (int, float))} if isinstance(lyssnat, dict) else {}
        if not isinstance(data.get("vald"), str):
            data["vald"] = None
        return data

    def spara(self):
        data = {"pos": [self.rot.winfo_rootx(), self.rot.winfo_rooty()], "vald": self.vald,
                "lyssnat": {n:t for n,t in self.lyssnat.items() if n not in self._webbkallor}, "kompakt": self.kompakt,
                "forbered_fonster": sorted(self.forbered_fonster - self._webbkallor.keys()), "autoplay": self.autoplay, "hastighet": self.spelare.fart}
        if self._sen_migrering:
            data.pop("forbered_fonster")
            data["forbered_alla_fonster"] = True
        try:
            las_upp.skriv_atomiskt(LAGE, json.dumps(data, ensure_ascii=False))
        except OSError as fel:
            las_upp.logga(f"Kunde inte spara kontrollens läge: {fel!r}")

    def valj_standard(self):
        if self.vald not in self.kallorna:
            sparad = self.vald or self.sparat.get("vald")
            gammalt_namn = (sparad or "").casefold()
            self.vald = max(self.kallorna, key=lambda n: (
                n == sparad or self.kallorna[n].tidigare_nyckel == sparad and sparad is not None,
                self.kallorna[n].namn.casefold() == gammalt_namn, self.kallorna[n].andringstid),
                default=None)

    def har_svar(self):
        kalla = self.kallorna.get(self.vald)
        return kalla is not None and kalla.andringstid > 0

    def olast(self, nyckel):
        kalla = self.kallorna.get(nyckel)
        return kalla is not None and kalla.andringstid > self.lyssnat.get(nyckel, 0)

    def sorterade_kallor(self):
        return sorted(self.namnen, key=lambda n: self.namnen[n].casefold())

    def byt_kalla(self, namn=None):
        if not self.kallorna:
            return
        if namn is None:
            namnen = self.sorterade_kallor()
            i = namnen.index(self.vald) if self.vald in namnen else -1
            namn = namnen[(i + 1) % len(namnen)]
        if namn in self.kallorna and self.vald != namn:
            webb = namn in self._webbkallor
            if webb and namn not in self._webbspelare:
                self._webbspelare[namn] = Spelare(webb=True)
            ny = self._webbspelare[namn] if webb else self._claudespelare
            if ny is not self.spelare:
                if self.spelare.lage in ("spelar", "laddar"):
                    self.spelare.vaxla_paus()
                ny.satt_fart(self.spelare.fart)
                self.spelare = ny
            if self.spelare.kalla not in (None, namn):
                self.spelare.lamna_kalla()
            self.vald = namn
            self._lasfel = None
            self.nollstall_autoplay()
            self.uppdatera_automatik()
            self.spara()
            self.rita_om()

    def ta_bort_webb(self, nyckel):
        if nyckel not in self._webbkallor:
            return
        motor = self._webbspelare.pop(nyckel, None)
        if motor is not None:
            motor.avsluta()
        del self._webbkallor[nyckel]
        del self._webbtexter[nyckel]
        self.forbered_fonster.discard(nyckel)
        self._ljudbegaranden.pop(nyckel, None)
        self.lyssnat.pop(nyckel, None)
        self.kallorna.pop(nyckel, None)
        self.namnen = kallnamn(self.kallorna)
        if self.vald == nyckel:
            self.vald = None
            self._claudespelare.satt_fart(self.spelare.fart)
            self.spelare = self._claudespelare
            if self.kallorna:
                tidigare = self.spelare.kalla
                self.byt_kalla(tidigare if tidigare in self.kallorna else self.sorterade_kallor()[0])
                return
            self.nollstall_autoplay()
        self.uppdatera_automatik()
        self.spara()
        self.rita_om()

    def nollstall_autoplay(self):
        self._senast_sedd = self.vald, self.kallorna.get(self.vald)
        self._auto_ko = None

    def vaxla_autoplay(self):
        pafran = not self.autoplay
        if pafran:
            text = "Nya svar från valt fönster läses upp automatiskt med NST. Om NST misslyckas skickas återstående klipp till Microsofts talsyntes."
            if not messagebox.askyesno("Slå på autoplay?", text, parent=self.rot):
                return
        self.autoplay = pafran
        self.hamta_kallor()
        self.nollstall_autoplay()
        self.uppdatera_automatik()
        self.spara()

    def vaxla_forbered_fonster(self, nyckel):
        if nyckel in self.forbered_fonster:
            self.forbered_fonster.remove(nyckel)
        else:
            text = f"Färdiga svar från {self.namnen[nyckel]} förbereds lokalt med NST. Om NST misslyckas skickas återstående klipp till Microsofts talsyntes."
            if not messagebox.askyesno("Förbered ljud för fönstret?", text, parent=self.meny or self.rot):
                return
            self.forbered_fonster.add(nyckel)
        self.uppdatera_automatik()
        self.spara()
        if self._uppdatera_meny is not None:
            self._uppdatera_meny(True)

    def stoppa_upplasning(self):
        self.hamta_kallor()
        self.spelare.glom_position(self.vald)
        self.nollstall_autoplay()
        if self.vald not in self.forbered_fonster:
            self._ljudbegaranden.pop(self.vald, None)
        self.spelare.stoppa()
        self.uppdatera_automatik()

    def skala_om(self):
        dpi = user32.GetDpiForWindow(fonsterhandtag(self.rot)) or 96
        s = dpi / 96
        matt = MINI if self.kompakt else NORMAL
        if s == self.s and matt == self.matt:
            return False
        self.s, self.matt = s, matt
        self.yta.passa(matt, s)
        self.b, self.h = self.yta.b, self.yta.h
        self.underlag.configure(width=self.b, height=self.h)
        self.rot.geometry(f"{self.b}x{self.h}")
        self.textfont = tkfont.Font(self.rot, family="Segoe UI Semibold", size=-round(12 * s))
        self._etikett = None
        self.rot.update_idletasks()
        self.rita_om()
        return True

    def vaxla_storlek(self):
        hoger = self.rot.winfo_rootx() + self.b
        y = self.rot.winfo_rooty()
        self.kompakt = not self.kompakt
        self.skala_om()
        self.flytta_kontroll(hoger-self.b, y)
        self.hall_inom_skarmen()
        self.spara()
        self.rita_om()

    def knapp_vid(self, x, y):
        if not (0 <= x < self.b and 0 <= y < self.h):
            return None
        if x < self.matt.kallans_hoger * self.s:
            return "kalla"
        return "spela" if x < self.matt.spelas_hoger * self.s else "stoppa"

    def satt_hover(self, namn):
        if namn == self.hover:
            return
        self.hover = namn
        self.gom_tips()
        self.rita_om()
        if namn == "kalla":
            self._tipstid = self.rot.after(220, self.oppna_vid_hover)
        elif namn:
            self._tipstid = self.rot.after(450, lambda: self.visa_tips(namn))

    def starta_kortkommando(self):
        self._tangentfokus = threading.Event()
        self._tangenttrad = None
        hwnd = fonsterhandtag(self.rot)
        def bevaka():
            if not user32.RegisterHotKey(None, 1, 0x4000 | 0x0001 | 0x0002, ord("U")):
                las_upp.logga("Ctrl+Alt+U kunde inte registreras.")
                return
            try:
                self._tangenttrad = ctypes.windll.kernel32.GetCurrentThreadId()
                msg = wintypes.MSG()
                while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                    if msg.message == 0x0312:
                        user32.SetForegroundWindow(hwnd)
                        self._tangentfokus.set()
            finally:
                user32.UnregisterHotKey(None, 1)
        threading.Thread(target=bevaka, name="Widgetens kortkommando", daemon=True).start()

    def bind_speltangenter(self, fonster):
        def kommando(e):
            tangent = e.keysym
            if tangent == "space":
                # Tab-fokuserade knappar behåller sin vanliga aktivering.
                if isinstance(e.widget, tk.Button):
                    return
                self.spela_pausa()
            elif tangent in ("Left", "Right"):
                self.spelare.hoppa(-10 if tangent == "Left" else 10)
            elif tangent == "Home":
                self.spelare.sok_till(0)
            elif tangent in ("plus", "minus", "KP_Add", "KP_Subtract"):
                steg = 1 if tangent in ("plus", "KP_Add") else -1
                i = HASTIGHETER.index(self.spelare.fart)
                self.valj_fart(HASTIGHETER[max(0, min(len(HASTIGHETER)-1, i+steg))])
                if self._uppdatera_meny:
                    self._uppdatera_meny(False)
            else:
                if self.meny is not None:
                    self.stang_meny(self.meny)
                self.oppna_meny(self.rot.winfo_rootx(), self.rot.winfo_rooty(),
                                atgarder=tangent == "F10")
            return "break"
        for tangent in ("space", "Left", "Right", "Home", "plus", "minus", "KP_Add", "KP_Subtract", "Down", "Shift-F10"):
            fonster.bind(f"<{tangent}>", kommando)

    def oppna_vid_hover(self):
        self._tipstid = None
        if self.hover == "kalla" and self.meny is None and self.tryck is None:
            self.oppna_meny(self.rot.winfo_rootx(), self.rot.winfo_rooty()+self.h, via_hover=True)

    def tipstext(self, namn):
        vald = self.namnen.get(self.vald)
        lage, kalla = self.spelare.status()
        forberett = self.spelare.forberedelselage(self._ljudbegaranden.get(self.vald))
        if namn == "stoppa":
            return "Stoppa uppläsningen (Ctrl+Alt+Q)"
        if self._lasfel == self.vald and self.vald:
            return "Svaret kunde inte läsas. Klicka för att försöka igen."
        if self.har_svar():
            tid = self.spelare.sparad_tid(self.vald, self.kallorna[self.vald].andringstid)
            if tid:
                return f"Fortsätt vid {tidskod(tid)} · {vald}"
        if kalla == self.vald:
            texter = {"spelar": "Pausa · Rulla ±10 s · Högerklicka för tid och fart", "paus": "Fortsätt · Rulla ±10 s · Högerklicka för tid och fart", "laddar": "Förbereder ljud. Klicka för att pausa.",
                      "fel": "Uppläsningen avbröts. Klicka för att försöka igen."}
            if lage == "laddar" and forberett is None and self.vald not in self.forbered_fonster:
                return "Skapar ljud efter klicket. Bakgrundsförberedelse är av."
            if lage in texter:
                return texter[lage]
        if forberett == "laddar":
            return "Förbereder ljud i bakgrunden"
        if forberett == "fel":
            return "Ljudet kunde inte förberedas. Klicka för att försöka igen."
        return f"Läs upp senaste svaret från {vald}" if self.har_svar() else "Inga svar att läsa upp än"

    def ljudstatus_text(self):
        valda = self.forbered_fonster & self.kallorna.keys()
        if not valda:
            return "Ljudförhämtning av"
        lagen = Counter(self._webbspelare.get(n, self._claudespelare).forberedelselage(self._ljudbegaranden.get(n)) for n in valda)
        text = f"Ljudförhämtning · {lagen['klar']}/{len(valda)} klara"
        return f"{text} · {lagen['fel']} misslyckades" if lagen["fel"] else text

    def visa_tips(self, namn):
        self._tipstid = None
        if self.hover != namn or self.tips or self.tryck or self.meny:
            return
        t = tk.Toplevel(self.rot)
        t.overrideredirect(True)
        t.attributes("-topmost", True)
        self.tips = t
        self._tipsrad = tk.Label(t, bg="#242424", fg="white", padx=round(8*self.s), pady=round(4*self.s), justify="left",
                                  wraplength=round(280 * self.s), font=self.textfont)
        self._tipsrad.pack()
        self.uppdatera_tips()

    def uppdatera_tips(self):
        t = self.tips
        if t is None or self.hover is None:
            return
        text = self.tipstext(self.hover)
        if self.hover == "spela":
            text += "\nTangentbord: Ctrl+Alt+U"
        if self._tipsrad.cget("text") == text:
            return
        self._tipsrad.configure(text=text)
        t.update_idletasks()
        v, topp, h, botten = arbetsyta(self.rot)
        x0, y0 = self.rot.winfo_rootx(), self.rot.winfo_rooty()
        bredd, hojd = t.winfo_width(), t.winfo_height()
        runda_popup(fonsterhandtag(t), bredd, hojd, round(5*self.s))
        x = max(v, min(h - bredd, x0 + self.b - bredd))
        marginal = round(5 * self.s)
        y = y0 - hojd - marginal
        if y < topp:
            y = min(botten - hojd, y0 + self.h + marginal)
        flytta(t, x, max(topp, y))

    def gom_tips(self):
        if self._tipstid is not None:
            self.rot.after_cancel(self._tipstid)
            self._tipstid = None
        if self.tips:
            self.tips.destroy()
            self.tips = None

    def rita_om(self):
        lage, kalla = self.spelare.status()
        eget = kalla is not None and kalla == self.vald
        namn = self.namnen.get(self.vald, "Inga svar")
        if not self.kompakt and (self._etikett is None or self._etikett[0] != namn):
            bas, avgransare, suffix = namn.partition(" · ")
            kort = f"{bas}·{suffix}" if avgransare else namn
            maxbredd = round(50 * self.s)
            if self.yta.textbredd(kort) > maxbredd:
                slut = f"…{suffix}" if avgransare else "…"
                while bas and self.yta.textbredd(bas + slut) > maxbredd:
                    bas = bas[:-1]
                kort = bas + slut
            self._etikett = namn, kort
        knapp = lage if eget else "tyst"
        if knapp == "tyst" and self.vald:
            begaran = self._ljudbegaranden.get(self.vald)
            if self._lasfel == self.vald or self.spelare.forberedelselage(begaran) == "fel":
                knapp = "fel"
        aktiv = lage in ("spelar", "paus", "laddar")
        kan_spela = self.har_svar() or (eget and aktiv)
        visning = Visning("" if self.kompakt else self._etikett[1], knapp, kan_spela,
                         aktiv or self._auto_ko is not None, self.hover,
                         self.tryck[-1] if self.tryck and not self.drar else None)
        self.yta.visa(visning)

    def ta_emot_lyssnat(self):
        andrat = False
        while not self.spelare.lyssnat.empty():
            namn, tid = self.spelare.lyssnat.get_nowait()
            if tid > self.lyssnat.get(namn, 0):
                self.lyssnat[namn] = tid
                andrat = True
        if andrat:
            self.spara()
        return andrat

    def las_kommando(self):
        kommando_fil = las_upp.KOMMANDO.with_suffix(".mottaget")
        try:
            if not kommando_fil.exists():
                las_upp.KOMMANDO.replace(kommando_fil)
        except OSError:
            return
        try:
            kommando = kommando_fil.read_bytes().strip()
        except OSError:
            return
        try:
            kommando_fil.unlink(missing_ok=True)
        except OSError:
            return
        if kommando == b"stopp":
            self.stoppa_upplasning()

    def hamta_fonster_och_filer(self):
        if self.terminalbevakare is None:
            terminaler = kallor()
        else:
            flikar = self.terminalbevakare.bild()
            terminaler = kallor(flikar) if flikar is not None else None
        if self._webbkallor:
            if terminaler is None:
                terminaler = {n:k for n,k in self.kallorna.items() if n not in self._webbkallor}
            return {**terminaler, **self._webbkallor}
        return terminaler

    def hamta_kallor(self):
        nya = self.hamta_fonster_och_filer()
        if nya is None:
            if self._vantar_pa_flikbild or not self.kallorna:
                self._vantar_pa_flikbild = True
                return False
            self.sparat["vald"] = self.vald
            self._vantar_pa_flikbild = True
            self.kallorna, self.namnen, self.vald = {}, {}, None
            self._ljudbegaranden.clear()
            self.nollstall_autoplay()
            self.spelare.stoppa()
            return True
        forsta_flikbild = self._vantar_pa_flikbild
        self._vantar_pa_flikbild = False
        if self._sen_migrering and (nya.keys() - self._webbkallor.keys()):
            self.forbered_fonster.update(n for n in nya if n not in self._webbkallor)
            self._sen_migrering = False
            self.spara()
        if nya == self.kallorna:
            return False
        gammal, kalla = self.vald, self.kallorna.get(self.vald)
        for nyckel in self.kallorna.keys() - nya.keys():
            self._claudespelare.glom_position(nyckel)
        for nyckel in tuple(self._ljudbegaranden):
            gammal_kalla = self.kallorna.get(nyckel)
            ny = nya.get(nyckel)
            if ny is None or gammal_kalla is None or (ny.fil, ny.filidentitet) != (gammal_kalla.fil, gammal_kalla.filidentitet):
                self._ljudbegaranden.pop(nyckel)
        self.kallorna, self.namnen = nya, kallnamn(nya)
        self.valj_standard()
        if forsta_flikbild:
            self.nollstall_autoplay()
        kopplingar = Counter(k.tidigare_nyckel for k in nya.values())
        migrerat = False
        for nyckel, aktuell in nya.items():
            tidigare = aktuell.tidigare_nyckel
            if tidigare in self.forbered_fonster and kopplingar[tidigare] == 1:
                self.forbered_fonster.remove(tidigare)
                self.forbered_fonster.add(nyckel)
                migrerat = True
        if migrerat:
            self.spara()
        if self.kallorna.get(self.vald) != kalla:
            self._lasfel = None
        if self.vald != gammal and self.vald in self._webbkallor:
            ny = self.vald
            self.vald = None
            self.byt_kalla(ny)
        elif self.vald != gammal and self.spelare.kalla is not None:
            self.spelare.stoppa()
        return True

    def uppdatera_automatik(self):
        vald, kalla = self.vald, self.kallorna.get(self.vald)
        forra_vald, forra_kalla = self._senast_sedd
        version = (vald, kalla.andringstid) if kalla is not None else None
        self._senast_sedd = vald, kalla
        if vald != forra_vald or (kalla[1:3] if kalla else None) != (forra_kalla[1:3] if forra_kalla else None):
            self._auto_ko = None
            if (self.autoplay and kalla is not None and forra_vald in (None, vald)
                    and (forra_kalla is None or kalla.andringstid > forra_kalla.andringstid)
                    and version != self._spelad_version and self.olast(vald)):
                self._auto_ko = kalla
        elif self._auto_ko is not None:
            self._auto_ko = kalla
        begaran = self._ljudbegaranden.get(vald)
        samma_svar = begaran is not None and (begaran.kalla, begaran.andringstid) == version
        onskade = {n: k for n, k in self.kallorna.items() if k.andringstid > 0 and n in self.forbered_fonster}
        if kalla is not None and self.autoplay and (self._auto_ko is not None or samma_svar):
            onskade[vald] = kalla
        begaranden = {}
        for nyckel in sorted(onskade, key=lambda n: n != vald):
            aktuell = onskade[nyckel]
            tidigare = self._ljudbegaranden.get(nyckel)
            if tidigare is None or tidigare.andringstid != aktuell.andringstid:
                tidigare = self.las_ljudbegaran(nyckel, aktuell)
            if tidigare is not None:
                begaranden[nyckel] = tidigare
        self._ljudbegaranden = begaranden
        self._claudespelare.forbered({n:b for n,b in begaranden.items() if n not in self._webbkallor},
                                    self.forbered_fonster - self._webbkallor.keys())
        for n, motor in self._webbspelare.items():
            motor.forbered({n:begaranden[n]} if n in begaranden else {})

        begaran = begaranden.get(vald)
        if kalla is None or self._auto_ko != kalla or begaran is None or begaran.andringstid != kalla.andringstid:
            return
        forberett = self.spelare.forberedelselage(begaran)
        if forberett == "fel":
            self._auto_ko = None
        elif forberett in ("spelbar", "klar") and self.spelare.lage in ("tyst", "fel"):
            self.starta_upplasning(begaran)

    def ta_emot_webb(self):
        if not WEBBKO.is_dir():
            return
        fil = next(iter(sorted(WEBBKO.glob("*.json"))), None)
        if fil is None:
            return
        try:
            if fil.stat().st_size > 1500000:
                raise ValueError()
            data = json.loads(fil.read_text(encoding="utf-8"))
            text = data["text"]
            titel = " ".join(data["titel"].split())
            if not isinstance(text, str) or not text.strip() or len(text) > 200000:
                raise ValueError()
            moln = data.get("sofie") is True
        except (ValueError, KeyError, TypeError, AttributeError):
            fil.unlink(missing_ok=True)
            return
        except OSError:
            return
        fil.unlink(missing_ok=True)
        nyckel = ("webb-sofie:" if moln else "webb-lokal:") + fil.stem
        tid = time.time()
        namn = (titel[:29].rstrip() + "…") if len(titel) > 30 else titel or "Webbsida"
        self._webbkallor[nyckel] = Kalla(namn, fil, tid)
        self._webbtexter[nyckel] = Ljudbegaran(nyckel, tid, text)
        self.hamta_kallor()
        # Första källan kan redan ha valts av valj_standard.
        if self.vald == nyckel and self.spelare is not self._webbspelare.get(nyckel):
            self.vald = None
        self.byt_kalla(nyckel)
        self.starta_upplasning(self._webbtexter[nyckel])

    def uppdatera(self):
        self._uppdateringstid = None
        try:
            if self._tangentfokus.is_set() or (AKTIVERA and kernel.WaitForSingleObject(AKTIVERA, 0) == 0):
                self.hall_inom_skarmen()
                self._tangentfokus.clear()
                if self.meny is not None:
                    self.stang_meny(self.meny)
                self.oppna_spelmeny()
            self.ta_emot_webb()
            self.las_kommando()
            self.ta_emot_lyssnat()
            andrade = self.hamta_kallor()
            self.uppdatera_automatik()
            if self._uppdatera_meny is not None:
                self._uppdatera_meny(andrade)
            self.uppdatera_tips()
            if self.tryck is None and self.skala_om():
                self.hall_inom_skarmen()
            self.rita_om()
        finally:
            if not self._stanger:
                self._uppdateringstid = self.rot.after(220, self.uppdatera)

    def logga_granssnittsfel(self, typ, fel, traceback):
        las_upp.logga(f"Fel i widgeten: {fel!r}")

    def hall_overst(self):
        self.rot.attributes("-topmost", True)
        self._overst_tid = self.rot.after(2000, self.hall_overst)

    def visa_meny(self, e):
        if self.meny is not None:
            self.stang_meny(self.meny)
        if self.knapp_vid(e.x, e.y) == "spela":
            self.oppna_spelmeny()
        else:
            self.oppna_meny(e.x_root, e.y_root, True)

    def placera_popup(self, meny):
        meny.update_idletasks()
        bredd, hojd = meny.winfo_reqwidth(), meny.winfo_reqheight()
        v, topp, hoger, botten = arbetsyta(self.rot)
        gap = max(1, round(6*self.s))
        x = self.rot.winfo_rootx() + (self.rot.winfo_width() - bredd)//2
        y = self.rot.winfo_rooty() - hojd - gap
        if y < topp:
            y = self.rot.winfo_rooty() + self.rot.winfo_height() + gap
        x = max(v, min(hoger - bredd, x))
        y = max(topp, min(botten - hojd, y))
        # Tk måste känna till positionen innan Windows visar popupen.
        meny.geometry(f"{bredd}x{hojd}+{x}+{y}")
        meny.update_idletasks()
        runda_popup(fonsterhandtag(meny), bredd, hojd, round(9*self.s))

    def visa_hjalp(self, e=None):
        if self.meny is not None:
            self.stang_meny(self.meny)
        self.satt_hover(None)
        bg = "#101010"
        meny = tk.Toplevel(self.rot, bg="#393939")
        meny.withdraw()
        meny.overrideredirect(True)
        meny.attributes("-topmost", True)
        self.meny = meny
        pad = round(8 * self.s)
        ram = tk.Frame(meny, bg=bg, padx=pad, pady=pad)
        ram.pack(padx=1, pady=1)
        tk.Label(ram, text="Kortkommandon", font=self.textfont, bg=bg, fg="white").grid(
            row=0, column=0, sticky="w")
        stang = lambda: self.stang_meny(meny)
        tk.Button(ram, text="×", command=stang, cursor="hand2", font=self.textfont,
                  bd=0, bg=bg, fg="white", activebackground="#333333", activeforeground="white"
                  ).grid(row=0, column=1, sticky="e")
        for i, (namn, tangent) in enumerate((
                ("Öppna spelaren", "Ctrl+Alt+U"),
                ("Spela / pausa", "Mellanslag"),
                ("Hoppa 10 s", "←   →"),
                ("Till början", "Home"),
                ("Hastighet", "−   +"),
                ("Välj källa", "↓   ↑   Enter"),
                ("Stäng markering", "Del i listan"),
                ("Alla val", "Shift+F10"),
                ("Stoppa", "Ctrl+Alt+Q"),
                ("Stäng menyn", "Esc")), 1):
            tk.Label(ram, text=namn, bg=bg, fg="#c8c8c8", font=self.textfont).grid(
                row=i, column=0, sticky="w", padx=(0, pad*2), pady=1)
            tk.Label(ram, text=tangent, bg=bg, fg="white", font=self.textfont).grid(
                row=i, column=1, sticky="e")
        meny.bind("<Escape>", lambda e: stang())
        def lamna():
            if self.meny is meny:
                fokus = meny.focus_displayof()
                if not fokus or fokus.winfo_toplevel() != meny:
                    stang()
        meny.bind("<FocusOut>", lambda e: meny.after_idle(lamna))
        self.placera_popup(meny)
        meny.deiconify()
        meny.focus_force()
        return "break"

    def skapa_tidslinje(self, ram, bg, pad):
        rad = tk.Frame(ram, bg=bg)
        nu = tk.Label(rad, text="0:00", font=self.textfont, bg=bg, fg="white")
        slut = tk.Label(rad, text="–:––", font=self.textfont, bg=bg, fg="#bbbbbb")
        nu.pack(side="left")
        slut.pack(side="right")
        spar = tk.Canvas(rad, width=1, height=4*pad, bg=bg, bd=0, highlightthickness=0)
        spar.pack(side="left", fill="both", expand=True, padx=pad)
        drag = None

        def rita(e=None):
            tid, langd = self.spelare.speltid()
            if drag is not None and drag[:2] == (self.spelare, self.spelare._gen):
                tid = drag[2]
            nu.configure(text=tidskod(tid))
            slut.configure(text=tidskod(langd) if langd else "–:––")
            spar.configure(cursor="hand2" if langd else "arrow")
            spar.delete("all")
            x, y = spar.winfo_width() - pad, spar.winfo_height() // 2
            if x <= pad:
                return
            bredd = max(2, pad // 2)
            spar.create_line(pad, y, x, y, width=bredd, fill="#505050", capstyle="round")
            if langd:
                mitt = pad + round((x - pad) * tid / langd)
                spar.create_line(pad, y, mitt, y, width=bredd, fill="white", capstyle="round")
                spar.create_oval(mitt-pad, y-pad, mitt+pad, y+pad, fill="white", outline="")

        def sok(e, borja=False, slapp=False):
            nonlocal drag
            _, langd = self.spelare.speltid()
            version = (self.spelare, self.spelare._gen)
            if not langd or (not borja and (drag is None or drag[:2] != version)):
                drag = None
                return
            andel = (e.x - pad) / max(1, spar.winfo_width() - 2*pad)
            tid = round(langd * min(1, max(0, andel)))
            if slapp:
                drag = None
                self.spelare.sok_till(tid)
            else:
                drag = (*version, tid)
            rita()

        spar.bind("<Configure>", rita)
        spar.bind("<ButtonPress-1>", lambda e: sok(e, borja=True))
        spar.bind("<B1-Motion>", sok)
        spar.bind("<ButtonRelease-1>", lambda e: sok(e, slapp=True))
        return rad, rita

    def oppna_spelmeny(self):
        self.satt_hover(None)
        meny = tk.Toplevel(self.rot, bg="#363636")
        meny.withdraw()
        meny.overrideredirect(True)
        meny.attributes("-topmost", True)
        self.meny = meny
        bg, panel, fg = "#111111", "#222222", "#f4f4f4"
        pad = max(2, round(4*self.s))
        ram = tk.Frame(meny, bg=bg, padx=pad, pady=pad)
        ram.pack(fill="both", expand=True, padx=1, pady=1)

        def knapp(rad, text, kommando, kolumn):
            b = tk.Button(rad, text=text, command=kommando, bg=panel, fg=fg,
                          activebackground="#393939", activeforeground="white", bd=0,
                          disabledforeground="#777777", highlightthickness=0, cursor="hand2",
                          padx=pad, pady=pad//2, font=self.textfont)
            b.grid(row=0, column=kolumn, sticky="ew", padx=1)
            return b

        hopp = tk.Frame(ram, bg=bg)
        hopp.pack(fill="x")
        bak = knapp(hopp, "−10 s", lambda: self.spelare.hoppa(-10), 0)
        fram = knapp(hopp, "+10 s", lambda: self.spelare.hoppa(10), 1)
        for i in range(2):
            hopp.columnconfigure(i, weight=1, uniform="hopp")

        rad = tk.Frame(ram, bg=bg)
        rad.pack(fill="x", pady=(pad, 0))
        tk.Label(rad, text="Fart", bg=bg, fg="#c7c7c7", font=self.textfont).grid(
            row=0, column=0, sticky="w", padx=(2, pad))
        def andra(steg):
            i = HASTIGHETER.index(self.spelare.fart) + steg
            if 0 <= i < len(HASTIGHETER):
                self.valj_fart(HASTIGHETER[i])
                uppdatera()
        minus = knapp(rad, "−", lambda: andra(-1), 1)
        varde = tk.Label(rad, width=5, bg=bg, fg=fg, font=self.textfont)
        varde.grid(row=0, column=2)
        plus = knapp(rad, "+", lambda: andra(1), 3)
        tidsrad, rita_tid = self.skapa_tidslinje(ram, bg, pad)
        visad = False

        def uppdatera(*args, **kwargs):
            nonlocal visad
            aktiv = self.spelare.lage in ("paus", "spelar", "laddar")
            if aktiv != visad:
                visad = aktiv
                if aktiv:
                    tidsrad.pack(fill="x", before=hopp, pady=(0, pad))
                else:
                    tidsrad.pack_forget()
                if meny.winfo_ismapped():
                    self.placera_popup(meny)
            if aktiv:
                rita_tid()
            for b, tillaten in ((bak, aktiv), (fram, aktiv),
                                (minus, self.spelare.fart > HASTIGHETER[0]),
                                (plus, self.spelare.fart < HASTIGHETER[-1])):
                b.configure(state="normal" if tillaten else "disabled")
            varde.configure(text=f"{self.spelare.fart:g}×".replace(".", ","))

        self._uppdatera_meny = uppdatera
        uppdatera()
        def lamna():
            if self.meny is meny:
                fokus = meny.focus_displayof()
                if fokus is None or fokus.winfo_toplevel() != meny:
                    self.stang_meny(meny)
        meny.bind("<FocusOut>", lambda e: meny.after_idle(lamna))
        meny.bind("<Escape>", lambda e: self.stang_meny(meny))
        self.placera_popup(meny)
        meny.deiconify()
        meny.lift()
        self.bind_speltangenter(meny)
        meny.focus_force()

    def oppna_meny(self, x, y, atgarder=False, via_hover=False):
        if not via_hover:
            self.satt_hover(None)
        if self.meny is not None:
            self.stang_meny(self.meny)
            return
        self.hamta_kallor()
        kant, bg, fg, markering = "#393939", "#0d0d0d", "#f1f1f1", "#292929"
        hoverfarg, tryckfarg = "#1e1e1e", "#353535"
        meny = tk.Toplevel(self.rot, bg=kant)
        meny.withdraw()
        meny.title("Välj källa")
        meny.overrideredirect(True)
        meny.attributes("-topmost", True)
        self.meny = meny
        ram = tk.Frame(meny, bg=bg, padx=round(5*self.s), pady=round(3*self.s))
        ram.pack(fill="both", expand=True, padx=1, pady=1)
        tabell = tk.Frame(ram, bg=bg)
        tabell.pack(fill="x")
        mellanrum = round(6*self.s)
        ikonmarginal = round(2*self.s)
        ikoner = {motiv: tk.PhotoImage(master=meny, data=menyikon_data(motiv, self.s, farg), format="png")
                  for motiv, farg in (("fonster", "#c0c0c0"), ("hamta", "#c0c0c0"),
                                      ("av", "#bababa"), ("pa", "#ffffff"))}
        menytips = tipstid = None

        def gom_menytips(e=None):
            nonlocal tipstid, menytips
            if tipstid is not None:
                meny.after_cancel(tipstid)
                tipstid = None
            if menytips is not None:
                if menytips.winfo_exists():
                    menytips.destroy()
                menytips = None

        def visa_menytips(widget, text):
            nonlocal tipstid, menytips
            tipstid = None
            if self.meny != meny or not widget.winfo_exists():
                return
            menytips = tk.Toplevel(meny)
            menytips.overrideredirect(True)
            menytips.attributes("-topmost", True)
            tk.Label(menytips, text=text(), bg="#242424", fg=fg, font=self.textfont,
                     padx=mellanrum, pady=ikonmarginal).pack()
            menytips.update_idletasks()
            v, topp, h, botten = arbetsyta(meny)
            bredd, hojd = menytips.winfo_reqwidth(), menytips.winfo_reqheight()
            runda_popup(fonsterhandtag(menytips), bredd, hojd, round(5*self.s))
            xx = meny.winfo_rootx() + meny.winfo_width() + ikonmarginal
            if xx+bredd > h:
                xx = meny.winfo_rootx()-bredd-ikonmarginal
            yy = widget.winfo_rooty() + (widget.winfo_height()-hojd)//2
            flytta(menytips, max(v, min(h-bredd, xx)), max(topp, min(botten-hojd, yy)))

        def menytips_for(widget, text, fokustips=False):
            def schemalagg(e):
                nonlocal tipstid
                gom_menytips()
                tipstid = meny.after(450, lambda: visa_menytips(widget, text))

            widget.bind("<Enter>", schemalagg, add="+")
            for handelse in ("<Leave>", "<ButtonPress-1>"):
                widget.bind(handelse, gom_menytips, add="+")
            if fokustips:
                widget.bind("<FocusIn>", schemalagg, add="+")
                widget.bind("<FocusOut>", gom_menytips, add="+")

        for kolumn, (motiv, rubrik) in enumerate((("fonster", "Fönster"), ("hamta", "Förhämtning"))):
            bild = tk.Label(tabell, text=rubrik, image=ikoner[motiv], compound="none", bg=bg,
                            bd=0, padx=mellanrum if kolumn == 0 else 0, pady=ikonmarginal)
            bild.grid(row=0, column=kolumn, sticky="w" if kolumn == 0 else "ew")
            menytips_for(bild, lambda r=rubrik: "Hämta ljud i förväg" if r == "Förhämtning" else r)
        tk.Frame(tabell, bg="#272727", height=1).grid(row=1, column=0, columnspan=2, sticky="ew",
                                                     padx=ikonmarginal, pady=(0, ikonmarginal))
        yta = tk.Canvas(tabell, bg=bg, bd=0, highlightthickness=0, takefocus=False)
        yta.grid(row=2, column=0, columnspan=2, sticky="w")
        rull = tk.Scrollbar(tabell, orient="vertical", command=yta.yview)
        yta.configure(yscrollcommand=rull.set)
        rader = tk.Frame(yta, bg=bg)
        yta.create_window(0, 0, window=rader, anchor="nw")
        kallknappar, reglage = {}, {}
        listade = ()
        visat_val = None
        hoverrad = None
        reglerat = i_dialog = False
        klick_pa_rad = False
        vantande_uppdatering = None
        slapptid = fokustid = pekartid = None

        def stada_meny(e):
            if e.widget == meny:
                for tid in (slapptid, fokustid, pekartid):
                    if tid is not None:
                        meny.after_cancel(tid)
                gom_menytips()

        meny.bind("<Destroy>", stada_meny)

        def malarad(nyckel):
            markerad = nyckel == self.vald
            hover = nyckel == hoverrad
            farg = tryckfarg if markerad and hover else markering if markerad else hoverfarg if hover else bg
            for knapp in (kallknappar[nyckel], reglage[nyckel]):
                knapp.configure(bg=farg, highlightbackground=farg)

        def radhover(nyckel):
            nonlocal hoverrad
            foregaende, hoverrad = hoverrad, nyckel
            for rad in (foregaende, hoverrad):
                if rad in kallknappar:
                    malarad(rad)

        def valj(nyckel):
            andrat = self.hamta_kallor()
            if nyckel not in self.kallorna:
                uppdatera_lista(True)
                return
            self.byt_kalla(nyckel)
            if atgarder:
                self.stang_meny(meny)
            else:
                uppdatera_lista(andrat, folj_vald=True)

        def stang_webb(nyckel):
            self.stang_meny(meny)
            self.ta_bort_webb(nyckel)
            return "break"

        def andra_forhamtning(nyckel):
            nonlocal reglerat, i_dialog
            gom_menytips()
            if nyckel not in self.kallorna:
                uppdatera_lista(True)
                return
            reglerat = i_dialog = True
            reglage[nyckel].focus_force()
            try:
                self.vaxla_forbered_fonster(nyckel)
            finally:
                if self.meny == meny and nyckel in reglage:
                    reglage[nyckel].focus_force()
                i_dialog = False

        def rad_trycks(e):
            nonlocal klick_pa_rad, slapptid
            if slapptid is not None:
                meny.after_cancel(slapptid)
                slapptid = None
            klick_pa_rad = True

        def avsluta_radklick():
            nonlocal klick_pa_rad, slapptid, vantande_uppdatering
            slapptid = None
            klick_pa_rad = False
            uppdatering, vantande_uppdatering = vantande_uppdatering, None
            if uppdatering is not None:
                uppdatera_lista(*uppdatering)

        def rad_slapps(e):
            nonlocal slapptid
            if slapptid is None:
                # Låt Tk-knappen köra kommandot innan en rad kan byggas om.
                slapptid = meny.after_idle(avsluta_radklick)

        def radknapp(text, kommando, justering):
            knapp = tk.Button(rader, text=text, command=kommando, anchor=justering, bd=0,
                              padx=mellanrum, pady=round(self.s), bg=bg, fg=fg,
                              activebackground=tryckfarg, activeforeground=fg, cursor="hand2",
                              font=self.textfont, takefocus=True, highlightthickness=1,
                              highlightbackground=bg, highlightcolor="#8c8c8c")
            def aktivera(e):
                knapp.invoke()
                return "break"

            def flytta_radfokus(e):
                plats = knapp.grid_info()
                rad = plats["row"] + (1 if e.keysym == "Down" else -1)
                grannar = rader.grid_slaves(row=rad, column=plats["column"]) if rad >= 0 else ()
                if grannar:
                    grannar[0].focus_set()
                return "break"

            knapp.bind("<Return>", aktivera)
            knapp.bind("<Up>", flytta_radfokus)
            knapp.bind("<Down>", flytta_radfokus)
            knapp.bind("<ButtonPress-1>", rad_trycks)
            knapp.bind("<ButtonRelease-1>", rad_slapps)
            knapp.bind("<FocusIn>", lambda e: visa_rad(knapp))
            return knapp

        def visa_rad(knapp):
            yta.update_idletasks()
            hojd = rader.winfo_height()
            if knapp.winfo_exists() and hojd > yta.winfo_height():
                oversida, undersida = yta.yview()
                topp = knapp.winfo_y()
                botten = topp + knapp.winfo_height()
                if topp < oversida*hojd:
                    yta.yview_moveto(topp/hojd)
                elif botten > undersida*hojd:
                    yta.yview_moveto((botten-yta.winfo_height())/hojd)

        def rulla(e):
            if e.delta:
                yta.yview_scroll(-1 if e.delta > 0 else 1, "units")
            return "break"

        meny.bind("<MouseWheel>", rulla)

        def menyknapp(rad, etikett, kommando, tips, kolumn, radnr=0, vald=False):
            def aktivera():
                self.stang_meny(meny)
                kommando()
            knapp = tk.Button(rad, text=etikett, command=aktivera, bd=0, padx=2, pady=1,
                              bg=markering if vald else bg, fg=fg, activebackground=tryckfarg,
                              activeforeground=fg, highlightthickness=1, highlightbackground=bg,
                              highlightcolor="#8c8c8c", font=self.textfont, cursor="hand2")
            knapp.grid(row=radnr, column=kolumn, sticky="ew")
            rad.columnconfigure(kolumn, weight=1)
            def enter(e):
                knapp.invoke()
                return "break"
            knapp.bind("<Return>", enter)
            menytips_for(knapp, lambda: tips, fokustips=True)
            return knapp

        if atgarder:
            tk.Frame(ram, bg=kant, height=1).pack(fill="x", pady=2)
            transport = tk.Frame(ram, bg=bg)
            transport.pack(fill="x")
            spela = menyknapp(transport, "↺", lambda: self.spela_pausa(fran_borjan=True),
                              "Läs senaste från början", 0)
            if self.spelare.lage in ("spelar", "paus", "laddar"):
                for i, steg in enumerate((-10, 10), 1):
                    menyknapp(transport, f"{steg:+} s", lambda s=steg: self.spelare.hoppa(s),
                              "Bakåt 10 sekunder" if steg < 0 else "Framåt 10 sekunder", i)
            menyknapp(transport, "Auto ✓" if self.autoplay else "Auto ○", self.vaxla_autoplay,
                      "Slå av autoplay" if self.autoplay else "Slå på autoplay", 3)
            fartrad = tk.Frame(ram, bg=bg)
            fartrad.pack(fill="x")
            for i, fart in enumerate(HASTIGHETER):
                etikett = f"{fart:g}×".replace(".", ",")
                menyknapp(fartrad, etikett, lambda f=fart: self.valj_fart(f),
                          f"Uppläsningshastighet {etikett}", i%3, i//3, fart == self.spelare.fart)
            verktyg = tk.Frame(ram, bg=bg)
            verktyg.pack(fill="x")
            if self.vald in self._webbkallor:
                aktuell_webb = self.vald
                menyknapp(verktyg, "Stäng markering", lambda: self.ta_bort_webb(aktuell_webb),
                          "Ta bort markeringen och dess ljud", 0, 1).grid_configure(columnspan=5)
            for i, (etikett, kommando, tips) in enumerate((
                    ("Namn", self.vaxla_storlek, "Visa källnamnet" if self.kompakt else "Dölj källnamnet"),
                    ("Mapp", self.oppna_mappen, "Öppna textmappen"),
                    ("Hörn", self.till_hornet, "Flytta widgeten till hörnet"),
                    ("?", self.visa_hjalp, "Kortkommandon · F1"),
                    ("×", self.avsluta, "Avsluta widgeten"))):
                menyknapp(verktyg, etikett, kommando, tips, i)
            forbered = tk.Label(ram, bg=bg, fg="#c0c0c0", anchor="w", font=self.textfont)
            forbered.pack(fill="x")
            menytips_for(forbered, self.ljudstatus_text)

        def uppdatera_lista(andrad, folj_vald=False):
            nonlocal listade, visat_val, vantande_uppdatering
            if klick_pa_rad:
                andrad_nu, folj_nu = vantande_uppdatering or (False, False)
                vantande_uppdatering = (andrad or andrad_nu, folj_vald or folj_nu)
                return
            nya = tuple((n, self.namnen[n]) for n in self.sorterade_kallor())
            bygg_om = nya != listade or not rader.winfo_children()
            listade = nya
            folj_vald = folj_vald or self.vald != visat_val
            visat_val = self.vald
            if bygg_om:
                gom_menytips()
                rad_hade_fokus = meny.focus_displayof() in rader.winfo_children()
                if rad_hade_fokus:
                    meny.focus_set()
                for barn in rader.winfo_children():
                    barn.destroy()
                kallknappar.clear()
                reglage.clear()
                vanster = ikoner["fonster"].width() if listade else self.textfont.measure("Inga svar än")
                tecken = max(1, self.textfont.measure("0"))
                for i, (nyckel, namn) in enumerate(listade):
                    if self.textfont.measure(namn) > 24*tecken:
                        bas, avgransare, nummer = namn.rpartition(" · ")
                        slut = "…"
                        if avgransare and nummer.isdecimal():
                            namn, slut = bas, f"… · {nummer}"
                        while namn and self.textfont.measure(namn + slut) > 24*tecken:
                            namn = namn[:-1]
                        namn += slut
                    vanster = max(vanster, self.textfont.measure(namn))
                    kallknappar[nyckel] = radknapp(namn, lambda n=nyckel: valj(n), "w")
                    if nyckel in self._webbkallor:
                        kallknappar[nyckel].bind("<Delete>", lambda e, n=nyckel: stang_webb(n))
                        menytips_for(kallknappar[nyckel], lambda n=nyckel: f"{self.namnen[n]} · Del stänger markeringen")
                    reglage[nyckel] = radknapp("Av", lambda n=nyckel: andra_forhamtning(n), "center")
                    reglage[nyckel].configure(image=ikoner["av"], compound="none", padx=ikonmarginal)
                    menytips_for(reglage[nyckel],
                                  lambda n=nyckel: ("Förhämtning på · klicka för att slå av" if n in self.forbered_fonster
                                                    else "Förhämtning av · klicka för att slå på"),
                                  fokustips=True)
                    kallknappar[nyckel].grid(row=i, column=0, sticky="nsew")
                    reglage[nyckel].grid(row=i, column=1, padx=ikonmarginal, sticky="nsew")
                    for knapp in (kallknappar[nyckel], reglage[nyckel]):
                        knapp.bind("<Enter>", lambda e, n=nyckel: radhover(n), add="+")
                        knapp.bind("<Leave>", lambda e: radhover(None), add="+")
                if not listade:
                    tk.Label(rader, text="Inga svar än", bg=bg, fg=fg, anchor="w", font=self.textfont,
                             padx=mellanrum).grid(row=0, column=0, columnspan=2, sticky="ew")
                hoger = ikoner["hamta"].width() + 4*ikonmarginal+4
                bredder = (vanster+2*mellanrum+4, hoger)
                for kolumn, bredd in enumerate(bredder):
                    tabell.columnconfigure(kolumn, minsize=bredd)
                    rader.columnconfigure(kolumn, minsize=bredd)
                rader.update_idletasks()
                radhojd = max(k.winfo_reqheight() for k in rader.winfo_children())
                hojd = rader.winfo_reqheight()
                vishojd = min(hojd, 8*radhojd)
                yta.configure(width=sum(bredder), height=vishojd,
                              scrollregion=(0, 0, sum(bredder), hojd), yscrollincrement=radhojd)
                if vishojd < hojd:
                    rull.grid(row=2, column=2, sticky="ns")
                else:
                    rull.grid_remove()
                if rad_hade_fokus:
                    kallknappar.get(self.vald, meny).focus_set()
            if bygg_om or andrad or folj_vald:
                for nyckel in kallknappar:
                    pa = nyckel in self.forbered_fonster
                    reglage[nyckel].configure(text="På" if pa else "Av", image=ikoner["pa" if pa else "av"])
                    malarad(nyckel)
            placera_meny = bygg_om
            if atgarder:
                spellage = "normal" if self.har_svar() else "disabled"
                if spela.cget("state") != spellage:
                    spela.configure(state=spellage)
                text = self.ljudstatus_text().replace("Ljudförhämtning · ", "↓ ").replace("Ljudförhämtning av", "↓ Av")
                if forbered.cget("text") != text:
                    forbered.configure(text=text)
                    placera_meny = True
            if placera_meny:
                self.placera_popup(meny)
            if (bygg_om or folj_vald) and self.vald in kallknappar:
                visa_rad(kallknappar[self.vald])

        def stang_utan_fokus():
            nonlocal fokustid
            fokustid = None
            if not (i_dialog or klick_pa_rad) and (not via_hover or reglerat):
                fokus = meny.focus_displayof()
                if fokus is None or fokus.winfo_toplevel() != meny:
                    self.stang_meny(meny)

        def fokus_lamnar(e):
            nonlocal fokustid
            if self.meny == meny and fokustid is None:
                fokustid = meny.after_idle(stang_utan_fokus)

        meny.bind("<FocusOut>", fokus_lamnar)
        meny.bind("<Escape>", lambda e: self.stang_meny(meny))
        self._uppdatera_meny = uppdatera_lista
        uppdatera_lista(True)
        meny.deiconify()
        meny.lift()
        if via_hover:
            senaste = time.monotonic()

            def folj_pekaren():
                nonlocal senaste, pekartid
                pekartid = None
                if reglerat:
                    return
                px, py = self.rot.winfo_pointerxy()
                rx, ry = self.rot.winfo_rootx(), self.rot.winfo_rooty()
                mx, my = meny.winfo_rootx(), meny.winfo_rooty()
                pa_widget = self.knapp_vid(px-rx, py-ry) == "kalla"
                pa_meny = mx <= px < mx+meny.winfo_width() and my <= py < my+meny.winfo_height()
                nu = time.monotonic()
                if klick_pa_rad or pa_widget or pa_meny:
                    senaste = nu
                elif nu-senaste >= .28:
                    self.stang_meny(meny)
                    return
                pekartid = meny.after(50, folj_pekaren)

            pekartid = meny.after(50, folj_pekaren)
        else:
            kallknappar.get(self.vald, meny).focus_force()

    def stang_meny(self, meny):
        if meny == self.meny:
            self.meny = None
            self._uppdatera_meny = None
            meny.destroy()

    def oppna_mappen(self):
        las_upp.TEXTMAPP.mkdir(parents=True, exist_ok=True)
        os.startfile(las_upp.TEXTMAPP)

    def avsluta(self):
        self._stanger = True
        if self._tangenttrad:
            user32.PostThreadMessageW(self._tangenttrad, 0x0012, 0, 0)
        for tid in (self._uppdateringstid, self._overst_tid):
            if tid is not None:
                self.rot.after_cancel(tid)
        self.gom_tips()
        if self.meny is not None:
            self.stang_meny(self.meny)
        if self.terminalbevakare is not None:
            self.terminalbevakare.stang()
        for motor in self._webbspelare.values():
            motor.avsluta()
        self._claudespelare.avsluta()
        self.ta_emot_lyssnat()
        self.yta.stang()
        self.rot.destroy()

    def flytta_kontroll(self, x, y):
        flytta(self.rot, x, y)

    def till_hornet(self):
        _, _, h, b = arbetsyta(self.rot)
        self.flytta_kontroll(h - self.b - round(18 * self.s), b - self.h - round(42 * self.s))
        self.spara()

    def hall_inom_skarmen(self):
        v, t, h, b = arbetsyta(self.rot)
        x, y = self.rot.winfo_rootx(), self.rot.winfo_rooty()
        nx, ny = max(v, min(h - self.b, x)), max(t, min(b - self.h, y))
        if (x, y) != (nx, ny):
            self.flytta_kontroll(nx, ny)

    def placera(self):
        pos = self.sparat.get("pos")
        if isinstance(pos, list) and len(pos) == 2 and all(type(v) is int and abs(v) < 100_000 for v in pos):
            x, y = pos
            if "kompakt" not in self.sparat and self.kompakt:
                x += round((NORMAL.bredd-MINI.bredd)*self.s)
            self.flytta_kontroll(x, y)
        else:
            self.till_hornet()
        self.hall_inom_skarmen()

    def spelhjul(self, e):
        if e.delta and self.knapp_vid(e.x, e.y) == "spela":
            self.spelare.hoppa(10 if e.delta > 0 else -10)
            return "break"

    def valj_fart(self, fart):
        self.spelare.satt_fart(fart)
        self.spara()

    def vid_rorelse(self, e):
        if self.tryck is None:
            if self.handpekare:
                user32.SetCursor(self.handpekare)
            self.satt_hover(self.knapp_vid(e.x, e.y))

    def vid_tryck(self, e):
        self.gom_tips()
        self.tryck = (e.x_root, e.y_root, self.rot.winfo_rootx(), self.rot.winfo_rooty(), self.knapp_vid(e.x, e.y))
        self.rita_om()

    def vid_drag(self, e):
        if self.tryck is None:
            return
        x0, y0, wx, wy, _ = self.tryck
        if self.drar or abs(e.x_root - x0) + abs(e.y_root - y0) > round(4*self.s):
            if not self.drar:
                self.drar = True
                if self.meny is not None:
                    self.stang_meny(self.meny)
                self.underlag.configure(cursor="fleur")
                self.rot.configure(cursor="fleur")
                self.rita_om()
            self.flytta_kontroll(wx + e.x_root - x0, wy + e.y_root - y0)

    def vid_slapp(self, e):
        if self.tryck is None:
            return
        x0, y0, _, _, namn = self.tryck
        self.tryck = None
        drogs, self.drar = self.drar, False
        if drogs or abs(e.x_root - x0) + abs(e.y_root - y0) > round(4*self.s):
            self.underlag.configure(cursor="hand2")
            self.rot.configure(cursor="hand2")
            self.skala_om()
            self.hall_inom_skarmen()
            self.spara()
        elif namn == self.knapp_vid(e.x, e.y):
            if namn == "kalla":
                andrade = self.hamta_kallor()
                self.byt_kalla()
                if self.meny is None:
                    self.oppna_meny(self.rot.winfo_rootx(), self.rot.winfo_rooty() + self.h)
                elif self._uppdatera_meny is not None:
                    self._uppdatera_meny(andrade, folj_vald=True)
            elif namn == "spela":
                self.spela_pausa()
            elif namn == "stoppa":
                self.stoppa_upplasning()
            if self.hover and self.hover != "kalla" and self.meny is None:
                self._tipstid = self.rot.after(450, lambda: self.visa_tips(self.hover))
        self.rita_om()

    def spela_pausa(self, fran_borjan=False):
        vald = self.vald
        self.hamta_kallor()
        if vald is not None and vald != self.vald:
            return
        lage, spelad = self.spelare.status()
        if not fran_borjan and spelad == self.vald and lage in ("laddar", "spelar", "paus"):
            self.spelare.vaxla_paus()
            return
        kalla = self.kallorna.get(self.vald)
        if kalla is None or kalla.andringstid == 0:
            return
        begaran = self._ljudbegaranden.get(self.vald)
        if begaran is None or begaran.andringstid != kalla.andringstid:
            begaran = self.las_ljudbegaran(self.vald, kalla)
        if begaran is not None:
            if fran_borjan:
                self.spelare.glom_position(self.vald)
            self.starta_upplasning(begaran)

    def las_ljudbegaran(self, nyckel, kalla):
        if nyckel in self._webbtexter:
            return self._webbtexter[nyckel]
        try:
            with kalla.fil.open(encoding="utf-8") as strom:
                text, mtime = strom.read(), os.fstat(strom.fileno()).st_mtime
        except (OSError, UnicodeError) as fel:
            if nyckel == self.vald and self._lasfel != nyckel:
                las_upp.logga(f"Kunde inte läsa svaret: {fel!r}")
        else:
            if text.strip():
                if nyckel == self.vald:
                    self._lasfel = None
                return Ljudbegaran(nyckel, mtime, text)
        if nyckel == self.vald:
            self._lasfel = nyckel
        return None

    def starta_upplasning(self, begaran):
        self._auto_ko = None
        self._spelad_version = begaran.kalla, begaran.andringstid
        self.gom_tips()
        self.spelare.starta(begaran.text, begaran.kalla, begaran.andringstid)


AKTIVERA = None

if __name__ == "__main__":
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateEventW.argtypes = (ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR)
    kernel.CreateEventW.restype = wintypes.HANDLE
    kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    kernel.SetEvent.argtypes = (wintypes.HANDLE,)
    AKTIVERA = kernel.CreateEventW(None, False, False, "Local\\ClaudeReaderAktivera")
    if en_instans():
        try:
            bevakare = terminal.Terminalbevakare(terminal.FLIKMINNE) if terminal.BRYGGA.is_file() else None
            Kontroll(bevakare).rot.mainloop()
        except Exception as fel:
            las_upp.logga(f"Kontrollen kunde inte starta: {fel!r}")
            if "--bakgrund" not in sys.argv:
                user32.MessageBoxW(None, "Uppläsningen kunde inte starta. Se las_upp.log i hooks.",
                                   "Claude Reader", 0x10)
            sys.exit(1)
    elif AKTIVERA and "--bakgrund" not in sys.argv:
        kernel.SetEvent(AKTIVERA)
