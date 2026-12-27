"""Moves an arm that runs in ROS 2, through ropaca's bridge. ropaca itself never needs ROS.

Every command that goes there also says how the arm brakes if nothing follows. So if this program or
the bridge dies, the arm comes to rest and holds still.
"""

import contextlib
import json
import math
import socket
from collections.abc import Callable, Sequence
from typing import Any, Protocol

import numpy as np

from ropaca import APP_NAME, bridge, folders
from ropaca.bridge import Done, Hello, Here, Look, Move, Refused, Stop, Use, Where
from ropaca.protocol import Message, ProtocolError, encode
from ropaca.robot import Robot
from ropaca.types import (
    TICK,
    Array,
    Before,
    JointTargets,
    RobotInfo,
    RobotState,
    StopMode,
    ignore,
    now,
)

# Seconds. An answer takes less than a millisecond, unless the computer is busy.
PATIENCE = 0.5
# The bridge may have to ask others in ROS first.
LOOKING = 10.0
# The arm brakes before a stop is confirmed.
BRAKING = 6.0
# If ROS hasn't said for so long where the arm is, nobody knows it any more. Some arms only say it
# ten times a second.
STALE = 0.15

START = f"In a terminal where ROS works, start it with `ros2 run {APP_NAME}_ros bridge`."


def warning(others: Sequence[str]) -> str:
    """About nodes that can move the arm too. They never pass ropaca's safety layer."""
    names = ", ".join(others)
    return (
        f"Something else in ROS can move this arm too: {names}. {APP_NAME} can't prevent that, and "
        "doesn't check what it does. End it if you don't need it."
    )


class Connection(Protocol):
    """What is needed of a socket."""

    def sendall(self, data: bytes, /) -> None: ...
    def settimeout(self, seconds: float | None, /) -> None: ...
    def readline(self, most: int, /) -> bytes: ...
    def close(self) -> None: ...


class _Socket:
    def __init__(self, port: int) -> None:
        self._socket = socket.create_connection(("127.0.0.1", port), PATIENCE)
        self._socket.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)  # don't collect messages
        self._lines = self._socket.makefile("rb")
        self.sendall, self.settimeout = self._socket.sendall, self._socket.settimeout
        self.readline = self._lines.readline

    def close(self) -> None:
        with contextlib.suppress(OSError):  # or closing would wait for a thread that still reads
            self._socket.shutdown(socket.SHUT_RDWR)
        self._lines.close()
        self._socket.close()


def dial() -> tuple[Connection, str]:
    """A connection to the bridge, and the key that it wants to see. Raises OSError."""
    try:
        there = json.loads((folders.data() / "bridge.json").read_text())
        return _Socket(int(there["port"])), str(there["key"])
    except (OSError, ValueError, KeyError, TypeError):
        raise OSError(f"{APP_NAME}'s bridge to ROS isn't running. {START}") from None


class Link:
    """One question at a time to the bridge. Close it in the end."""

    def __init__(self, dial: Callable[[], tuple[Connection, str]] = dial) -> None:
        """Raises OSError or ValueError."""
        from importlib.metadata import version

        self._number = 0
        self._connection, key = dial()
        try:
            self._connection.settimeout(PATIENCE)
            self.tell(Hello(protocol=bridge.VERSION, version=version(APP_NAME), key=key))
            hello = self.listen()
            if not isinstance(hello, Hello):
                raise ValueError("Something else than the bridge answers there.")
            if hello.protocol != bridge.VERSION:
                raise ValueError(
                    f"The bridge to ROS belongs to another version of {APP_NAME}. Update both."
                )
            self.ros = hello.version  # its name, such as jazzy
        except BaseException:
            self.close()
            raise

    def close(self) -> None:
        with contextlib.suppress(OSError):
            self._connection.close()

    def settimeout(self, seconds: float | None) -> None:
        """How long `listen` waits. None is for ever."""
        self._connection.settimeout(seconds)

    def ask[T: Message](
        self, answer: type[T], question: Callable[[int], Message], patience: float = PATIENCE
    ) -> T:
        """`question` gets the number that goes into it. Raises OSError if nobody answers, and
        ValueError if the bridge refuses it."""
        self._number += 1
        self._connection.settimeout(patience)
        self.tell(question(self._number))
        said = self.listen()
        if isinstance(said, Refused):
            raise ValueError(said.why)
        if not isinstance(said, answer) or getattr(said, "number", None) != self._number:
            raise OSError("The bridge to ROS gave the wrong answer. Start it again.")
        return said

    def tell(self, message: Message) -> None:
        try:
            self._connection.sendall(encode(message))
        except OSError as error:
            raise OSError(self._lost(error)) from error

    def listen(self) -> Any:
        try:
            said = bridge.receive(self._connection)
        except (OSError, ProtocolError) as error:
            raise OSError(self._lost(error)) from error
        if said is None:
            raise OSError(self._lost(None))
        return said

    def _lost(self, error: Exception | None) -> str:
        why = "It doesn't answer." if isinstance(error, TimeoutError) else "It has ended."
        if isinstance(error, ProtocolError):
            why = str(error)
        return f"The connection to ROS broke off, and the arm brakes by itself. {why} {START}"


