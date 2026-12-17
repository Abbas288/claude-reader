import os
import subprocess
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from test_support import gui, stage


class NativeSelection(unittest.TestCase):
    def test_windows_selection_with_hidden_controls(self):
        framework = Path(os.environ["WINDIR"]) / "Microsoft.NET/Framework64/v4.0.30319"
        libraries = ("UIAutomationClient", "UIAutomationTypes", "WindowsBase",
                     "PresentationCore", "PresentationFramework")
        with tempfile.TemporaryDirectory() as folder:
            fixture = Path(folder) / "SelectionFixture.exe"
            command = [framework / "csc.exe", "/nologo", "/codepage:65001", "/main:SelectionFixture", "/reference:System.Xaml.dll",
                       f"/out:{fixture}", *(f"/reference:{framework}/WPF/{name}.dll" for name in libraries),
                       stage / "tests/SelectionFixture.cs", stage / "SelectionBridge.cs"]
            for args in (command, [fixture]):
                completed = subprocess.run(args, capture_output=True, timeout=20,
                                           creationflags=subprocess.CREATE_NO_WINDOW)
                self.assertEqual(completed.returncode, 0, completed.stdout + completed.stderr)


class Capture(unittest.TestCase):
    def setUp(self):
        self.module = gui["desktop_selection"]
        self.target = (0x123456789, 0x123456790)
        self.focus = self.enterContext(patch.object(self.module, "foreground", return_value=self.target))
        self.run = self.enterContext(patch.object(self.module.subprocess, "run"))
        self.reader = self.module.Reader()
        self.addCleanup(self.reader.close)

    def finish(self):
        deadline = time.monotonic() + 3
        while self.reader.busy and time.monotonic() < deadline:
            time.sleep(.005)
        self.assertFalse(self.reader.busy)
        return self.reader.take()

    def test_only_reads_a_successful_bounded_selection_once(self):
        text = "Läs detta med åäö. Read only this. 🦊"
        self.run.return_value = subprocess.CompletedProcess([], 0, text.encode())
        self.reader.request()
        self.assertEqual(self.finish(), ("ok", text))
        self.assertIsNone(self.reader.take())
        args, kwargs = self.run.call_args
        self.assertEqual(Path(args[0][0]).name, "SelectionBridge.exe")
        self.assertEqual(args[0][1:], [str(n) for n in self.target])
        self.assertLessEqual(kwargs["timeout"], 3)
        self.assertEqual(kwargs["creationflags"], subprocess.CREATE_NO_WINDOW)
        self.assertFalse(kwargs.get("shell"))

    def test_unavailable_protected_and_oversize_selections_never_play(self):
        for code, data, expected in ((2, b"secret", "protected"), (1, b"old", "empty"),
                                     (3, b"long", "long"), (0, b"x"*200001, "long"),
                                     (0, b" ", "empty"), (0, bytes([255]), "unavailable")):
            with self.subTest(code=code, expected=expected):
                self.run.return_value = subprocess.CompletedProcess([], code, data)
                self.reader.request()
                self.assertEqual(self.finish(), (expected, ""))
        for error in (subprocess.TimeoutExpired("selection", 2), FileNotFoundError()):
            self.run.side_effect = error
            self.reader.request()
            self.assertEqual(self.finish(), ("unavailable", ""))

    def test_focus_change_stop_and_quit_discard_stale_results(self):
        self.run.return_value = subprocess.CompletedProcess([], 0, b"old")
        for action in ("focus", "cancel", "close"):
            self.focus.return_value = self.target
            self.reader.request()
            if action == "focus":
                self.focus.return_value = (1, 2)
            else:
                getattr(self.reader, action)()
            self.assertIsNone(self.finish())
        self.run.reset_mock()
        self.reader.request()
        self.run.assert_not_called()

    def test_rapid_requests_keep_only_the_latest_without_blocking_hotkeys(self):
        started, release = threading.Event(), threading.Event()
        def capture(args, **kwargs):
            started.set()
            release.wait(2)
            return subprocess.CompletedProcess([], 0, args[-1].encode())
        self.run.side_effect = capture
        self.reader.request()
        self.assertTrue(started.wait(1))
        try:
            for n in range(10, 30):
                self.focus.return_value = (1, n)
                self.reader.request()
            self.assertIsNone(self.reader.take())
            self.assertEqual(self.run.call_count, 1)
        finally:
            release.set()
        self.assertEqual(self.finish(), ("ok", "29"))
        self.assertEqual(self.run.call_count, 2)
