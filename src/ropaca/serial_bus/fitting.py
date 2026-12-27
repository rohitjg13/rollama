"""Gets to know one particular arm, while a person moves it by hand. Its motors stay off."""

import contextlib
import math
from collections.abc import Callable, Iterator, Mapping
from dataclasses import dataclass

import numpy as np

from ropaca.robot import Robot
from ropaca.schemas.profile import BusServo
from ropaca.serial_bus import (
    COUNTS_TURNS,
    HIGHEST,
    ID,
    LOCK,
    LOWEST,
    MODE,
    NOBODY,
    OFFSET,
    PHASE,
    PLACE,
    SETTINGS,
    TORQUE,
    TURN,
    UNPLUGGED,
    VOLTAGE,
    Encoders,
    check_model,
    offset_in,
)
from ropaca.serial_bus.bus import EVERYONE, Bus, NoAnswer, Port, open_port
from ropaca.types import Array, now

# How much of a joint's range someone has to go through before its middle counts as known, and how
# much more than all of it can't be true.
ENOUGH, TOO_MUCH = 0.9, 1.15

# Degrees. The arm stays this far away from the ends that it was moved to.
MARGIN = 1.0


@dataclass
class Part:
    """A joint or the gripper, and where its servo has been. Everything is in steps. Those of the
    servo count from its encoder's beginning, and go on past a whole turn."""

    name: str
    servo: BusServo
    least: float  # its range in the model
    most: float
    sign: int = 1  # -1 if the servo counts the other way than the model
    by_eye: str | None = None  # it has no ends. This is how it looks at 0
    now: float = 0
    low: float = 0
    high: float = 0
    marked: float | None = None  # where it was when it looked like that

    @property
    def turned(self) -> float:
        """The part of its range that it has been through."""
        return (self.high - self.low) / (self.most - self.least)


