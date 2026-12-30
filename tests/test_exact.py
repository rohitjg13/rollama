"""An arm that draws a line goes as slowly as it has to, and no slower."""

import threading
from collections.abc import Callable
from typing import cast

import numpy as np
import pytest

from ropaca.kinematics import Kinematics, plan
from ropaca.protocol import Pose
from ropaca.robot import Robot
from ropaca.runtime.controller import Controller
from ropaca.runtime.exact import WAITS, Exact
from ropaca.safety import SafetyLayer
from ropaca.types import TICK, Array, JointTargets, RobotState

DOWN = (0.0, 1.0, 0.0, 0.0)


class Arm:
    """In place of the safety layer and all that comes after it. Each test gives it one weakness."""

    def __init__(self, start: Array) -> None:
        self.told = [start]
        self.joints = start.copy()
        self.slow = np.zeros(len(start))  # how much of its way each joint still has after a tick
        self.hangs: Callable[[Array], Array] = np.zeros_like  # by posture
        self.corrects = True  # while it stands, as the safety layer does it
        self.correction = np.zeros(len(start))
        self.says: Callable[[Array], Array] = lambda joints: joints

    def read(self) -> RobotState:
        return RobotState(len(self.told) * TICK, self.says(self.joints), 0)

    def send(self, targets: JointTargets) -> JointTargets:
        if self.corrects and np.array_equal(targets.joints, self.told[-1]):
            self.correction += (targets.joints - self.joints) * TICK / 0.4
        self.told.append(targets.joints)
        goal = targets.joints + self.correction - self.hangs(targets.joints)
        self.joints = goal + self.slow * (self.joints - goal)
        return targets

    def stop(self) -> None: ...

    def fault(self, code: str, why: str) -> None: ...

    def obstacle(self, joints: Array, gripper: float) -> str | None: ...


class Line:
    """10 cm to the side, 15 cm in front of the arm."""

    def __init__(self, robot: Robot) -> None:
        self.tool = Kinematics(robot)
        start = self.tool.reach(Pose(position=(0.15, -0.05, 0.1), rotation=DOWN), robot.home)
        end = Pose(position=(0.15, 0.05, 0.1), rotation=DOWN)
        self.postures = self.tool.line(start, end, tilt=0.1, turn=0.5, steady=True)
        self.arm = Arm(start)
        self.most = 0.0  # how far the arm really was beside the line, in metres
        self.exact = Exact(self.tool, 0.3)

    def draw(self, speed: float = 0.3, *, exact: bool = True) -> float:
        """Returns how many seconds it took."""

        def look(state: RobotState, sent: JointTargets) -> None:
            x, _, z = self.tool.tool(self.arm.joints).position
            self.most = max(self.most, float(np.hypot(x - 0.15, z - 0.1)))

        with Controller(
            cast(SafetyLayer, self.arm), live=False, limit=60, stop=threading.Event(), on_tick=look
        ) as controller:
            motion = plan(self.tool, self.postures, speed)
            if exact:
                self.exact = Exact(self.tool, speed)
                controller.follow(motion, self.exact.along(self.postures))
            else:
                controller.follow(motion)
        return len(self.arm.told) * TICK


@pytest.fixture
def line(sketch: Robot) -> Callable[[], Line]:
    return lambda: Line(sketch)


def test_an_arm_that_keeps_up_is_as_fast_as_ever(line: Callable[[], Line]) -> None:
    before, now = line(), line()
    assert now.draw() == before.draw(exact=False)
    assert now.most == before.most < 0.001


def test_an_arm_that_is_only_late_is_not_slowed_down(line: Callable[[], Line]) -> None:
    """It is a centimetre behind, but on its line."""
    before, now = line(), line()
    before.arm.slow[:] = now.arm.slow[:] = 0.8
    assert now.draw() == before.draw(exact=False)


def test_an_arm_with_one_sluggish_joint_goes_slower(line: Callable[[], Line]) -> None:
    before, now = line(), line()
    before.arm.slow[:] = now.arm.slow[:] = [0.3, 0.92, 0.3, 0.3, 0.3]
    seconds = before.draw(exact=False)
    assert before.most > 0.0025
    assert seconds < now.draw() < 10 * seconds
    assert now.most < 0.002
    assert not now.exact.gave_up


def test_an_arm_that_hangs_down_stands_still_until_it_is_corrected(
    line: Callable[[], Line],
) -> None:
    """It hangs down more and more on its way to the left. To go slowly doesn't help there."""

    def hangs(joints: Array) -> Array:
        down: Array = np.array([0, 0.05, 0, 0, 0]) * (joints[0] - start)
        return down

    before, now = line(), line()
    start = before.postures[0][0]
    before.arm.hangs = now.arm.hangs = hangs
    before.draw(exact=False)
    assert before.most > 0.003
    now.draw()
    assert now.most < 0.002
    assert not now.exact.gave_up


def test_late_and_rough_readings_do_not_slow_it_down(line: Callable[[], Line]) -> None:
    chance, before, now = np.random.default_rng(0), line(), line()
    seen = [now.arm.joints]

    def says(joints: Array) -> Array:
        seen.append(joints)
        rough = seen[max(0, len(seen) - 10)] + np.radians(0.2) * chance.normal(size=5)
        step = np.radians(0.088)  # of an ordinary servo's encoder
        return cast(Array, np.round(rough / step) * step)

    now.arm.says = says
    assert now.draw() <= 1.05 * before.draw(exact=False) + 1  # it takes longer to be sure it stands


def test_an_arm_that_never_gets_there_does_not_wait_forever(line: Callable[[], Line]) -> None:
    before, now = line(), line()
    for each in (before, now):
        each.arm.hangs = lambda joints: np.array([0, 0.04, 0, 0, 0])
        each.arm.corrects = False
    assert now.draw() < before.draw(exact=False) + 2 * WAITS
    assert now.exact.gave_up
    assert now.exact.most == pytest.approx(now.most, abs=0.001)


@pytest.mark.parametrize("speed", [0.1, 0.3, 0.5, 0.9, 1])
def test_braking_keeps_the_limits_of_the_arm(
    line: Callable[[], Line], sketch: Robot, speed: float
) -> None:
    """Whatever the arm says. Or the safety layer would hold it back, and the run would end."""
    chance = np.random.default_rng(1)
    now, off = line(), np.zeros(5)

    def says(joints: Array) -> Array:
        if chance.random() < 0.1:
            off[1] = chance.choice([0, 0.2])
        return joints + off

    now.arm.says = says
    now.draw(speed)
    steps = np.diff(now.arm.told, axis=0) / TICK
    assert (abs(steps) <= sketch.max_speed * speed + 1e-9).all()
    assert (abs(np.diff(steps, axis=0)) / TICK <= sketch.max_accel + 1e-6).all()


def test_a_line_of_one_point(line: Callable[[], Line]) -> None:
    now = line()
    assert Exact(now.tool, 0.5).along(now.postures[:1])(now.arm.read()) == 1
