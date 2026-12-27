"""Arms made of smart servos that share a serial cable, such as the SO-101."""

import contextlib
import math
from collections.abc import Callable, Collection, Iterator, Sequence
from dataclasses import dataclass

import numpy as np

from ropaca import APP_NAME
from ropaca.robot import Robot
from ropaca.schemas.profile import BusServo
from ropaca.serial_bus.bus import Bus, NoAnswer, Port, open_port
from ropaca.types import Before, JointTargets, RobotInfo, RobotState, StopMode, ignore, now

__all__ = ["Encoders", "SerialBus"]

TURN = 4096  # steps

# The number that a servo gives for its model, by the name in the profile.
MODELS = {"sts3215": 777}

# Registers, as in the maker's memory table. Numbers of two bytes have the lower one first.
SETTINGS = 0, 40  # the first, and how many: what a servo remembers without power
MODEL, ID, LOWEST, HIGHEST, PHASE, OFFSET, MODE = 3, 5, 9, 11, 18, 31, 33
STATE = 40, 31  # everything that changes while it runs
TORQUE, ACCELERATION, TARGET, LOCK, PLACE = 40, 41, 42, 55, 56
LOAD, VOLTAGE, HEAT, STATUS = 60, 62, 63, 65

# Bits of PHASE. Speeds are in steps a second, or else in 50 of them. It counts whole turns.
FINE_SPEEDS, COUNTS_TURNS = 0b100, 0b10000

# A servo also limits its own speed, to a little more than the arm ever needs. If anything goes
# wrong between here and there, it can't whip around.
SPARE = 1.5

# Steps, about 5 degrees. A servo that is switched on with its target further away than that would
# jump. If someone moves a limp arm while it is switched on, it is less.
NEAR = 57

# Bits of STATUS, as the rest of "the elbow servo ...".
FAULTS = {
    0b000001: "gets {volts:.1f} V, which is too much or too little",
    0b000010: "can't tell where it is",
    0b000100: "is too hot ({degrees} °C)",
    0b001000: "draws too much current",
    0b100000: "has to work too hard",
}
OVERLOAD = 0b100000

NOBODY = "None of the arm's servos answers. Is its power on? A USB cable alone doesn't move an arm."
UNPLUGGED = "The connection to the arm broke off. Its USB cable may be loose."
CALIBRATE = f"Run `{APP_NAME} setup` again."


@dataclass(frozen=True)
class Encoders:
    """Where the encoders of one particular arm stand. In steps from an encoder's own beginning,
    so it stays right if another program gives a servo another offset."""

    zeros: Sequence[int]  # with each of the model's joints at 0
    closed: int  # the gripper
    open: int


@dataclass(frozen=True)
class _Servo:
    """Turns a joint's angle, or how far the gripper is open, into a servo's steps and back."""

    number: int
    name: str
    middle: float  # of the range, as an angle or an opening
    scale: float  # steps for each radian, or from closed to open. Negative if it counts backwards
    low: int  # the range as targets for the servo
    high: int
    speed: int  # its own limit, in its own unit
    torque: int  # in tenths of a percent

    def target(self, value: float) -> int:
        steps = (self.low + self.high) / 2 + (value - self.middle) * self.scale
        return min(max(round(steps), self.low), self.high)

    def value(self, place: int) -> float:
        """Also right a little beyond the point where the steps begin again at 0."""
        steps = (place - (self.low + self.high) / 2 + TURN / 2) % TURN - TURN / 2
        return self.middle + steps / self.scale


