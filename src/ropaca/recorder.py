"""Keeps a folder for every run: what was asked for, what the arm did and how it ended."""

import contextlib
from collections.abc import Iterator, Sequence
from pathlib import Path
from typing import Literal, TextIO

import numpy as np
from pydantic import AwareDatetime, ValidationError

from ropaca import APP_NAME, folders
from ropaca.protocol import Message, ParamValue, Result, SceneObject
from ropaca.types import Array, JointTargets, RobotState

RECORD, MOTION = "run.json", "motion.csv"

# How much space the movements of all runs may take together. What was asked for and how it ended
# takes next to nothing, so that is never deleted.
MOST = 500_000_000


class Unreadable(Exception):
    """There is no such run, or it can't be used. The message says why."""


class Event(Message):
    time: float
    text: str


class Final(Message):
    """A test that shows how well a finished skill works, in scenes that nobody has seen before."""

    approval: str  # the mark of what someone agreed to before
    trials: int  # how many there should be, for one that was stopped


class Run(Message):
    schema_version: Literal[1] = 1
    id: int = 0
    started: AwareDatetime
    ropaca: str
    skill: str
    skill_version: str
    skill_hash: str
    arm: str  # its name, or the path of its profile
    arm_name: str  # as people know it
    arm_model: str  # which kind of arm it is, for comparing runs on several of them
    profile_version: str
    profile_hash: str = ""  # of its files. Runs from before ropaca 0.7.1 don't have it
    simulated: bool
    estimated: bool = False  # what is written down as measured is only what the arm was told
    seed: int
    speed: float
    params: dict[str, ParamValue]
    # The skill was told where things are, so the result says nothing about how well it sees.
    true_positions: bool = False
    test: AwareDatetime | None = None  # when the test began that this is a trial of
    final: Final | None = None
    objects: tuple[SceneObject, ...] = ()
    events: tuple[Event, ...] = ()
    result: Result | None = None  # None if the run never ended, such as after a power cut
    seconds: float = 0  # of the arm's own time
    trace: str = ""  # where the skill's own code went wrong
    invalid: str = ""  # why this trial doesn't count
    judged_by_person: bool = False  # someone said whether it worked, because the arm couldn't tell
    calibration: str = ""  # which one a real arm had


class Recording:
    """Writes a run down while it happens."""

    def __init__(self, run: Run, joints: Sequence[str], start: float = 0) -> None:
        """`start` is the time on the arm's clock when the run began."""
        self.folder = _new_folder()
        self.run = run.model_copy(update={"id": int(self.folder.name)})
        self._events: list[Event] = []
        self._start, self._time = start, 0.0
        self._save()
        self._motion: TextIO | None = (self.folder / MOTION).open(
            "w", encoding="utf-8", buffering=1
        )
        names = [*joints, "gripper"]
        self._write(",".join(["time", *names, *(f"{name} target" for name in names)]))

    def say(self, text: str) -> None:
        self._events.append(Event(time=round(self._time, 2), text=text))

    def tick(self, state: RobotState, sent: JointTargets) -> None:
        self._time = state.time - self._start
        measured = [f"{value:.5f}" for value in (self._time, *state.joints, state.gripper)]
        # In full, so that a replay does exactly the same again.
        targets = [repr(float(value)) for value in (*sent.joints, sent.gripper)]
        self._write(",".join(measured + targets))

    def finish(
        self,
        result: Result,
        seconds: float,
        trace: str,
        objects: Sequence[SceneObject],
        invalid: str = "",
    ) -> Run:
        if self._motion:
            self._motion.close()
        self.run = self.run.model_copy(
            update={
                "result": result,
                "seconds": round(seconds, 2),
                "trace": trace,
                "invalid": invalid,
                "objects": tuple(objects),
                "events": tuple(self._events),
            }
        )
        with contextlib.suppress(OSError):  # the result still gets shown
            self._save()
        return self.run

    def _save(self) -> None:
        _save(self.run)

    def _write(self, line: str) -> None:
        if self._motion is None:
            return
        try:
            self._motion.write(line + "\n")
        except OSError as error:  # a full disk is no reason to let go of an arm that is moving
            self._motion = None
            self.say(f"The rest of the movement wasn't recorded: {error.strerror}.")


def load(number: int) -> Run:
    """Raises Unreadable."""
    file = _runs() / str(number) / RECORD
    try:
        return Run.model_validate_json(file.read_bytes())
    except FileNotFoundError:
        raise Unreadable(f"There is no run {number}. `{APP_NAME} logs` lists them.") from None
    except ValidationError:
        raise Unreadable(f"{file} is damaged, or from another version of {APP_NAME}.") from None


def newest() -> Iterator[Run]:
    """Every run, with the newest first. Leaves out what can't be read."""
    for number in sorted(_numbers(), reverse=True):
        with contextlib.suppress(Unreadable):
            yield load(number)


def targets(run: Run) -> Array:
    """What was sent to the arm: a row for each tick, with the gripper last. Raises Unreadable."""
    file = _runs() / str(run.id) / MOTION
    if not file.is_file():
        raise Unreadable(f"The movement of run {run.id} was deleted to save space.")
    # Without what comes after the last line break, because a power cut can leave half a line.
    lines = file.read_text(encoding="utf-8").rpartition("\n")[0].splitlines()[1:]
    if not lines:
        raise Unreadable(f"The arm never moved in run {run.id}.")
    rows = np.loadtxt(lines, delimiter=",", ndmin=2)
    return rows[:, 1 + rows.shape[1] // 2 :]


def leave_out(number: int, why: str) -> None:
    """Say that a trial doesn't count. It stays in the list, with the reason."""
    _save(load(number).model_copy(update={"invalid": why}))


def judge(number: int, worked: bool) -> Run:
    """What a person says about a run that nobody else could judge."""
    run = load(number)
    result = Result(success=worked, message=f"You said that it {'worked' if worked else 'failed'}.")
    run = run.model_copy(update={"result": result, "judged_by_person": True})
    _save(run)
    return run


def tidy(most: int = MOST) -> None:
    """Delete the oldest movements if all of them together take too much space."""
    total = 0
    for number in sorted(_numbers(), reverse=True):
        file = _runs() / str(number) / MOTION
        with contextlib.suppress(FileNotFoundError):
            total += file.stat().st_size
            if total > most:
                file.unlink()


def _runs() -> Path:
    return folders.data() / "runs"


def _numbers() -> list[int]:
    with contextlib.suppress(FileNotFoundError):
        return [int(path.name) for path in _runs().iterdir() if path.name.isdecimal()]
    return []


def _new_folder() -> Path:
    _runs().mkdir(parents=True, exist_ok=True)
    number = max(_numbers(), default=0)
    while True:
        number += 1
        with contextlib.suppress(FileExistsError):  # another run took it first
            (_runs() / str(number)).mkdir()
            return _runs() / str(number)


def _save(run: Run) -> None:
    folders.write(_runs() / str(run.id) / RECORD, run.model_dump_json(indent=1))
