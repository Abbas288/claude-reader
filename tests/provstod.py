from pathlib import Path
from runpy import run_path

stage = Path(__file__).resolve().parents[1]
# Tk-modulen sätter ctypes-signaturer som måste använda samma typobjekt i hela processen.
gui = run_path(str(stage / "las_upp_gui.pyw"))["Kontroll"].__init__.__globals__
