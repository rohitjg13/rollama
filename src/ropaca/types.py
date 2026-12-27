"""What the parts of the runtime hand to each other. Metres, radians and seconds, always."""

import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np
from numpy.typing import NDArray

type Array = NDArray[np.float64]
type StopMode = Literal["hold", "release"]
type Before = Callable[[str], None]  # hears of a part of the arm, right before that part could jump

# Seconds between two commands to the arm. One tick reads, interpolates, checks and sends.
TICK = 0.02


def ignore(part: str) -> None:
    """A `Before` for arms whose parts can't jump."""


def now() -> float:
    """The time for everything about a real arm, in seconds from some point in the past.

    `time.monotonic` stands still while a Mac or a Linux computer sleeps. With it, nobody would
    notice that a laptop was closed in the middle of a movement.
    """
    if sys.platform == "win32":
        return time.monotonic()
    if sys.platform == "linux":
        return time.clock_gettime(time.CLOCK_BOOTTIME)
    return time.clock_gettime(time.CLOCK_MONOTONIC)


@dataclass(frozen=True)
class JointTargets:
    joints: Array  # from the base to the gripper, in the profile's order
    gripper: float  # 0 is closed, 1 is open
    # How the arm comes to rest if nothing follows: a posture for each tick after this one, and it
    # stands still in the last. The safety layer adds it, for arms that need more than one step.
    stopping: Array | None = None


@dataclass(frozen=True)
class RobotState:
    time: float  # from a clock that never jumps. In a simulation, simulated time
    joints: Array
    gripper: float
    # True if these are only the last commands, as with hobby servos. Never proof that it moved.
    estimated: bool = False
    # How hard each motor works, from 0 to 1, with the gripper last. None if the arm can't tell.
    load: Array | None = None
    # Faults the hardware reports, in plain language, such as "the elbow servo is too hot".
    problems: tuple[str, ...] = ()
    # Whole sentences that people should read, although the arm may go on.
    notes: tuple[str, ...] = ()


@dataclass(frozen=True)
class RobotInfo:
    description: str
    simulated: bool


class Backend(Protocol):
    """One kind of arm, real or simulated. Only the safety layer may hold one."""

    def connect(self) -> RobotInfo: ...

    def enable(self, before: Before = ignore) -> None:
        """Let the motors hold their position. The arm must not move.

        Nobody can promise that for hobby servos, which don't say where they are. So this calls
        `before` with the name of each part that could jump, right before it is switched on. If
        that raises an exception, the part stays off.
        """

    def read(self) -> RobotState: ...

    def write(self, targets: JointTargets) -> None:
        """Called once in every tick. A simulation moves on by one tick here."""

    def stop(self, mode: StopMode) -> None: ...

    def disconnect(self) -> None: ...


@dataclass(frozen=True)
class Lens:
    """How a camera turns directions into pixels, in OpenCV's terms.

    `distortion` is k1, k2, p1, p2 and k3. What is left out is 0.
    """

    width: int
    height: int
    fx: float
    fy: float
    cx: float
    cy: float
    distortion: tuple[float, ...] = ()


@dataclass(frozen=True)
class View:
    """One picture, and where it was taken from."""

    image: NDArray[np.uint8]  # RGB, height x width x 3
    time: float  # when it was taken, on the same clock as RobotState.time
    lens: Lens
    position: Array  # of the camera, in the base frame
    rotation: Array  # 3x3, from the camera's frame (+z into the scene, +y down) to the base frame


class Camera(Protocol):
    def take(self) -> View: ...
