"""Stops an arm from another terminal.

The program that moves the arm listens on this computer only, and leaves a file that says where. The
file has a key in it that only the same user can read, so nobody else can get in the way.
"""

import contextlib
import hmac
import json
import os
import secrets
import socket
import socketserver
import threading
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, Literal

from ropaca import folders

type Order = Literal["stop", "release"]

STOPPED, NO_REACTION = b"stopped\n", b"no reaction\n"

# Seconds. An arm that is told to stop has confirmed it, or failed to, long before that.
PATIENCE = 3.0


class NoReaction(Exception):
    """The program or the arm didn't confirm the stop. Only the power switch is left."""


@contextlib.contextmanager
def reachable(what: str, obey: Callable[[Order], bool]) -> Iterator[None]:
    """`obey` stops the arm, on another thread, and says whether the arm confirmed it."""
    key = secrets.token_hex(16)

    class Handler(socketserver.StreamRequestHandler):
        timeout = PATIENCE  # for whoever connects and says nothing

        def handle(self) -> None:
            with contextlib.suppress(OSError):
                said = self.rfile.readline(100).split()
                if len(said) == 2 and hmac.compare_digest(said[0], key.encode()):
                    done = obey("release" if said[1] == b"release" else "stop")
                    self.wfile.write(STOPPED if done else NO_REACTION)

    with socketserver.ThreadingTCPServer(("127.0.0.1", 0), Handler) as server:
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, args=(0.05,), daemon=True)
        thread.start()
        _file().parent.mkdir(parents=True, exist_ok=True)
        # It appears with everything in it. Or else a stop that comes right now would find it empty,
        # and the arm would begin to move all the same.
        new = _file().with_suffix(".new")
        new.unlink(missing_ok=True)  # one that a crashed program left behind
        # Windows ignores 0o600. There, only the rights of the folder keep others out. They do so in
        # %LOCALAPPDATA%, but not everywhere that ROPACA_HOME can lead.
        with os.fdopen(os.open(new, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            json.dump({"what": what, "port": server.server_address[1], "key": key}, file)
        new.replace(_file())
        try:
            yield
        finally:
            _file().unlink(missing_ok=True)
            server.shutdown()


def order(what: Order) -> str | None:
    """Stop whatever moves the arm, and say what that was. None if nothing does.

    Raises NoReaction if the arm may still be moving.
    """
    try:
        running: dict[str, Any] = json.loads(_file().read_text())
        address, message = ("127.0.0.1", running["port"]), f"{running['key']} {what}\n"
        with socket.create_connection(address, PATIENCE) as connection:
            connection.sendall(message.encode())
            answer = connection.makefile("rb").readline(100)
    except (FileNotFoundError, ConnectionRefusedError):
        return None  # or the program crashed, and left its file behind
    except (OSError, ValueError, KeyError) as error:
        raise NoReaction from error
    if answer != STOPPED:
        raise NoReaction
    return str(running["what"])


def _file() -> Path:
    return folders.data() / "running.json"
