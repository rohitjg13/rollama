"""Moving an arm with the keyboard, without a keyboard."""

import math
import threading
from collections.abc import Callable, Iterator

import numpy as np
import pytest

from ropaca import library
from ropaca.cli import keys
from ropaca.cli.steering import DOWN, LEFT, RIGHT, UP, Steering
from ropaca.kinematics import Kinematics, plan
from ropaca.runtime.controller import Controller
from ropaca.runtime.run import connected, switch_on
from ropaca.sim import Simulation
from ropaca.types import TICK, Array, JointTargets, RobotState


class Hand:
    """Someone who holds keys down, on a simulated SO-101."""

    def __init__(self, controller: Controller, told: list[str]) -> None:
        self.controller, self.told = controller, told
        self.steering = Steering(library.arm("so101"), clock=lambda: controller.state.time)

    def hold(self, key: str, seconds: float) -> None:
        end = self.controller.state.time + seconds

        def goes_on() -> bool:
            if self.controller.state.time < end:
                self.steering.press(key)
                return True
            return not self.steering.resting

        self.controller.steer(self.steering.step, goes_on)

    @property
    def joints(self) -> Array:
        return np.degrees(self.controller.sent.joints)


@pytest.fixture
def sent() -> list[JointTargets]:
    return []


@pytest.fixture
def hand(sent: list[JointTargets]) -> Iterator[Hand]:
    robot, told = library.arm("so101"), list[str]()

    def on_tick(state: RobotState, targets: JointTargets) -> None:
        sent.append(targets)

    with (
        connected(Simulation(robot, ()), robot, 0.25, told.append) as safety,
    ):
        switch_on(safety, stop := threading.Event(), told.append)
        with Controller(
            safety, live=False, limit=math.inf, stop=stop, on_tick=on_tick
        ) as controller:
            yield Hand(controller, told)


def test_a_joint_turns_only_while_its_key_is_held(hand: Hand, sent: list[JointTargets]) -> None:
    robot = library.arm("so101")
    start = hand.joints
    hand.hold(RIGHT, 0.02)
    nudge = hand.joints - start
    assert 0.5 < nudge[0] < 15
    assert nudge[1:] == pytest.approx(0, abs=0.01)
    hand.hold(LEFT, 0.02)
    assert hand.joints == pytest.approx(start, abs=0.5)

    hand.steering.press("5")
    hand.hold(RIGHT, 1)
    assert hand.joints[4] - start[4] > 3 * nudge[0]

    path = np.array([each.joints for each in sent])
    steps = np.diff(path, axis=0)
    assert (abs(steps) <= robot.max_speed * 0.25 * TICK * 1.001).all()
    assert (abs(np.diff(steps, axis=0)) <= robot.max_accel * TICK**2 * 1.001).all()
    assert hand.told == []


def test_a_tap_is_a_small_step(hand: Hand) -> None:
    """Small enough to put the fingertips on the corner of a sheet of paper."""
    for _ in range(3):
        before = hand.joints
        hand.steering.press(RIGHT)
        hand.hold("", 0.3)  # until it has come to rest
        assert 0.1 < hand.joints[0] - before[0] < 1.2
    before = hand.joints
    hand.hold(RIGHT, 0.1)  # the key repeats itself
    assert hand.joints[0] - before[0] > 2


def test_the_table_and_the_end_of_a_joint_end_nothing(hand: Hand) -> None:
    hand.steering.press("2")
    hand.hold(RIGHT, 20)
    low = hand.joints
    assert any("The arm holds back, because" in each for each in hand.told)
    hand.hold(LEFT, 1)
    assert hand.joints[1] < low[1] - 5  # and it can go back
    hand.steering.press("1")
    hand.hold(RIGHT, 20)
    limit = library.arm("so101").limits[0, 1]
    assert hand.joints[0] <= math.degrees(limit) + 1e-6


def test_going_on_after_something_else_has_moved_it(hand: Hand) -> None:
    hand.hold(RIGHT, 1)
    away = hand.joints + 20 * np.eye(5)[4]
    path = [hand.controller.sent.joints, np.radians(away)]
    hand.controller.follow(plan(Kinematics(library.arm("so101")), path, 0.25))
    hand.steering.begin()
    hand.hold("", 0.1)
    assert hand.joints == pytest.approx(away, abs=0.1)
    assert hand.told == []


def test_the_gripper(hand: Hand) -> None:
    hand.hold(DOWN, 10)
    assert hand.controller.sent.gripper == 0
    hand.hold(UP, 10)
    assert hand.controller.sent.gripper == 1


@pytest.mark.parametrize("arm", ["so101", "panda"])  # their first joints count in opposite ways
def test_the_right_arrow_key_turns_the_arm_to_the_right(arm: str) -> None:
    robot = library.arm(arm)
    steering = Steering(robot, clock=lambda: 0)
    steering.press(RIGHT)
    there = steering.step(JointTargets(robot.home, 0)).joints
    kinematics = Kinematics(robot)
    assert kinematics.tool(there).position[1] < kinematics.tool(robot.home).position[1]


def test_choosing_a_joint() -> None:
    steering = Steering(library.arm("so101"))
    chosen = []
    for key in ("3", "9", "0", "²", "x", "\t", "\t", "\t"):
        steering.press(key)
        chosen.append(steering.joint)
    assert chosen == [2, 2, 2, 2, 2, 3, 4, 0]


@pytest.mark.parametrize(
    ("typed", "expected"),
    [
        ("1h", ["1", "h"]),
        ("\x1b[A\x1b[A q", [UP, UP, " ", "q"]),
        ("\x1bOC", [RIGHT]),
        ("\x1b[1;2C2", ["\x1b[1;2C", "2"]),  # Shift and an arrow key don't choose joint 2
        ("\x1b[15~h", ["\x1b[15~", "h"]),  # nor does F5 choose joint 5
        ("\x1b \x1b[ ", ["\x1b", " ", "\x1b", "[", " "]),  # the space bar always gets through
    ],
)
def test_several_keys_at_once(typed: str, expected: list[str]) -> None:
    split: Callable[[str], Iterator[str]] = keys._split
    assert list(split(typed)) == expected