class SerialBus:
    """A Backend. Every call comes back within a fraction of a second, or raises OSError."""

    def __init__(
        self,
        robot: Robot,
        port: str,
        encoders: Encoders,
        *,
        open_port: Callable[[str], Port] = open_port,
        clock: Callable[[], float] = now,
    ) -> None:
        self._robot, self._name, self._encoders = robot, port, encoders
        self._open_port, self._clock = open_port, clock
        self._bus: Bus | None = None
        self._servos: tuple[_Servo, ...] = ()
        self._on = False

    # --- Backend ---

    def connect(self) -> RobotInfo:
        self._bus = Bus(self._open_port(self._name), self._clock)
        try:
            self._servos = tuple(self._get_to_know())
        except BaseException:
            self.disconnect()  # or nobody could use the port any more, not even this program
            raise
        name = self._robot.profile.display_name
        return RobotInfo(f"{name} on {self._name}", simulated=False)

    def enable(self, before: Before = ignore) -> None:
        """Every servo has to confirm that its target is where it is. Only then it may move."""
        with self._cable() as bus:
            places = bus.read(self._numbers, PLACE, 2)
            start = {
                servo.number: b"\x00"  # it speeds up as fast as it can. ropaca does the rest
                + places[servo.number]
                + _two(0)  # no time limit
                + _two(servo.speed)
                + _two(servo.torque)
                for servo in self._servos
            }
            bus.write(ACCELERATION, start)
            # Look again. If the first answer was wrong, the arm would jump to where it never was.
            states = bus.read(self._numbers, *STATE)
            for servo in self._servos:
                state = states[servo.number]
                if abs(_number(state, TARGET) - _number(state, PLACE)) > NEAR:
                    raise ValueError(
                        f"The {servo.name} servo said two different things about where it is. Hold "
                        "the arm still while it is switched on."
                    )
            self._on = True
            bus.write(TORQUE, dict.fromkeys(self._numbers, b"\x01"))

    def read(self) -> RobotState:
        with self._cable() as bus:
            found = bus.read(self._numbers, *STATE)
        time = self._clock()
        problems: list[str] = []
        values, load = [], []
        for servo in self._servos:
            state = found[servo.number]
            values.append(servo.value(_number(state, PLACE)))
            load.append((_number(state, LOAD) & 0x3FF) / 1000)  # the next bit is its direction
            problems += self._faults(servo, state)
        *joints, opening = values
        return RobotState(time, np.array(joints), opening, False, np.array(load), tuple(problems))

    def vitals(self) -> tuple[float, int]:
        """The lowest voltage and the highest temperature, in °C, of all servos."""
        with self._cable() as bus:
            states = bus.read(self._numbers, *STATE).values()
        volts = min(_number(state, VOLTAGE, 1) for state in states) / 10
        return volts, max(_number(state, HEAT, 1) for state in states)

    def write(self, targets: JointTargets) -> None:
        values = (*targets.joints, targets.gripper)
        with self._cable() as bus:
            bus.send(
                TARGET,
                {s.number: _two(s.target(v)) for s, v in zip(self._servos, values, strict=True)},
            )

    def stop(self, mode: StopMode) -> None:
        """If some servos don't answer, all the others still stop."""
        with self._cable() as bus:
            if mode == "release":
                bus.write(TORQUE, dict.fromkeys(self._numbers, b"\x00"))
                self._on = False
                return
            bus.copy(self._numbers, PLACE, TARGET, 2)

    def disconnect(self) -> None:
        bus, self._bus = self._bus, None
        if bus:
            with contextlib.suppress(OSError):  # it may be unplugged, and then it is closed as well
                bus.close()

    # --- The servos ---

    @property
    def _numbers(self) -> list[int]:
        return [servo.number for servo in self._servos]

    def _faults(self, servo: _Servo, state: bytes) -> Iterator[str]:
        status = _number(state, STATUS, 1)
        if servo is self._servos[-1]:
            status &= ~OVERLOAD  # fingers that hold something press on it all the time
        for bit, fault in FAULTS.items():
            if status & bit:
                volts, degrees = _number(state, VOLTAGE, 1) / 10, _number(state, HEAT, 1)
                yield f"the {servo.name} servo {fault.format(volts=volts, degrees=degrees)}"
        if self._on and _number(state, TORQUE, 1) != 1:
            yield f"the {servo.name} servo has switched itself off, as after a dip in its power"

    def _get_to_know(self) -> Iterator[_Servo]:
        """Checks that these are the right servos, and that no target can surprise anyone."""
        profile, at = self._robot.profile, self._encoders
        # Name, actuator, steps at 0, range, steps for each radian, and speed.
        parts: list[tuple[str, object, int, tuple[float, float], float, float]] = []
        for joint, zero in zip(profile.joints, at.zeros, strict=True):
            name, scale = joint.name.replace("_", " "), TURN / math.tau
            scale = -scale if joint.reversed else scale
            parts.append((name, joint.actuator, zero, joint.limits, scale, joint.max_speed))
        gripper, width = profile.gripper, (at.open - at.closed + TURN / 2) % TURN - TURN / 2
        parts.append(
            ("gripper", gripper.actuator, at.closed, (0, 1), width, 1 / gripper.seconds_to_close)
        )
        servos = {a.id: name for name, a, *_ in parts if isinstance(a, BusServo)}
        with self._cable(servos) as bus:
            try:
                settings = bus.read(servos, *SETTINGS)
            except NoAnswer:
                raise NoAnswer([n for n in servos if not bus.ping(n)] or servos, {}) from None
        for name, actuator, zero, (least, most), scale, fastest in parts:
            assert isinstance(actuator, BusServo)  # noqa: S101 - the profile makes sure
            has = settings[actuator.id]
            check_model(name, actuator, has)
            if has[MODE] != 0 or has[PHASE] & COUNTS_TURNS:
                raise ValueError(
                    f"The {name} servo (ID {actuator.id}) is set up to turn round and round. "
                    f"{CALIBRATE}"
                )
            offset = offset_in(has)
            middle = (least + most) / 2
            half = abs(scale) * (most - least) / 2
            # Where the middle is for the servo, which counts from 0 to 4095 and never past that.
            centre = (zero + scale * middle - offset) % TURN
            low, high = math.ceil(centre - half), math.floor(centre + half)
            if low < 0 or high >= TURN or half < 1:
                raise ValueError(
                    f"The {name} servo counts past its end inside the joint's range, and would "
                    f"turn the wrong way round there. {CALIBRATE}"
                )
            # It never leaves its own limits, whatever it is told. So with others than setup gave
            # it, it would jump there once it is switched on, and no stop could prevent that.
            own = _pair(has, LOWEST), _pair(has, HIGHEST)
            if not own[0] <= low < high <= own[1] or own == (0, TURN - 1):
                raise ValueError(
                    f"The {name} servo (ID {actuator.id}) doesn't have the limits that setup gave "
                    "it. Either it is a new one, or another program has set it up, or this is "
                    f"another arm. {CALIBRATE}"
                )
            unit = 1 if has[PHASE] & FINE_SPEEDS else 50
            speed = min(math.ceil(fastest * abs(scale) * SPARE / unit), 0x7FFF)
            torque = actuator.max_torque_percent * 10
            yield _Servo(actuator.id, name, middle, scale, low, high, speed, torque)

    @contextlib.contextmanager
    def _cable(self, names: dict[int, str] | None = None) -> Iterator[Bus]:
        """Use the cable. What goes wrong with it becomes a sentence for the user."""
        if self._bus is None:
            raise OSError("The arm isn't connected.")
        names = names or {servo.number: servo.name for servo in self._servos}
        try:
            yield self._bus
        except NoAnswer as error:
            raise OSError(_silence(error.missing, names)) from None
        except OSError as error:
            raise OSError(UNPLUGGED) from error


