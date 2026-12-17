"""On-demand selection capture. No keyboard hooks, clipboard access or text files."""

import ctypes
import subprocess
import threading
from ctypes import wintypes as w
from pathlib import Path


BRIDGE = Path(__file__).with_name("SelectionBridge.exe")
LIMIT = 200_000


class _GuiInfo(ctypes.Structure):
    _fields_ = [("size", w.DWORD), ("flags", w.DWORD), ("active", w.HWND), ("focus", w.HWND),
                ("capture", w.HWND), ("menu", w.HWND), ("move", w.HWND), ("caret", w.HWND),
                ("rect", w.RECT)]


_user = ctypes.WinDLL("user32")
_user.GetGUIThreadInfo.argtypes = (w.DWORD, ctypes.POINTER(_GuiInfo))
_user.GetForegroundWindow.restype = w.HWND


def foreground():
    info = _GuiInfo(ctypes.sizeof(_GuiInfo))
    if (_user.GetGUIThreadInfo(0, ctypes.byref(info)) and info.active
            and info.active == _user.GetForegroundWindow()):
        return info.active, info.focus or 0
    return None


def capture(target):
    try:
        result = subprocess.run([str(BRIDGE), *map(str, target)], timeout=2.5,
                                stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        if result.returncode:
            return {1: "empty", 2: "protected", 3: "long", 4: "changed"}.get(result.returncode, "unavailable"), ""
        text = result.stdout.decode("utf-8")
    except (OSError, UnicodeError, subprocess.TimeoutExpired):
        return "unavailable", ""
    if len(text) > LIMIT:
        return "long", ""
    return ("ok", text) if text.strip() else ("empty", "")


class Reader:
    """Run at most one UI Automation client and coalesce repeated requests."""

    def __init__(self):
        self._lock = threading.Lock()
        self._pending = self._result = None
        self._serial = 0
        self._closed = False
        self.busy = False

    def request(self):
        with self._lock:
            if self._closed:
                return
            self._serial += 1
            self._result = None
            self._pending = self._serial, foreground()
            if not self.busy:
                self.busy = True
                threading.Thread(target=self._work, name="Read selection", daemon=True).start()

    def _work(self):
        while True:
            with self._lock:
                if self._pending is None:
                    self.busy = False
                    return
                (serial, target), self._pending = self._pending, None
            result = capture(target) if target else ("empty", "")
            with self._lock:
                if serial == self._serial:
                    self._result = target, result

    def take(self):
        with self._lock:
            if self._result is not None:
                (target, result), self._result = self._result, None
                if result[0] != "changed" and (not target or foreground() == target):
                    return result
        return None

    def cancel(self, *, close=False):
        with self._lock:
            self._serial += 1
            self._pending = self._result = None
            self._closed |= close

    def close(self):
        self.cancel(close=True)
