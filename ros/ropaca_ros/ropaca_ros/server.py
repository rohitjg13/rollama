"""Listens for ropaca on this computer. See ros/README.md.

Nothing here needs ROS, so ropaca's own tests use it as well.
"""

import contextlib
import hmac
import json
import os
import secrets
import socket
import socketserver
import sys
import threading
from pathlib import Path

from ropaca_ros import messages

FILE = "bridge.json"
PATIENCE = 3.0  # seconds, for whoever connects and says nothing


class Refused(Exception):
    """What was asked for isn't possible. The code is for programs, and the sentence for people."""

    def __init__(self, code, why):
        super().__init__(why)
        self.code = code


def folder():
    """Where ropaca keeps its files. This has to be the same as in ropaca's `folders.py`."""
    if chosen := os.environ.get("ROPACA_HOME"):
        return Path(chosen).expanduser()
    if sys.platform == "darwin":
        return Path.home() / "Library/Application Support/ropaca"
    return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local/share") / "ropaca"


class Server(socketserver.ThreadingTCPServer):
    """`talk(kind, say)` makes a new partner for each program that connects. It gets the kind of the
    first message, and `say(kind, **fields)` for what it has to tell unasked. The partner has
    `answer(message)`, which returns the kind and fields of the answer or None, and `close()`."""

    daemon_threads = True

    def __init__(self, talk, version, where):
        super().__init__(("127.0.0.1", 0), _Connection)
        self.talk, self.version, self.key = talk, version, secrets.token_hex(16)
        self._file = Path(where) / FILE
        self._file.parent.mkdir(parents=True, exist_ok=True)
        new = self._file.with_suffix(".new")
        new.unlink(missing_ok=True)  # one that a crashed bridge left behind
        with os.fdopen(os.open(new, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w") as file:
            json.dump({"port": self.server_address[1], "key": self.key}, file)
        new.replace(self._file)

    def server_close(self):
        super().server_close()
        with contextlib.suppress(OSError, ValueError):
            if json.loads(self._file.read_text())["key"] == self.key:  # not that of a newer one
                self._file.unlink()


class _Connection(socketserver.StreamRequestHandler):
    # Small messages go out at once. Or else each could wait for the answer to the one before.
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self._speaking = threading.Lock()

    def handle(self):
        with contextlib.suppress(OSError, messages.Wrong):  # it has gone, or isn't ropaca
            self.connection.settimeout(PATIENCE)
            hello = self._next()
            key = self.server.key.encode()
            if hello["kind"] != "hello" or not hmac.compare_digest(
                hello["key"].encode(errors="replace"), key
            ):
                return
            self._say("hello", protocol=messages.VERSION, version=self.server.version, key="")
            if hello["protocol"] != messages.VERSION:
                return
            self.connection.settimeout(None)
            message = self._next()
            with contextlib.closing(self.server.talk(message["kind"], self._say)) as talk:
                while True:
                    self._answer(talk, message)
                    message = self._next()

    def _next(self):
        """Raises Wrong also if there is nothing more."""
        return messages.decode(self.rfile.readline(messages.MAX_LINE + 1))

    def _say(self, kind, **fields):
        data = messages.encode(kind, **fields)
        with self._speaking:
            self.wfile.write(data)

    def _answer(self, talk, message):
        try:
            answer = talk.answer(message)
        except Refused as error:
            answer = "refused", {"code": error.code, "why": str(error)}
        if answer and "number" in message:
            kind, fields = answer
            self._say(kind, number=message["number"], **fields)

    def finish(self):
        with contextlib.suppress(OSError):
            super().finish()
        with contextlib.suppress(OSError):
            self.connection.shutdown(socket.SHUT_RDWR)
