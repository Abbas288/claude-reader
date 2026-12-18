"""Use English names for new installations and preserve existing user data."""

import json
import os
from pathlib import Path


def existing_or_default(parent, legacy_name, name):
    legacy = parent / legacy_name
    return legacy if legacy.is_dir() else parent / name


LOCAL = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
DATA_DIR = existing_or_default(LOCAL, "Claude-uppläsning", "Claude Reader")
TEXT_DIR = existing_or_default(Path.home() / "Desktop", "Uppläsning", "Claude Reader")
AUDIO_CACHE = existing_or_default(DATA_DIR, "ljudcache-nst-v2", "audio-cache-nst-v2")
# Cache identities must remain stable across upgrades.
CACHE_PREFIX = "NST-först:"
WEB_QUEUE = DATA_DIR / "browser-queue"


def ffmpeg_executable() -> str:
    """Prefer the per-user installation and keep PATH support for manual setups."""
    installed = DATA_DIR / "tools" / "ffmpeg.exe"
    return str(installed) if installed.is_file() else "ffmpeg"


def session_dir(folder):
    return existing_or_default(folder, "las_upp_fliksessioner", "tab_sessions")


def load_preferences(path):
    """Prefer current settings. Import older keys without modifying the original file."""
    try:
        if not path.exists():
            path = path.with_name("las_upp_gui.json")
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    aliases = {
        "vald": "selected", "hastighet": "speed", "kompakt": "compact",
        "lyssnat": "listened", "forbered_fonster": "prefetch_sources",
        "forbered_alla_fonster": "prefetch_all",
    }
    for old, new in aliases.items():
        if old in data:
            data.setdefault(new, data.pop(old))
    return data


def import_tab_bindings(path, write_atomic):
    """Carry over tab colors and process identities once before the watcher starts."""
    previous = path.with_name("las_upp_flikminne.json")
    if path.exists() or not previous.is_file():
        return
    try:
        old = json.loads(previous.read_text(encoding="utf-8"))
        if not isinstance(old, dict):
            return
        fields = {"Element": "Element", "Farg": "Color", "Klient": "ClientId", "Skapad": "CreatedAt"}
        migrated = {
            key: {new: item[name] for name, new in fields.items()}
            for key, item in old.items() if isinstance(item, dict) and fields.keys() <= item.keys()
        }
        write_atomic(path, json.dumps(migrated))
    except (OSError, ValueError):
        # The watcher can rebuild the tab map.
        return
