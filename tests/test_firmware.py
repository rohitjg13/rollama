"""What the board of a homemade arm does. These tests run its own code, compiled for here."""

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from boards import FIRMWARE, FakeBoard
from ropaca.firmware import messages
from ropaca.firmware.messages import (
    ANSWER,
    ERROR,
    GO_ON,
    Board,
    Kind,
    Message,
    Output,
    Phase,
    Status,
    Why,
)
from servos import Clock

EXAMPLES = {e["name"]: e for e in json.loads((FIRMWARE / "messages.json").read_text())}
SHOULDER = Output(False, 13, 500, 2500, 1000)
GRIPPER = Output(True, 0, 1000, 2000, 2500)


def status(answer: Message) -> Status:
    assert answer.kind != ERROR, f"error {list(answer.content)}"
    return Status.read(answer.content)


def refused(answer: Message) -> tuple[int, int]:
    assert answer.kind == ERROR
    error, output = answer.content
    return error, output


def configured(*outputs: Output) -> FakeBoard:
    board = FakeBoard()
    status(board.ask(Kind.CONFIGURE, messages.configure(outputs or (SHOULDER, GRIPPER))))
    return board


def moving() -> FakeBoard:
    board = configured()
    board.ask(Kind.ENABLE, messages.enable(0, 1500))
    board.ask(Kind.ENABLE, messages.enable(1, 1200))
    return board


def wait(board: FakeBoard, seconds: float) -> None:
    """Let time pass, but keep talking to it."""
    for _ in range(round(seconds / 0.02)):
        board.clock.sleep(0.02)
        assert board.ask(Kind.HEARTBEAT).kind == Kind.HEARTBEAT | ANSWER


def test_the_conversation_of_the_examples() -> None:
    """Each question from the examples has the answer from the examples, byte by byte."""
    board = FakeBoard()

    def ask(question: str, answer: str) -> None:
        board.hear(bytes.fromhex(EXAMPLES[question]["bytes"]))
        assert board.say().hex(" ") == EXAMPLES[answer]["bytes"]

    ask("hello", "hello answered")
    ask("configure", "configured")
    ask("enable", "enabled")
    ask("heartbeat", "heartbeat answered")
    board.ask(Kind.ENABLE, messages.enable(1, 1280))
    board.catch_up()
    board.hear(bytes.fromhex(EXAMPLES["targets"]["bytes"]))
    board.say()
    board.clock.sleep(0.005)  # at 1000 microseconds a second it gets 5 further
    assert board.pulse(0) == 1505
    board.clock.sleep(0.3)
    state = status(board.ask(Kind.GET_STATE))
    assert (state.phase, state.why) == (Phase.STOPPED, Why.LOST)
    assert refused(board.ask(Kind.SET_TARGETS, messages.targets([1500, 5000]))) == (10, 255)
    status(board.ask(Kind.ENABLE, messages.enable(GO_ON)))
    board.hear(Message(Kind.SET_TARGETS, 7, messages.targets([1500, 900])).pack())
    assert board.say().hex(" ") == EXAMPLES["error"]["bytes"]


def test_all_outputs_are_off_until_each_is_enabled() -> None:
    board = FakeBoard()
    assert status(board.ask(Kind.GET_STATE)) == Status(Phase.NEW, Why.NONE, (), ())
    assert refused(board.ask(Kind.ENABLE, messages.enable(0, 1500))) == (3, 255)
    assert refused(board.ask(Kind.SET_TARGETS, b"")) == (3, 255)
    board = configured()
    status(board.ask(Kind.SET_TARGETS, messages.targets([1600, 1600])))
    board.clock.sleep(0.1)
    assert (board.pulse(0), board.pulse(1)) == (0, 0)
    assert status(board.ask(Kind.ENABLE, messages.enable(1, 1200))).on == (False, True)
    assert (board.pulse(0), board.pulse(1)) == (0, 1200)


def test_a_pulse_never_changes_faster_than_it_may() -> None:
    board = moving()
    board.ask(Kind.SET_TARGETS, messages.targets([2500, 1200]))
    before = board.pulse(0)
    for _ in range(40):
        wait(board, 0.02)
        now = board.pulse(0)
        assert before < now <= before + 1000 * 0.025 + 1
        before = now
    wait(board, 0.3)
    assert board.pulse(0) == 2500
    # Enabling an output again is no way around it.
    board.ask(Kind.ENABLE, messages.enable(0, 500))
    assert board.pulse(0) > 2480


def test_it_doesnt_catch_up_in_one_jump() -> None:
    """If the board was busy with something else for a while, the arm waits, too."""
    board = moving()
    board.ask(Kind.SET_TARGETS, messages.targets([2500, 1200]))
    board.clock.sleep(0.2)
    board._ticked = board.clock.now - 0.005  # it didn't look at the clock in all that time
    assert board.pulse(0) <= 1500 + 20


