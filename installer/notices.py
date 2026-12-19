"""Collect notices from the exact Python environment used to build the installer."""
import hashlib
import sys
import urllib.request
from importlib.metadata import distribution
from pathlib import Path


def main():
    build = Path(__file__).resolve().parents[1] / "build"
    build.mkdir(exist_ok=True)
    sections = []
    python = Path(sys.base_prefix)
    for name, file in (("CPython", python / "LICENSE.txt"), ("Tcl/Tk", python / "tcl/tk8.6/license.terms")):
        sections.append(f"{name}\n{file.read_text('utf-8')}")
    for package in ("aiohappyeyeballs", "aiohttp", "aiosignal", "attrs", "certifi", "edge-tts",
                    "frozenlist", "idna", "multidict", "propcache", "tabulate", "typing-extensions", "yarl"):
        dist = distribution(package)
        licenses = [f for f in dist.files if ".dist-info" in str(f) and "LICENSE" in f.name.upper()]
        if not licenses:
            raise RuntimeError(f"No license found for {package}")
        for file in licenses:
            text = dist.locate_file(file).read_text(encoding="utf-8")
            sections.append(f"{package} {dist.version}\nhttps://pypi.org/project/{package}/{dist.version}/\n{text}")
    (build / "notices.txt").write_text("\n\n".join(sections), encoding="utf-8")

    # Provide source for the unmodified LGPL library alongside the MIT app.
    if distribution("edge-tts").version != "7.4.2":
        raise RuntimeError("Update the pinned edge-tts source when changing requirements")
    archive = build / "edge_tts-7.4.2.tar.gz"
    digest = "5fbb9f94f1bcde2964776cd62640e652a1f8b437e3d1b853e81af252e1136492"
    if not archive.exists() or hashlib.sha256(archive.read_bytes()).hexdigest() != digest:
        url = ("https://files.pythonhosted.org/packages/e1/c9/f1320d79a9f39b80604c561dff171a1cd725d99c89a15b24"
               "ab98fec85a49/edge_tts-7.4.2.tar.gz")
        with urllib.request.urlopen(url, timeout=60) as response:
            data = response.read()
        if hashlib.sha256(data).hexdigest() != digest:
            raise RuntimeError("Unexpected edge-tts source digest")
        archive.write_bytes(data)


if __name__ == "__main__":
    main()
