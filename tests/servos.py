"""A fake arm: smart servos on one cable, down to the bytes. It breaks in any way it is told to.

It is written from the maker's documents and not from ropaca's own driver, so that the same mistake
can't be in both. The register numbers are those of Feetech's STS3215:
https://docs.waveshare.com/Memory_Map_Explanation/ST_Servo_Memory_Map_Explanation
"""

import math
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

from ropaca.robot import Robot
from ropaca.schemas import Profile
from ropaca.serial_bus import Encoders

TURN = 4096  # steps in one turn
FASTEST = 3400.0  # steps a second
LAG = 0.04  # seconds that a servo is behind its target

EVERYONE = 0xFE
PING, READ, WRITE, SYNC_READ, SYNC_WRITE = 0x01, 0x02, 0x03, 0x82, 0x83

ID, LOWEST, HIGHEST, OFFSET, MODE = 5, 9, 11, 31, 33
TORQUE, TARGET, SPEED, TORQUE_LIMIT, LOCK = 40, 42, 46, 48, 55
PLACE, NOW, LOAD, VOLTAGE, HEAT, STATUS, MOVING, CURRENT = 56, 58, 60, 62, 63, 65, 66, 69

# What a new servo has in it, as address: (value, bytes). The rest is 0, and so is the target.
NEW = {
    0: (3, 1),  # firmware 3.10
    1: (10, 1),
    3: (777, 2),  # the model: STS3215
    7: (250, 1),  # it waits half a millisecond before it answers
    8: (1, 1),  # it answers to everything
    HIGHEST: (4095, 2),
    13: (70, 1),  # too hot, in degrees
    14: (140, 1),  # too many volts, in tenths
    15: (40, 1),  # too few
    16: (1000, 2),  # the torque limit after switching on, in tenths of a percent
    18: (12, 1),  # speeds are in steps a second, and 0 means as fast as it can
    34: (20, 1),  # percent of its torque that are left after an overload
    35: (200, 1),  # hundredths of a second until then
    36: (80, 1),  # percent that count as one
    TORQUE_LIMIT: (1000, 2),
    LOCK: (1, 1),
    VOLTAGE: (121, 1),
    HEAT: (31, 1),
}
KEPT = 40  # what comes before this address survives without power, if it was written unlocked


class Clock:
    """Time that only passes when someone waits."""

    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def sleep(self, seconds: float) -> None:
        self.now += seconds


class RealClock(Clock):
    """A fake arm on a port that other programs can open has to keep to real time."""

    def __call__(self) -> float:
        return time.monotonic()

    def sleep(self, seconds: float) -> None:
        time.sleep(seconds)


class SlowClock(RealClock):
    """The board stops if it hears nothing for a quarter of a second, and a busy computer can be
    that late. So time passes more slowly for this one."""

    def __call__(self) -> float:
        return time.monotonic() / 4


