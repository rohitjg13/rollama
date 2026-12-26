"""Where rollama keeps its files on this computer."""

import os
import sys
from pathlib import Path

from rollama import APP_NAME


def data() -> Path:
    """The folder that this system has for the data of programs. `ROLLAMA_HOME` replaces it."""
    if chosen := os.environ.get(f"{APP_NAME.upper()}_HOME"):
        return Path(chosen).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support" / APP_NAME
    if sys.platform == "win32":
        return Path(os.environ["LOCALAPPDATA"]) / APP_NAME
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / APP_NAME


def built_in(kind: str) -> Path:
    """The skills or profiles that come with rollama."""
    packed = Path(__file__).parent / "built_in" / kind
    # In a copy of the repository they are at the top, where people look for them.
    return packed if packed.is_dir() else Path(__file__).parents[2] / kind