def check_model(name: str, actuator: BusServo, settings: bytes) -> None:
    model = _pair(settings, MODEL)
    if model != MODELS[actuator.model]:
        raise ValueError(
            f"The {name} servo (ID {actuator.id}) isn't a {actuator.model.upper()}. It says that "
            f"it is model {model}. Is this the right arm?"
        )


def offset_in(settings: bytes) -> int:
    """What a servo takes away from where its encoder is, before it says so. Bit 11 is the sign."""
    offset = _pair(settings, OFFSET)
    return -(offset & 0x7FF) if offset & 0x800 else offset


def _silence(missing: Collection[int], names: dict[int, str]) -> str:
    if len(missing) == len(names):
        return NOBODY
    silent = [f"{names[number]} servo (ID {number})" for number in missing]
    if len(silent) == 1:
        return f"The {silent[0]} doesn't answer. Is the cable to it loose?"
    return (
        f"The {', the '.join(silent[:-1])} and the {silent[-1]} don't answer. Is the cable to the "
        "first of them loose?"
    )


def _number(state: bytes, register: int, size: int = 2) -> int:
    at = register - STATE[0]
    return int.from_bytes(state[at : at + size], "little")


def _pair(settings: bytes, register: int) -> int:
    return int.from_bytes(settings[register : register + 2], "little")


def _two(value: int) -> bytes:
    return value.to_bytes(2, "little")
