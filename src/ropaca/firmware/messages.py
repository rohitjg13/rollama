"""What the computer and the board of a homemade arm say to each other. See docs/firmware.md."""

import binascii
import enum
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Self

VERSION = 1
MOST = 129  # bytes that a message can carry, enough to configure 16 outputs
ANSWER, ERROR = 0x80, 0xFF
HOLD, LET_GO = b"\0", b"\1"  # what STOP can say
GO_ON = 0xFF  # instead of an output


class Kind(enum.IntEnum):
    HELLO = 1
    CONFIGURE = 2
    ENABLE = 3
    SET_TARGETS = 4
    GET_STATE = 5
    STOP = 6
    HEARTBEAT = 7


class Phase(enum.IntEnum):
    NEW = 0
    CONFIGURED = 1
    MOVING = 2
    STOPPED = 3


class Why(enum.IntEnum):
    """Why it stopped."""

    NONE = 0
    ASKED = 1
    LOST = 2  # it heard nothing from the computer
    NO_ANSWER = 3  # from the PCA9685


class Damaged(ValueError):
    """This isn't a message, or not one that this version can read."""


@dataclass(frozen=True)
class Message:
    kind: int
    number: int
    content: bytes = b""
    version: int = VERSION

    def pack(self) -> bytes:
        if len(self.content) > MOST:
            raise ValueError(f"A message can't carry more than {MOST} bytes.")
        inside = bytes([self.version, self.kind, self.number]) + self.content
        return _without_zeros(inside + struct.pack("<H", _checksum(inside))) + b"\0"

    @classmethod
    def unpack(cls, frame: bytes) -> Self:
        """The bytes up to a zero, with or without it."""
        whole = _with_zeros(frame.removesuffix(b"\0"))
        inside, checksum = whole[:-2], whole[-2:]
        if len(inside) < 3 or struct.pack("<H", _checksum(inside)) != checksum:
            raise Damaged("The checksum is wrong.")
        version, kind, number = inside[:3]
        return cls(kind, number, inside[3:], version)


@dataclass(frozen=True)
class Board:
    """The answer to HELLO."""

    firmware: tuple[int, int, int]
    chip: int
    most_outputs: int
    own_number: bytes

    @classmethod
    def read(cls, content: bytes) -> Self:
        major, minor, patch, chip, most = _take("<5B", content[:5])
        return cls((major, minor, patch), chip, most, content[5:])


@dataclass(frozen=True)
class Output:
    channel: bool  # on a PCA9685, or else a pin of the board
    number: int
    shortest: int  # pulses in microseconds
    longest: int
    fastest: int  # microseconds a second

    def pack(self) -> bytes:
        return struct.pack(
            "<2B3H", self.channel, self.number, self.shortest, self.longest, self.fastest
        )


def configure(outputs: Sequence[Output]) -> bytes:
    return bytes([len(outputs)]) + b"".join(output.pack() for output in outputs)


def enable(output: int, pulse: int = 0) -> bytes:
    return struct.pack("<BH", output, pulse)


def targets(pulses: Sequence[int]) -> bytes:
    return struct.pack(f"<{len(pulses)}H", *pulses)


@dataclass(frozen=True)
class Status:
    phase: Phase
    why: Why
    on: tuple[bool, ...]
    pulses: tuple[int, ...]

    @classmethod
    def read(cls, content: bytes) -> Self:
        phase, why, on, count = _take("<BBHB", content[:5])
        pulses = _take(f"<{count}H", content[5:])
        try:
            known = Phase(phase), Why(why)
        except ValueError as error:
            raise Damaged(str(error)) from None
        return cls(*known, tuple(bool(on >> i & 1) for i in range(count)), pulses)


def _take(form: str, content: bytes) -> tuple[int, ...]:
    try:
        return struct.unpack(form, content)
    except struct.error as error:
        raise Damaged(str(error)) from None


def _checksum(data: bytes) -> int:
    return binascii.crc_hqx(data, 0xFFFF)


def _without_zeros(data: bytes) -> bytes:
    """COBS: before each stretch without a zero is how far it is to the next one. A message is so
    short that a stretch always fits."""
    return b"".join(bytes([len(part) + 1]) + part for part in data.split(b"\0"))


def _with_zeros(packed: bytes) -> bytes:
    parts, at = [], 0
    while at < len(packed):
        step = packed[at]
        part = packed[at + 1 : at + step]
        if step == 0 or len(part) != step - 1:
            raise Damaged("It isn't packed right.")
        parts.append(part)
        at += step
    return b"\0".join(parts)
