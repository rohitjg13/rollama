"""Single keys, as they are pressed. A terminal usually keeps them until someone presses Enter."""

import contextlib
import os
import re
import sys
import threading
from collections.abc import Callable, Iterator


@contextlib.contextmanager
def pressed(handle: Callable[[str], None]) -> Iterator[None]:
    """Calls `handle` with every key, on another thread. Arrow keys come as in `"\\x1b[A"`.

    Without a terminal there are no keys, and this does nothing.
    """
    if not sys.stdin.isatty():
        yield
        return
    over = threading.Event()
    listen = _windows if sys.platform == "win32" else _unix
    with listen(handle, over):
        try:
            yield
        finally:
            over.set()


@contextlib.contextmanager
def _unix(handle: Callable[[str], None], over: threading.Event) -> Iterator[None]:
    import select
    import termios
    import tty

    terminal = sys.stdin.fileno()

    def listen() -> None:
        while not over.is_set():
            if not select.select([terminal], [], [], 0.05)[0]:
                continue
            try:
                keys = os.read(terminal, 1000).decode("utf-8", "replace")
            except OSError:  # the terminal was closed
                return
            if not keys:
                return
            for key in _split(keys):
                handle(key)

    before = termios.tcgetattr(terminal)
    thread = threading.Thread(target=listen, daemon=True)
    try:
        tty.setcbreak(terminal)  # Ctrl+C and Ctrl+Z still send their signals
        thread.start()
        yield
    finally:
        over.set()
        if thread.is_alive():  # Ctrl+C can come before it starts
            thread.join(1)
        with contextlib.suppress(termios.error):
            termios.tcsetattr(terminal, termios.TCSAFLUSH, before)


@contextlib.contextmanager
def _windows(handle: Callable[[str], None], over: threading.Event) -> Iterator[None]:
    import msvcrt

    arrows = {"H": "\x1b[A", "P": "\x1b[B", "M": "\x1b[C", "K": "\x1b[D"}

    def listen() -> None:
        while not over.wait(0.02):
            while msvcrt.kbhit():  # type: ignore[attr-defined, unused-ignore]
                key = msvcrt.getwch()  # type: ignore[attr-defined, unused-ignore]
                if key in "\x00\xe0":
                    key = arrows.get(msvcrt.getwch(), "")  # type: ignore[attr-defined, unused-ignore]
                if key:
                    handle(key)

    thread = threading.Thread(target=listen, daemon=True)
    thread.start()
    yield
    over.set()
    thread.join(1)


def _split(keys: str) -> Iterator[str]:
    """An arrow key is three characters. With Shift it is more, and that is another key. Several can
    come at once, and none may hide a space bar."""
    keys = keys.replace("\x1bO", "\x1b[")  # some terminals say it like this
    yield from re.findall(r"\x1b\[[0-?]*[@-~]|.", keys, re.DOTALL)


# Whether someone is being asked. Then Ctrl+C has to end the question, and not only be remembered.
asking = threading.Event()


def stopped() -> bool:
    """Whether Ctrl+C has already been pressed. Whoever listens for it puts the answer here."""
    return False


def ask(question: str) -> str:
    """Without what was typed before anyone was asked. Ctrl+C raises KeyboardInterrupt."""
    forget()
    asking.set()
    try:
        if stopped():  # just before the question was there, so nothing would end it any more
            raise KeyboardInterrupt
        return input(f"{question} ")
    finally:
        asking.clear()


def forget() -> None:
    """Throw away what was typed before anyone was asked."""
    if not sys.stdin.isatty():
        return
    if sys.platform == "win32":
        import msvcrt

        while msvcrt.kbhit():
            msvcrt.getwch()
    else:
        import termios

        termios.tcflush(sys.stdin.fileno(), termios.TCIFLUSH)