def test_silence_stops_it() -> None:
    board = moving()
    board.ask(Kind.SET_TARGETS, messages.targets([2500, 1200]))
    board.clock.sleep(0.245)
    assert board.pulse(0) < 1500 + 246
    board.clock.sleep(0.3)
    held = board.pulse(0)
    assert held <= 1500 + 256
    state = status(board.ask(Kind.GET_STATE))
    assert (state.phase, state.why, state.pulses[0]) == (Phase.STOPPED, Why.LOST, held)
    assert refused(board.ask(Kind.SET_TARGETS, messages.targets([2500, 1200]))) == (10, 255)
    wait(board, 0.5)
    assert board.pulse(0) == held  # talking to it again isn't enough
    assert status(board.ask(Kind.ENABLE, messages.enable(GO_ON))).phase == Phase.MOVING
    wait(board, 0.1)
    assert board.pulse(0) == held  # and it doesn't finish the old movement


def test_a_computer_that_does_something_else_between_two_looks_at_the_clock() -> None:
    """If the simulated board looked twice for one message, time could run backwards for it. Then it
    would believe that it had heard nothing for more than an hour."""

    class Busy(Clock):
        def __call__(self) -> float:
            self.sleep(0.003)
            return self.now

    board = moving()
    board.clock = Busy()
    for _ in range(10):
        state = status(board.ask(Kind.GET_STATE))
        assert (state.phase, state.why) == (Phase.MOVING, Why.NONE)


@pytest.mark.parametrize("noise", [b"\x07\x07\x07\0", b"\0", b"\x01" * 300 + b"\0"])
def test_noise_doesnt_keep_it_going(noise: bytes) -> None:
    board = moving()
    for _ in range(20):
        board.clock.sleep(0.02)
        board.hear(noise)
        assert board.say() == b""
    assert status(board.ask(Kind.GET_STATE)).why == Why.LOST


def test_stopping() -> None:
    board = moving()
    board.ask(Kind.SET_TARGETS, messages.targets([2500, 1200]))
    wait(board, 0.1)
    state = status(board.ask(Kind.STOP, b"\0"))
    held = board.pulse(0)
    assert (state.phase, state.why) == (Phase.STOPPED, Why.ASKED)
    wait(board, 0.2)
    assert board.pulse(0) == held
    state = status(board.ask(Kind.STOP, b"\1"))
    assert (state.phase, state.on, board.pulse(0)) == (Phase.CONFIGURED, (False, False), 0)


@pytest.mark.parametrize(
    "pin", [0, 1, 2, 3, 5, 6, 7, 8, 9, 10, 11, 12, 15, 20, 24, 34, 39, 40, 255]
)
def test_dangerous_pins_are_refused(pin: int) -> None:
    outputs = messages.configure([SHOULDER, Output(False, pin, 500, 2500, 1000)])
    assert refused(FakeBoard().ask(Kind.CONFIGURE, outputs)) == (5, 1)


@pytest.mark.parametrize(
    ("outputs", "error"),
    [
        ([SHOULDER, SHOULDER], (6, 1)),
        ([GRIPPER, GRIPPER], (6, 1)),
        ([Output(True, 16, 500, 2500, 1000)], (6, 0)),
        ([GRIPPER, Output(False, 21, 500, 2500, 1000)], (5, 1)),  # the PCA9685 is on this pin
        ([Output(False, 13, 399, 2500, 1000)], (7, 0)),
        ([Output(False, 13, 500, 2701, 1000)], (7, 0)),
        ([Output(False, 13, 1500, 1500, 1000)], (7, 0)),
        ([Output(False, 13, 500, 2500, 0)], (7, 0)),
        ([], (2, 255)),
    ],
)
def test_wrong_settings_are_refused(outputs: list[Output], error: tuple[int, int]) -> None:
    board = FakeBoard()
    assert refused(board.ask(Kind.CONFIGURE, messages.configure(outputs))) == error
    assert status(board.ask(Kind.GET_STATE)).phase == Phase.NEW


def test_the_pins_of_the_servo_board_are_free_without_one() -> None:
    configured(Output(False, 21, 500, 2500, 1000), Output(False, 22, 500, 2500, 1000))


def test_a_servo_board_that_isnt_there() -> None:
    board = FakeBoard()
    board.connect_servo_board(False)
    assert refused(board.ask(Kind.CONFIGURE, messages.configure([GRIPPER]))) == (11, 255)
    assert refused(board.ask(Kind.ENABLE, messages.enable(0, 1500))) == (3, 255)


def test_the_cable_to_the_servo_board_comes_loose() -> None:
    board = moving()
    board.ask(Kind.SET_TARGETS, messages.targets([1600, 1800]))
    wait(board, 0.04)
    board.connect_servo_board(False)
    held = board.pulse(1)
    wait(board, 0.04)
    state = status(board.ask(Kind.GET_STATE))
    assert (state.phase, state.why, state.pulses[1]) == (Phase.STOPPED, Why.NO_ANSWER, held)
    # Letting go works for the servos on the board's own pins. The other one keeps its pulse.
    assert refused(board.ask(Kind.STOP, b"\1")) == (11, 1)
    state = status(board.ask(Kind.GET_STATE))
    assert (state.on, state.pulses) == ((False, True), (0, held))
    assert refused(board.ask(Kind.CONFIGURE, messages.configure([SHOULDER]))) == (4, 1)
    board.connect_servo_board(True)
    assert status(board.ask(Kind.STOP, b"\1")).on == (False, False)


