import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from test_support import stage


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
