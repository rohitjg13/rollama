"""Runs ropaca in a terminal of its own, for tests of everything that asks a person."""

import contextlib
import os
import signal
import subprocess
import sys
import threading
import time
from collections.abc import Callable

# What the installed command does, with a few differences:
# - Ctrl+C works. Whatever a script starts in the background ignores it from the beginning, and so
#   would this, if a script had started the tests.
# - It takes over the terminal, so that Ctrl+C reaches it there.
# - It tells the test where it hangs.
# - macOS refuses the usual speed for a port that isn't real.
# - A busy computer may be late. How late is too late has tests of its own.
# - Nobody has to get out of the way of a fake servo, or to pull a towel out from under it.
PROGRAM = """
import faulthandler, fcntl, signal, sys, termios
faulthandler.register(signal.SIGUSR1)
signal.signal(signal.SIGINT, signal.default_int_handler)
if sys.stdin.isatty():
    fcntl.ioctl(0, termios.TIOCSCTTY, 0)
from ropaca.serial_bus import bus
bus.BAUD, bus.PATIENCE, bus.SENDING = 115200, 0.2, 2
from ropaca.firmware import link
link.PATIENCE = 0.2
from ropaca.runtime import controller, run
controller.LATEST, controller.PATIENCE = 2, 10
run.WARNING, run.PULLING_OUT = 1.0, 1.0
from ropaca.cli import main
main()
"""


class Terminal:
    """A program in a terminal of its own. What it says is read all the time, or else it would have
    to wait before it can say more."""

    def __init__(self, *words: str, first: str = "") -> None:
        """`first` is Python that runs before anything else."""
        import pty

        self.ours, theirs = pty.openpty()
        self.program = subprocess.Popen(
            [sys.executable, "-c", first + PROGRAM, *words],
            stdin=theirs,
            stdout=theirs,
            stderr=theirs,
            start_new_session=True,
        )
        os.close(theirs)
        self.shown = ""
        self._closing = False
        self._reader = threading.Thread(target=self._read, daemon=True)
        self._reader.start()

    def until(self, text: str, seconds: float = 30, *, then: str = "") -> None:
        """Until it says this, and `then` that."""
        self._wait(lambda: then in self.shown.partition(text)[2] and text in self.shown, seconds)

    def type(self, keys: str) -> None:
        try:
            os.write(self.ours, keys.encode())
        except OSError:
            raise AssertionError(f"It has ended:\n{self.shown}") from None

    def ends(self, seconds: float = 30) -> int:
        self._wait(lambda: self.program.poll() is not None, seconds)
        self._reader.join(1)
        return self.program.returncode

    def close(self) -> None:
        if not self._closing:
            self._closing = True
            self._reader.join()
            os.close(self.ours)

    def _wait(self, done: Callable[[], bool], seconds: float) -> None:
        end = time.monotonic() + seconds
        while not done():
            if time.monotonic() > end:
                self.program.send_signal(signal.SIGUSR1)  # it says what it is doing
                time.sleep(0.5)
                raise AssertionError(self.shown)
            time.sleep(0.02)

    def _read(self) -> None:
        import select

        with contextlib.suppress(OSError):
            while not self._closing:
                if select.select([self.ours], [], [], 0.05)[0]:
                    said = os.read(self.ours, 10_000)
                    if not said:  # the program has ended
                        return
                    self.shown += said.decode(errors="replace").replace("\r\n", "\n")
