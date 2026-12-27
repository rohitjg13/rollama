"""What ropaca and its ROS 2 bridge say to each other. The bridge has the same tests, in ros/."""

import io
import json
from pathlib import Path
from typing import Any, get_args

import pytest

from ropaca import bridge
from ropaca.protocol import ProtocolError, encode

EXAMPLES = json.loads((Path(__file__).parents[1] / "ros/messages.json").read_text())


def received(message: object) -> Any:
    return bridge.receive(io.BytesIO(json.dumps(message).encode() + b"\n"))


@pytest.mark.parametrize("example", EXAMPLES["good"], ids=lambda example: example["kind"])
def test_the_examples(example: dict[str, Any]) -> None:
    message = received(example)
    assert json.loads(encode(message)) == example


def test_there_is_an_example_of_every_kind() -> None:
    kinds = {each.model_fields["kind"].default for each in get_args(get_args(bridge.AnyMessage)[0])}
    assert {example["kind"] for example in EXAMPLES["good"]} == kinds


@pytest.mark.parametrize("example", EXAMPLES["bad"], ids=str)
def test_what_is_wrong_is_refused(example: dict[str, Any]) -> None:
    with pytest.raises(ProtocolError):
        received(example)


@pytest.mark.parametrize(
    "number", ["NaN", "Infinity", "1e999", "1" + 400 * "0"], ids=lambda n: n[:8]
)
def test_numbers_that_are_none(number: str) -> None:
    line = f'{{"kind":"state","time":1,"joints":[{number}],"gripper":0}}\n'
    with pytest.raises(ProtocolError, match="joints"):
        bridge.receive(io.BytesIO(line.encode()))


def test_the_other_side_has_gone() -> None:
    assert bridge.receive(io.BytesIO()) is None
