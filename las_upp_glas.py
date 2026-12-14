"""Svart kontrollyta med kantutjämnad text och genomskinliga hörn."""

import ctypes
import math
import struct
import zlib
from base64 import b64encode
from ctypes import wintypes as w
from functools import lru_cache
from typing import NamedTuple

HOJD = 28


class Reglagematt(NamedTuple):
    bredd: int
    kallans_hoger: int
    spelas_hoger: int

    @property
    def mittpunkter(self):
        return (self.kallans_hoger / 2, (self.kallans_hoger + self.spelas_hoger) / 2,
                (self.spelas_hoger + self.bredd) / 2 - 1)


NORMAL = Reglagematt(126, 75, 101)
MINI = Reglagematt(74, 24, 49)


class Visning(NamedTuple):
    namn: str
    lage: str
    kan_spela: bool
    kan_stoppa: bool
    hover: str | None
    tryckt: str | None = None


def _funktion(dll, namn, retur, *argument):
    funktion = getattr(dll, namn)
    funktion.restype, funktion.argtypes = retur, argument
    return funktion


u, g = ctypes.windll.user32, ctypes.windll.gdi32
H, INT, PTR, P = w.HANDLE, ctypes.c_int, ctypes.c_void_p, ctypes.POINTER
_funktion(u, "GetWindowLongW", w.LONG, H, INT)
_funktion(u, "SetWindowLongW", w.LONG, H, INT, w.LONG)
_funktion(u, "DrawTextW", INT, H, w.LPCWSTR, INT, P(w.RECT), w.UINT)
_funktion(g, "CreateCompatibleDC", H, H)
_funktion(g, "DeleteDC", w.BOOL, H)
_funktion(g, "DeleteObject", w.BOOL, H)
_funktion(g, "CreateRoundRectRgn", H, INT, INT, INT, INT, INT, INT)
_funktion(u, "SetWindowRgn", INT, H, H, w.BOOL)
_funktion(g, "SelectObject", H, H, H)
_funktion(g, "CreateDIBSection", H, H, PTR, w.UINT, P(PTR), H, w.DWORD)
_funktion(g, "CreateFontW", H, INT, INT, INT, INT, INT, *((w.DWORD,) * 8), w.LPCWSTR)
_funktion(g, "SetTextColor", w.DWORD, H, w.DWORD)
_funktion(g, "SetBkMode", INT, H, INT)
_funktion(g, "GetTextExtentPoint32W", w.BOOL, H, w.LPCWSTR, INT, P(w.SIZE))


class Blandning(ctypes.Structure):
    _fields_ = [(namn, w.BYTE) for namn in ("operation", "flaggor", "opacitet", "alpha")]


_funktion(u, "UpdateLayeredWindow", w.BOOL, H, H, P(w.POINT), P(w.SIZE), H, P(w.POINT),
          w.DWORD, P(Blandning), w.DWORD)


def runda_popup(handtag, bredd, hojd, radie):
    diameter = min(bredd, hojd, 2*radie)
    if diameter <= 1:
        return
    omrade = g.CreateRoundRectRgn(0, 0, bredd+1, hojd+1, diameter, diameter)
    if omrade and not u.SetWindowRgn(handtag, omrade, True):
        g.DeleteObject(omrade)


class Bildyta:
    def __init__(self, bredd, hojd):
        self.langd = bredd * hojd * 4
        self.dc = g.CreateCompatibleDC(None)
        if not self.dc:
            raise OSError("Kunde inte skapa en bildyta för kontrollen")
        # 32-bitars DIB med första raden högst upp.
        info = (w.DWORD * 10)(40, bredd, -hojd, 32 << 16 | 1, 0, self.langd, 0, 0, 0, 0)
        self.data = PTR()
        self.bmp = g.CreateDIBSection(self.dc, info, 0, ctypes.byref(self.data), None, 0)
        if not self.bmp:
            g.DeleteDC(self.dc)
            raise OSError("Kunde inte skapa kontrollens bildminne")
        self.tidigare = g.SelectObject(self.dc, self.bmp)

    def las(self):
        return ctypes.string_at(self.data, self.langd)

    def stang(self):
        g.SelectObject(self.dc, self.tidigare)
        g.DeleteObject(self.bmp)
        g.DeleteDC(self.dc)


def _kapsel(bredd, hojd, skala):
    bild = bytearray(bredd*hojd*4)
    r = hojd / 2
    for y in range(hojd):
        for x in range(bredd):
            dx = x+.5 - min(bredd-r, max(r, x+.5))
            djup = r-math.hypot(dx, y+.5-r)
            tackning = max(0, min(1, djup))
            kant = max(0, min(1, 1.65-djup/skala))
            ton = round((3 + (67-27*y/hojd)*kant)*tackning)
            i = (y*bredd+x)*4
            bild[i:i+4] = ton, ton, ton, round(255*tackning)
    return bild


