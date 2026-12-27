"""The cable that smart servos share: one question at a time, and short waits for the answers.

The messages are those of Feetech's STS series. docs/decisions.md says why ropaca has its own code
for them.
"""

from collections import deque
from collections.abc import Callable, Collection, Mapping
from typing import Protocol

from ropaca.types import now

BAUD = 1_000_000
START, EVERYONE = b"\xff\xff", 0xFE
PING, SYNC_READ, SYNC_WRITE = 0x01, 0x82, 0x83
OVERHEAD = 6  # bytes of an answer that aren't data

# A servo answers within a millisecond or two, but a USB adapter may sit on that for 16. All
# attempts together have to take less than what the control loop puts up with.
PATIENCE = 0.03
ATTEMPTS = 3
# Sending takes no time. But if the computer does something else meanwhile, pySerial counts that
# too, and with less than this, a short pause looked like a broken cable.
SENDING = 0.1


class Port(Protocol):
    """What ropaca uses of a `serial.Serial`. `read` has to give up after a few milliseconds."""

    def write(self, data: bytes, /) -> int | None: ...
    def read(self, size: int = 1, /) -> bytes: ...
    def reset_input_buffer(self) -> None: ...
    def close(self) -> None: ...


class NoAnswer(OSError):
    """Some servos didn't answer, although they were asked several times."""

    def __init__(self, missing: Collection[int], answers: Mapping[int, bytes]) -> None:
        self.missing = tuple(sorted(missing))
        self.answers = answers  # from the others
        super().__init__(f"no answer from {', '.join(map(str, self.missing))}")


def open_port(name: str, baud: int | None = None) -> Port:
    """Raises OSError with a sentence for the user."""
    import serial  # here, because most of what ropaca does needs no real arm

    try:
        port: Port = serial.Serial(
            name, baud or BAUD, timeout=0.002, write_timeout=SENDING, exclusive=True
        )
        return port
    except serial.SerialException as error:
        text = str(error).lower()
    if "lock" in text or "busy" in text or "access is denied" in text:
        raise OSError(f"Another program is using the arm on {name}. Close that first.")
    if "permission" in text:
        raise OSError(
            f"You aren't allowed to use {name}. On Linux, `sudo usermod -aG dialout $USER` changes "
            "that, once you have logged out and in again."
        )
    raise OSError(f"There is no arm on {name}. Is its USB cable plugged in?")


def ports() -> dict[str, str]:
    """The names of the serial ports on USB, and what is plugged in there."""
    from serial.tools import list_ports

    return {port.device: port.description for port in sorted(list_ports.comports()) if port.vid}


class Bus:
    def __init__(self, port: Port, clock: Callable[[], float] = now) -> None:
        self._port, self._clock = port, clock
        self._sizes: deque[int] = deque(maxlen=ATTEMPTS)  # of the last answers

    def ping(self, number: int) -> bool:
        return bool(self._ask(_message(number, PING), [number], 0))

    def read(self, numbers: Collection[int], address: int, size: int) -> dict[int, bytes]:
        """The same registers of several servos, all at once. Raises NoAnswer."""
        found: dict[int, bytes] = {}
        for attempt in range(ATTEMPTS):
            found |= self._look(set(numbers) - set(found), address, size, attempt)
            if len(found) == len(numbers):
                return found
        raise NoAnswer(set(numbers) - set(found), found)

    def send(self, address: int, data: Mapping[int, bytes]) -> None:
        """Write to several servos, all at once. They don't answer, so nobody knows if it arrived.

        That is fine for something that is sent again in the next moment. Otherwise use `write`.
        """
        size = len(next(iter(data.values())))
        parts = b"".join(bytes([number]) + value for number, value in data.items())
        self._port.write(_message(EVERYONE, SYNC_WRITE, bytes([address, size]) + parts))

    def write(self, address: int, data: Mapping[int, bytes]) -> None:
        """Write to several servos, and read it back to be sure. Raises NoAnswer."""
        left, answers = dict(data), dict[int, bytes]()
        size = len(next(iter(data.values())))
        for attempt in range(ATTEMPTS):
            self.send(address, left)
            answers |= self._look(left, address, size, attempt)
            left = {number: value for number, value in left.items() if answers.get(number) != value}
            if not left:
                return
        raise NoAnswer(left, answers)

    def copy(self, numbers: Collection[int], source: int, target: int, size: int) -> None:
        """Let each servo do this with its own registers, as quickly as it answers. If some don't,
        the others still do it. Raises NoAnswer."""
        left = set(numbers)
        for attempt in range(ATTEMPTS):
            if found := self._look(left, source, size, attempt):
                self.send(target, found)
                has = self._look(found, target, size, attempt)
                left -= {number for number, value in found.items() if has.get(number) == value}
            if not left:
                return
        raise NoAnswer(left, {})

    def close(self) -> None:
        self._port.close()

    def _look(
        self, numbers: Collection[int], address: int, size: int, attempt: int
    ) -> dict[int, bytes]:
        """Servos answer in the order in which they are named, each after the one before it. So one
        that is silent silences the rest, and the next attempt goes the other way round.

        Only its length shows which question an answer belongs to. So this always asks for a few
        bytes more than one of the last times. Or else an old answer that comes late could pass for
        a new one, and even confirm a stop that never got through.
        """
        order = sorted(numbers, reverse=attempt % 2 == 1)
        more = next(more for more in range(ATTEMPTS + 1) if size + more not in self._sizes)
        self._sizes.append(size + more)
        question = _message(EVERYONE, SYNC_READ, bytes([address, size + more, *order]))
        answers = self._ask(question, order, size + more)
        return {number: data[:size] for number, data in answers.items()}

    def _ask(self, question: bytes, numbers: Collection[int], size: int) -> dict[int, bytes]:
        """The answers that arrive in time, by the servo's number."""
        self._port.reset_input_buffer()  # an answer that came too late belongs to something else
        self._port.write(question)
        until, heard, found = self._clock() + PATIENCE, b"", dict[int, bytes]()
        while len(found) < len(numbers) and self._clock() < until:
            heard += self._port.read((len(numbers) - len(found)) * (size + OVERHEAD))
            found = {n: data for n, data in _answers(heard, size).items() if n in numbers}
        return found


def _message(number: int, what: int, data: bytes = b"") -> bytes:
    body = bytes([number, len(data) + 2, what]) + data
    return START + body + _checksum(body)


def _answers(heard: bytes, size: int) -> dict[int, bytes]:
    """The whole and correct answers with this much data, whatever else is in between."""
    found, at = {}, heard.find(START)
    while at >= 0:
        message = heard[at : at + size + OVERHEAD]
        body = message[2:-1]
        whole = len(message) == size + OVERHEAD and body[1] == size + 2
        if whole and _checksum(body) == message[-1:]:
            found[body[0]] = body[3:]  # body[2] is the servo's status, which is a register as well
            at += len(message) - 1
        at = heard.find(START, at + 1)
    return found


def _checksum(body: bytes) -> bytes:
    return bytes([~sum(body) & 0xFF])
