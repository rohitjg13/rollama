"""Run any robot skill with one command."""

import importlib.util
import os
import sys
from importlib.metadata import version

# The only place where the project's name is written, apart from imports, so that it can be changed.
APP_NAME = "ropaca"

__version__ = version(APP_NAME)

# What each extra brings.
EXTRAS = {"camera": "cv2", "flash": "esptool"}


def install_with(extra: str) -> str:
    """The command that adds it. uv takes away an extra that it isn't told again."""
    here = [name for name, module in EXTRAS.items() if importlib.util.find_spec(module)]
    wanted = [name for name in EXTRAS if name == extra or name in here]
    return f'uv tool install "{APP_NAME}[{",".join(wanted)}]"'


# MuJoCo decides how to draw when it is first imported. Its default on Linux needs a screen, and
# this one also works on a server.
if sys.platform == "linux":
    os.environ.setdefault("MUJOCO_GL", "egl")
