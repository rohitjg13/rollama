"""Puts our firmware on the board of a homemade arm.

The flash tool is Espressif's, and it runs as a program of its own. Nothing of it is in ropaca.
"""

import contextlib
import importlib.util
import subprocess
import sys
from pathlib import Path

import typer

from ropaca import APP_NAME, firmware
from ropaca.cli import keys, words
from ropaca.cli.wizard import choose_port

IMAGE = Path(firmware.__file__).with_name("esp32.bin")

BEFORE = f"""
This puts {APP_NAME}'s program on the board at {{port}}. Whatever is on the board now will be gone.

  - It has to be a board with a classic ESP32, such as an "ESP32 DevKit". Its successors, with an S3
    or a C3 in their names, don't work yet.
  - Switch off the power of the servos first. The board gets its own from the USB cable.

Nobody has tried this on a real board yet. It is untested on hardware.
"""


def flash(port: str | None, *, yes: bool) -> None:
    if importlib.util.find_spec("esptool") is None:
        source = f"git+https://github.com/rohitjg13/{APP_NAME}"
        raise words.stop(
            "This needs Espressif's flash tool, which isn't installed. This adds it: "
            f'`uv tool install "{APP_NAME}[flash] @ {source}"`',
            words.HARDWARE,
        )
    port = port or choose_port("board")
    new = _dotted(firmware.SHIPPED)
    typer.echo(BEFORE.format(port=port))
    if old := _version(port):
        typer.echo(f"It has {APP_NAME}'s program already, version {old}. You would get {new}.")
    if not yes and keys.ask("Go on? [y/N]").strip().lower()[:1] != "y":
        raise words.stop("Nothing has changed.", words.STOPPED)
    options = ["--chip", "esp32", "--port", port, "--baud", "460800"]
    command = [sys.executable, "-m", "esptool", *options, "write-flash", "0x0", str(IMAGE)]
    if subprocess.run(command, check=False).returncode != 0:  # noqa: S603 - nothing is made up
        raise words.stop(
            "\nThat didn't work, and the reason is above. If it couldn't connect, hold down the "
            "button BOOT on the board while it tries.",
            words.HARDWARE,
        )
    if _version(port) != new:
        raise words.stop(
            "\nThe program is on the board, but it doesn't answer. Unplug the board, plug it in "
            f"again, and see whether `{APP_NAME} flash` finds it now.",
            words.HARDWARE,
        )
    typer.echo(f"\nDone. The board answers, with version {new}.")


def _version(port: str) -> str | None:
    """Of our firmware on this board. None if something else is on it."""
    with contextlib.suppress(OSError), contextlib.closing(firmware.Link(port)) as link:
        return _dotted(link.meet().firmware)
    return None


def _dotted(version: tuple[int, int, int]) -> str:
    return ".".join(map(str, version))
