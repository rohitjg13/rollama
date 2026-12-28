"""`ropaca setup`, with a fake arm and someone who moves it."""

import math
import time
from collections.abc import Callable
from pathlib import Path

import numpy as np
import pytest
from typer.testing import CliRunner

from ropaca import frames, own
from ropaca.cli import app
from ropaca.kinematics import Kinematics
from ropaca.protocol import Pose
from ropaca.serial_bus import OFFSET
from servos import TORQUE, ServoArm, steps
from terminal import Terminal

A4 = {"near left": (0, 1), "near right": (0, -1), "far right": (1, -1), "far left": (1, 1)}


pytestmark = pytest.mark.usefixtures("home")


class Person:
    """Moves the arm by hand, and answers what they are asked."""

    def __init__(self, arm: ServoArm, terminal: Terminal) -> None:
        self.arm, self.terminal = arm, terminal
        self.kinematics = Kinematics(arm.robot)
        self.chance = np.random.default_rng(5)

    def answer(self, question: str, answer: str = "") -> None:
        self.terminal.until(question)
        self.terminal.shown = ""  # so that the same question can come again
        time.sleep(0.05)
        self.terminal.type(f"{answer}\n")

    def turn(self, number: int, to: float) -> None:
        servo = self.arm.servos[number]
        assert servo[TORQUE, 1] == 0  # or it couldn't be moved
        for place in np.linspace(servo.place, to, 8):
            servo.place = place
            time.sleep(0.015)

    def pose(self, joints: np.ndarray) -> None:
        for i, angle in enumerate(joints):
            self.turn(i + 1, self.arm.encoders.zeros[i] + steps(angle))

    def begin(self) -> None:
        self.answer("Press Enter once all of that is done.")
        self.answer("Press Enter once you hold it.")

    def go_through_every_joint(self) -> None:
        self.terminal.until("Take each joint")
        for i, limits in enumerate(self.arm.robot.limits):
            for end in limits:
                self.turn(i + 1, self.arm.encoders.zeros[i] + steps(end))
        self.turn(6, self.arm.encoders.closed - 1100)
        self.turn(6, self.arm.encoders.closed)
        time.sleep(0.2)
        self.terminal.type("\n")

    def close_the_hand(self) -> None:
        self.terminal.until("one finger is straight above the other")
        self.turn(5, self.arm.encoders.zeros[4])
        self.answer("Then press Enter.")
        self.terminal.until("press the gripper's fingers together")
        self.answer("Then press Enter.")

    def touch(self, corner: str, instead: str = "") -> None:
        self.terminal.until(f"Touch the {corner} corner")
        deep, side = A4[instead or corner]
        x, y = 0.12 + 0.21 * deep, 0.297 / 2 * side
        x, y = np.array([x, y]) + self.chance.normal(0, 0.001, 2)
        pose = Pose(position=(x, y, 0), rotation=frames.pointing_down(0))
        lean = math.radians(60)
        self.pose(self.kinematics.reach(pose, self.arm.robot.home, tilt=lean, turn=math.pi))
        time.sleep(0.1)
        self.answer("Then press Enter.")


def test_an_arm_that_was_never_set_up(
    plugged_in: tuple[str, ServoArm], start: Callable[..., Terminal]
) -> None:
    port, arm = plugged_in
    for servo in arm.servos.servos.values():
        servo.save(OFFSET, b"\x00\x00")
    terminal = start("setup", "--port", port)
    person = Person(arm, terminal)
    person.answer("Which one? [1/2/3]", "1")
    person.begin()
    terminal.until("All 6 servos answer, and get 12.1 V.")
    person.go_through_every_joint()
    person.close_the_hand()
    person.answer("[A4/Letter]", "a4")
    for corner in A4:
        person.touch(corner)
    assert terminal.ends() == 0, terminal.shown
    assert "The arm is set up. It hasn't moved by itself yet." in terminal.shown
    assert "ropaca control" in terminal.shown
    assert not any(servo[TORQUE, 1] for servo in arm.servos.servos.values())

    assert own.config() == own.Config(arm="so101", port=port)
    saved = own.calibration()
    assert saved
    _, encoders = saved.fit(arm.robot)
    assert encoders.zeros == pytest.approx(arm.encoders.zeros, abs=10)  # less than a degree
    assert (encoders.closed, encoders.open) == pytest.approx((2700, 2700 - 569), abs=1)

    # And it can be used right away.
    checked = start("doctor")
    assert checked.ends() == 0, checked.shown
    assert "all 6 answer" in checked.shown


def test_mistakes_on_the_way(
    plugged_in: tuple[str, ServoArm], start: Callable[..., Terminal]
) -> None:
    port, arm = plugged_in
    arm.servos.silent.add(3)
    terminal = start("setup", "--arm", "so101", "--port", port)
    person = Person(arm, terminal)
    person.answer("Press Enter once all of that is done.")
    terminal.until("These servos don't answer: elbow flex (3). Is a cable loose?")
    arm.servos.silent.clear()
    person.answer("[look/number]", "look")
    person.answer("Press Enter once you hold it.")
    terminal.until("gripper  ")
    terminal.type("\n")
    terminal.until("The shoulder pan hasn't been to both of its ends yet.")
    person.go_through_every_joint()
    person.close_the_hand()
    person.answer("[A4/Letter]", "a4")
    person.touch("near left")
    person.touch("near right", instead="far right")
    person.touch("far right")
    person.touch("far left")
    # Two touches in the same place. It says which one was wrong, or asks for all of them again.
    terminal.until("corner")
    terminal.type("\x03")
    assert terminal.ends() == 130, terminal.shown
    assert "Nothing was saved." in terminal.shown
    assert own.calibration() is None
    assert own.config() is None


def test_an_arm_without_servos(start: Callable[..., Terminal]) -> None:
    terminal = start("setup", "--arm", "panda")
    assert terminal.ends() == 3
    assert "can only simulate Franka Panda so far" in terminal.shown.replace("\n", " ")


def test_a_config_that_nobody_can_read_does_not_keep_anyone_from_a_new_one(
    home: Path, start: Callable[..., Terminal]
) -> None:
    (home / "config.yaml").write_text("schema_version: 0\narm: so101\nserial: /dev/ttyACM0\n")
    done = CliRunner().invoke(app, ["run", "wave"])
    assert done.exit_code == 2
    assert "`ropaca setup` makes a new one. If you have no real arm, delete" in done.output
    terminal = start("setup")
    terminal.until("So its name is config.old now")
    terminal.until("Which one? [1/2/3]")
    terminal.type("\x03")
    assert terminal.ends() == 130
    assert [file.name for file in home.iterdir()] == ["config.old"]


def test_an_arm_that_is_gone_is_not_a_typing_mistake(home: Path) -> None:
    own.save(own.Config(arm="my-arm", port="/dev/ttyACM0"))
    done = CliRunner().invoke(app, ["check", "wave"])
    assert (done.exit_code, "that is set up here, in" in done.output) == (2, True), done.output
    done = CliRunner().invoke(app, ["check", "wave", "--arm", "my-arn"])
    assert (done.exit_code, "that is set up here, in" in done.output) == (2, False), done.output
