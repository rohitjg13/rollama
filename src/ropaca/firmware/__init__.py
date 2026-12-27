"""Homemade arms: hobby servos on a small board that runs our firmware.

A hobby servo never says where it is. All positions here are what the board tells the servos, or a
guess as long as they are off. docs/firmware.md describes the messages.
"""

import math
from collections.abc import Callable, Iterable, Iterator, Sequence
from dataclasses import dataclass

import numpy as np

from ropaca import APP_NAME
from ropaca.firmware import messages
from ropaca.firmware.link import BAUD, NO_SERVO_BOARD, Link
from ropaca.firmware.messages import GO_ON, Kind, Output, Status, Why
from ropaca.robot import Robot
from ropaca.schemas.profile import PwmServo
from ropaca.serial_bus.bus import Port, open_port
from ropaca.types import Before, JointTargets, RobotInfo, RobotState, StopMode, ignore, now

__all__ = ["OLDEST", "SHIPPED", "FirmwareArm", "Link", "Pulses"]

SHIPPED = (0, 4, 0)  # the firmware in esp32.bin, which the command `flash` puts on a board
OLDEST = (0, 4, 0)  # the oldest that this version of ropaca can work with
ESP32 = 1

# The board also limits how fast a pulse changes, to a little more than the arm ever needs.
SPARE = 1.5


@dataclass(frozen=True)
class Pulses:
    """What the servos of one particular arm need, in microseconds."""

    zeros: Sequence[float]  # with each of the model's joints at 0
    per_radian: Sequence[float]  # negative if a longer pulse turns the joint backwards
    closed: float  # the gripper
    open: float


@dataclass(frozen=True)
class _Part:
    """Turns a joint's angle, or how far the gripper is open, into a pulse and back."""

    name: str
    zero: float
    scale: float  # microseconds for each radian, or from closed to open
    output: Output

    def pulse(self, value: float) -> int:
        """Never outside the limits, whatever anyone asks for."""
        wanted = round(self.zero + self.scale * value)
        return min(max(wanted, self.output.shortest), self.output.longest)

    def value(self, pulse: int) -> float:
        return (pulse - self.zero) / self.scale


class FirmwareArm:
    """A backend. Everything it says about where the arm is, is estimated."""

    def __init__(
        self,
        robot: Robot,
        port: str,
        pulses: Pulses,
        *,
        opening: float = 1.0,
        open_port: Callable[[str], Port] = lambda name: open_port(name, BAUD),
        clock: Callable[[], float] = now,
    ) -> None:
        """`opening` is how far the gripper opens when it is switched on."""
        self._robot, self._name, self._clock, self._opening = robot, port, clock, opening
        self._open_port = open_port
        self._parts = tuple(_parts(robot, pulses))
        self._link: Link | None = None
        self._held = False  # whether we told it to stop, so that we may also tell it to go on

    # --- Backend ---

    def connect(self) -> RobotInfo:
        names = [part.name for part in self._parts]
        self._link = Link(self._name, names, open_port=self._open_port, clock=self._clock)
        try:
            board = self._link.meet()
            if board.chip != ESP32 or board.most_outputs < len(self._parts):
                raise ValueError(f"This kind of board doesn't work with this {APP_NAME} yet.")
            if board.firmware < OLDEST:
                old, new = (".".join(map(str, each)) for each in (board.firmware, OLDEST))
                raise ValueError(
                    f"The program on the arm's board is too old: {old}, and this {APP_NAME} needs "
                    f"{new}. `{APP_NAME} flash` updates it."
                )
            # If the arm still holds itself since the last time, it goes on doing that.
            self._board.ask(
                Kind.CONFIGURE, messages.configure([part.output for part in self._parts])
            )
            self.stop("hold")
        except BaseException:
            self.disconnect()  # or nobody could use the port any more, not even this program
            raise
        version = ".".join(map(str, board.firmware))
        name = f"{self._robot.profile.display_name} on {self._name}, with firmware {version}"
        return RobotInfo(name, simulated=False)

    def enable(self, before: Before = ignore) -> None:
        """One servo at a time. Each goes to where we guess that it is, and jumps if it isn't."""
        on = self._status().on
        start = self._pulses(self._guess())
        for i, (part, pulse) in enumerate(zip(self._parts, start, strict=True)):
            if on[i]:
                continue  # it holds its position since the last time
            before(part.name)
            # Whoever was asked just now may have taken longer than the board waits for us.
            self._board.ask(Kind.ENABLE, messages.enable(GO_ON))
            self._board.ask(Kind.ENABLE, messages.enable(i, pulse))
        self.stop("hold")  # so that it doesn't wait for us until the first movement

    def read(self) -> RobotState:
        status = self._status()
        guess = self._guess()
        values = [
            part.value(pulse) if on else value
            for part, pulse, on, value in zip(
                self._parts, status.pulses, status.on, (*guess.joints, guess.gripper), strict=True
            )
        ]
        *joints, opening = values
        problems = []
        if status.why is Why.LOST:
            problems.append("it heard nothing from this computer for a moment, and stopped")
        if status.why is Why.NO_ANSWER:
            problems.append(NO_SERVO_BOARD)
        return RobotState(self._clock(), np.array(joints), opening, True, None, tuple(problems))

    def write(self, targets: JointTargets) -> None:
        if self._held:
            self._board.ask(Kind.ENABLE, messages.enable(GO_ON))
            self._held = False
        # Nobody waits for the answer. If the board refuses it, the next answer that we wait for
        # comes after that one.
        self._board.send(Kind.SET_TARGETS, messages.targets(self._pulses(targets)))

    def stop(self, mode: StopMode) -> None:
        self._board.ask(Kind.STOP, messages.LET_GO if mode == "release" else messages.HOLD)
        self._held = mode == "hold"

    def disconnect(self) -> None:
        link, self._link = self._link, None
        if link:
            link.close()

    # --- The servos ---

    @property
    def _board(self) -> Link:
        if self._link is None:
            raise OSError("The arm isn't connected.")
        return self._link

    def _guess(self) -> JointTargets:
        """Where the arm is while its servos are off: where someone was asked to put it."""
        return JointTargets(self._robot.home, self._opening)

    def _pulses(self, targets: JointTargets) -> list[int]:
        values = (*targets.joints, targets.gripper)
        return [part.pulse(value) for part, value in zip(self._parts, values, strict=True)]

    def _status(self) -> Status:
        status = Status.read(self._board.ask(Kind.GET_STATE))
        if len(status.on) != len(self._parts):
            raise OSError("The arm's board has started anew. Its power may have dipped.")
        return status