@dataclass
class Servo:
    place: float = 2048.0  # where it really is, in steps. This can be more than one turn
    registers: bytearray = field(default_factory=lambda: bytearray(128))
    kept: bytearray = field(default_factory=lambda: bytearray(KEPT))
    stuck: bool = False  # something holds it

    def __post_init__(self) -> None:
        for address, (value, size) in NEW.items():
            self[address, size] = value
        self.kept[:] = self.registers[:KEPT]

    def __getitem__(self, where: tuple[int, int]) -> int:
        address, size = where
        return int.from_bytes(self.registers[address : address + size], "little")

    def __setitem__(self, where: tuple[int, int], value: int) -> None:
        address, size = where
        self.registers[address : address + size] = value.to_bytes(size, "little")

    @property
    def offset(self) -> int:
        """Bit 11 is the sign. What the servo says is where it is, minus this."""
        value = self[OFFSET, 2]
        return -(value & 0x7FF) if value & 0x800 else value

    def restart(self) -> None:
        """As after a dip in the voltage: everything that wasn't saved is gone."""
        fresh = Servo()
        self.registers[:] = fresh.registers
        self.registers[:KEPT] = self.kept

    def write(self, address: int, data: bytes) -> None:
        for at, value in enumerate(data, address):
            if at >= PLACE or at < ID:  # these can only be read
                continue
            self.registers[at] = value
            if at < KEPT and not self.registers[LOCK]:
                self.kept[at] = value

    def save(self, address: int, data: bytes) -> None:
        """What a program for setting up servos does."""
        self.write(LOCK, b"\x00")
        self.write(address, data)
        self.write(LOCK, b"\x01")

    def limit(self, lowest: int, highest: int) -> None:
        self.save(LOWEST, lowest.to_bytes(2, "little") + highest.to_bytes(2, "little"))

    def move(self, seconds: float) -> None:
        said = (round(self.place) - self.offset) % TURN
        speed = 0.0
        if self[TORQUE, 1] == 1:
            target = self[TARGET, 2]
            if self[HIGHEST, 2]:
                target = min(max(target, self[LOWEST, 2]), self[HIGHEST, 2])
            # It goes there without ever crossing the step from 4095 to 0, also if that is longer.
            missing = target - said
            fastest = self[SPEED, 2] or FASTEST
            speed = max(-fastest, min(fastest, missing / LAG))
            # The torque it needs. A little if it only moves, and all it has if it can't.
            load = 1000 if self.stuck and abs(missing) > 20 else min(1000, abs(speed) / 10)
            self[LOAD, 2] = int(min(load, self[TORQUE_LIMIT, 2])) | (0x400 if missing < 0 else 0)
            if not self.stuck:
                self.place += speed * seconds
        said = (round(self.place) - self.offset) % TURN
        self[PLACE, 2] = said
        self[NOW, 2] = abs(int(speed)) | (0x8000 if speed < 0 else 0)
        self[MOVING, 1] = int(abs(speed) > 5)


class Servos:
    """The other end of a serial port, with the part of pySerial's interface that ropaca uses."""

    def __init__(self, ids: Iterable[int] = range(1, 7), clock: Clock | None = None) -> None:
        self.servos = {number: Servo() for number in ids}
        for number, servo in self.servos.items():
            servo.save(ID, bytes([number]))
        self.clock = clock or Clock()
        self.log: list[bytes] = []  # every message that got here
        self.closed = False

        # What can go wrong.
        self.silent: set[int] = set()  # these have no power, or a cable is loose
        self.unplugged = False
        self.late = 0.0002  # seconds until an answer arrives
        self.lose: Callable[[bytes], bool] = lambda message: False  # on the way there, or back
        self.spoil: Callable[[bytes], bytes] = lambda message: message

        self._moved = self.clock()
        self._answers: list[tuple[float, bytes]] = []  # when they arrive

    def __getitem__(self, number: int) -> Servo:
        return self.servos[number]

    # --- pySerial's side ---

    def write(self, data: bytes) -> int:
        self._be_there()
        for message in _messages(data):
            self.log.append(message)
            if not self.lose(message):
                self.pass_time()
                self._obey(message)
                self.servos = {servo[ID, 1]: servo for servo in self.servos.values()}
                self.pass_time()
        return len(data)

    def read(self, size: int = 1) -> bytes:
        """What has arrived, up to `size` bytes. Waits a little if that isn't enough."""
        self._be_there()
        if sum(len(data) for when, data in self._answers if when <= self.clock()) < size:
            self.clock.sleep(0.002)
        got = b"".join(data for when, data in self._answers if when <= self.clock())
        still = [(when, data) for when, data in self._answers if when > self.clock()]
        self._answers = [(0.0, got[size:]), *still] if got[size:] else still
        return got[:size]

    def reset_input_buffer(self) -> None:
        self._be_there()
        self._answers = [answer for answer in self._answers if answer[0] > self.clock()]

    def close(self) -> None:
        self.closed = True

    def _be_there(self) -> None:
        if self.unplugged or self.closed:
            raise OSError(6, "Device not configured")

    # --- The servos' side ---

    def pass_time(self) -> None:
        """Move on to where the servos are by now."""
        now = self.clock()
        while now - self._moved > 1e-9:
            step = min(0.002, now - self._moved)
            for servo in self.servos.values():
                servo.move(step)
            self._moved += step

    def _obey(self, message: bytes) -> None:
        number, what, data = message[2], message[4], message[5:-1]
        if what == SYNC_WRITE:
            address, size = data[0], data[1]
            for start in range(2, len(data), size + 1):
                if servo := self._listening(data[start]):
                    servo.write(address, data[start + 1 : start + 1 + size])
        elif what == SYNC_READ:
            address, size = data[0], data[1]
            for asked in data[2:]:
                servo = self._listening(asked)
                if servo is None:
                    break  # they take turns, so those after it wait for it in vain
                self._answer(asked, servo, bytes(servo.registers[address : address + size]))
        elif number == EVERYONE:
            if what == WRITE:
                for asked in self.servos:
                    if servo := self._listening(asked):
                        servo.write(data[0], data[1:])
        elif servo := self._listening(number):
            if what == READ:
                self._answer(number, servo, bytes(servo.registers[data[0] : data[0] + data[1]]))
                return
            if what == WRITE:
                servo.write(data[0], data[1:])
            self._answer(number, servo, b"")

    def _listening(self, number: int) -> Servo | None:
        return None if number in self.silent else self.servos.get(number)

    def _answer(self, number: int, servo: Servo, data: bytes) -> None:
        body = bytes([number, len(data) + 2, servo[STATUS, 1], *data])
        message = self.spoil(b"\xff\xff" + body + bytes([~sum(body) & 0xFF]))
        if not self.lose(message):
            self._answers.append((self.clock() + self.late, message))


