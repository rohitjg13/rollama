"""Run any robot skill with one command."""

from importlib.metadata import version

# The only place the project's name is written in code, so it can be changed.
APP_NAME = "rollama"

__version__ = version(APP_NAME)
