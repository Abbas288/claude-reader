"""Claude Codes Stop-hook sparar senaste svaret lokalt. Spelaren sköter talsyntes och ljud."""
import asyncio
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import textwrap
import time
from pathlib import Path
from contextlib import asynccontextmanager
from contextvars import ContextVar

import las_upp_terminal as terminal

ROST = "sv-SE-SofieNeural"
MAPP = Path(__file__).resolve().parent
TEXTMAPP = Path.home() / "Desktop" / "Uppläsning"
KOMMANDO = MAPP / "las_upp.kommando"
LOGG = MAPP / "las_upp.log"
TMP = Path(tempfile.gettempdir()) / "claude_las_upp"
MAX_BITLANGD = 850
_rostsession = ContextVar("rostsession", default=None)


def logga(meddelande):
    try:
        if LOGG.exists() and LOGG.stat().st_size > 200_000:
            LOGG.unlink()
        with LOGG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')} {meddelande}\n")
    except OSError:
        pass


# --- hämta sista svaret och fönstrets namn ----------------------------------

def las_rader(sokvag):
    try:
        return Path(sokvag).read_text(encoding="utf-8", errors="replace").splitlines()
    except (OSError, TypeError):
        return []


def sista_svaret(rader):
    """Texten efter sista verktygsanropet i den sista assistentturen."""
    delar = []
    for rad in reversed(rader):
        try:
            post = json.loads(rad)
        except ValueError:
            continue
        if not isinstance(post, dict):
            continue
        typ = post.get("type")
        if typ not in ("assistant", "user") or post.get("isSidechain"):
            continue
        if typ == "user":
            break
        meddelande = post.get("message")
        innehall = meddelande.get("content") if isinstance(meddelande, dict) else None
        if not isinstance(innehall, list):
            continue
        if any(isinstance(b, dict) and b.get("type") == "tool_use" for b in innehall):
            break
        text = "\n".join(b["text"] for b in innehall if isinstance(b, dict)
                         and b.get("type") == "text" and isinstance(b.get("text"), str))
        if text.strip():
            delar.append(text)
    return "\n\n".join(reversed(delar))


def hamta_svar(indata):
    text = indata.get("last_assistant_message")
    if isinstance(text, str) and text.strip():
        return text
    sokvag = indata.get("transcript_path")
    if not isinstance(sokvag, str) or not sokvag:
        return ""
    for forsok in range(4):
        rader = las_rader(sokvag)
        text = sista_svaret(rader)
        if text.strip():
            indata["_upplasning_rader"] = rader
            return text
        if forsok < 3:
            time.sleep(0.15)
    return ""


def fonster_namn(indata):
    rader = indata.pop("_upplasning_rader", None)
    if not isinstance(rader, list):
        rader = las_rader(indata.get("transcript_path"))
    for rad in reversed(rader):
        if '"customTitle"' in rad:
            try:
                post = json.loads(rad)
            except ValueError:
                continue
            titel = post.get("customTitle") if isinstance(post, dict) else None
            if isinstance(titel, str) and titel.strip():
                return filnamn(titel)
    cwd = indata.get("cwd")
    if not isinstance(cwd, str) or not cwd:
        cwd = os.getcwd()
    kurs = re.search(r"\d?dv\d{3}", cwd, re.I)
    return kurs.group(0).lower() if kurs else filnamn(Path(cwd).name or "claude")


def filnamn(namn):
    namn = re.sub(r"[^\w\- åäöÅÄÖ]", "", namn).strip()
    namn = namn[:40].rstrip() or "claude"
    if re.fullmatch(r"CON|PRN|AUX|NUL|(?:COM|LPT)[1-9¹²³]", namn, flags=re.I):
        namn = "_" + namn
    return namn


def kallfil(indata):
    namn = fonster_namn(indata)
    nyckel = sessionsnyckel(indata)
    return TEXTMAPP / f"{namn + '--' + nyckel if nyckel else namn}.txt"


def sessionsnyckel(indata):
    session = indata.get("session_id")
    if not isinstance(session, str) or not session.strip():
        sokvag = indata.get("transcript_path")
        session = os.path.normcase(os.path.abspath(sokvag)) if isinstance(sokvag, str) and sokvag else ""
    return hashlib.sha256(session.encode("utf-8")).hexdigest()[:24] if session else ""