def _rita_mask(bild, mask, ton):
    for i, a in mask:
        rest = 1-a
        v = round(ton*a + bild[i]*rest)
        bild[i:i+4] = v, v, v, round(255*a + bild[i+3]*rest)


def _linje(x, y, ax, ay, bx, by):
    dx, dy = bx-ax, by-ay
    t = min(1, max(0, ((x-ax)*dx+(y-ay)*dy)/(dx*dx+dy*dy)))
    return math.hypot(x-ax-t*dx, y-ay-t*dy)


def _rundruta(x, y, halvb, halvh, radie):
    dx, dy = abs(x)-halvb+radie, abs(y)-halvh+radie
    return math.hypot(max(0, dx), max(0, dy)) + min(0, max(dx, dy)) - radie


def _menyform(motiv, x, y):
    if motiv == "fonster":
        skarm = abs(_rundruta(x, y+1.6, 5.2, 3.4, 1.25))-.56
        fot = min(_linje(x,y,0,2,0,4.7), _linje(x,y,-2.4,4.7,2.4,4.7))-.56
        return min(skarm, fot)
    if motiv == "hamta":
        streck = ((0,-5,0,1.3), (-2.4,-1.2,0,1.3), (0,1.3,2.4,-1.2),
                  (-4.65,2.35,-4.65,4.55), (-4.65,4.55,4.65,4.55), (4.65,4.55,4.65,2.35))
        return min(_linje(x,y,*segment) for segment in streck)-.58
    ruta = _rundruta(x, y, 4.65, 4.65, 1.55)
    if motiv == "av":
        return abs(ruta)-.55
    bock = min(_linje(x,y,-2.1,.1,-.55,1.65), _linje(x,y,-.55,1.65,2.35,-1.8))
    return max(ruta, .67-bock)


@lru_cache(maxsize=24)
def menyikon_data(motiv, skala, farg):
    """Tk PhotoImage läser den lilla ikonen som PNG med alfakanal."""
    sida = max(1, round(14*skala))
    rgb = bytes.fromhex(farg.lstrip("#"))
    rader = bytearray()
    for y in range(sida):
        rader.append(0)
        for x in range(sida):
            avstand = _menyform(motiv, (x+.5-sida/2)/skala, (y+.5-sida/2)/skala)
            a = round(255*max(0, min(1, .5-avstand*skala)))
            rader.extend((*rgb, a))

    def png_del(typ, data):
        return struct.pack(">I", len(data)) + typ + data + struct.pack(">I", zlib.crc32(typ+data))

    huvud = struct.pack(">IIBBBBB", sida, sida, 8, 6, 0, 0, 0)
    return b64encode(b"\x89PNG\r\n\x1a\n" + png_del(b"IHDR", huvud)
                     + png_del(b"IDAT", zlib.compress(rader)) + png_del(b"IEND", b""))


def _symbol(typ, x, y):
    if typ == "v":
        return min(_linje(x,y,-2.3,-1,0,1.3), _linje(x,y,0,1.3,2.3,-1)) - .68
    if typ == "spelar":
        return max(abs(abs(x)-1.9)-.87, abs(y)-4.25)
    if typ == "stoppa":
        return math.hypot(max(abs(x)-2.85, 0), max(abs(y)-2.85, 0)) - .8
    if typ == "laddar":
        return math.hypot(min(abs(x+3.5), abs(x), abs(x-3.5)), y) - .95
    if typ == "fel":
        return min(max(abs(x)-.85, abs(y+1.5)-2.45), math.hypot(x,y-3) - .92)
    return max(-x-2.7, (x + abs(y)*1.44-4.7)/1.75)


@lru_cache(maxsize=160)
def _symbolmask(typ, s, bredd, hojd, placering):
    cx, cy = placering*s, hojd/2
    mask = []
    for y in range(max(0, int(cy-6*s)), min(hojd, math.ceil(cy+6*s))):
        for x in range(max(0, int(cx-6*s)), min(bredd, math.ceil(cx+6*s))):
            avstand = _symbol(typ, (x+.5-cx)/s, (y+.5-cy)/s)
            a = max(0, min(1, .5-avstand*s))
            if a:
                mask.append(((y*bredd+x)*4, a))
    return mask


@lru_cache(maxsize=24)
def _hovermask(bredd, hojd, skala, vanster, hoger):
    r = min(9*skala, (hoger-vanster)/2)
    cy = hojd/2
    mask = []
    for y in range(max(0, int(cy-r)), min(hojd, math.ceil(cy+r))):
        for x in range(max(0, int(vanster)), min(bredd, math.ceil(hoger))):
            dx = x+.5-min(hoger-r, max(vanster+r, x+.5))
            a = max(0, min(1, r-math.hypot(dx, y+.5-cy)+.5))
            if a:
                mask.append(((y*bredd+x)*4, a))
    return mask