def _messages(data: bytes) -> list[bytes]:
    """Splits what was sent. A servo ignores everything that isn't a whole and correct message."""
    found = []
    while len(data) >= 6:
        size = data[3] + 4
        message, body = data[:size], data[2 : size - 1]
        if data[:2] != b"\xff\xff" or len(message) < size or ~sum(body) & 0xFF != message[-1]:
            data = data[1:]
            continue
        found.append(message)
        data = data[size:]
    return found


@dataclass
class ServoArm:
    """A fake arm that is ready for ropaca, and stands in its home pose with its gripper closed."""

    robot: Robot
    encoders: Encoders
    servos: Servos

    @classmethod
    def like(cls, robot: Robot, clock: Clock | None = None) -> "ServoArm":
        """The same arm, but with servos. No two of them are mounted in the same way."""
        data = robot.profile.model_dump()
        data["controller"] = {"backend": "serial_bus"}
        for i, part in enumerate((*data["joints"], data["gripper"]), 1):
            part["actuator"] = {"type": "bus_servo", "id": i, "model": "sts3215"}
        data["joints"][1]["reversed"] = True
        return cls.of(Robot(Profile.model_validate(data), robot.file), clock)

    @classmethod
    def of(cls, robot: Robot, clock: Clock | None = None) -> "ServoArm":
        """For an arm whose profile already has servos with the IDs 1 to 6."""
        servos, zeros = Servos(range(1, len(robot.joints) + 2), clock), []
        for i, joint in enumerate(robot.profile.joints):
            servo, sign = servos[i + 1], -1 if joint.reversed else 1
            zero = 300 + 900 * i  # anywhere on its encoder
            low, high = joint.limits
            servo.save(OFFSET, _signed(round(zero + sign * steps((low + high) / 2)) - 2048))
            half = math.ceil(steps(high - low) / 2) + 2
            servo.limit(2048 - half, 2048 + half)
            servo.place = zero + sign * steps(joint.home)
            zeros.append(zero)
        servos.pass_time()
        servos[len(zeros) + 1].place = 2700  # closed. It opens by counting backwards
        servos[len(zeros) + 1].limit(1498, 2702)
        for servo in servos.servos.values():
            servo.move(0)
        return cls(robot, Encoders(zeros, closed=2700, open=1500), servos)


def steps(radians: float) -> float:
    return radians * TURN / math.tau


def _signed(offset: int) -> bytes:
    offset = (offset + 2048) % TURN - 2048
    return (min(abs(offset), 2047) | (0x800 if offset < 0 else 0)).to_bytes(2, "little")


def servos(arm: ServoArm) -> list[Servo]:
    return list(arm.servos.servos.values())


def places(arm: ServoArm) -> list[float]:
    arm.servos.pass_time()
    return [servo.place for servo in servos(arm)]


def moves(arm: ServoArm, seconds: float = 0.5) -> bool:
    before = places(arm)
    time.sleep(seconds)
    return any(abs(new - old) > 15 for new, old in zip(places(arm), before, strict=True))


def comes_to_rest(arm: ServoArm) -> bool:
    """Soon, and for good. How soon exactly, a busy computer can't tell."""
    return any(not moves(arm) for _ in range(4)) and not moves(arm, 1)
