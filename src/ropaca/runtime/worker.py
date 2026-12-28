"""A skill's process, as the runtime sees it. Expect anything from it."""

import contextlib
import os
import queue
import re
import signal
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

import ropaca
from ropaca import APP_NAME, library, protocol
from ropaca.protocol import Refused

# How often to look up from waiting for the skill, to see whether someone pressed stop.
LOOK_UP = 0.02

# Names of environment variables that a stranger's program has no use for. This only prevents
# accidents: the skill can still read the same files as the user.
SECRET = re.compile("TOKEN|SECRET|PASSW|CREDENTIAL|KEY", re.IGNORECASE)

type Handler = Callable[[protocol.Request[Any]], Any]
type AnyEnding = (
    protocol.SceneBuilt | protocol.PolicyReady | protocol.SkillFinished | protocol.Crashed
)

# Jobs that end in their own way. Every job can also be given up, or crash.
ENDS_WITH = {protocol.BuildScene: protocol.SceneBuilt, protocol.LoadPolicy: protocol.PolicyReady}


class WorkerFailed(Exception):
    """The skill's process died, froze or sent nonsense."""


def lend(folder: Path, package: Path) -> None:
    """For a Python that looks for packages in `folder`, this one is installed."""
    about = folder / f"{package.name}.dist-info/METADATA"
    about.parent.mkdir(parents=True)
    about.write_text(
        f"Metadata-Version: 2.1\nName: {package.name}\nVersion: {ropaca.__version__}\n"
    )
    (folder / package.name).symlink_to(package, target_is_directory=True)


