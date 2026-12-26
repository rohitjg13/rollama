"""Run any robot skill with one command."""

import os
import sys
from importlib.metadata import version

# The only place the project's name is written in code, so it can be changed.
APP_NAME = "rollama"

__version__ = version(APP_NAME)

# MuJoCo decides how to draw when it is first imported. Its default on Linux needs a screen, and
# this one also works on a server.
if sys.platform == "linux":
    os.environ.setdefault("MUJOCO_GL", "egl")
