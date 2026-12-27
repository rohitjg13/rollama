"""The same examples that ropaca's own tests use, in tests/test_bridge.py."""

import json
from pathlib import Path

import pytest
from ropaca_ros import messages

EXAMPLES = json.loads((Path(__file__).parents[2] / "messages.json").read_text())


@pytest.mark.parametrize("example", EXAMPLES["good"], ids=lambda example: example["kind"])
def test_the_examples(example):
    line = messages.encode(**example)
    assert line.count(b"\n") == 1
    assert messages.decode(line) == example


def test_there_is_an_example_of_every_kind():
    assert {example["kind"] for example in EXAMPLES["good"]} == set(messages.FIELDS)


@pytest.mark.parametrize("example", EXAMPLES["bad"], ids=str)
def test_what_is_wrong_is_refused(example):
    with pytest.raises(messages.Wrong):
        messages.decode(json.dumps(example).encode() + b"\n")


@pytest.mark.parametrize(
    "line",
    [b"", b"[]\n", b"7\n", b"{\n", b'{"kind": "look", "number": 1}', b"[" * 100_000 + b"\n"],
    ids=["nothing", "a list", "a number", "not JSON", "cut off", "too deep"],
)
def test_what_is_not_a_message(line):
    with pytest.raises(messages.Wrong):
        messages.decode(line)


@pytest.mark.parametrize(
    "number", ["NaN", "Infinity", "1e999", "1" + 400 * "0"], ids=lambda n: n[:8]
)
def test_numbers_that_are_none(number):
    with pytest.raises(messages.Wrong):
        messages.decode(b'{"kind":"state","time":1,"joints":[%s],"gripper":0}\n' % number.encode())
    with pytest.raises(messages.Wrong):
        messages.encode("state", time=1, joints=[json.loads(number)], gripper=0)