class Worker:
    """Use as a context manager, so that the process never outlives the run."""

    def __init__(self, skill: Path, python: str = sys.executable) -> None:
        self._skill = skill.resolve()
        self._folder = tempfile.TemporaryDirectory(
            prefix=f"{APP_NAME}-",
            # Windows can't delete a file that a process has only just let go of, or hasn't yet.
            ignore_cleanup_errors=os.name == "nt",
        )
        self._images = Path(self._folder.name, "image")
        # Kept open, and written like any other file. In a memory map, a skill that makes the file
        # smaller at the wrong moment would end this whole process.
        self._picture = self._images.open("wb")
        self.output = Path(self._folder.name, "output.txt")
        env = dict(os.environ) if python == sys.executable else self._lend_ropaca()
        env["PYTHONUTF8"] = "1"  # so that a skill prints and reads the same letters on Windows
        if library.is_by_others(self._skill):
            env = {name: value for name, value in env.items() if not SECRET.search(name)}
        with self.output.open("wb") as output:
            self._process = subprocess.Popen(  # noqa: S603 - running the skill is the point
                [python, "-m", "ropaca.worker", str(self._skill), str(self._images)],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=output,
                env=env,
                # Ctrl+C in a terminal goes to every process there. This one mustn't get it, because
                # only the runtime decides how a run ends.
                start_new_session=True,
                creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),  # on Windows
            )
        self._inbox = cast(BinaryIO, self._process.stdin)
        self._outbox = cast(BinaryIO, self._process.stdout)
        # Threads do the reading and writing. So a skill that never listens can't hold up a stop,
        # and one that never stops talking has to wait.
        self._messages: queue.Queue[dict[str, Any] | Exception | None] = queue.Queue(2)
        self._answers: queue.Queue[bytes | None] = queue.Queue(1)
        self._listener = threading.Thread(target=self._listen, daemon=True)
        self._speaker = threading.Thread(target=self._speak, daemon=True)
        self._listener.start()
        self._speaker.start()

    def _lend_ropaca(self) -> dict[str, str]:
        """For a Python without ropaca: this very one, so that the two can't be different versions.
        That Python needs its own copies of what ropaca depends on."""
        folder = Path(self._folder.name, "lent")
        lend(folder, Path(ropaca.__file__).parent)
        return {**os.environ, "PYTHONPATH": str(folder)}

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

    def _speak(self) -> None:
        with contextlib.suppress(OSError), self._inbox:
            while (line := self._answers.get()) is not None:
                self._inbox.write(line)
                self._inbox.flush()

    def _next(self, patience: float, check: Callable[[], None]) -> dict[str, Any]:
        deadline = time.monotonic() + patience
        while True:
            check()
            try:
                message = self._messages.get(timeout=LOOK_UP)
            except queue.Empty:
                if time.monotonic() > deadline:
                    raise self._too_slow(patience) from None
                continue
            if message is None:
                deadline = min(deadline, time.monotonic() + 1)
                while (code := self._process.poll()) is None and time.monotonic() < deadline:
                    check()
                    time.sleep(LOOK_UP)
                how = "stopped talking" if code is None else f"ended by itself (exit code {code})"
                raise WorkerFailed(f"The skill's process {how}.")
            if isinstance(message, Exception):
                raise WorkerFailed(f"The skill's process sent something unreadable. {message}")
            return message

    def _too_slow(self, patience: float) -> Refused:
        return Refused("timeout", f"The skill did nothing for {patience:g} seconds.{self._where()}")

    def _where(self) -> str:
        """Which line of the skill the process is at, if it can still say so."""
        if sys.platform == "win32":
            return ""
        with contextlib.suppress(OSError):
            os.kill(self._process.pid, signal.SIGUSR1)
        time.sleep(0.1)
        said = self.output.read_bytes()[-20_000:].decode(errors="replace")
        lines = re.findall(r'^  File "(.+)", line (\d+) in ', said, re.M)  # the innermost first
        found = (f" It was at line {n} of {Path(f).name}." for f, n in lines if self._owns(f))
        return next(found, "")

    def _owns(self, file: str) -> bool:
        return Path(file).parent == self._skill and Path(file).is_file()

    def _send(self, message: protocol.Message, patience: float, check: Callable[[], None]) -> None:
        deadline = time.monotonic() + patience
        while True:
            check()
            try:
                return self._answers.put(protocol.encode(message), timeout=LOOK_UP)
            except queue.Full:  # it hasn't read the last answer yet
                if time.monotonic() > deadline:
                    raise self._too_slow(patience) from None

    def hello(self, patience: float = 20, check: Callable[[], None] = lambda: None) -> None:
        """Wait until the process is ready."""
        message = self._next(patience, check)
        if message != protocol.Hello(protocol=protocol.VERSION).model_dump():
            raise WorkerFailed(
                f"The skill was installed with a different version of {APP_NAME}. Install it again."
            )

    def do(
        self,
        job: protocol.Job,
        handle: Handler,
        patience: float = 30,
        check: Callable[[], None] = lambda: None,
    ) -> AnyEnding:
        """Give the worker a job, and answer what it asks until the job is done.

        `handle` returns the answer to a request, or raises Refused, which the skill gets to hear.
        `patience` is how long, in seconds, the skill may think without asking for anything. While
        it thinks, `check` is called again and again, and ends the job by raising an exception.
        Raises Refused if the patience runs out, and WorkerFailed if the process breaks.
        """
        self._send(job, patience, check)
        its_own = ENDS_WITH.get(type(job), protocol.SkillFinished)
        while True:
            message = self._next(patience, check)
            try:
                if "done" in message:
                    ending = protocol.ENDING.validate_python(message)
                    if not isinstance(ending, (its_own, protocol.SkillFinished, protocol.Crashed)):
                        raise WorkerFailed("The skill's process ended something else than its job.")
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
            self._send(answer, patience, check)

    def share(self, image: NDArray[np.uint8]) -> tuple[int, ...]:
        """Put an image where the worker can read it. Returns its shape, for the answer."""
        self._picture.seek(0)
        self._picture.write(image.tobytes())
        self._picture.flush()
        return image.shape

    def close(self) -> None:
        with contextlib.suppress(queue.Full):
            self._answers.put_nowait(None)  # a worker with nothing left to read ends by itself
        with contextlib.suppress(subprocess.TimeoutExpired):
            self._process.wait(timeout=0.5)
        if sys.platform == "win32":
            self._process.kill()
        else:
            # Also whatever the skill has started, even if its own process has ended. If nothing is
            # left, macOS says that it isn't permitted, and Linux that there is no such process.
            with contextlib.suppress(ProcessLookupError, PermissionError):
                os.killpg(self._process.pid, signal.SIGKILL)
        self._process.wait()
        deadline = time.monotonic() + 1
        while self._listener.is_alive() and time.monotonic() < deadline:
            with contextlib.suppress(queue.Empty):
                self._messages.get_nowait()  # it may be waiting for room
            self._listener.join(timeout=0.01)
        if not self._listener.is_alive():
            self._outbox.close()
        self._picture.close()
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