def test_nobody_changes_the_settings_of_an_arm_that_is_on() -> None:
    board = moving()
    outputs = messages.configure([SHOULDER])
    assert refused(board.ask(Kind.CONFIGURE, outputs)) == (4, 0)
    board.ask(Kind.STOP, b"\1")
    assert status(board.ask(Kind.CONFIGURE, outputs)).pulses == (0,)


def test_sixteen_outputs() -> None:
    outputs = [Output(True, i, 500, 2500, 1000) for i in range(16)]
    board = configured(*outputs)
    for i in range(16):
        board.ask(Kind.ENABLE, messages.enable(i, 1000 + i))
    state = status(board.ask(Kind.GET_STATE))
    assert state.pulses == tuple(range(1000, 1016))
    assert all(state.on)


@pytest.mark.parametrize(
    ("kind", "content", "error"),
    [
        (42, b"", (1, 255)),
        (Kind.CONFIGURE, b"", (2, 255)),
        (Kind.CONFIGURE, b"\x02" + bytes(8), (2, 255)),
        (Kind.CONFIGURE, b"\x11" + bytes(128), (2, 255)),
        (Kind.ENABLE, b"\0\0", (2, 255)),
        (Kind.ENABLE, messages.enable(2, 1500), (8, 2)),
        (Kind.ENABLE, messages.enable(1, 999), (9, 1)),
        (Kind.SET_TARGETS, messages.targets([1500]), (2, 255)),
        (Kind.SET_TARGETS, messages.targets([1500, 2001]), (9, 1)),
        (Kind.STOP, b"", (2, 255)),
        (Kind.STOP, b"\2", (2, 255)),
        (Kind.GET_STATE, b"\0", (2, 255)),
    ],
)
def test_wrong_messages_are_refused(kind: int, content: bytes, error: tuple[int, int]) -> None:
    board = moving()
    assert refused(board.ask(kind, content)) == error
    assert (board.pulse(0), board.pulse(1)) == (1500, 1200)


def test_a_newer_computer_can_still_ask_who_it_is() -> None:
    board = FakeBoard()
    board.hear(Message(Kind.GET_STATE, 1, version=2).pack())
    assert board.say() == b""
    board.hear(Message(Kind.HELLO, 1, b"something new", version=2).pack())
    answer = Message.unpack(board.say())
    assert answer.version == messages.VERSION
    assert Board.read(answer.content).chip == 1


def test_it_works_past_the_end_of_its_clock() -> None:
    """The board counts microseconds in 32 bits, so it begins again after 72 minutes."""
    board = FakeBoard()
    board.clock.now = board._ticked = 2**32 / 1e6 - 0.5
    board.ask(Kind.CONFIGURE, messages.configure([SHOULDER]))
    board.ask(Kind.ENABLE, messages.enable(0, 1000))
    board.ask(Kind.SET_TARGETS, messages.targets([2000]))
    wait(board, 1.2)
    assert status(board.ask(Kind.GET_STATE)).pulses == (2000,)
    board.clock.sleep(0.3)
    assert status(board.ask(Kind.GET_STATE)).why == Why.LOST


commands = st.one_of(
    st.tuples(st.just(Kind.CONFIGURE), st.just(messages.configure([SHOULDER, GRIPPER]))),
    st.tuples(st.just(Kind.ENABLE), st.builds(messages.enable, st.sampled_from([0, 1, 2, GO_ON]))),
    st.tuples(
        st.just(Kind.ENABLE),
        st.builds(messages.enable, st.sampled_from([0, 1]), st.integers(0, 3000)),
    ),
    st.tuples(
        st.just(Kind.SET_TARGETS),
        st.builds(messages.targets, st.lists(st.integers(400, 2700), min_size=2, max_size=2)),
    ),
    st.tuples(st.just(Kind.STOP), st.sampled_from([b"\0", b"\1"])),
    st.tuples(st.integers(0, 255), st.binary(max_size=messages.MOST)),
)


@given(st.lists(st.tuples(commands, st.floats(0, 0.4)), max_size=30))
def test_no_order_of_messages_breaks_its_promises(steps: list[tuple[Any, float]]) -> None:
    """Whatever it hears, a pulse is off or inside its limits, and it never changes too fast."""
    board = configured()
    before = [0, 0]
    for (kind, content), pause in steps:
        board.hear(Message(kind, 0, content).pack())
        board.say()
        for part in range(2):  # right after the message, and later
            passed = pause * part + 0.005
            for i, output in enumerate((SHOULDER, GRIPPER)):
                now = board.pulse(i)
                assert now == 0 or output.shortest <= now <= output.longest
                if now and before[i]:
                    assert abs(now - before[i]) <= output.fastest * passed + 1
                before[i] = now
            if part == 0:
                board.clock.sleep(pause)