def servos_of(robot: Robot) -> list[PwmServo]:
    """Its hobby servos: those of the joints, and then the gripper's."""
    actuators = [
        *(joint.actuator for joint in robot.profile.joints),
        robot.profile.gripper.actuator,
    ]
    return [servo for servo in actuators if isinstance(servo, PwmServo)]


def let_go(board: Link, servos: Iterable[PwmServo]) -> None:
    """No servo gets a pulse after this. Raises OSError or ValueError.

    A board that has restarted doesn't know that its servo board may still be at work. Only new
    settings end that, whatever they are.
    """
    board.ask(Kind.STOP, messages.LET_GO)
    outputs = [
        Output(*_place(servo), round(servo.pulse_us[0]), round(servo.pulse_us[1]), fastest=1)
        for servo in servos
    ]
    board.ask(Kind.CONFIGURE, messages.configure(outputs))


def _place(servo: PwmServo) -> tuple[bool, int]:
    """Whether it is on a servo board, and its number there or its pin."""
    number = servo.pin if servo.channel is None else servo.channel
    assert number is not None  # noqa: S101 - the profile makes sure
    return servo.channel is not None, number


def _parts(robot: Robot, pulses: Pulses) -> Iterator[_Part]:
    profile = robot.profile
    # Name, actuator, pulse at 0, microseconds for each unit, range, and speed.
    parts: list[tuple[str, object, float, float, tuple[float, float], float]] = [
        (joint.name.replace("_", " "), joint.actuator, zero, scale, joint.limits, joint.max_speed)
        for joint, zero, scale in zip(profile.joints, pulses.zeros, pulses.per_radian, strict=True)
    ]
    gripper = profile.gripper
    width = pulses.open - pulses.closed
    parts.append(
        ("gripper", gripper.actuator, pulses.closed, width, (0, 1), 1 / gripper.seconds_to_close)
    )
    for name, actuator, zero, scale, ends, speed in parts:
        assert isinstance(actuator, PwmServo)  # noqa: S101 - the profile makes sure
        low, high = sorted(zero + scale * end for end in ends)
        least, most = actuator.pulse_us
        if low < least - 0.5 or high > most + 0.5 or high - low < 1:
            raise ValueError(
                f"The {name} would need pulses from {low:.0f} to {high:.0f} microseconds, and its "
                f"servo takes {least:g} to {most:g}. Run `{APP_NAME} setup` again."
            )
        fastest = min(math.ceil(speed * abs(scale) * SPARE), 0xFFFF)
        yield _Part(
            name, zero, scale, Output(*_place(actuator), math.ceil(low), math.floor(high), fastest)
        )