def spara_svar(indata, text, flik):
    TEXTMAPP.mkdir(parents=True, exist_ok=True)
    fil = terminal.arbetsfil(TEXTMAPP, flik) if flik else kallfil(indata)
    if flik:
        import msvcrt
        session = terminal.sessionsfil(flik)
        session.parent.mkdir(parents=True, exist_ok=True)
        with session.with_suffix(".lock").open("a+b") as las:
            las.seek(0)
            for forsok in range(40):
                try:
                    msvcrt.locking(las.fileno(), msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if forsok == 39:
                        fil = kallfil(indata)
                        skriv_atomiskt(fil, text + "\n")
                        return fil
                    time.sleep(.015)
            # Ta bort föregående bindning före publicering så även ett avbrott är entydigt.
            session.unlink(missing_ok=True)
            skriv_atomiskt(fil, text + "\n")
            nyckel = sessionsnyckel(indata)
            if nyckel:
                skriv_atomiskt(session, nyckel)
        return fil
    skriv_atomiskt(fil, text + "\n")
    return fil


# --- gör texten talbar ------------------------------------------------------

FORKORTNINGAR = {"t.ex.": "till exempel", "bl.a.": "bland annat", "dvs.": "det vill säga",
                 "osv.": "och så vidare", "m.m.": "med mera", "s.k.": "så kallad"}


def _kod(m):
    innehall = m.group(1).strip()
    if " " in innehall and re.search(r"[\\/~]|--", innehall):
        return "kommandot i texten"
    if "/" in innehall or "\\" in innehall:              # sökväg: bara filnamnet
        innehall = re.split(r"[\\/]", innehall.rstrip("/\\"))[-1]
    return re.sub(r"^([\w-]+)\.(md|png|svg|py|pyw|sql|json|txt|pdf|html|docx|drawio)$", r"\1", innehall)


def _tabellrad(rad):
    celler = [c.strip() for c in rad.strip().strip("|").split("|")]
    celler = [c for c in celler if c and c not in ("–", "-")]
    if not celler:
        return ""
    return celler[0] + (": " + ", ".join(celler[1:]) if len(celler) > 1 else "")


def talbar(text):
    """Markdown till text som låter naturlig uppläst."""
    text = re.sub(r"```.*?```", "\n\nKodexemplet finns i texten.\n\n", text, flags=re.S)
    text = re.sub(r"<!--.*?-->|</?[A-Za-z][\w:-]*(?:\s+[^<>\n]*)?\s*/?>", " ", text, flags=re.S)
    rader = text.splitlines()
    ut = []
    foregaende_prosa = False
    for i, rad in enumerate(rader):
        s = rad.strip()
        prosa = bool(s) and not re.match(r"^(?:[#>|]|[-*+]\s|\d+[.)]\s|[-=*_ ]{3,}$)", s)
        fortsattning = prosa and foregaende_prosa
        foregaende_prosa = prosa and not rad.endswith(("  ", "\\"))
        nasta = rader[i + 1].strip() if i + 1 < len(rader) else ""
        if re.fullmatch(r"\|?[\s:|-]*-{3,}[\s:|-]*", s):
            continue                                       # tabellens avgränsare
        if s.startswith("|"):
            if re.fullmatch(r"\|?[\s:|-]*-{3,}[\s:|-]*", nasta):
                continue                                   # tabellens rubrikrad
            s = _tabellrad(s)
        if re.fullmatch(r"[-=*_ ]{3,}", s):
            continue
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^[-*+]\s+", "", s)
        s = re.sub(r"^>\s?", "", s)
        if fortsattning:
            ut[-1] += " " + s
        else:
            ut.append(s)
    text = "\n".join(ut)

    text = re.sub(r"`([^`\n]+)`", _kod, text)
    text = re.sub(r"!?\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", " ", text)
    text = re.sub(r"[A-Za-z]:\\\S+", " ", text)
    text = re.sub(r"(?<=\d)(?:\*|[ \t]+\*[ \t]+)(?=\d)", " gånger ", text)
    text = re.sub(r"\*{1,3}([^*\n]+)\*{1,3}", r"\1", text)
    text = text.replace("**", "").replace("`", "")
    jamforelser = {"<": "mindre än", ">": "större än", "<=": "högst", ">=": "minst"}
    text = re.sub(r"(?<=\d)\s*([<>]=?)\s*(?=\d)", lambda m: f" {jamforelser[m[1]]} ", text)
    text = re.sub(r"(\d)\s*–\s*(\d)", r"\1 till \2", text)
    text = re.sub(r"\bs\.\s*(\d)", r"sidan \1", text)
    for kort, lang in FORKORTNINGAR.items():
        text = text.replace(kort, lang)
    for tecken, ord_ in (("→", " till "), ("≥", " minst "), ("≤", " högst "), ("×", " gånger "),
                         ("–", ", "), ("—", ", "), ("Σ", " summan av "), ("…", "...")):
        text = text.replace(tecken, ord_)
    text = re.sub(r"[\U0001F000-\U0001FAFF☀-➿]", "", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r" +([.,:;!?])", r"\1", text)

    rader = []
    for rad in text.splitlines():                          # varje rad blir en hel mening
        rad = rad.strip()
        if rad and rad[-1] not in ".!?:;,":
            rad += "."
        rader.append(rad)
    text = "\n".join(rader)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def dela_upp(text, maxlangd=MAX_BITLANGD):
    """Fyll ljudklippen över styckegränser och behåll meningarnas skiljetecken."""
    bitar = []
    nu = ""
    for mening in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        startgrans = min(180, maxlangd)
        if not bitar and not nu and len(mening) > startgrans and startgrans > 0:
            bryt = mening.rfind(" ", 0, startgrans + 1)
            if bryt < 1:
                bryt = startgrans
            bitar.append(mening[:bryt])
            mening = mening[bryt:].lstrip()
        for delmening in textwrap.wrap(mening, maxlangd, break_on_hyphens=False):
            grans = maxlangd if bitar else min(180, maxlangd)
            if nu and len(nu) + 1 + len(delmening) > grans:
                bitar.append(nu)
                nu = ""
            nu = f"{nu} {delmening}" if nu else delmening
    if nu:
        bitar.append(nu)
    # Ett kortare andra klipp hinner oftare bli klart medan det första spelas.
    if len(bitar) >= 2 and len(bitar[1]) > 420:
        andra = bitar[1]
        mellanrum = list(re.finditer(r"(?<=[.!?]) ", andra[:421]))
        bryt = mellanrum[-1].start() if mellanrum else andra.rfind(" ", 0, 421)
        if bryt < 1:
            bryt = 420
        bitar[1:2] = [andra[:bryt], andra[bryt:].lstrip()]
    return bitar


# --- talsyntes och uppspelning (används av kontrollen) ----------------------

class Pipersvar:
    """En Piper-process som matas med ett JSON-objekt per ljudklipp."""

    def __init__(self):
        self.process = None
        self.reserv = False
        self.tillat_edge = True

    async def stang(self):
        if self.process is not None:
            if self.process.returncode is None:
                self.process.kill()
            await self.process.wait()
            self.process = None

    async def skriv(self, text, mp3):
        if self.process is None:
            rot = Path(os.environ["LOCALAPPDATA"]) / "Claude-uppläsning" / "piper-nst" / "piper"
            self.process = await asyncio.create_subprocess_exec(
                str(rot / "piper.exe"), "--model", "../sv_SE-nst-medium.onnx",
                "--espeak_data", "espeak-ng-data", "--json-input", "--output_dir", ".",
                cwd=rot, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
        wav = mp3.resolve().with_suffix(".wav")
        try:
            rad = json.dumps({"text": text, "output_file": str(wav)})
            self.process.stdin.write((rad + "\n").encode())
            await self.process.stdin.drain()
            if not await self.process.stdout.readline() or not wav.is_file():
                raise RuntimeError("Piper lämnade inget ljudklipp")
            kodare = await asyncio.create_subprocess_exec(
                "ffmpeg", "-nostdin", "-loglevel", "error", "-y", "-i", str(wav), "-ac", "1",
                "-ar", "24000", "-b:a", "48k", "-write_xing", "0", "-id3v2_version", "0", str(mp3),
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                if await kodare.wait() or not mp3.stat().st_size:
                    raise RuntimeError("Ljudkonverteringen misslyckades")
            finally:
                if kodare.returncode is None:
                    kodare.kill()
                    await kodare.wait()
        finally:
            wav.unlink(missing_ok=True)


@asynccontextmanager
async def rostsession():
    session = Pipersvar()
    token = _rostsession.set(session)
    try:
        yield session
    finally:
        _rostsession.reset(token)
        await session.stang()


async def edge_tal(text, mp3):
    import edge_tts
    await edge_tts.Communicate(text, ROST, max_retries=0).save(str(mp3))


async def syntetisera(text, mp3):
    session = _rostsession.get()
    if session is None:
        async with rostsession():
            return await syntetisera(text, mp3)
    if not session.reserv:
        try:
            await asyncio.wait_for(session.skriv(text, mp3), timeout=10 + len(text)/35)
            return
        except (OSError, RuntimeError, TimeoutError):
            if not session.tillat_edge:
                raise RuntimeError('Lokal uppläsning misslyckades. Reservröst är av för markeringen.')
            session.reserv = True
            await session.stang()
    await edge_tal(text, mp3)


def mci(kommando):
    from ctypes import create_unicode_buffer, windll
    buf = create_unicode_buffer(256)
    fel = windll.winmm.mciSendStringW(kommando, buf, 254, 0)
    if fel:
        raise RuntimeError(f"MCI-fel {fel}: {kommando}")
    return buf.value


# --- huvudprogram -----------------------------------------------------------

def skriv_atomiskt(fil, text):
    strom = tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", newline="\n", delete=False,
                                        dir=fil.parent, prefix=f".{fil.stem}.", suffix=".tmp")
    tmp = Path(strom.name)
    try:
        with strom:
            strom.write(text)
        for forsok in range(3):
            try:
                os.replace(tmp, fil)
                return
            except PermissionError:
                if forsok == 2:
                    raise
                time.sleep(0.02)
    finally:
        tmp.unlink(missing_ok=True)


def main():
    args = sys.argv[1:]
    if args[:1] == ["--stopp"]:
        skriv_atomiskt(KOMMANDO, "stopp")
        return

    try:
        indata = json.loads(sys.stdin.buffer.read().decode("utf-8") or "{}")
    except ValueError:
        indata = {}
    if not isinstance(indata, dict):
        indata = {}
    text = hamta_svar(indata)
    if args[:1] == ["--visa"]:
        sys.stdout.buffer.write((talbar(text) + "\n").encode("utf-8"))
        return
    text = talbar(text)
    if not text:
        return
    spara_svar(indata, text, terminal.befintlig_flik())


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        logga(f"fel: {e!r}")
