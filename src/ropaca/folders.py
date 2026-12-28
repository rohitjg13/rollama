"""Where ropaca keeps its files on this computer."""

import os
import sys
import threading
from pathlib import Path

from ropaca import APP_NAME


def data() -> Path:
    """The folder that this system has for the data of programs. `ROPACA_HOME` replaces it."""
    if chosen := os.environ.get(f"{APP_NAME.upper()}_HOME"):
        return Path(chosen).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support" / APP_NAME
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / APP_NAME


def built_in(kind: str) -> Path:
    """The skills, the profiles or the plugin that come with ropaca."""
    here = Path(__file__).resolve()  # LeRobot's programs get here through a link
    packed = here.parent / "built_in" / kind
    # In a copy of the repository they are at the top, where people look for them.
    return packed if packed.is_dir() else here.parents[2] / kind


def write(file: Path, text: str) -> None:
    """All at once, so that a crash can't leave half a file."""
    file.parent.mkdir(parents=True, exist_ok=True)
    # Another ropaca may write the same file right now, and so may another thread of this one.
    new = file.with_suffix(f".{os.getpid()}-{threading.get_ident()}.new")
    new.write_text(text, encoding="utf-8")
    new.replace(file)