class Fitting:
    def __init__(
        self,
        robot: Robot,
        port: str,
        *,
        open_port: Callable[[str], Port] = open_port,
        clock: Callable[[], float] = now,
    ) -> None:
        """Raises OSError with a sentence for the user, as everything here does."""
        self._robot = robot
        self._bus = Bus(open_port(port), clock)
        self.joints = [
            Part(
                joint.name.replace("_", " "),
                _servo(joint.actuator),
                _steps(joint.limits[0]),
                _steps(joint.limits[1]),
                -1 if joint.reversed else 1,
                joint.zero_by_eye,
            )
            for joint in robot.profile.joints
        ]
        opens = _steps(abs(robot.finger(1) - robot.finger(0)))
        self.gripper = Part("gripper", _servo(robot.profile.gripper.actuator), 0, opens)
        self.parts = [*self.joints, self.gripper]
        self._numbers = [part.servo.id for part in self.parts]
        self._offsets: dict[int, int] = {}

    def close(self) -> None:
        self._bus.close()

    # --- Finding the servos ---

    def missing(self) -> list[Part]:
        return [part for part in self.parts if not self._bus.ping(part.servo.id)]

    def number(self, part: Part) -> None:
        """Give the only servo that is connected the number that belongs to this part."""
        found = [number for number in range(EVERYONE) if self._bus.ping(number)]
        if not found:
            raise OSError(
                "No servo answers. Is the power on, and is the cable plugged in at both ends?"
            )
        if len(found) > 1:
            raise OSError("More than one servo answers. Connect only this one.")
        old, new = found[0], part.servo.id
        if old != new:
            self._bus.write(LOCK, {old: b"\x00"})
            self._bus.send(ID, {old: bytes([new])})  # from here on, it answers to the new one
            self._bus.write(LOCK, {new: b"\x01"})

    def let_go(self) -> None:
        """Switch the motors off. If some servos don't answer, the others still go limp."""
        with self._explained():
            self._bus.write(TORQUE, dict.fromkeys(self._numbers, b"\x00"))

    def begin(self) -> float:
        """Switch the motors off, and look where everything is. Returns the lowest voltage."""
        self.let_go()
        with self._explained():
            settings = self._bus.read(self._numbers, *SETTINGS)
            volts = self._bus.read(self._numbers, VOLTAGE, 1).values()
        for part in self.parts:
            check_model(part.name, part.servo, settings[part.servo.id])
        self._offsets = {number: offset_in(has) for number, has in settings.items()}
        places = self._places()
        for part in self.parts:
            part.now = part.low = part.high = places[part.servo.id]
        return min(each[0] for each in volts) / 10

    # --- While someone moves the arm ---

    def look(self) -> None:
        """Call this often. Between two looks, no servo may turn by half a turn."""
        places = self._places()
        for part in self.parts:
            part.now += _wrapped(places[part.servo.id] - part.now)
            part.low, part.high = min(part.low, part.now), max(part.high, part.now)

    def angles(self, encoders: Encoders) -> Array:
        """What the joints read, in radians."""
        zeros = zip(self.joints, encoders.zeros, strict=True)
        return np.array([_radians(part.sign * _wrapped(part.now - zero)) for part, zero in zeros])

    def encoders(self) -> Encoders:
        """Call this with the gripper closed. The middle of what each joint has been through is the
        middle of its range in the model."""
        zeros = []
        for part in self.joints:
            middle = (part.low + part.high - part.sign * (part.least + part.most)) / 2
            zeros.append(round(middle if part.marked is None else part.marked) % TURN)
        gripper = self.gripper
        nearer_to_low = gripper.now - gripper.low < gripper.high - gripper.now
        closed, way = (gripper.low, 1) if nearer_to_low else (gripper.high, -1)
        if abs(gripper.now - closed) > gripper.most / 4:
            raise ValueError("The gripper isn't closed. Press its fingers together.")
        return Encoders(zeros, round(closed) % TURN, round(closed + way * gripper.most) % TURN)

    def ends(self, encoders: Encoders) -> dict[str, tuple[float, float]]:
        """How far each joint may turn, in degrees: no further than the model says, and than this
        arm can."""
        found = {}
        for joint, part, start in zip(
            self._robot.profile.joints, self.joints, encoders.zeros, strict=True
        ):
            least, most = joint.limits_deg
            if part.marked is None:
                zero = part.now - _wrapped(part.now - start)
                turned = [_degrees(part.sign * (end - zero)) for end in (part.low, part.high)]
                least, most = max(least, min(turned) + MARGIN), min(most, max(turned) - MARGIN)
            found[joint.name] = round(least, 1), round(most, 1)
        return found

    def save(self, encoders: Encoders, ends: Mapping[str, tuple[float, float]]) -> None:
        """Tell each servo what it has to know by itself, also without power.

        It counts from 0 to 4095, and must never get past that inside its range. And it refuses to
        go where this arm can't, whatever a program tells it.
        """
        ranges = [
            sorted(zero + part.sign * _steps(math.radians(end)) for end in both)
            for part, zero, both in zip(self.joints, encoders.zeros, ends.values(), strict=True)
        ]
        width = _wrapped(encoders.open - encoders.closed)
        ranges.append(sorted((encoders.closed, encoders.closed + width)))
        phases = self._bus.read(self._numbers, PHASE, 1)
        write: dict[int, dict[int, bytes]] = {
            OFFSET: {},
            LOWEST: {},
            HIGHEST: {},
            MODE: dict.fromkeys(self._numbers, b"\x00"),
            PHASE: {n: bytes([phase[0] & ~COUNTS_TURNS]) for n, phase in phases.items()},
        }
        for number, (low, high) in zip(self._numbers, ranges, strict=True):
            offset = round(_wrapped((low + high) / 2 - TURN / 2))
            offset = max(-2047, min(2047, offset))
            half = math.ceil((high - low) / 2) + 2
            write[OFFSET][number] = _two(abs(offset) | (0x800 if offset < 0 else 0))
            write[LOWEST][number] = _two(max(0, TURN // 2 - half))
            write[HIGHEST][number] = _two(min(TURN - 1, TURN // 2 + half))
        with self._explained():
            self._bus.write(LOCK, dict.fromkeys(self._numbers, b"\x00"))
            try:
                for register, values in write.items():
                    self._bus.write(register, values)
            finally:
                self._bus.write(LOCK, dict.fromkeys(self._numbers, b"\x01"))
            settings = self._bus.read(self._numbers, *SETTINGS)
        self._offsets = {number: offset_in(has) for number, has in settings.items()}

    def _places(self) -> dict[int, int]:
        """Where the encoders are, whatever offset their servos take away from that."""
        with self._explained():
            found = self._bus.read(self._numbers, PLACE, 2)
        return {n: int.from_bytes(place, "little") + self._offsets[n] for n, place in found.items()}

    @contextlib.contextmanager
    def _explained(self) -> Iterator[None]:
        try:
            yield
        except NoAnswer as error:
            silent = [part.name for part in self.parts if part.servo.id in error.missing]
            if len(silent) == len(self.parts):
                raise OSError(NOBODY) from None
            names, verb = " and the ".join(silent), "don't" if len(silent) > 1 else "doesn't"
            raise OSError(f"The {names} {verb} answer. Is a cable loose?") from None
        except OSError as error:
            raise OSError(UNPLUGGED) from error


def _servo(actuator: object) -> BusServo:
    if not isinstance(actuator, BusServo):
        raise ValueError("This arm has no smart servos.")
    return actuator


def _steps(radians: float) -> float:
    return radians * TURN / math.tau


def _radians(steps: float) -> float:
    return steps * math.tau / TURN


def _degrees(steps: float) -> float:
    return steps * 360 / TURN


def _wrapped(steps: float) -> float:
    """The short way round, as at most half a turn."""
    return (steps + TURN / 2) % TURN - TURN / 2


def _two(value: int) -> bytes:
    return value.to_bytes(2, "little")
