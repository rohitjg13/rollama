"""One question at a time to the board of a homemade arm. See docs/firmware.md."""

import contextlib
from collections.abc import Callable, Iterator, Sequence

from ropaca import APP_NAME
from ropaca.firmware import messages
from ropaca.firmware.messages import ANSWER, ERROR, Board, Damaged, Kind, Message
from ropaca.serial_bus.bus import Port, open_port
from ropaca.types import now

BAUD = 115_200

# Opening the port restarts many boards, and then it takes a moment until they listen.
STARTING = 4.0
# An answer takes a few milliseconds, and some USB adapters sit on it for 16. All attempts together
# have to take less than what the control loop puts up with.
PATIENCE = 0.03
ATTEMPTS = 3

SILENCE = (
    "The arm's board doesn't answer. Is its USB cable plugged in, and is our program on it? "
    f"`{APP_NAME} flash` puts it there."
)
UNPLUGGED = "The connection to the arm's board broke off. Its USB cable may be loose."

NO_SERVO_BOARD = "the servo board (PCA9685) doesn't answer. Its cable or its power may be loose"
HAS_STOPPED = b"\x0a"
ERRORS = {
    1: "it doesn't know this message",
    2: "a message had the wrong length",
    3: "it isn't configured",
    4: "its servos are still on with other settings. `{app} stop --release` lets go of the arm",
    5: "the {part}'s pin can't be used for a servo",
    6: "the {part}'s pin or channel is used twice, or there is no such channel",
    7: "the {part}'s limits make no sense",
    8: "there is no such output",
    9: "the {part} would leave its limits",
    10: "it has stopped",
    11: NO_SERVO_BOARD,
}


class Link:
    """The cable to a board. Close it in the end, or nobody else can use the board."""

    def __init__(
        self,
        name: str,
        parts: Sequence[str] = (),
        *,
        open_port: Callable[[str], Port] = lambda name: open_port(name, BAUD),
        clock: Callable[[], float] = now,
    ) -> None:
        """`parts` are what the outputs move, for messages to the user. Raises OSError."""
        self._port, self._clock, self._parts = open_port(name), clock, parts
        self._received = bytearray()
        self._number = 0
        self._sent: set[int] = set()  # numbers of messages whose answer nobody waits for

    def close(self) -> None:
        with contextlib.suppress(OSError):  # it may be unplugged, and then it is closed as well
            self._port.close()

    def meet(self) -> Board:
        """The first answer of a board that may still be starting. Raises OSError."""
        until = self._clock() + STARTING
        while self._clock() < until:
            number = self.send(Kind.HELLO, wait=True)
            if answer := self._listen(number, 0.1):
                return Board.read(answer.content)
        raise OSError(SILENCE)

    def ask(self, kind: Kind, content: bytes = b"") -> bytes:
        """Raises OSError if nobody answers, and ValueError if the board refuses it."""
        for _ in range(ATTEMPTS):
            number = self.send(kind, content, wait=True)
            if answer := self._listen(number, PATIENCE):
                return answer.content
        raise OSError(SILENCE)

    def send(self, kind: Kind, content: bytes = b"", *, wait: bool = False) -> int:
        """Raises OSError. If you don't `wait` for the answer, the next one who does hears of a
        refusal."""
        self._number = (self._number + 1) % 256
        self._sent.discard(self._number)
        try:
            self._port.write(Message(kind, self._number, content).pack())
        except OSError as error:
            raise OSError(UNPLUGGED) from error
        if not wait:
            self._sent.add(self._number)
        return self._number

    def _listen(self, number: int, patience: float) -> Message | None:
        """The answer with this number. Raises ValueError if the board refused something."""
        until = self._clock() + patience
        while True:
            for message in self._messages():
                ours = message.number == number
                if message.kind == ERROR and not ours and message.content[:1] == HAS_STOPPED:
                    continue  # why it did is in its state, which somebody will read
                if message.kind == ERROR and (ours or message.number in self._sent):
                    raise ValueError(self._refusal(message.content))
                self._sent.discard(message.number)
                if ours and message.kind & ANSWER:
                    return message
            if self._clock() >= until:
                return None

    def _messages(self) -> Iterator[Message]:
        try:
            self._received += self._port.read(256)
        except OSError as error:
            raise OSError(UNPLUGGED) from error
        *frames, rest = self._received.split(b"\0")
        self._received = rest[-messages.MOST - 6 :]  # what a chip says while it starts has no end
        for frame in frames:
            with contextlib.suppress(Damaged):
                yield Message.unpack(bytes(frame))

    def _refusal(self, content: bytes) -> str:
        error, output = content if len(content) == 2 else (0, 255)
        part = self._parts[output] if output < len(self._parts) else "servo"
        what = ERRORS.get(error, f"error {error}").format(part=part, app=APP_NAME)
        return f"The arm's board refused that: {what}."
