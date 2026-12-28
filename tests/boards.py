"""A simulated board for a homemade arm. It runs the firmware's own code, compiled for here."""

import ctypes
import functools
import math
import shutil
import subprocess
import sys
import tempfile
import threading
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest

from ropaca.firmware import FirmwareArm, Pulses
from ropaca.firmware.messages import Message
from ropaca.robot import Robot
from ropaca.schemas import Profile
from servos import Clock

FIRMWARE = Path(__file__).parents[1] / "firmware"
TICK = 0.005  # seconds between two looks at the clock, as on the real board


@functools.cache
def _library() -> ctypes.CDLL:
    if sys.platform == "win32":
        pytest.skip("ropaca moves no homemade arm on Windows")
    compiler = shutil.which("c++") or shutil.which("g++")
    if compiler is None:
        pytest.skip("There is no C++ compiler here.")
    folder = tempfile.TemporaryDirectory()
    built = Path(folder.name) / "board.so"
    strict = ["-std=c++17", "-O1", "-Wall", "-Wextra", "-Wconversion", "-Werror"]
    strict += ["-fsanitize=undefined", "-fsanitize-trap=undefined"]  # or else it goes unnoticed
    sources = [FIRMWARE / "lib/board/board.cpp", FIRMWARE / "host/host.cpp"]
    include = f"-I{FIRMWARE / 'lib/board'}"
    subprocess.run(
        [compiler, *strict, "-shared", "-fPIC", include, "-o", built, *sources], check=True
    )
    library = ctypes.CDLL(str(built))
    library.board_new.restype = ctypes.c_void_p
    library.board_delete.argtypes = [ctypes.c_void_p]
    library.board_connect_servo_board.argtypes = [ctypes.c_void_p, ctypes.c_bool]
    library.board_receive.argtypes = [
        ctypes.c_void_p,
        ctypes.c_char_p,
        ctypes.c_size_t,
        ctypes.c_uint32,
    ]
    library.board_tick.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
    library.board_pulse.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
    library.board_pulse.restype = ctypes.c_uint16
    library.board_sent.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t]
    library.board_sent.restype = ctypes.c_size_t
    weakref.finalize(library, folder.cleanup)
    return library


class FakeBoard:
    """The board, and the cable to it. A test may ask it things while a program talks to it."""

    def __init__(self, clock: Clock | None = None) -> None:
        self.clock = clock or Clock()
        self._lock = threading.RLock()
        self._library = _library()
        self._board = self._library.board_new()
        self._ticked = self.clock() - TICK
        self.catch_up()

    def __del__(self) -> None:
        if hasattr(self, "_board"):  # not if the test was skipped before there was one
            self._library.board_delete(self._board)

    def _microseconds(self, seconds: float) -> int:
        return round(seconds * 1e6) & 0xFFFFFFFF

    def catch_up(self) -> int:
        """Do what the board did since the last time. Returns its time now, in microseconds. Whoever
        needs that must not look at the clock again, or time could run backwards for the board."""
        with self._lock:
            now = self.clock()
            while self._ticked + TICK <= now + 1e-9:
                self._ticked += TICK
                self._library.board_tick(self._board, self._microseconds(self._ticked))
            return self._microseconds(now)

    def restart(self) -> None:
        """As after a dip in its power."""
        self._library.board_delete(self._board)
        self._board = self._library.board_new()
        self._ticked = self.clock() - TICK
        self.catch_up()

    def connect_servo_board(self, there: bool) -> None:
        self.catch_up()
        self._library.board_connect_servo_board(self._board, there)

    def hear(self, data: bytes) -> None:
        with self._lock:
            now = self.catch_up()
            self._library.board_receive(self._board, data, len(data), now)

    def say(self) -> bytes:
        """What it sent since the last time."""
        buffer = ctypes.create_string_buffer(4096)
        with self._lock:
            self.catch_up()
            size = self._library.board_sent(self._board, buffer, len(buffer))
        return buffer.raw[:size]

    def ask(self, kind: int, content: bytes = b"", number: int = 0) -> Message:
        self.hear(Message(kind, number, content).pack())
        answer = self.say()
        assert answer.count(0) == 1, answer
        message = Message.unpack(answer)
        assert message.number == number
        return message

    def pulse(self, output: int) -> int:
        with self._lock:
            self.catch_up()
            return int(self._library.board_pulse(self._board, output))


class Cable:
    """A `serial.Serial` with a board at its end."""

    def __init__(self, board: FakeBoard) -> None:
        self.board = board
        self.closed = self.unplugged = False
        self.arrived = b""  # what has arrived, and nobody has read yet
        self.loses: Callable[[int], bool] = lambda count: False  # which messages get lost
        self.count = 0
        self.deaf_until = -math.inf  # while it starts
        self._coming: list[tuple[float, bytes]] = []
        self.delay = 0.004

    def write(self, data: bytes, /) -> int:
        self._check()
        self.count += 1
        if not self.loses(self.count) and self.board.clock() >= self.deaf_until:
            self.board.hear(data)
            self._coming.append((self.board.clock() + self.delay, self.board.say()))
        return len(data)

    def read(self, size: int = 1, /) -> bytes:
        """Gives up after two milliseconds, like the real one."""
        self._check()
        now = self.board.clock()
        new = b"".join(data for at, data in self._coming if at <= now)
        self._coming = [each for each in self._coming if each[0] > now]
        self.arrived += new
        if not self.arrived:
            self.board.clock.sleep(0.002)
        found, self.arrived = self.arrived[:size], self.arrived[size:]
        return found

    def reset_input_buffer(self) -> None:
        self._coming.clear()
        self.arrived = b""

    def close(self) -> None:
        self.closed = True

    def _check(self) -> None:
        if self.unplugged or self.closed:
            raise OSError("[Errno 6] Device not configured")


@dataclass
class BoardArm:
    """A fake homemade arm that is ready for ropaca."""

    robot: Robot
    pulses: Pulses
    board: FakeBoard
    cable: Cable
    backend: FirmwareArm

    @classmethod
    def like(cls, robot: Robot, clock: Clock | None = None) -> "BoardArm":
        """The same arm, but with hobby servos. No two of them are mounted in the same way."""
        data = robot.profile.model_dump()
        data["controller"] = {"backend": "firmware", "board": "esp32"}
        pins = (13, 14, 25, 26, 27)
        for i, part in enumerate((*data["joints"], data["gripper"])):
            place = {"pin": pins[i]} if i < len(pins) else {"channel": i - len(pins)}
            part["actuator"] = {"type": "pwm_servo", "travel_deg": 360, **place}
        if data["gripper"]["open_mm"] is not None:  # the servo turns, and the model's joint slides
            data["gripper"] |= {"closed_deg": 252, "open_deg": 108}
        fake = Robot(Profile.model_validate(data), robot.file)
        zeros, scales = [], []
        for i, joint in enumerate(fake.profile.joints):
            scales.append((-1 if i == 1 else 1) * 2000 / math.tau)
            zeros.append(1500 - scales[-1] * sum(joint.limits) / 2)
        pulses = Pulses(zeros, scales, closed=1900, open=1100)
        board = FakeBoard(clock)
        cable = Cable(board)
        backend = FirmwareArm(
            fake, "/dev/fake", pulses, open_port=lambda name: cable, clock=board.clock
        )
        return cls(fake, pulses, board, cable, backend)
