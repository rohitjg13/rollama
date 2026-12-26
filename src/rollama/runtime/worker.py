"""A skill's process, as the runtime sees it. Expect anything from it."""

import contextlib
import queue
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from types import TracebackType
from typing import Any, BinaryIO, Self, cast

import numpy as np
from numpy.typing import NDArray
from pydantic import ValidationError

from rollama import protocol
from rollama.protocol import Refused

# How often to look up from waiting for the skill, to see whether someone pressed stop.
LOOK_UP = 0.02

type Handler = Callable[[protocol.Request[Any]], Any]
type AnyEnding = protocol.SceneBuilt | protocol.SkillFinished | protocol.Crashed


class WorkerFailed(Exception):
    """The skill's process died, froze or sent nonsense."""


class Worker:
    """Use as a context manager, so that the process never outlives the run."""

    def __init__(self, skill: Path, python: str = sys.executable) -> None:
        self._folder = tempfile.TemporaryDirectory(prefix="rollama-")
        self._images = Path(self._folder.name, "image")
        self._images.touch()
        self.output = Path(self._folder.name, "output.txt")
        with self.output.open("wb") as output:
            self._process = subprocess.Popen(  # noqa: S603 - running the skill is the point
                [python, "-m", "rollama.worker", str(skill.resolve()), str(self._images)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=output,
            )
        self._inbox = cast(BinaryIO, self._process.stdin)
        self._outbox = cast(BinaryIO, self._process.stdout)
        self._messages: queue.Queue[dict[str, Any] | Exception | None] = queue.Queue()
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._listener.start()

    def _listen(self) -> None:
        message: dict[str, Any] | Exception | None
        while True:
            try:
                message = protocol.receive(self._outbox)
            except (protocol.ProtocolError, OSError, ValueError) as error:
                message = error
            self._messages.put(message)
            if message is None or isinstance(message, Exception):
                return

    def _next(self, patience: float, stopped: Callable[[], bool]) -> dict[str, Any]:
        deadline = time.monotonic() + patience
        while True:
            if stopped():
                raise Refused("stopped_by_user", "Stopped.")
            try:
                message = self._messages.get(timeout=LOOK_UP)
            except queue.Empty:
                if time.monotonic() > deadline:
                    raise Refused(
                        "timeout", f"The skill did nothing for {patience:g} seconds."
                    ) from None
                continue
            if message is None:
                code = self._process.wait()
                raise WorkerFailed(f"The skill's process ended by itself (exit code {code}).")
            if isinstance(message, Exception):
                raise WorkerFailed(f"The skill's process sent something unreadable. {message}")
            return message

    def _send(self, message: protocol.Message) -> None:
        try:
            protocol.send(self._inbox, message)
        except (BrokenPipeError, OSError):
            raise WorkerFailed("The skill's process has gone.") from None

    def hello(self, patience: float = 20) -> None:
        """Wait until the process is ready."""
        message = self._next(patience, lambda: False)
        if message != protocol.Hello(protocol=protocol.VERSION).model_dump():
            raise WorkerFailed(
                "The skill was installed with a different version of rollama. Install it again."
            )

    def do(
        self,
        job: protocol.BuildScene | protocol.RunSkill,
        handle: Handler,
        patience: float = 30,
        stopped: Callable[[], bool] = lambda: False,
    ) -> AnyEnding:
        """Give the worker a job, and answer what it asks until the job is done.

        `handle` returns the answer to a request, or raises Refused. `patience` is how long, in
        seconds, the skill may think without asking for anything. Raises Refused if that runs out or
        the user stops the run, and WorkerFailed if the process breaks.
        """
        self._send(job)
        while True:
            message = self._next(patience, stopped)
            try:
                if "done" in message:
                    ending = protocol.ENDING.validate_python(message)
                    if isinstance(ending, protocol.Hello):
                        raise WorkerFailed("The skill's process said hello twice.")
                    return ending
                request = protocol.REQUEST.validate_python(message)
            except ValidationError as error:
                raise WorkerFailed(
                    f"The skill's process sent something unexpected. {error.errors()[0]['msg']}."
                ) from None
            try:
                answer = protocol.Answer(value=handle(request))
            except Refused as refused:
                answer = protocol.Answer(refused=refused.code, why=str(refused))
            self._send(answer)

    def share(self, image: NDArray[np.uint8]) -> tuple[int, ...]:
        """Put an image where the worker can read it. Returns its shape, for the answer."""
        shared = np.memmap(self._images, dtype=np.uint8, mode="w+", shape=image.shape)
        shared[:] = image
        shared.flush()
        return image.shape

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._inbox.close()  # a worker with nothing left to read ends by itself
        try:
            self._process.wait(timeout=0.5)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._listener.join(timeout=1)
        if not self._listener.is_alive():
            self._outbox.close()
        self._folder.cleanup()

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.close()
