"""What ropaca and the board of a homemade arm say to each other."""

import json
from pathlib import Path
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from ropaca.firmware import messages
from ropaca.firmware.messages import ANSWER, MOST, Board, Damaged, Kind, Message, Output, Status

ROOT = Path(__file__).parents[1]
EXAMPLES = json.loads((ROOT / "firmware/messages.json").read_text())


def content(kind: int, says: dict[str, Any]) -> bytes | None:
    """What the computer would write for this. None for what only a board writes."""
    match kind:
        case Kind.HELLO | Kind.GET_STATE | Kind.HEARTBEAT:
            return b""
        case Kind.CONFIGURE:
            return messages.configure([Output(**each) for each in says["outputs"]])
        case Kind.ENABLE:
            return messages.enable(says["output"], says["pulse"])
        case Kind.SET_TARGETS:
            return messages.targets(says["pulses"])
        case Kind.STOP:
            return bytes([says["mode"]])
    return None


@pytest.mark.parametrize("example", EXAMPLES, ids=lambda example: example["name"])
def test_the_examples(example: dict[str, Any]) -> None:
    data, says = bytes.fromhex(example["bytes"]), example["says"]
    assert data.count(0) == 1
    assert data.endswith(b"\0")
    message = Message.unpack(data)
    assert (message.kind, message.number) == (example["kind"], example["number"])
    assert message.pack() == data
    if (expected := content(message.kind, says)) is not None:
        assert message.content == expected
    elif message.kind == messages.ERROR:
        assert list(message.content) == [says["error"], says["output"]]
    elif message.kind == Kind.HELLO | ANSWER:
        board = Board.read(message.content)
        assert (list(board.firmware), board.chip) == (says["firmware"], says["chip"])
        assert (board.most_outputs, board.own_number.hex(" ")) == (16, says["own_number"])
    elif message.kind != Kind.HEARTBEAT | ANSWER:
        state = Status.read(message.content)
        assert (state.phase, state.why) == (says["phase"], says["why"])
        assert (list(state.on), list(state.pulses)) == (says["on"], says["pulses"])


def test_there_is_an_example_of_each_kind() -> None:
    kinds = {example["kind"] for example in EXAMPLES}
    assert {*Kind, messages.ERROR, *(kind | ANSWER for kind in (1, 2, 3, 4, 5, 7))} <= kinds


@given(kind=st.integers(0, 255), number=st.integers(0, 255), inside=st.binary(max_size=MOST))
def test_everything_comes_out_as_it_went_in(kind: int, number: int, inside: bytes) -> None:
    message = Message(kind, number, inside)
    data = message.pack()
    assert data.index(0) == len(data) - 1
    assert Message.unpack(data) == message


@given(st.data())
def test_a_damaged_message_is_noticed(data: st.DataObject) -> None:
    good = Message(Kind.SET_TARGETS, 7, messages.targets([1500, 0, 1024])).pack()[:-1]
    at, bit = data.draw(st.integers(0, len(good) - 1)), data.draw(st.integers(0, 7))
    bad = bytearray(good)
    bad[at] ^= 1 << bit
    with pytest.raises(Damaged):
        Message.unpack(bytes(bad))


@given(st.binary(max_size=120))
def test_noise_is_no_message(noise: bytes) -> None:
    """Whatever it is, it is refused, or it packs into the same bytes again."""
    try:
        message = Message.unpack(noise)
    except Damaged:
        return
    assert message.pack() == noise.removesuffix(b"\0") + b"\0"


def test_the_checksum_is_the_usual_one() -> None:
    assert messages._checksum(b"123456789") == 0x29B1  # from the catalogue of CRCs


def test_the_page_about_it_is_complete() -> None:
    page = (ROOT / "docs/firmware.md").read_text()
    for kind in Kind:
        assert f"| {kind.value} | `{kind.name}` |" in page
