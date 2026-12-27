"""Moving a real arm with the keyboard, and trials with it. It is a fake arm on a serial port."""

import re
import threading
import time
from collections.abc import Callable
from types import SimpleNamespace
from typing import Any, cast

import pytest

from ropaca import library, recorder
from ropaca.cli import real, trials
from ropaca.runtime import remote
from ropaca.safety import SafetyLayer
from servos import TORQUE, ServoArm, comes_to_rest, places, servos
from terminal import Terminal

pytestmark = pytest.mark.usefixtures("home")


def test_moving_it_with_the_keyboard(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    def hold(key: str, seconds: float = 1) -> list[float]:
        before = places(arm)
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            program.type(key)
            time.sleep(0.03)
        assert comes_to_rest(arm)
        return [after - was for after, was in zip(places(arm), before, strict=True)]

    program = start("control")
    program.until('Type "go"')
    assert "This one is real." in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))
    program.type("go\n")
    program.until("% open")
    turned = hold("\x1b[C")
    assert abs(turned[0]) > 100
    assert turned[1:] == pytest.approx([0] * 5, abs=15)
    program.type("5")
    turned = hold("\x1b[D")
    assert abs(turned[4]) > 100
    assert turned[:4] == pytest.approx([0] * 4, abs=15)
    assert abs(hold("\x1b[A")[5]) > 100
    program.type("h")
    program.until("It is home.")
    home = ServoArm.of(arm.robot).servos
    assert places(arm)[:5] == pytest.approx([home[i].place for i in range(1, 6)], abs=15)
    program.type("q")
    assert program.ends() == 0, program.shown
    assert "`ropaca stop --release` lets go of it" in program.shown
    assert all(servo[TORQUE, 1] == 1 for servo in servos(arm))


def test_the_space_bar_ends_the_keyboard_too(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    program = start("control")
    program.until('Type "go"')
    program.type("go\n")
    program.until("% open")
    program.type("h")
    program.type(" ")
    assert program.ends() == 130, program.shown
    assert "You stopped it." in program.shown
    assert comes_to_rest(arm)


def test_moving_a_simulated_arm(start: Callable[..., Terminal]) -> None:
    program = start("control", "--headless")
    program.until("% open")
    assert "simulated. Choose a joint" in program.shown
    before = program.shown
    for _ in range(20):
        program.type("\x1b[C")
        time.sleep(0.03)
    program.type("q")
    assert program.ends() == 0, program.shown
    assert "stop --release" not in program.shown
    assert len(set(re.findall(r"shoulder pan +(-?\d+)°", program.shown[len(before) - 80 :]))) > 3


def test_trials_of_a_skill(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    program = start("test", "wave", "--times", "1", "--trials", "3", "--seed", "7")
    program.until('Type "go"')
    assert "There are 3 trials." in program.shown
    assert "That goes for all 3 trials." in program.shown
    program.type("go\n")
    for number, answer in enumerate(("", "I bumped into it", ""), 1):
        program.until(f"Trial {number} of 3")
        program.until("your hands are away")
        program.type("\n")
        program.until("write what happened:", 60)
        program.shown = ""
        program.type(f"{answer}\n")
    assert program.ends() == 0, program.shown
    assert "wave on a real SO-101: 2 of 2 (100%" in program.shown
    assert "1 left out" in program.shown
    runs = sorted(recorder.newest(), key=lambda run: run.id)
    assert [run.seed for run in runs] == [7, 8, 9]
    assert [run.invalid for run in runs] == ["", "I bumped into it", ""]
    assert [run.speed for run in runs] == [0.25] * 3  # one speed for a whole test
    assert len({run.test for run in runs}) == 1
    assert not any(run.simulated for run in runs)


def test_opening_the_gripper_can_be_stopped_too(monkeypatch: pytest.MonkeyPatch) -> None:
    stop = threading.Event()
    safety = cast(SafetyLayer, SimpleNamespace(stop=lambda mode: None, stopped=True))

    def let_go(*_: object, reachable: Callable[..., Any], **__: object) -> None:
        with reachable(safety):
            assert remote.order("stop") == "the gripper"

    monkeypatch.setattr("ropaca.runtime.run.let_go", let_go)
    arm = cast(real.Mine, SimpleNamespace(backend=None))
    trials._open(arm, library.arm("so101"), print, stop)
    assert stop.is_set()


def test_ctrl_c_at_a_question(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    for command in ("run", "test"):
        program = start(command, "wave")
        program.until('Type "go"')
        time.sleep(0.2)
        program.type("\x03")
        assert program.ends(5) == 130, program.shown
        assert "Nothing has moved." in program.shown
    assert not any(servo[TORQUE, 1] for servo in servos(arm))


def test_ctrl_c_between_two_trials(arm: ServoArm, start: Callable[..., Terminal]) -> None:
    program = start("test", "wave", "--times", "1", "--trials", "3")
    program.until('Type "go"')
    program.type("go\n")
    program.until("your hands are away")
    program.type("\n")
    program.until("write what happened:", 60)
    program.type("\n")
    program.until("Trial 2 of 3")
    program.until("your hands are away")
    time.sleep(0.2)
    program.type("\x03")
    assert program.ends(5) == 130, program.shown
    assert "wave on a real SO-101: 1 of 1" in program.shown
