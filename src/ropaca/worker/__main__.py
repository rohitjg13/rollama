"""Started by the runtime as `python -m ropaca.worker <skill folder> <image file>`."""

import contextlib
import faulthandler
import importlib.util
import os
import signal
import sys
import threading
import time
import traceback
from collections.abc import Callable
from pathlib import Path
from typing import Any, BinaryIO

import numpy as np
from numpy.typing import NDArray
from pydantic import ValidationError

from ropaca import protocol, sdk
from ropaca.worker import policy


class Stopped(BaseException):
    """The run is over. Not an Exception, so a skill's own `except Exception` can't swallow it."""


class Runtime:
    """The SDK's connection to the runtime."""

    def __init__(self, inbox: BinaryIO, outbox: BinaryIO, images: Path) -> None:
        self._inbox, self._outbox, self._images = inbox, outbox, images
        self.policy: policy.Policy | None = None

    def ask[Answer](self, request: protocol.Request[Answer]) -> Answer:
        protocol.send(self._outbox, request)
        reply = protocol.receive(self._inbox)
        if reply is None:
            raise Stopped
        answer = protocol.Answer.model_validate(reply)
        if answer.refused == "stopped_by_user":
            raise Stopped
        if answer.refused is not None:
            raise sdk.Refused(answer.refused, answer.why)
        value: Answer = protocol.answer_type(request).validate_python(answer.value)
        return value

    def image(self, shape: tuple[int, int, int], at: int = 0) -> NDArray[np.uint8]:
        # A copy, because the next image is written to the same place.
        return np.array(np.memmap(self._images, dtype=np.uint8, mode="r", offset=at, shape=shape))


def _load(folder: Path, file: str, kind: str) -> Callable[..., Any]:
    path = folder / file
    spec = importlib.util.spec_from_file_location(kind, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"{file} can't be loaded.")
    module = importlib.util.module_from_spec(spec)
    sys.path.insert(0, str(folder))  # so that a skill can import its own files
    spec.loader.exec_module(module)
    marked = [f for f in vars(module).values() if getattr(f, "_kind", None) == kind]
    if len(marked) != 1:
        raise ImportError(
            f"{file} needs exactly one function marked @{kind}. It has {len(marked)}."
        )
    function: Callable[..., Any] = marked[0]
    return function


def _hide(module: str) -> None:
    """From now on, importing it fails. A skill mustn't know how its scenes are made. And if a scene
    could depend on the skill, changing the skill could make its test easier."""
    sys.modules[module] = None  # type: ignore[assignment]


def _do(job: protocol.Job, runtime: Runtime, folder: Path) -> Any:
    if isinstance(job, protocol.LoadPolicy):
        runtime.policy, ready = policy.load(job)
        return ready
    if isinstance(job, protocol.RunPolicy):
        if runtime.policy is None:
            raise RuntimeError("No policy was loaded.")
        try:
            return protocol.SkillFinished(result=policy.run(runtime, runtime.policy))
        except sdk.Refused as refused:
            return _failed(refused)
    if isinstance(job, protocol.BuildScene):
        _hide("skill")
        world = sdk.World(runtime, job.seed)
        try:
            _load(folder, job.file, "scene")(world, **job.params)
        except sdk.Refused as refused:
            return _failed(refused)
        return protocol.SceneBuilt(objects=tuple(world.objects))
    _hide("scene")
    function = _load(folder, "skill.py", "skill")
    try:
        result = function(sdk.Context(runtime, job.robot), **job.params)
    except sdk.Refused as refused:
        return _failed(refused)
    if not isinstance(result, protocol.Result):
        raise TypeError(f"The skill returned {type(result).__name__}, not a Result.")
    return protocol.SkillFinished(result=result)


def _failed(refused: sdk.Refused) -> protocol.SkillFinished:
    result = protocol.Result(success=False, code=refused.code, message=str(refused))
    return protocol.SkillFinished(result=result)


def _trace(error: BaseException, folder: Path) -> str:
    """Python's own explanation, from the first line that belongs to the skill."""
    start = error.__traceback__
    while start and Path(start.tb_frame.f_code.co_filename).parent != folder:
        start = start.tb_next
    return "".join(traceback.format_exception(error.with_traceback(start or error.__traceback__)))


def _exit_with_parent(inbox: BinaryIO) -> None:
    """Don't outlive the runtime, even when the skill is stuck in a loop."""
    if sys.platform == "win32":  # getppid stays the same there, but the pipe breaks
        import _winapi
        import msvcrt

        pipe = msvcrt.get_osfhandle(inbox.fileno())
        with contextlib.suppress(OSError):
            while True:
                _winapi.PeekNamedPipe(pipe, 0)
                time.sleep(1)
        os._exit(1)
    parent = os.getppid()
    while os.getppid() == parent:
        time.sleep(1)
    os._exit(1)


def main() -> None:
    folder, images = Path(sys.argv[1]), Path(sys.argv[2])
    # Keep the pipes for messages. Anything the skill prints goes to the error output instead.
    inbox, outbox = os.fdopen(os.dup(0), "rb"), os.fdopen(os.dup(1), "wb")
    os.dup2(os.open(os.devnull, os.O_RDONLY), 0)
    os.dup2(2, 1)
    threading.Thread(target=_exit_with_parent, args=(inbox,), daemon=True).start()
    if sys.platform != "win32":  # the runtime asks like this where a frozen skill is
        faulthandler.register(signal.SIGUSR1, all_threads=False)

    runtime = Runtime(inbox, outbox, images)
    protocol.send(outbox, protocol.Hello(protocol=protocol.VERSION))
    while (message := protocol.receive(inbox)) is not None:
        try:
            ending = _do(protocol.JOB.validate_python(message), runtime, folder)
        except Stopped:
            return
        except (Exception, SystemExit) as error:
            what = (
                "; ".join(e["msg"] for e in error.errors())
                if isinstance(error, ValidationError)
                else str(error)
            )
            ending = protocol.Crashed(
                error=f"{type(error).__name__}: {what}", trace=_trace(error, folder)
            )
        protocol.send(outbox, ending)


if __name__ == "__main__":
    main()
