"""The keyboard, while someone moves an arm with it."""

import os
import sys
import threading

import pytest

from ropaca.cli import keys

if sys.platform == "win32":
    pytest.skip("Windows has no such terminal", allow_module_level=True)

import termios


def test_ctrl_c_before_anyone_listens(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever it interrupts, the terminal is as before in the end."""

    def interrupted(thread: threading.Thread) -> None:
        raise KeyboardInterrupt

    ours, theirs = os.openpty()
    with os.fdopen(ours, "rb"), os.fdopen(theirs, "r") as terminal:
        monkeypatch.setattr(sys, "stdin", terminal)
        monkeypatch.setattr(threading.Thread, "start", interrupted)
        before = termios.tcgetattr(terminal)
        with pytest.raises(KeyboardInterrupt), keys.pressed(lambda key: None):
            pytest.fail("it was interrupted")
        assert termios.tcgetattr(terminal) == before