class Kontrollyta:
    def __init__(self, handtag):
        self.handtag = handtag
        self.bild = self.textyta = self.font = None
        self.blandning = Blandning(0, 0, 255, 1)
        stil = u.GetWindowLongW(handtag, -20)
        u.SetWindowLongW(handtag, -20, stil | 0x80000)  # WS_EX_LAYERED

    def passa(self, matt, skala):
        self.stang()
        self.matt, self.s = matt, skala
        self.b, self.h = round(matt.bredd*skala), round(HOJD*skala)
        self.tidigare = self.text = None
        self.bas = _kapsel(self.b, self.h, skala)
        for y in range(round(9*skala), round(19*skala)):
            i = (y*self.b+round(matt.kallans_hoger*skala))*4
            self.bas[i:i+3] = (38, 38, 38)
        try:
            self.bild = Bildyta(self.b, self.h)
            if matt == NORMAL:
                self.textyta = Bildyta(self.b, self.h)
                self.font = g.CreateFontW(-round(11.5*skala), 0, 0, 0, 500, 0, 0, 0, 1, 0, 0, 4, 0, "Segoe UI")
                self.gammal_font = g.SelectObject(self.textyta.dc, self.font) if self.font else None
                g.SetTextColor(self.textyta.dc, 0xffffff)
                g.SetBkMode(self.textyta.dc, 1)
        except Exception:
            self.stang()
            raise

    def stang(self):
        if self.font:
            if self.gammal_font:
                g.SelectObject(self.textyta.dc, self.gammal_font)
            g.DeleteObject(self.font)
        for yta in (self.textyta, self.bild):
            if yta:
                yta.stang()
        self.bild = self.textyta = self.font = None

    def textbredd(self, text):
        storlek = w.SIZE()
        g.GetTextExtentPoint32W(self.textyta.dc, text, len(text.encode("utf-16-le"))//2, ctypes.byref(storlek))
        return storlek.cx

    def _textmask(self, namn):
        if self.text is None or self.text[0] != namn:
            yta = self.textyta
            ctypes.memset(yta.data, 0, yta.langd)
            ram = w.RECT(round(14*self.s), 0, round(64*self.s), self.h)
            u.DrawTextW(yta.dc, namn, -1, ctypes.byref(ram), 0x8824)
            g.GdiFlush()
            mask = [(4*i, v/255) for i, v in enumerate(yta.las()[::4]) if v]
            self.text = namn, mask
        return self.text[1]

    def visa(self, visning):
        if visning == self.tidigare:
            return
        bild = self.bas.copy()
        vald_knapp = visning.tryckt or visning.hover
        if vald_knapp == "kalla" or (vald_knapp == "spela" and visning.kan_spela) or (
                vald_knapp == "stoppa" and visning.kan_stoppa):
            mitten = self.matt.kallans_hoger
            tredje = self.matt.spelas_hoger
            vanster, hoger = {
                "kalla": (3, mitten-2),
                "spela": (mitten+2, tredje-2),
                "stoppa": (tredje+2, self.matt.bredd-3),
            }[vald_knapp]
            mask = _hovermask(self.b, self.h, self.s, vanster*self.s, hoger*self.s)
            _rita_mask(bild, mask, 45 if visning.tryckt else 29)

        def ton(knapp, aktiv):
            if not aktiv:
                return 107
            if visning.tryckt == knapp:
                return 220
            return 255 if visning.hover == knapp else 239

        if self.matt == NORMAL:
            _rita_mask(bild, self._textmask(visning.namn), ton("kalla", True))
        kallmitt, spelmitt, stoppmitt = self.matt.mittpunkter
        if self.matt == NORMAL:
            kallmitt = self.matt.kallans_hoger-6.5
        symboler = [
            ("v", kallmitt, ton("kalla", True)),
            (visning.lage, spelmitt, ton("spela", visning.kan_spela)),
            ("stoppa", stoppmitt, ton("stoppa", visning.kan_stoppa)),
        ]
        for typ, x, ljus in symboler:
            _rita_mask(bild, _symbolmask(typ, self.s, self.b, self.h, x), ljus)
        ctypes.memmove(self.bild.data, bytes(bild), len(bild))
        if not u.UpdateLayeredWindow(self.handtag, None, None, ctypes.byref(w.SIZE(self.b,self.h)),
                                     self.bild.dc, ctypes.byref(w.POINT(0,0)), 0, ctypes.byref(self.blandning), 2):
            raise OSError("Windows kunde inte visa kontrollen")
        self.tidigare = visning