class RosArm:
    """A backend."""

    def __init__(
        self,
        robot: Robot,
        *,
        dial: Callable[[], tuple[Connection, str]] = dial,
        clock: Callable[[], float] = now,
    ) -> None:
        controller, gripper = robot.profile.controller, robot.profile.gripper
        self._robot, self._dial, self._clock = robot, dial, clock
        self._link: Link | None = None
        self._on = False
        self._step = 0
        self._told: Array | None = None  # where the arm should be by now, while it moves
        self._use = lambda number: Use(
            number=number,
            joints=tuple(joint.name for joint in robot.profile.joints),
            controller=controller.arm_controller or "",
            gripper=gripper.joint,
            gripper_controller=controller.gripper_controller or "",
        )
        if gripper.open_deg is not None and gripper.closed_deg is not None:
            closed, opened = math.radians(gripper.closed_deg), math.radians(gripper.open_deg)
        else:
            closed, opened = (gripper.closed_mm or 0) / 1000, (gripper.open_mm or 0) / 1000
        self._closed, self._width = closed, opened - closed

    # --- Backend ---

    def connect(self) -> RobotInfo:
        self._link = Link(self._dial)
        try:
            arm = self._link.ask(bridge.Robot, lambda number: Look(number=number), LOOKING)
            self._link.ask(Done, self._use, LOOKING)
        except BaseException:
            self.disconnect()
            raise
        name = f"{self._robot.profile.display_name}, in ROS 2 {self._link.ros.capitalize()}"
        return RobotInfo(name, simulated=arm.simulated)

    def enable(self, before: Before = ignore) -> None:
        """In ROS, the motors are on as soon as the arm's controllers are active. This only allows
        that something is sent to them."""
        self._on = True

    def read(self) -> RobotState:
        here = self._bridge.ask(Here, lambda number: Where(number=number))
        problems: tuple[str, ...] = ()
        if here.age > STALE:
            problems = (f"ROS hasn't said for {here.age:.1f} seconds where the arm is",)
        opening = (here.gripper - self._closed) / self._width
        notes = (warning(here.others),) if here.others else ()
        # Not ROS's time, because a webcam's pictures have this one.
        return RobotState(
            self._clock(), np.array(here.joints), opening, problems=problems, notes=notes
        )

    def write(self, targets: JointTargets) -> None:
        if not self._on:
            return
        if self._told is None:  # a new movement
            self._step, self._told = 0, targets.joints
        rest = () if targets.stopping is None else targets.stopping
        self._bridge.tell(
            Move(
                step=self._step,
                tick=TICK,
                path=tuple(
                    tuple(joints.tolist()) for joints in (self._told, targets.joints, *rest)
                ),
                gripper=self._closed + targets.gripper * self._width,
            )
        )
        self._step += 1
        self._told = targets.joints

    def stop(self, mode: StopMode) -> None:
        """The arm brakes and holds still. Nobody can make it limp from here: how that goes is
        different for every arm in ROS."""
        self._told = None
        if mode == "release":
            self._on = False
        self._bridge.ask(Done, lambda number: Stop(number=number), BRAKING)

    def disconnect(self) -> None:
        link, self._link = self._link, None
        if link:
            link.close()

    @property
    def _bridge(self) -> Link:
        if self._link is None:
            raise OSError("The arm isn't connected.")
        return self._link
